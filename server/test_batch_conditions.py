"""Conditional fields in reconciliation, including group-only and pre-upgrade history."""

import io
import datetime as dt
import csv
import json
import sqlite3
import unittest
import zipfile
from contextlib import closing

from . import batches, operations, report, test_batches as base, test_close_support

H = "key,amt,state,days,unit"
A = "a011,42,01,,分部甲\nb012,38,01,8,分部甲"
B = "a011,42,00,,分部甲\nb012,38,01,8,分部甲"
C = "b012,38,01,8,分部甲\na011,42,01,7,分部甲"
PRIOR = "a011,42,01,6,分部甲\nb012,38,01,8,分部甲"
R = base.rule("required_if", "state=01", "days")


class BatchConditions(unittest.TestCase):
    setUp = base.BatchTests.setUp
    call = base.BatchTests.call
    upload = base.BatchTests.upload
    source = base.BatchTests.source
    done = base.BatchTests.done
    config = base.BatchTests.config
    start = base.BatchTests.start
    items = base.BatchTests.items
    confirm = base.BatchTests.confirm
    archive = base.BatchTests.archive

    def first(self, raw=A, **kw):
        return self.start(self.config(raw, PRIOR, H, **(dict(rules=[R]) | kw)))

    def again(self, prev, raw, expected="ready"):
        return base.BatchTests.again(self, prev, raw, H, expected)

    def status(self, run):
        return next(c["status"] for c in run["checks"] if c["label"] == "条件覆盖")

    def pending(self, r, kind="holds", **data):
        return self.items(r, **(dict(view="conditions", kind=kind, rule=R["id"]) | data))

    def resolve(self, r):
        for link in r["links"]:
            t = link["ticket"]
            if t["status"] != "已关闭":
                test_close_support.enable_team(self.s)
                operations.record(
                    self.s,
                    t
                    | dict(
                        project=self.p,
                        actor="数据核实人",
                        note="已逐笔核实",
                        status="已关闭",
                        # 触发范围未完整重验时，只有例外关闭可以关单。
                        exception="已人工核对原始记录",
                    ),
                )
        return self.call("detail", id=r["id"])

    def test_retest_trigger_change_survives_multiple_intervening_inputs(self):
        a = self.first()
        b = self.again(a, B)
        self.assertEqual(b["summary"]["diff"], 0)
        self.assertEqual(b["summary"]["changes"], {"条件待核": 1})
        self.assertEqual(b["summary"]["failures"], 0)
        self.assertIn("未重验", b["links"][0]["ticket"]["note"])
        self.assertEqual(self.status(b), "block")
        self.assertEqual(self.call("analyze", id=b["id"])["options"][0]["reason"], "条件待核")
        with self.assertRaisesRegex(ValueError, "不可批量"):
            self.confirm(b, "close")
        c = self.again(b, "\n".join(B.splitlines()[::-1]))
        self.assertEqual(c["summary"]["changes"], {"条件待核": 1})
        self.assertEqual(
            self.pending(c), [dict(key=["a011"], line=3, original=2, origin=1, reason="条件未触发")]
        )
        self.assertEqual(self.pending(c, q="b012"), [])
        d = self.again(c, C)
        self.assertEqual(self.status(d), "ok")
        self.assertEqual(self.pending(d), [])
        self.assertEqual(self.confirm(self.confirm(d, "close"))["reviewed"], "已签收")

    def test_review_cannot_bypass_changed_trigger_by_closing_a_ticket(self):
        a = self.first()
        b = self.resolve(self.again(a, B))
        with self.assertRaisesRegex(ValueError, "未通过"):
            self.confirm(
                b,
                allowException=True,
                exception="有一条金额相同",
                checkedDetails=True,
                conditionEvidence="原始记录",
            )
        c = self.again(b, B.replace("00", " 01"))
        self.assertEqual(self.status(c), "block")
        self.assertEqual(self.pending(c, "unknown")[0]["key"], ["a011"])
        self.assertEqual(self.pending(c)[0]["reason"], "触发值待核")
        self.assertEqual(
            {v["reason"] for v in c["links"]}, {"规则 · Trequired_if", "触发范围 · Trequired_if"}
        )
        self.assertEqual(sum(v["ticket"]["status"] == "待复测" for v in c["links"]), 1)

    def test_weekly_gaps_follow_latest_without_identifiers(self):
        a = self.first()
        b = self.again(a, B)
        day = dt.datetime.fromtimestamp(b["completed"], report.CST).date().isoformat()

        def weekly():
            return report.run(
                "weekly",
                dict(start=day, end=day),
                dict(project="验收", tasks=[], batches=batches.report_rows(self.s, self.p)),
            )

        r = weekly()
        self.assertEqual(r["reportStats"]["batchConditionGaps"], 1)
        self.assertIn("条件待核 1", r["content"])
        self.assertNotIn("a011", r["content"])
        self.assertNotIn("state=01", r["content"])
        self.again(b, C)
        self.assertEqual(weekly()["reportStats"]["batchConditionGaps"], 0)

    def test_zero_scope_creates_pending_item_not_violation(self):
        a = self.first(C.replace(",01,", ",00,"))
        self.assertEqual(a["summary"]["failures"], 0)
        self.assertEqual(a["summary"]["conditions"][0]["triggered"], 0)
        self.assertEqual(self.status(a), "block")
        self.assertIn("零触发", a["links"][0]["ticket"]["evidence"])
        b = self.again(a, C)
        self.assertEqual(self.confirm(self.confirm(b, "close"))["reviewed"], "已签收")

    def test_total_without_transaction_key_needs_separate_basis(self):
        a = self.first(mode="total", groups=[base.pair("unit")], keys=[])
        b = self.again(a, C)
        self.assertEqual(self.status(b), "explain")
        self.assertIsNone(self.pending(b)[0]["line"])
        with self.assertRaisesRegex(ValueError, "不可批量"):
            self.confirm(b, "close")
        b = self.resolve(b)
        ack = dict(allowException=True, exception="资料人工确认")
        with self.assertRaisesRegex(ValueError, "逐笔"):
            self.confirm(b, **ack)
        with self.assertRaisesRegex(ValueError, "编号"):
            self.confirm(b, **ack, checkedDetails=True)
        d = self.confirm(b, **ack, checkedDetails=True, conditionEvidence="CRM-PRIVATE-001 原始贷款状态记录")
        self.assertEqual(d["reviewed"], "附说明签收")
        self.assertIn("CRM-PRIVATE-001", d["review"]["conditionEvidence"])
        internal = self.archive(d, "internal", confirmed=True)
        self.assertIn("CRM-PRIVATE-001", internal["底稿/复核记录.json"].decode())
        self.assertIn("底稿/历史未重验.csv", internal)
        with self.assertRaisesRegex(ValueError, "客户披露"):
            self.archive(d, "client")
        public = self.archive(d, "client", note="另附逐笔人工核实说明")
        for name, value in public.items():
            self.assertNotIn("底稿/", name)
            if name.endswith((".xlsx", ".docx")):
                with zipfile.ZipFile(io.BytesIO(value)) as z:
                    value = b"".join(z.read(k) for k in z.namelist())
            self.assertNotIn(b"CRM-PRIVATE-001", value)
            self.assertNotIn(b">a011<", value)

    # Simulate a batch whose immutable data predates the trigger tables.
    def downgrade(self, r):
        path = batches.result(self.s, self.p, r["id"])
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                "DROP TABLE trigger_pending; DROP TABLE trigger_history; DROP TABLE trigger_rows;"
            )
        with self.s.db() as db:
            db.execute(
                "UPDATE batch_runs SET sha=?,summary=json_remove(summary,'$.conditions') WHERE id=?",
                (batches.digest(path), r["id"]),
            )
        return self.call("detail", id=r["id"])

    def test_older_evidence_is_rebuilt_and_checked(self):
        a = self.first()
        b = self.again(a, B)
        self.downgrade(a)
        old = self.downgrade(b)
        self.assertEqual(self.status(old), "block")
        c = self.again(old, "\n".join(B.splitlines()[::-1]))
        self.assertEqual(self.pending(c)[0]["origin"], 1)
        self.assertEqual(self.status(c), "block")
        self.assertEqual(self.status(self.again(c, C)), "ok")

    def test_legacy_chain_digest_mismatch_cannot_drop_earlier_key(self):
        a = self.first()
        b = self.again(a, B)
        old = self.downgrade(b)
        with self.s.db() as db:
            db.execute("UPDATE batch_runs SET sha='invalid' WHERE id=?", (a["id"],))
        failed = self.again(old, C, "failed")
        self.assertIn("校验值", failed["step"])

    def test_many_masks_and_overlapping_evidence(self):
        rules = [R | dict(id=f"Q{i}", arg="state=02" if i % 2 == 0 else "state=01") for i in range(50)]
        a = self.first(A.replace("b012,38,01", "b012,38,02"), rules=rules)
        b = self.again(a, "b012,38,02,8,分部甲\na011,42, 01,,分部甲")
        self.assertEqual(len(b["summary"]["conditions"]), 50)
        self.assertEqual(self.pending(b, rule="Q49")[0]["key"], ["a011"])
        self.assertEqual(self.pending(b, rule="Q48"), [])
        self.assertEqual(len(self.pending(b, "unknown", rule="Q49")), 1)
        self.assertEqual(len(self.pending(b, "unknown", rule="Q0")), 1)
        z = self.archive(b, "internal", confirmed=True)
        for name, n in (("历史未重验", 25), ("触发值待核", 50)):
            lines = list(csv.reader(io.StringIO(z["底稿/" + name + ".csv"].decode("utf-8-sig"))))
            self.assertEqual(len(lines), n + 1)
            self.assertEqual(json.loads(lines[-1][1]), ["a011"])
        with self.assertRaises(ValueError):
            self.pending(b, rule="invalid")
        with self.assertRaises(ValueError):
            self.pending(b, project=self.q)
        with self.assertRaises(ValueError):
            self.pending(b, page=-1)

    def test_previously_failed_key_cannot_be_replaced_by_one_elsewhere(self):
        a = self.first()
        b = self.again(a, "b012,38,01,8,分部甲\nc013,42,01,4,分部甲")
        self.assertEqual(self.pending(b)[0]["reason"], "本次缺行")
        self.assertIsNone(self.pending(b)[0]["line"])
        c = self.again(b, B)
        self.assertEqual(self.pending(c)[0]["origin"], 1)
        self.assertEqual(self.status(c), "block")
        d = self.again(c, "a011,2,01,7,分部甲\na011,40,01,9,分部甲\nb012,38,01,8,分部甲")
        self.assertEqual(self.pending(d)[0]["reason"], "需逐笔依据")
        self.assertTrue(any(c["label"] == "核对基础" and c["status"] == "block" for c in d["checks"]))


# The same three-valued gate is used in reconciliation and quality runs.
class BatchProhibition(unittest.TestCase):
    setUp = base.BatchTests.setUp
    call = base.BatchTests.call
    upload = base.BatchTests.upload
    source = base.BatchTests.source
    done = base.BatchTests.done
    config = base.BatchTests.config
    start = base.BatchTests.start
    items = base.BatchTests.items
    confirm = base.BatchTests.confirm
    first = BatchConditions.first
    again = BatchConditions.again
    status = BatchConditions.status

    def test_blank_when_cannot_be_resolved_by_moving_outside_scope(self):
        rule = base.rule("blank_when", "state=01|02!unit=分部乙", "days")
        rows = "a011,42,01,7,分部甲\nb012,38,01,,分部甲\nc013,12,02,0,分部乙"
        a = self.start(self.config(rows, rows, H, rules=[rule]))
        self.assertEqual(a["summary"]["conditions"][0]["exempt"], 1)
        self.assertEqual(a["summary"]["failures"], 1)
        b = self.again(a, rows.replace("a011,42,01,7", "a011,42,00,7"))
        self.assertEqual((b["summary"]["diff"], b["summary"]["failures"]), (0, 0))
        self.assertEqual(self.status(b), "block")
        self.assertEqual(
            self.items(b, view="conditions", kind="holds", rule=rule["id"])[0]["reason"], "条件未触发"
        )
        c = self.again(b, rows.replace("01,7", "01,"))
        self.assertEqual((c["summary"]["failures"], self.status(c)), (0, "ok"))
