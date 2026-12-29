"""Private postmortems, stale source invalidation, independent sharing and as-of reporting."""

import base64
import datetime as dt
import tempfile
import unittest
from . import worklist
from unittest.mock import patch

from . import (
    collaboration,
    diagnosis,
    diagnosis_links,
    knowledge,
    local_model,
    mapping_excel,
    operations,
    report,
    test_close_support,
    workbench,
)

PLAN = dict(
    title="季度切换两侧的重复计数",
    theme="重复与粒度",
    layer="取数与映射",
    owner="开发甲",
    due="2026-12-15",
    impact="两个汇总组受影响",
    reason="内部样例维表多条版本同时生效",
    solution="先校验区间相交，再按报告日关联",
    prevention="加入维表双版本反例",
    proof="回查同一键的两组日期区间，确有相交",
)


class RootCauseTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.s = workbench.Workbench(td.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("归因甲组")["id"]
        self.q = self.s.new_project("归因乙组")["id"]
        self.a = self.create("重复借据 · 内部样例甲")
        self.b = self.create("内部样例乙 · 币种码值不正确")
        self.refs = [self.a, self.b]

    def create(self, title):
        return operations.record(
            self.s,
            dict(
                project=self.p,
                title=title,
                owner="内部成员",
                actor="经办甲",
                category="产品问题",
                priority="高",
                status="待处理",
                evidence="样本键原始证据",
            ),
        )

    def op(self, op, **args):
        return diagnosis.handle(self.s, dict(op=op, project=self.p, actor="复盘人", confirmed=True) | args)

    def submit(self, **args):
        return self.op("submit", **(dict(items=self.refs, data=PLAN) | args))

    def approve(self, record=None):
        r = record or self.submit()
        return self.op("approve", id=r["id"], version=r["version"], comment="逐条核对完毕")

    def propose(self, item, kind="产品需求"):
        return self.op("proposal", id=item["id"], version=item["version"], kind=kind)

    def change(self, **kw):
        self.a = operations.record(self.s, self.a | dict(project=self.p, actor="处理员") | kw)
        self.refs[0] = self.a

    def test_search_and_inbox_reveal_no_customer_evidence(self):
        pending = self.submit()

        def find(op="inbox", **kw):
            return [
                r
                for r in worklist.handle(self.s, dict(op=op, project=self.p) | kw)["items"]
                if r["kind"] == "diagnosis"
            ]

        self.assertEqual(find()[0]["action"], "待复核")
        self.assertNotIn("内部样例", str(find()))
        self.assertEqual(find(project=self.q), [])
        self.assertEqual(find("search", q="重复计数")[0]["id"], pending["id"])
        self.approve(pending)
        self.assertFalse(find())
        self.change(note="变化")
        self.assertEqual(find()[0]["action"], "待更新")

    def test_dashboard_source_recurrence_and_pruning(self):
        self.assertEqual(self.op("index", scope="new")["total"], 2)
        test_close_support.enable_team(self.s)
        self.change(status="已关闭", note="原复测通过", actor="复核丙")
        self.change(status="修复中", note="跨期再次出现")
        self.assertEqual(self.op("index", scope="reopened")["total"], 1)
        self.assertEqual(self.op("index", theme="重复与粒度")["items"][0]["hints"], ["重复"])
        self.assertEqual(self.op("analyze", items=self.refs)["items"][0]["reopenCount"], 1)
        self.submit()
        self.assertEqual(self.op("index", scope="new")["total"], 0)
        self.assertEqual(self.op("index", project=self.q)["total"], 0)

    def test_model_receives_no_user_text_and_cannot_invent_categories(self):
        with (
            patch.object(local_model, "_generate", return_value={"theme": "码值与字典"}) as call,
            patch.object(local_model, "status", return_value={"model": "离线"}),
        ):
            result = self.op("analyze", items=self.refs, model=True)
            self.assertEqual(result["options"][0]["theme"], "码值与字典")
            for marker in [self.a["id"], "内部成员", "样本键", "内部样例", "归因甲组"]:
                self.assertNotIn(marker, str(call.call_args))
        with patch.object(local_model, "_generate", return_value={"theme": "不存在"}):
            result = self.op("analyze", items=self.refs, model=True)
            self.assertTrue(result["notice"])
            self.assertEqual(result["mode"], "证据匹配")

    def test_manual_bucket_is_never_suggested_over_specific_hypotheses(self):
        empty = self.create("人工核实")
        with patch.object(local_model, "_generate", return_value={"theme": "待研判"}) as call:
            response = self.op("analyze", items=[empty, *self.refs], model=True)
            self.assertNotIn("待研判", str(call.call_args))
            self.assertEqual(response["options"][-1]["theme"], "待研判")
            self.assertNotEqual(response["options"][0]["theme"], "待研判")
            self.assertEqual(self.op("analyze", items=[empty], model=True)["options"][0]["theme"], "待研判")

    def test_save_does_not_infer_proof_and_invalidation(self):
        for kw in [
            dict(items=[]),
            dict(items=[self.a, self.a]),
            dict(project=self.q),
            dict(data=PLAN | dict(proof="")),
            dict(data=PLAN | dict(theme="待研判")),
            dict(confirmed=False),
        ]:
            with self.assertRaises(ValueError):
                self.submit(**kw)
        pending = self.submit()
        with self.assertRaisesRegex(ValueError, "先撤回"):
            self.submit(id=pending["id"], version=1)
        self.change(note="问题补充")
        with self.assertRaisesRegex(ValueError, "更新归因"):
            self.approve(pending)
        approved = self.approve(self.submit(id=pending["id"], version=1))
        self.assertEqual(len(self.op("related", id=self.a["id"], version=self.a["version"])["matches"]), 1)
        self.assertEqual(self.op("index")["stats"]["reviewed"], 2)
        self.change(note="报告期更正")
        self.assertFalse(self.op("guide", theme=PLAN["theme"])["private"])
        with self.assertRaisesRegex(ValueError, "已复核"):
            self.propose(approved)
        d = self.op("detail", id=approved["id"])
        self.assertTrue(d["stale"])
        self.assertEqual(d["items"][0]["version"], 3)
        self.assertEqual(d["history"][0]["facts"][0]["version"], 2)
        with self.assertRaisesRegex(ValueError, "变更原因"):
            self.submit(id=d["id"], version=3)
        with self.assertRaisesRegex(ValueError, "更新"):
            self.submit(id=d["id"], version=1)

    def test_publication_keeps_full_private_record_out_of_other_projects(self):
        approved = self.approve()
        proposal = self.propose(approved)
        self.assertNotIn(PLAN["reason"], str(proposal))
        self.assertNotIn("内部样例", str(proposal))
        item = knowledge.handle(self.s, proposal | dict(project=self.p, op="publish", confirmed=True))[0]
        self.assertEqual(len(item["projectTickets"]), 2)
        self.assertEqual(self.op("detail", id=approved["id"])["shared"][0]["item"], item["id"])
        outside = knowledge.handle(self.s, dict(project=self.q))
        desk = collaboration.handle(self.s, dict(op="products", project=self.q))["items"]
        self.assertEqual((desk[0]["evidence"], desk[0]["tickets"]), (2, []))
        for value in [
            PLAN["title"],
            "内部成员",
            self.a["id"],
            self.b["id"],
            "样本键",
            approved["id"],
            "diagnosisId",
        ]:
            self.assertNotIn(value, str(outside) + str(desk))
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("detail", id=approved["id"], project=self.q)
        with self.assertRaises(ValueError):
            knowledge.handle(self.s, proposal | dict(project=self.p, op="publish", confirmed=True))

    def test_review_queue_revalidates_source_before_sharing(self):
        approved = self.approve()
        proposal = self.propose(approved, "解决方案")
        submit = collaboration.handle(
            self.s, proposal | dict(project=self.p, op="submit", actor="甲", confirmed=True)
        )
        self.change(note="复测未通过")
        with self.assertRaisesRegex(ValueError, "已复核"):
            collaboration.handle(
                self.s,
                dict(
                    project=self.p,
                    op="resolve",
                    id=submit["id"],
                    actor="乙",
                    comment="已复核",
                    confirmed=True,
                    decision="发布",
                ),
            )
        self.assertEqual(knowledge.handle(self.s, dict(project=self.q)), [])

    def test_product_merge_is_all_or_nothing(self):
        def make(title):
            return knowledge.handle(
                self.s,
                dict(
                    project=self.q,
                    kind="产品需求",
                    op="publish",
                    title=title,
                    area="测试工具",
                    context="校验输入",
                    solution="检查批次键",
                    acceptance="考虑历史版本",
                    status="待评估",
                    confirmed=True,
                ),
            )[0]["id"]

        x, y = make("跨批次"), make("跨周期")
        collaboration.handle(self.s, dict(op="signal", project=self.p, id=x, version=1, ticket=self.b["id"]))
        approved = self.approve()
        with self.assertRaisesRegex(ValueError, "已关联"):
            self.op("link", id=approved["id"], version=2, item=y, edition=1)
        self.assertEqual(
            len(operations.case_list(self.s, dict(project=self.p, channel="product"))["items"]), 1
        )
        self.op("link", id=approved["id"], version=2, item=x, edition=1)
        self.assertEqual(
            len(operations.case_list(self.s, dict(project=self.p, channel="product"))["items"]), 2
        )
        self.assertEqual(len(self.op("detail", id=approved["id"])["linked"]), 2)

    def test_withdraw_return_and_revise_retains_evidence(self):
        r = self.submit()
        for n, op in [(1, "return"), (2, "submit"), (3, "withdraw"), (4, "save")]:
            self.op(op, id=r["id"], version=n, comment="补充复现步骤", items=self.refs, data=PLAN)
        approved = self.approve(self.submit(id=r["id"], version=5))
        with self.op("export", id=r["id"], version=approved["version"]).stream as f:
            book = mapping_excel.read_workbook("复盘.xlsx", base64.b64encode(f.read()).decode())
        self.assertEqual(len(book["sheets"]), 5)
        self.assertEqual(len(book["sheets"][2]["rows"]), 8)
        self.assertEqual(len(book["sheets"][3]["rows"]), 15)
        with self.assertRaisesRegex(ValueError, "内部"):
            self.op("export", id=r["id"], version=7, confirmed=False)

    def test_as_of_report_does_not_leak_private_text_or_later_changes(self):
        today = dt.datetime.now(report.CST).date()
        self.approve()
        tomorrow = dt.datetime.combine(today + dt.timedelta(days=1), dt.time(12), report.CST)
        with patch("time.time", return_value=tomorrow.timestamp()):
            self.change(note="重新核实")
        rows = diagnosis_links.report_rows(self.s, self.p)
        for end, state in [(today, "已复核"), (tomorrow.date(), "待更新")]:
            sections = []
            report._diagnosis_block(rows, today, end, [], sections, {})
            self.assertEqual(sections[0]["rows"][0][-1], state)
            self.assertNotIn("内部", str(sections))
