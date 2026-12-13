"""Exercise real workbook writes, independent approval, version drift and stable reply identities."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import mapping_store, test_interviews, test_briefings as helper, team, test_customer, worklist

identity = helper.identity
reply = helper.reply


def fixture(defects=True):
    raw = test_interviews.fixture()
    sheets = {s["name"]: s["rows"] for s in raw["sheets"]}
    sheets["目标表目录"][1][1] = "R_LOAN"
    if defects:
        sheets["目标字段"][2][2] = "ACCT_NO"
    sheets["目标字段"].extend(
        [
            ["T1", "F3", "" if defects else "CCY", "币种", "VARCHAR(10)", "N", "Y"],
            ["T1", "F4", "BIZ_DATE", "业务日", "DATE", "N", "N"],
        ]
    )
    sheets["取数场景"].append(["S2", "T1", "第二细分场景"])
    sheets["字段映射"].extend([["S1", "F3"], ["S1", "F4"]] + [["S2", "F" + str(k)] for k in range(1, 5)])
    return raw


class Corrections(TestCase):
    op = helper.Kit.op
    build = helper.Kit.build
    note = helper.Kit.note
    workbook = helper.Kit.workbook
    check = helper.Kit.check
    merge = helper.Kit.merge

    def setUp(self):
        helper.Kit.setUp(self)
        self.other = team.Principal("z", "实施丙", False, {self.p: "engineer"})
        self.lead = team.Principal(self.eng.id, "另填姓名", True, {self.p: "engineer"})
        self.edits = [
            dict(id="F" + str(i), name=n, basis="接口编号-03")
            for i, n in enumerate(["acct_no", "BALANCE_FEN", "CCY"], 1)
        ]
        self.noteText = dict(note="按接口签字页-01核实", confirmed=True)

    def start(self, broken=True):
        self.raw = fixture(broken)
        mapping_store.save(self.s, self.p, self.raw, 0, "首次归档")
        b = self.build(self.input | dict(scene="S1", version=1, title="本期目标接口", text=""))
        x = self.note(b, "Q001", reply())
        a = self.note(x, "Q007", reply("账号按原样保持前导零"))
        return self.note(a, "Q008", reply("取自 ODS_LOAN.PRIN_FEN，原样报送"))

    def preview(self, b, rows=None):
        return self.op("briefNamePreview", self.eng, **identity(b), rows=self.edits if rows is None else rows)

    def submit(self, b):
        v = self.preview(b)
        pending = self.op(
            "briefNameSubmit", self.eng, **identity(b), rows=v["rows"], token=v["token"], **self.noteText
        )
        self.assertEqual(pending["record"]["kind"], "核名待复核")
        self.assertTrue(pending["own"])
        return pending

    def action(self, kind, b, by=None):
        return self.op(
            "briefName" + kind,
            by or self.reviewer,
            **identity(b),
            token=b["packet"]["change"]["identity"]["token"],
            **self.noteText,
        )

    def sync(self, b, preview=None):
        v = preview or self.op("briefSyncPreview", self.eng, **identity(b))
        return self.op("briefSync", self.eng, **identity(b), token=v["token"], **self.noteText)

    def test_scope_rejects_foreign_ids_collisions_payloads_and_tamper(self):
        b = self.start()
        for bad in [[], self.edits[:-1], self.edits + [self.edits[0]]]:
            with self.assertRaises(ValueError):
                self.preview(b, bad)
        for v in [
            dict(id="F4"),
            dict(id="F2"),
            dict(id="other"),
            dict(basis=""),
            dict(name="biz_date"),
            dict(name="Balance_Fen"),
            dict(name="I.TABLE"),
            dict(type="Y"),
            dict(name=""),
            dict(name="a--b"),
        ]:
            with self.assertRaises(ValueError):
                self.preview(b, [self.edits[0] | v] + self.edits[1:])
        with self.assertRaises(ValueError):
            self.op("briefNameSubmit", self.eng, **identity(b), rows=self.edits, token="old", **self.noteText)
        with self.assertRaises(team.Denied):
            self.op("briefNamePreview", self.eng, **identity(b), project=self.q, rows=self.edits)
        with self.assertRaises(ValueError):
            self.op("briefNamePreview", None, **identity(b), project=self.q, rows=self.edits)
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)

    def test_review_is_independent_and_atomic_across_shared_scenes(self):
        b = self.start()
        template = self.workbook(b)
        v = self.preview(b)
        self.assertEqual([x["id"] for x in v["scopes"]], ["S1", "S2"])
        self.assertEqual(v["impact"]["cells"], 2)
        self.assertEqual(v["alignment"]["counts"]["需复核"], 2)
        pending = self.submit(b)
        self.assertFalse(self.op("briefDetail", self.reviewer, **identity(pending))["own"])

        def pending_names():
            return worklist.handle(self.s, dict(op="inbox", project=self.p, q="核名待复核"))["items"]

        self.assertEqual([r["id"] for r in pending_names()], [pending["record"]["id"]])
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)
        with self.assertRaisesRegex(ValueError, "待复核"):
            self.note(pending, "Q002", reply())
        with self.assertRaises(team.Denied):
            self.action("Withdraw", pending, self.other)
        with self.assertRaises(team.Denied):
            self.action("Approve", pending, self.lead)
        with self.assertRaises(team.Denied):
            self.action("Approve", pending, self.eng)
        with patch("server.briefings.save", side_effect=ValueError("终止写入")):
            with self.assertRaisesRegex(ValueError, "终止写入"):
                self.action("Approve", pending)
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)
        accepted = self.action("Approve", pending)
        self.assertEqual(pending_names(), [])
        self.assertEqual(accepted["record"]["version"], 2)
        self.assertFalse(accepted["latest"]["stale"])
        self.assertEqual(accepted["packet"]["defects"], 0)
        self.assertEqual(mapping_store.load(self.s, self.p, 1)["book"], self.raw)
        self.raw["sheets"][1]["rows"][2][2] = "BALANCE_FEN"
        self.raw["sheets"][1]["rows"][3][2] = "CCY"
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)
        with self.assertRaisesRegex(ValueError, "其他版本"):
            self.action("Approve", pending)
        helper.fill(template, "Q008", reply("旧题号"))
        with self.assertRaisesRegex(ValueError, "题目"):
            self.check(accepted, template)
        p = accepted["packet"]
        self.assertEqual(p["answers"]["Q008"]["status"], "需补证")
        self.assertEqual(accepted["record"]["resolved"], 1)
        self.assertEqual(set(p["holds"]), {"Q007", "Q008"})
        prep = self.op("briefPreview", self.eng, **identity(accepted))
        self.assertEqual([s["key"] for s in prep["refs"]], ["Q001"])
        settled = self.note(accepted, "Q008", reply("取自 ODS_LOAN.PRIN_FEN，原样报送"), confirmed=True)
        self.assertNotIn("Q008", settled["packet"]["holds"])
        prep = self.op("briefPreview", self.eng, **identity(settled))
        self.assertIn("BALANCE_FEN", prep["refs"][1]["text"])
        self.assertEqual(self.op("briefDetail", self.eng, **identity(b))["packet"]["defects"], 3)

    # A second contributor changes the workbook during collection or approval.
    def test_review_withdraw_return_and_outdated_plan(self):
        b = self.start()
        review = self.submit(b)
        out = self.action("Return", review)
        self.assertEqual(out["record"]["kind"], "核名退回")
        self.assertEqual(out["record"]["version"], 1)
        pending = self.submit(out)
        mapping_store.save(self.s, self.p, self.raw, 1, "并发入版")
        with self.assertRaisesRegex(ValueError, "新版"):
            self.action("Approve", pending)
        withdrawn = self.action("Withdraw", pending, self.eng)
        self.assertEqual(withdrawn["record"]["kind"], "核名撤回")
        self.assertTrue(withdrawn["latest"]["stale"])
        synced = self.sync(withdrawn)
        self.assertFalse(synced["latest"]["stale"])
        self.assertEqual(synced["packet"]["answers"], b["packet"]["answers"])
        self.assertEqual(self.action("Approve", self.submit(synced))["record"]["version"], 3)

    def test_swap_rows_same_names_only_immutable_identifiers_follow_reply(self):
        b = self.start()
        template = self.workbook(b)
        t = self.raw["sheets"][1]["rows"]
        t[1], t[2] = t[2], t[1]
        mapping_store.save(self.s, self.p, self.raw, 1, "对调两行")
        before = self.op("briefSyncPreview", self.eng, **identity(b))
        c = self.sync(b, before)
        self.assertEqual(before["renumbered"], 2)
        self.assertEqual(c["packet"]["answers"]["Q007"]["answer"], b["packet"]["answers"]["Q008"]["answer"])
        self.assertEqual(c["packet"]["answers"]["Q008"]["answer"], b["packet"]["answers"]["Q007"]["answer"])
        self.assertEqual(c["packet"]["holds"], {})
        self.assertEqual([x.get("fieldId") for x in c["packet"]["cards"][6:8]], ["F2", "F1"])
        helper.fill(template, "Q007", reply("原始编号已变化"))
        with self.assertRaisesRegex(ValueError, "题目"):
            self.check(c, template)
        with self.assertRaisesRegex(ValueError, "已经是"):
            self.sync(c)

    def test_deletion_insertion_filter_change_and_stale_tokens(self):
        b = self.start(False)
        old = self.note(b, "Q010", reply("业务日期取期末日"))
        changed = deepcopy(self.raw)
        row = changed["sheets"][1]["rows"][4]
        row[1] = "F5"
        for r in changed["sheets"][3]["rows"][1:]:
            if r[1] == "F4":
                r[1] = "F5"
        changed["sheets"][1]["rows"][2][4] = "NUMBER(10)"
        mapping_store.save(self.s, self.p, changed, 1, "新增同名 ID 并变更精度")
        v = self.op("briefSyncPreview", self.eng, **identity(old))
        self.assertEqual(v["counts"]["仅旧版"], 1)
        self.assertEqual(v["counts"]["新增"], 1)
        self.assertEqual(v["counts"]["需复核"], 1)
        self.assertEqual(v["counts"]["保留"], 2)
        changed["sheets"][2]["rows"][1][3] = "FLAG = 'Y'"
        mapping_store.save(self.s, self.p, changed, 2, "修改过滤")
        with self.assertRaisesRegex(ValueError, "变化"):
            self.sync(old, v)
        fresh = self.sync(old)
        self.assertEqual(fresh["record"]["answered"], 3)
        self.assertEqual(fresh["record"]["resolved"], 0)
        self.assertNotIn("Q010", fresh["packet"]["answers"])
        with self.assertRaisesRegex(ValueError, "至少一项"):
            self.op("briefPreview", self.eng, **identity(fresh))
        changed["sheets"][0]["rows"][1][1] = "ANOTHER"
        mapping_store.save(self.s, self.p, changed, 3, "改为另一张表")
        with self.assertRaisesRegex(ValueError, "换目标表"):
            self.sync(fresh)

    def test_dictionary_refresh_locks_affected_questions_and_returns_resolve(self):
        a = test_interviews.InterviewTest.asset(self)
        self.input["source"] = dict(asset=a, table="T_LEDGER")
        b = self.start(False)
        a2 = test_interviews.InterviewTest.asset(self, test_customer.NEW)
        detail = self.op("briefDetail", self.reviewer, **identity(b))
        self.assertTrue(detail["latest"]["stale"])
        self.assertEqual(
            detail["latest"]["sources"], [dict(before=1, after=2, system="核心", table="T_LEDGER")]
        )
        c = self.sync(b)
        self.assertEqual(c["packet"]["source"]["source"]["asset"], a2)
        self.assertEqual(c["record"]["resolved"], 1)
        self.assertIn("来源字典更新", c["packet"]["holds"]["Q008"])
        s = self.workbook(c)
        helper.fill(s, "Q008", reply("复核 T_LEDGER 后确认新余额字段"))
        self.assertEqual(self.check(c, s)["items"][0]["status"], "需核实")
        e = self.merge(c, s, ["Q008"])
        self.assertEqual(set(e["packet"]["holds"]), {"Q007"})
        self.assertEqual(e["record"]["resolved"], 2)

    def test_dictionary_and_code_dependencies_change_without_editing_mapping(self):
        raw = fixture(False)
        sheets = {s["name"]: s["rows"] for s in raw["sheets"]}
        row = sheets["字段映射"][2]
        row[2:6] = ["贷款", "ODS_LOAN", "PRIN_FEN", "码值映射"]
        row[7] = "R1"
        sheets["源字段目录"].append(["贷款", "ODS_LOAN", "PRIN_FEN", "本金", "NUMBER(20)"])
        sheets["码值转换"].extend([["R1", "A", "01"], ["OTHER", "A", "02"]])
        mapping_store.save(self.s, self.p, raw, 0, "首次归档")
        a = self.build(self.input | dict(scene="S1", version=1, title="本期目标接口", text=""))
        b = self.note(a, "Q008", reply("按本期业务编码"))
        code = sheets["码值转换"]
        code[2][2] = "10"
        mapping_store.save(self.s, self.p, raw, 1, "不相关码表")
        c = self.sync(b)
        self.assertEqual(c["record"]["resolved"], 1)
        code[1][2] = "10"
        sheets["源字段目录"][1][4] = "NUMBER(18)"
        mapping_store.save(self.s, self.p, raw, 2, "本期码表和源字段")
        d = self.sync(c)
        self.assertEqual(d["record"]["resolved"], 0)
        self.assertEqual(d["packet"]["holds"]["Q008"], ["引用源字段定义变化", "引用码值转换变化"])

    def test_cutoff_distinguishes_return_and_publication(self):
        from . import brief_progress
        import datetime as dt
        from .report import CST

        b = self.start()
        c = self.action("Return", self.submit(b))
        pending = self.submit(c)
        self.action("Approve", pending)
        with self.s.db() as db:
            rows = brief_progress.events(db, self.p)
        for v in rows:
            v["created"] = int(dt.datetime(2026, 1, v["revision"], 12, tzinfo=CST).timestamp())

        def report(end):
            stats = {}
            blocks = []
            brief_progress.append(rows, dt.date(2026, 1, 1), dt.date(2026, 1, end), blocks, stats)
            self.assertNotIn(self.noteText["note"], str(blocks))
            return stats["briefNames"]

        self.assertEqual(report(5), dict(approved=0, returned=0, synced=0, waiting=1))
        self.assertEqual(report(6), dict(approved=0, returned=1, synced=0, waiting=0))
        self.assertEqual(report(8), dict(approved=1, returned=1, synced=0, waiting=0))

    def test_new_table_is_still_draft_after_refresh_without_writing_mapping(self):
        a = self.build()
        b = self.note(a, "Q001", reply())
        raw = fixture(False)
        mapping_store.save(self.s, self.p, raw, 0, "不相关改动")
        c = self.sync(b)
        self.assertEqual(c["record"]["resolved"], 1)
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], raw)
        raw["sheets"][0]["rows"][1][1] = self.input["table"]["table"]
        mapping_store.save(self.s, self.p, raw, 1, "另有同名目标")
        with self.assertRaisesRegex(ValueError, "目标表已存在"):
            self.sync(c)
