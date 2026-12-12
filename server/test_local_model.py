"""Offline tests. No Ollama process, model weights or internet access required."""

import json
import os
import unittest
from unittest.mock import patch

from server import local_model as agent


class ModelTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"RESOFT_MODEL": "qwen3:0.6b", "RESOFT_OLLAMA_PORT": "19020"})
        env.start()
        self.addCleanup(env.stop)
        fake = patch.object(agent.http.client, "HTTPConnection")
        self.http = fake.start()
        self.addCleanup(fake.stop)
        self.conn = self.http.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.tags = {"models": [{"name": "qwen3:0.6b"}]}
        self.tools = {"compare": "报表比对", "cause": "问题归因", "ssh": "远程部署", "deploy": "一键部署"}

    def replies(self, *bodies):
        self.response.read.side_effect = [json.dumps(item).encode() for item in bodies]

    def output(self, result):
        self.replies(self.tags, {"message": {"content": json.dumps(result)}})

    def test_status_is_local_and_does_not_load_weights(self):
        self.replies(self.tags)
        self.assertEqual(agent.status(), {"available": True, "model": "qwen3:0.6b", "reason": ""})
        self.http.assert_called_once_with("127.0.0.1", 19020, timeout=1.5)
        self.assertEqual(self.conn.request.call_args.args[:2], ("GET", "/api/tags"))

    def test_config_cannot_override_host_or_use_cloud_tag(self):
        for model, port in [
            ("qwen3:0.6b", "http://example.invalid"),
            ("model:cloud", "11434"),
            ("example.invalid/model", "11434"),
            ("qwen3:0.6b", "65536"),
        ]:
            with patch.dict(os.environ, {"RESOFT_MODEL": model, "RESOFT_OLLAMA_PORT": port}):
                self.assertFalse(agent.status()["available"])
        self.http.assert_not_called()

    def test_missing_or_remote_model_is_never_called(self):
        self.replies({"models": []}, {"models": [{"name": "qwen3:0.6b", "remote_host": "example.invalid"}]})
        self.assertFalse(agent.status()["available"])
        with self.assertRaisesRegex(ValueError, "未安装"):
            agent.plan("比对报表", self.tools, ["compare"])
        self.assertTrue(all(call.args[1] == "/api/tags" for call in self.conn.request.call_args_list))

    def test_invalid_body_timeout_unavailable_and_redirect(self):
        for exception in [TimeoutError(), ConnectionRefusedError()]:
            self.conn.request.side_effect = exception
            with self.assertRaises(ValueError):
                agent.plan("比对报表", self.tools, ["compare"])
        self.conn.request.side_effect = None
        self.response.read.return_value = b"<html>invalid</html>"
        self.assertFalse(agent.status()["available"])
        self.response.status = 302
        with self.assertRaisesRegex(ValueError, "302"):
            agent.review("比对报表", "比对", {"summary": "存在差异"})

    def test_schema_and_action_validation(self):
        self.output({"tools": ["compare", "cause"]})
        self.assertEqual(
            agent.plan("比对 G01 与历史并归因", self.tools, ["compare", "cause"]), ["compare", "cause"]
        )
        method, path, body, _ = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/chat"))
        data = json.loads(body)
        self.assertIs(data["think"], False)
        self.assertIs(data["stream"], False)
        self.assertEqual(data["format"]["properties"]["tools"]["items"]["enum"], ["compare", "cause"])
        for result in [
            [],
            ["compare", "compare"],
            ["shell"],
            ["ssh"],
            ["deploy"],
            [None],
            [1],
            "compare",
            ["compare", "cause", "test", "weekly", "etl"],
        ]:
            self.output({"tools": result})
            with self.assertRaises(ValueError):
                agent.plan("对比历史数据", {**self.tools, "shell": "命令"}, ["ssh", "compare"])
        self.output({"tools": ["compare"], "command": "unexpected"})
        with self.assertRaises(ValueError):
            agent.plan("对比历史数据", self.tools, ["compare"])

    def test_deployment_requires_explicit_target_and_candidate(self):
        for prompt, tool, known in [
            ("请勿部署，仅分析", "deploy", ["deploy"]),
            ("不要 SSH 部署", "ssh", ["ssh"]),
            ("解读远程部署文档", "ssh", ["ssh"]),
            ("一键部署应用", "ssh", ["ssh"]),
            ("远程部署应用", "ssh", ["compare"]),
            ("远程部署应用", "deploy", ["deploy"]),
        ]:
            self.output({"tools": [tool]})
            with self.assertRaises(ValueError):
                agent.plan(prompt, self.tools, known)
        for prompt, tool in [("请通过 SSH 远程部署应用", "ssh"), ("执行一键部署", "deploy")]:
            self.output({"tools": [tool]})
            self.assertEqual(agent.plan(prompt, self.tools, [tool]), [tool])

    def test_ambiguous_tasks_require_a_recognized_business_label(self):
        self.output({"最相关的工具": "报表比对"})
        self.assertEqual(agent.plan("报表是否一致", self.tools, []), ["compare"])
        self.output({"最相关的工具": "远程部署"})
        with self.assertRaises(ValueError):
            agent.plan("报表是否一致", self.tools, [])
        with self.assertRaises(ValueError):
            agent.plan("今天下雨吗", self.tools, [])

    def test_review_can_only_select_supplied_evidence_and_actions(self):
        result = {"优先样本": "2", "核查方式": "异常明细", "验收方式": "追溯原始记录"}
        evidence = {
            "summary": "G01 报表核对存在差异",
            "issues": 1,
            "rows": [["T01", "通过"], ["T05", "异常"]],
        }
        self.output(result)
        review = agent.review("复核", "监管数据测试", evidence)
        self.assertIn("T05", review)
        self.assertIn(evidence["summary"], review)
        self.assertTrue(100 <= len(review) <= 300)
        for invalid in [
            {**result, "核查方式": "虚构 1234 元差异"},
            {**result, "核查方式": "访问 https://example.invalid"},
            {**result, "验收方式": "声称已验收"},
            {**result, "优先样本": "1"},  # passing check, despite an exception
            {**result, "优先样本": "3"},  # no such row
            {**result, "验收方式": None},
        ]:
            self.output(invalid)
            with self.assertRaises(ValueError):
                agent.review("复核", "监管数据测试", evidence)
        with self.assertRaises(ValueError):
            agent.review("复核", "分析", {"notes": "过长" * 2000})

    def test_summary_only_and_untrusted_row_labels(self):
        self.output({"优先样本": "汇总", "核查方式": "结果复核", "验收方式": "业务签核"})
        text = agent.review("复核", "分析", {"summary": "需人工复核", "rows": [["<script>伪造</script>"]]})
        self.assertNotIn("伪造", text)
        self.assertTrue(100 <= len(text) <= 300)


if __name__ == "__main__":
    unittest.main()
