"""Cross-feature delivery evidence. All project materials are synthetic and temporary."""

import datetime as dt
import json
from unittest import TestCase
from unittest.mock import patch

from . import (
    dossier_sources,
    dossiers,
    implementation_history,
    progress_report,
    report,
    worklist,
    test_deltas,
    test_ledgers,
    test_meetings,
    test_rulebooks,
)


class Delivery(TestCase):
    def fixture(self, cls):
        c = cls()
        self.addCleanup(c.doCleanups)
        c.setUp()
        if hasattr(c, "service"):
            c.s, c.p = c.service, c.project
        self.c = c
        return c

    def evidence(self, kind, *, verify=True):
        c = self.c
        with c.s.db() as db:
            catalog = dossier_sources.inventory(db, c.p)
            rows = [r for r in catalog.values() if r["kind"] == kind]
            self.assertEqual(len(rows), 1)
            self.assertEqual(dossier_sources.inventory(db, c.p, {rows[0]["key"]}), {rows[0]["key"]: rows[0]})
            if verify:
                dossier_sources.check_files(c.s, db, c.p, rows)
            return rows[0]

    def report(self, start="2001-01-01", end="2099-12-31"):
        c = self.c
        data = progress_report.events(c.s, c.p)
        stats, blocks, sections = {}, [], []
        progress_report.append(
            data, dt.date.fromisoformat(start), dt.date.fromisoformat(end), blocks, sections, stats
        )
        return stats["implementation"], sections

    def queue(self, kind, q="", op="inbox"):
        c = self.c
        rows = worklist.handle(c.s, dict(op=op, project=c.p, q=q))["items"]
        return [r for r in rows if r["kind"] == kind]

    def test_pending_in_mapping_stays_actionable_without_exposing_answers(self):
        c = self.fixture(test_meetings.Meeting)
        r = c.op("submit", **c.approve(c.analyze()))
        item = self.evidence("meeting")
        self.assertTrue(item["blocks"])
        self.assertIn("待追问 1", item["summary"])
        self.assertEqual(self.queue("meeting")[0]["id"], r["id"])
        self.assertEqual(self.queue("meeting")[0]["action"], "待追问")
        self.assertFalse(self.queue("meeting", "PRIN_FEN", "search"))
        self.assertFalse(worklist.handle(c.s, dict(op="search", project=c.q, q="需求访谈"))["items"])

    def test_interview_source_and_demo(self):
        c = self.fixture(test_meetings.Meeting)
        r = c.op("submit", **c.approve(c.complete()))
        item = self.evidence("meeting")
        self.assertEqual(item["id"], r["id"])
        self.assertEqual(item["blocks"], [])
        self.assertTrue(item["sample"])
        self.assertFalse(self.queue("meeting"))
        stats, sections = self.report()
        self.assertEqual(stats["meeting"]["sample"], 1)
        self.assertEqual(stats["meeting"]["total"], 0)
        rows = next(x["rows"] for x in sections if x["title"] == "工作簿采纳记录")
        self.assertEqual(rows[0][1], "需求访谈")
        with c.s.db() as db:
            self.assertFalse(dossier_sources.inventory(db, c.q, {item["key"]}))
            db.execute("UPDATE meeting_revisions SET note='更改说明' WHERE id=?", (r["id"],))
        with self.assertRaisesRegex(ValueError, "访谈版本校验"):
            self.evidence("meeting")

    def test_rulebook_evidence_stopped_after_delivery(self):
        c = self.fixture(test_rulebooks.Workflow)
        row = c.op("submit", **c.confirmed(c.base()))
        item = self.evidence("rulebook")
        self.assertEqual(item["blocks"], [])
        self.assertIn("48 个用例", item["summary"])
        self.assertEqual(self.queue("rulebook", "质量规则", "search")[0]["id"], item["id"])
        self.assertFalse(self.queue("rulebook"))
        self.assertEqual(self.report()[0]["rulebook"]["sample"], 1)
        c.resolve("stop", row)
        blocked = self.evidence("rulebook")
        self.assertEqual(item["key"], blocked["key"])
        self.assertNotEqual(item["digest"], blocked["digest"])
        self.assertTrue(blocked["blocks"])

    def test_investigation_verification_with_later_batch(self):
        c = self.fixture(test_deltas.Workflow)
        r = c.send(c.work())
        before = self.evidence("delta")
        self.assertTrue(before["blocks"])
        self.assertEqual(self.queue("delta")[0]["id"], r["id"])
        r = c.sign("approve", r)
        self.assertTrue(self.evidence("delta")["blocks"])
        later = c.again(c.run1, "k,100\nl,105\nm,55")
        result = c.op("detail", id=r["id"])
        c.sign("verify", r, retest=later["id"], sha=result["later"]["sha"])
        after = self.evidence("delta")
        self.assertFalse(after["blocks"])
        self.assertFalse(self.queue("delta"))
        self.assertNotEqual(before["digest"], after["digest"])
        self.assertEqual(before["key"], after["key"])
        values, sections = self.report()
        x = values["delta"]
        self.assertEqual((x["active"], x["reviewed"], x["reached"], x["pending"]), (1, 1, 1, 0))
        self.assertNotIn("k,100", json.dumps(sections, ensure_ascii=False))

    def test_verified_register_and_audience_boundaries(self):
        c = self.fixture(test_ledgers.Ledger)
        req = c.basic()
        submitted = c.post(req)
        self.assertTrue(self.evidence("ledger")["blocks"])
        self.assertEqual(self.queue("ledger")[0]["id"], submitted["id"])
        row = c.approve(submitted)
        self.assertFalse(self.queue("ledger"))
        self.assertFalse(self.queue("ledger", "9007199254740993", "search"))
        self.assertEqual(self.queue("ledger", "tb_loan", "search")[0]["id"], row["id"])
        x = self.evidence("ledger")
        self.assertFalse(x["blocks"])
        self.assertIn("新增 1 笔", x["summary"])
        expected = self.report()[0]["ledger"]
        self.assertEqual((expected["active"], expected["states"]), (1, {"已发布": 1}))
        cfg = dict(
            op="prepare",
            project=c.p,
            scope="client",
            title="内部交接01",
            stage="专项交接",
            outward="按既定方案移交",
            selected=[x["key"]],
            publicConfirmed=True,
            projectConfirmed=True,
        )
        check = dossiers.handle(c.s, cfg)
        public = check["public"]
        self.assertEqual(public["coverage"], [{"label": "补录台账", "amount": 1}])
        for secret in [
            "未接入合同",
            "内部交接01",
            "分行承兑业务",
            row["id"],
            "9007199254740993",
            "凭证 01",
            "运营管理",
        ]:
            self.assertNotIn(secret, json.dumps(public, ensure_ascii=False))
        with c.s.db() as db:
            db.execute(
                "UPDATE ledger_events SET digest='err' WHERE ledger=? AND revision=?",
                (row["id"], row["current"]),
            )
        with self.assertRaisesRegex(ValueError, "摘要校验失败"):
            self.evidence("ledger")

    def test_interview_across_reporting_weeks(self):
        c = self.fixture(test_meetings.Meeting)
        c.input["title"] = "业务访谈"
        d = c.approve(c.complete())
        with patch("server.meetings.time.time", return_value=stamp("2026-11-29 23:59:59")):
            r = c.op("submit", c.eng, **d)
        with patch("server.meetings.time.time", return_value=stamp("2026-11-30 00:00:00")):
            c.op(
                "return",
                c.reviewer,
                id=r["id"],
                digest=r["digest"],
                confirmed=True,
                revision=1,
                series=r["series"],
                note="需补充业务范围",
            )
        with c.s.db() as db:
            data = implementation_history.events(db, c.p)
        # Exercise the actual timestamps as ordinary project evidence.
        for entry in data["meeting"]:
            entry["demo"] = 0
        one = implementation_history.period(data, dt.date(2026, 11, 23), dt.date(2026, 11, 29))[0]
        two = implementation_history.period(data, dt.date(2026, 11, 30), dt.date(2026, 12, 6))[0]
        self.assertEqual(one["states"], {"待复核": 1})
        self.assertEqual(two["states"], {"已退回": 1})

    def test_earlier_rule_revocation_never_replaces_a_later_draft(self):
        es = [
            dict(series="q", revision=v, state=state, created=stamp(t), demo=demo)
            for t, v, state, demo in [
                ("2026-11-15 12:00:00", 1, "已发布", 1),
                ("2026-11-25 12:00:00", 2, "草稿", 0),
                ("2026-11-26 12:00:00", 1, "已停用", 1),
                ("2026-11-30 00:00:00", 3, "已发布", 0),
            ]
        ]
        r = implementation_history.period({"rulebook": es}, dt.date(2026, 11, 23), dt.date(2026, 11, 29))[0]
        self.assertEqual((r["states"], r["reached"], r["sample"]), ({"草稿": 1}, 0, 0))


def stamp(s):
    return int(dt.datetime.fromisoformat(s).replace(tzinfo=report.CST).timestamp())
