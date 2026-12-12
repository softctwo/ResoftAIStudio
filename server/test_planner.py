"""The intent router is entirely local. No prompt can itself run a deployment."""

import unittest

from server.planner import suggest


class PlannerTests(unittest.TestCase):
    def test_workbench_prompts(self):
        prompts = {
            "对比G01初始化与历史报送数据，定位原因": ["compare", "cause"],
            "分析 IT-Mapping 生成 ETL 并造 50 条数据进行监管数据测试": ["etl", "test"],
            "生成项目周报": ["weekly"],
            "解读监管发文": ["policy"],
            "跨监管制度校验": ["cross"],
            "监管报送数据合规性检查": ["compliance"],
            "对明细进行比对并归因": ["detail", "cause"],
            "按元数据做业务分析，编写 ETL 并造数验证": ["metadata", "etl"],
            "请生成项目交付文档": ["delivery"],
        }
        for prompt, expected in prompts.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(suggest(prompt), expected)

    def test_comparison_granularity(self):
        self.assertEqual(suggest("比对初始化与历史报送数据"), ["compare"])
        self.assertEqual(suggest("逐笔比对历史报送明细"), ["detail"])
        self.assertEqual(suggest("检查明细数据是否合规"), ["compliance"])
        self.assertEqual(suggest("对比 Ｇ０１ 和 ＥＡＳＴ 明细数据"), ["cross"])
        self.assertEqual(suggest("1104、EAST 跨制度校验"), ["cross"])

    def test_paraphrases_without_keyword_rules(self):
        prompts = {
            "帮我编写数据转换脚本": ["etl"],
            "梳理字段关系": ["metadata"],
            "检查数据完整性": ["test"],
            "找出发生变化的记录": ["detail"],
            "提取通知中的填报要求": ["policy"],
            "整理项目验收材料": ["delivery"],
            "追踪误差的来源": ["cause"],
        }
        for prompt, expected in prompts.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(suggest(prompt), expected)

    def test_distinct_ordered_and_bounded(self):
        self.assertEqual(
            suggest("生成周报，监管数据测试，生成 ETL 并造数，解读发文，分析元数据，生成周报"),
            ["policy", "metadata", "etl", "test"],
        )
        self.assertEqual(
            suggest("比对历史报表，再比对明细并归因，生成周报"),
            ["compare", "detail", "cause", "weekly"],
        )
        self.assertEqual(suggest("造数，生成 ETL，再做造数验证"), ["etl"])

    def test_abstain_when_unclear_or_negated(self):
        for text in (
            "",
            None,
            "帮我分析一下",
            "监管数据",
            "数据比对",
            "明细数据",
            "今天天气怎么样",
            "abcxyz",
            "不想做监管数据测试",
            "字" * 4001,
        ):
            with self.subTest(text=str(text)[:20]):
                self.assertEqual(suggest(text), [])
        self.assertEqual(suggest("不要生成周报，请做合规检查"), ["compliance"])

    def test_deployment_requires_explicit_standalone_intent(self):
        for prompt in ("一键应用部署", "部署到本地沙箱", "请帮我部署版本 1.0.0", "回滚本地应用"):
            self.assertEqual(suggest(prompt), ["deploy"])
        for prompt in ("通过 SSH 部署应用", "AI远程部署应用", "请把 1.0.0 发布到 UAT"):
            self.assertEqual(suggest(prompt), ["ssh"])
        for prompt in (
            "ssh",
            "不要部署",
            "我不想部署",
            "是否部署成功",
            "如何使用 SSH 部署应用？",
            "在服务器上通过 SSH 回滚版本",
            "我已通过SSH部署应用",
            "部署失败日志",
            "部署后生成项目周报",
            "测试数据后再部署",
            "解读监管发文，再远程发布应用",
            "先在沙箱部署，然后在远程服务器部署",
            "部署脚本",
            "本地部署和 SSH 部署",
        ):
            with self.subTest(prompt=prompt):
                self.assertTrue(set(suggest(prompt)).isdisjoint({"deploy", "ssh"}))


if __name__ == "__main__":
    unittest.main()
