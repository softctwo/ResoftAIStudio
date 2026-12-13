"""Verify that unchanged issued questions survive unrelated edits, with no implicit approval."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import (
    brief_carry,
    briefings,
    mapping_store,
    team,
    test_brief_dispatch as helper,
    test_brief_focus as sample,
)

kit = helper.kit


class Carry(TestCase):
    setUp = sample.Focus.setUp
    op = sample.Focus.op
    start = sample.Focus.start
    prepare = sample.Focus.prepare
    batch = sample.Focus.batch
    issue = sample.Focus.issue
    export = sample.Focus.export
    accept = sample.Focus.accept
    check = sample.Focus.check
    note = kit.Kit.note
    workbook = kit.Kit.workbook

    def advance(self, base=1):
        mapping_store.save(self.s, self.p, self.raw, base, "调整其他接口")

    def plan(self, **kw):
        return self.op("briefCarryPlan", self.eng, **(dict(version=1, demo=False) | kw))

    def commit(self, p, **kw):
        return self.op(
            "briefCarrySave",
            self.eng,
            **(
                dict(
                    version=p["before"],
                    demo=p["demo"],
                    offset=p["offset"],
                    confirmed=True,
                    token=p["token"],
                    ids=[r["id"] for r in p["items"] if not r["hold"]],
                    note="核实变更单 XK-08",
                )
                | kw
            ),
        )

    def test_earlier_role_forms_survive_for_exact_rows_only(self):
        issue = self.issue(self.batch())
        self.assertEqual(self.op("briefCarryIndex", self.eng)["groups"], [])
        form = helper.opened(self.export(issue))
        helper.fill(form, "S001-Q008", kit.reply("按本场独立业务口径计算余额"))
        ready = kit.file(form)
        self.raw["sheets"][2]["rows"][5][2] = "更名后需要重新核实范围"
        self.advance()
        self.assertIn("需衔接新版", self.check([ready])["files"][0]["error"])
        p = self.plan()
        self.assertEqual([(r["scene"], bool(r["hold"])) for r in p["items"]], [("S5", True), ("S4", False)])
        self.assertIn("场景或筛选", p["items"][0]["hold"])
        self.assertNotIn("ODS_", str(p))
        with self.assertRaisesRegex(ValueError, "勾选"):
            self.commit(p, ids=[r["id"] for r in p["items"]])
        receipt = self.commit(p)
        self.assertEqual(len(receipt["items"]), 1)
        self.assertEqual(self.op("briefCarryIndex", self.eng)["groups"][0]["total"], 1)
        helper.fill(form, "S002-Q008", kit.reply("仍待确认", status="需补证"))
        mixed = self.check([kit.file(form)])
        self.assertIn("S002", mixed["files"][0]["error"])
        self.assertFalse(mixed["items"])
        preview = self.check([ready])
        self.assertEqual(preview["stats"]["fresh"], 1)
        self.accept([ready], preview)
        stats = self.op("briefDispatch", self.eng, id=issue["record"]["id"])
        self.assertEqual(stats["roles"][helper.BUS]["resolved"], 1)
        self.assertEqual(stats["roles"][helper.BUS]["unlinked"], 2)
        with self.assertRaisesRegex(ValueError, "需衔接新版"):
            self.export(issue)
        self.assertEqual(self.check([ready])["stats"]["fresh"], 0)
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)

    def test_keep_original_single_form_through_multiple_revisions_and_allow_draft(self):
        a = self.batch()
        initial = self.op("briefDetail", self.eng, id=a["ids"][0])
        original = initial["packet"]
        single = self.workbook(initial)
        kit.fill(single, "Q008", kit.reply("余额取自信贷系统，以元计"))
        first = self.note(initial, "Q001", kit.reply("逐笔按合同核对"))
        first = self.note(first, "Q010", kit.reply("审批记录待验", status="需补证"))
        old = self.op("briefDetail", self.eng, id=first["record"]["id"])
        self.advance()
        for v in (1, 2):
            receipt = self.commit(self.plan(version=v))
            self.assertEqual(receipt["answered"], 2)
            row = next(r for r in receipt["items"] if r["title"] == initial["record"]["title"])
            new = self.op("briefDetail", self.eng, id=row["id"])
            self.assertEqual(new["record"]["kind"], "批量衔接")
            p = new["packet"]
            self.assertEqual(p["cards"], original["cards"])
            self.assertEqual(p["tag"], original["tag"])
            self.assertNotEqual(p["stamp"], original["stamp"])
            self.assertEqual(p["change"]["carry"]["batch"], receipt["batch"])
            self.assertEqual(p["answers"], first["packet"]["answers"])
            self.assertEqual(p["source"]["version"], v + 1)
            self.assertFalse(new["latest"]["stale"])
            if v == 1:
                self.advance(2)
        self.assertEqual(self.op("briefDetail", self.eng, id=old["record"]["id"])["packet"], old["packet"])
        result = self.op("briefCheck", self.eng, file=kit.file(single), **kit.identity(new))
        self.assertEqual(result["items"][0]["status"], "新增")
        draft = self.op("briefPreview", self.eng, **kit.identity(new))
        self.assertEqual(draft["counts"]["statements"], 1)
        self.assertNotIn("审批记录待验", str(draft))

    def test_dependency_and_order_changes_need_individual_review(self):
        self.batch(["S1", "S2"])
        book = deepcopy(self.raw)

        def fields(n):
            return self.raw["sheets"][n]["rows"]

        for i, token in enumerate(
            ["源表定义", "场景或筛选", "目标字段或行号", "目标表定义", "字段映射", "访谈问题"], 1
        ):
            self.raw = deepcopy(book)
            if i == 1:
                fields(4).append(["信贷", "ODS_LOAN", "OTHER_COL", "测试", "TEXT"])
            elif i == 2:
                fields(2)[1][2] = "不同范围"
            elif i == 3:
                fields(1)[1], fields(1)[2] = fields(1)[2], fields(1)[1]
            elif i == 4:
                fields(0)[1][2] = "定义变更"
            elif i == 5:
                fields(3)[2][5] = "直取"
            else:
                fields(6).append(["I-01", "R_LOAN", "acct_no", "编号待核"])
            self.advance(i)
            self.assertIn(token, next(r["hold"] for r in self.plan()["items"] if r["scene"] == "S1"))

    def test_permission_stale_token_paging_and_transaction_rollback(self):
        args = self.batch()
        self.advance()
        with self.assertRaises(team.Denied):
            self.op("briefCarryIndex", self.reader)
        with self.assertRaises(team.Denied):
            self.op("briefCarrySave", self.eng, project=self.q)
        for invalid in (
            dict(demo=0),
            dict(version=True),
            dict(offset=-1),
            dict(version=3),
            dict(offset=True),
        ):
            with self.assertRaises(ValueError):
                self.plan(**invalid)
        with patch.object(brief_carry, "PAGE", 1):
            a, b = self.plan(), self.plan(offset=1)
            self.assertTrue(a["more"])
            self.assertFalse(b["more"])
            self.assertNotEqual(a["items"][0]["id"], b["items"][0]["id"])
            with self.assertRaisesRegex(ValueError, "勾选"):
                self.commit(a, ids=[b["items"][0]["id"]])
        p = self.plan()
        for wrong in (
            dict(confirmed=False),
            dict(ids=[]),
            dict(ids=args["ids"] * 2),
            dict(note=""),
            dict(token="x"),
        ):
            with self.assertRaises(ValueError):
                self.commit(p, **wrong)
        save = briefings.save

        def fail(*args, **kw):
            r = save(*args, **kw)
            if fail.mock.call_count == 2:
                raise RuntimeError("意外中断")
            return r

        with patch.object(briefings, "save", side_effect=fail) as fail.mock:
            with self.assertRaisesRegex(RuntimeError, "中断"):
                self.commit(p)
        self.assertEqual(self.plan(), p)
        self.note(self.op("briefDetail", self.eng, id=args["ids"][0]), "Q008", kit.reply("并发记录"))
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.commit(p)
        fresh = self.plan()
        self.advance(2)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.commit(fresh)

    # Changes in indirect dependencies must not be silently skipped, even when the questions look identical.
    def test_code_and_attached_original(self):
        from . import test_brief_alignment as align

        self.raw = align.fixture(False)
        sheets = {s["name"]: s["rows"] for s in self.raw["sheets"]}
        link = sheets["字段映射"][2]
        link[2:6] = ["贷款", "ODS_LOAN", "PRIN_FEN", "码值映射"]
        link[7] = "R1"
        link[13] = "接口原始口径"
        self.raw["sheets"].append(dict(name=link[13], rows=[["A"]]))
        codes = sheets["码值转换"]
        codes.extend([["R1", "A", "01"], ["OTHER", "A", "02"]])
        self.advance(0)
        kit.Kit.build(self, self.input | dict(scene="S1", version=1, title="项目提纲", text=""))
        codes[2][2] = "11"
        self.advance()
        self.assertFalse(self.plan()["items"][0]["hold"])
        codes[1][2] = "11"
        self.advance(2)
        self.assertIn("码值转换变化", self.plan()["items"][0]["hold"])
        self.raw["sheets"][-1]["rows"][0][0] = "B"
        self.advance(3)
        self.assertIn("原始附表", self.plan()["items"][0]["hold"])

    def test_project_dictionary_always_requires_individual_review(self):
        from . import test_brief_alignment as align, test_interviews as interview, test_customer

        self.raw = align.fixture(False)
        self.advance(0)
        asset = interview.InterviewTest.asset(self)
        kit.Kit.build(
            self,
            self.input
            | dict(
                scene="S1", version=1, title="项目提纲", text="", source=dict(asset=asset, table="T_LEDGER")
            ),
        )
        self.advance()
        plan = self.plan()
        self.assertFalse(plan["items"][0]["hold"])
        interview.InterviewTest.asset(self, test_customer.NEW)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.commit(plan)
        self.assertIn("来源字典", self.plan()["items"][0]["hold"])

    def test_demo_group_and_manual_template_are_isolated(self):
        self.batch()
        kit.Kit.build(self, self.input | dict(scene="S1", version=1, title="合成练习", text=""))
        self.advance()
        inquiry = self.op("briefCarryIndex", self.eng)
        self.assertEqual([r["total"] for r in inquiry["groups"]], [2, 1])
        d = self.plan(demo=True)
        p = self.plan()
        with self.assertRaisesRegex(ValueError, "勾选"):
            self.commit(p, ids=[d["items"][0]["id"]])
        self.assertEqual(self.commit(d)["items"][0]["title"], "合成练习")
        self.assertEqual(self.plan()["token"], p["token"])
