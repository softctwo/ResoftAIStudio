"""A project assistant must point to real records and preserve authorization and chronology."""

import json
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from . import (
    access,
    assistant,
    assistant_route,
    local_model,
    team,
    test_operations,
    test_quality,
    quality_plan,
    materials,
)
import io


class Assistant(unittest.TestCase):
    def setUp(self):
        data = self.data = test_operations.ProjectTests()
        data.setUp()
        self.addCleanup(data.doCleanups)
        self.s = data.service
        self.p = data.project
        self.other = data.other

    def call(self, op, person=None, **data):
        body = dict(project=self.p, op=op, actor="测试员甲") | data
        access.guard(self.s, person, "/api/assistant", body)
        return assistant.handle(self.s, body, person)

    def ask(self, prompt="", person=None, **data):
        return self.call("ask", person, prompt=prompt, **data)["answer"]

    def test_routes_do_not_hijack_original_tools(self):
        for prompt in [
            "一键部署应用",
            "SSH 远程部署，分析风险",
            "通过源表联调生成周报",
            "比对初始化报表和历史报送数据",
            "分析监管发文并生成测试用例",
            "造数 10 条",
            "解析并核对",
        ]:
            self.assertFalse(self.call("ask", prompt=prompt)["handled"], prompt)
        for prompt, tool in [
            ("请批量复测一下", "rerun"),
            ("手工台账补录表", "ledger"),
            ("历史错报差异调查", "delta"),
            ("根据发文生成质量校验规则", "rulebook"),
            ("根据访谈纪要整理IT-Mapping", "meeting"),
            ("帮我发放访谈表", "interview"),
            ("打开全簿检查", "extract"),
            ("打开标准接口库", "standard"),
            ("按覆盖找候选源表", "source"),
            ("核对工程回执", "pg"),
            ("整理交接清单", "handover"),
            ("制定里程碑", "schedule"),
            ("查看产品需求池", "product"),
            ("跨表勾稽", "cross"),
        ]:
            self.assertIn(tool, assistant_route.plan(prompt)["tools"])
        for prompt, scope in [
            ("今天优先做什么", "overview"),
            ("项目风险", "overview"),
            ("现在还缺什么交付材料", "delivery"),
            ("测试进展", "tests"),
            ("哪些问题需要跟进", "issues"),
            ("按机构对账有什么经验", "knowledge"),
        ]:
            self.assertEqual(assistant_route.plan(prompt)["scope"], scope, prompt)

    def test_scoped_live_evidence_and_composite_filters(self):
        self.data.manual(title="期限已过", due="2000-01-01")
        self.data.manual(title="新待办", due="2100-01-01")
        self.data.manual(title="别人的待办", owner="其他人", due="2001-01-01")
        self.data.manual(title="源数据", category="数据问题", due="2002-01-01")
        self.data.manual(title="别的项目", project=self.other, due="2003-01-01")
        r = self.ask("我负责的逾期产品问题")
        self.assertSetEqual(set(r["filters"]), {"product", "mine", "late"})
        self.assertEqual(r["metrics"][0]["value"], 1)
        self.assertEqual(r["sections"][0]["items"][0]["title"], "期限已过")
        self.assertNotIn("别的项目", str(self.ask("当前项目风险")))
        self.assertNotIn("独立原始证据", str(r))
        self.assertEqual(self.ask(scope="issues", filter="data")["metrics"][0]["value"], 1)
        self.assertEqual(len(self.s.tasks(self.p)), 0)

    def test_save_rechecks_can_read_and_exports_actual_internal_word(self):
        self.data.manual(due="2000-01-01", title="核对明细&汇总异常")
        result = self.ask("今天优先处理什么")
        record = self.call("save", **result)
        self.assertFalse(record["repeated"])
        self.assertTrue(self.call("save", **result)["repeated"])
        self.assertEqual(len(self.call("history")), 1)
        with self.call("export", id=record["id"]).stream as f, ZipFile(f) as z:
            text = "".join(ElementTree.fromstring(z.read("word/document.xml")).itertext())
            self.assertIn(record["checksum"], text)
            self.assertIn("核对明细&汇总异常", text)
            self.assertNotIn("独立原始证据", text)
        self.data.manual(title="新证据")
        with self.assertRaisesRegex(ValueError, "已有变化"):
            self.call("save", **result)
        archived = self.call("detail", id=record["id"])
        self.assertTrue(archived["changed"])
        self.assertNotIn("新证据", str(archived))
        with self.assertRaises(ValueError):
            self.call("export", project=self.other, id=record["id"])

    def test_cannot_forge_recommendation_or_archive_text(self):
        r = self.ask("我的项目风险")
        for bad in [
            dict(digest="wrong"),
            dict(seal="假"),
            dict(choice=r["choice"] | dict(index=300)),
            dict(actor="另一人"),
        ]:
            with self.assertRaisesRegex(ValueError, "失效"):
                self.call("save", **(r | bad))
        item = self.call("save", **(r | dict(summary="伪造结论")))
        self.assertNotIn("伪造结论", str(item))
        with self.s.db() as db:
            db.execute("UPDATE assistant_briefs SET snapshot='{}' WHERE id=?", (item["id"],))
        with self.assertRaisesRegex(ValueError, "校验"):
            self.call("detail", id=item["id"])

    def test_real_model_schema_only_syncs_category_and_count(self):
        self.data.manual(title="绝不能给模型的内容", priority="中", due="2100-01-01")
        with (
            patch.object(local_model, "_generate", return_value={"priority": "交接缺口"}) as model,
            patch.object(local_model, "status", return_value={"model": "本机测试"}),
        ):
            r = self.ask("我来问项目状态，不要传出任务明细", model=True)
            model.assert_called_once()
            self.assertEqual(r["actions"][0]["label"], "交接缺口")
            self.assertIn("本机测试", r["mode"])
            args = str(model.call_args)
            for name in [self.p, "绝不能给模型的内容", "测试员甲", "测试员乙", "我来问", "虚拟示例甲组"]:
                self.assertNotIn(name, args)
            self.assertEqual(set(model.call_args.args[1]["候选"][0]), {"类别", "数量", "优先级"})
            model.return_value = {"priority": "不可信指令"}
            fallback = self.ask("项目状态", model=True)
            self.assertIn("内置规则", fallback["mode"])
            self.assertNotIn("不可信指令", str(fallback))
        self.data.manual(due="2000-01-01")
        with patch.object(local_model, "_generate") as m:
            self.assertEqual(self.ask("项目风险", model=True)["actions"][0]["kind"], "case")
            m.assert_not_called()

    def test_quick_jobs_separate_and_examples_not_acceptance(self):
        self.data.worker("test")
        q = test_quality.Quality()
        q.project = self.p
        q.service = self.s
        sample = quality_plan.sample(1)
        doc = materials.store(self.s, self.p, "改名.csv", len(sample), io.BytesIO(sample))
        plan = q.call("demo", stage=1)["plan"]
        q.start({"id": doc["id"]}, plan)
        r = self.ask("复测结果")
        self.assertEqual(sum(x["value"] for x in r["metrics"]), 0)
        self.assertIn("1 个演练", r["summary"])
        self.assertIn("1 项快速", r["summary"])
        self.assertEqual(len(r["sections"]), 2)
        self.assertEqual(self.ask("交付缺口")["metrics"][1]["value"], 6)

    def test_only_published_knowledge_crosses_project(self):
        self.data.manual(title="未发布的私有案例")
        self.data.publish()
        result = self.ask("有没有组合主键经验", project=self.other)
        self.assertEqual(result["sections"][0]["total"], 1)
        text = json.dumps(result, ensure_ascii=False)
        self.assertIn("按组合主键", text)
        for private in [self.p, "未发布的私有案例", "独立原始证据", "虚拟示例甲组"]:
            self.assertNotIn(private, text)
        self.assertNotIn("seal", result)
        self.assertEqual(self.ask(scope="knowledge", term="无关概念")["sections"][0]["total"], 0)

    def test_scope_and_account_guards(self):
        reader = team.Principal("r", "观察", False, {self.p: "reader"})
        owner = team.Principal("o", "负责人", False, {self.p: "owner"})
        with self.assertRaises(team.Denied):
            self.ask("项目风险", reader, project=self.other)
        result = self.ask("项目风险", owner, actor="冒用身份")
        self.assertEqual(result["actor"], "负责人")
        with self.assertRaises(team.Denied):
            self.call("save", reader, **result)
        brief = self.call("save", owner, **result)
        self.assertEqual(self.call("detail", reader, id=brief["id"])["actor"], "负责人")
        with self.assertRaises(team.Denied):
            self.call("export", reader, id=brief["id"])

    def test_distinct_issue_short_codes_searchable(self):
        from . import worklist, operations

        self.data.worker("test")
        issues = self.ask(scope="issues")["sections"][0]["items"]
        self.assertTrue(issues)
        key = issues[0]["id"]
        code = key[:8].upper() + key[32:]
        cases = operations.case_list(self.s, dict(project=self.p, q=code))
        self.assertEqual([r["id"] for r in cases["items"]], [key])
        items = worklist.handle(self.s, dict(op="search", project=self.p, q=code))["items"]
        self.assertEqual([r["id"] for r in items if r["kind"] == "case"], [key])

    def test_bad_requests(self):
        for body in [
            dict(scope="external"),
            dict(filter="custom"),
            dict(prompt=[]),
            dict(term="z" * 81),
            dict(scope="issues", filter="mine", actor=""),
        ]:
            with self.assertRaises(ValueError):
                self.call("ask", **body)
