"""交付批次原报、补报、重报标记与验收隔离。作者：张彦龙。"""

from __future__ import annotations

import datetime as dt
import io
import unittest
import zipfile

from . import batches, dossier_sources, handover, report
from .test_batches import BatchTests


class FilingTests(unittest.TestCase):
    setUp = BatchTests.setUp
    call = BatchTests.call
    upload = BatchTests.upload
    source = BatchTests.source
    config = BatchTests.config
    done = BatchTests.done
    start = BatchTests.start
    again = BatchTests.again
    confirm = BatchTests.confirm

    def filing(self, run):
        return run["config"].get("filing", "原报")

    def signed(self, run):
        extras = {}
        if run["config"].get("sameSource"):
            extras = dict(allowException=True, exception="独立渠道导出，复核两次结果一致")
        closed = self.confirm(run, "close", **extras) if run["links"] else run
        return self.confirm(closed, **extras)

    def test_unmarked_batch_defaults_to_original_filing(self):
        run = self.start(self.config("A,1", "A,2"))
        self.assertEqual(self.filing(run), "原报")
        self.assertEqual(run.get("filing"), "原报")
        self.assertEqual(run["config"].get("filingSeq", 0), 0)
        self.assertFalse(run["config"].get("replaces"))

    def test_supplement_records_sequence_against_original(self):
        original = self.start(self.config("A,1", "A,2", name="原报核对"))
        first = self.start(
            self.config("B,1", "B,2", name="第一次补报", filing="补报", origin=original["id"])
        )
        second = self.start(
            self.config("C,1", "C,2", name="第二次补报", filing="补报", origin=original["id"])
        )
        self.assertEqual(self.filing(first), "补报")
        self.assertEqual(first["config"]["origin"], original["id"])
        self.assertEqual(first["config"]["filingSeq"], 1)
        self.assertEqual(second["config"]["filingSeq"], 2)
        self.assertNotEqual(first["family"], original["family"])
        listed = {item["id"]: item for item in self.call("index")["items"]}
        self.assertEqual(listed[first["id"]]["filing"], "补报")
        self.assertEqual(listed[first["id"]]["filingSeq"], 1)

    def test_supplement_sequence_follows_original_family_after_retest(self):
        original = self.start(self.config("A,1", "A,2", name="原报核对"))
        first = self.start(
            self.config("B,1", "B,2", name="第一次补报", filing="补报", origin=original["id"])
        )
        revised = self.again(original, "A,3")
        second = self.start(
            self.config("C,1", "C,2", name="第二次补报", filing="补报", origin=revised["id"])
        )
        self.assertEqual(first["config"]["filingSeq"], 1)
        self.assertEqual(second["config"]["filingSeq"], 2)
        self.assertEqual(second["config"]["origin"], revised["id"])

    def test_supplement_requires_original_batch(self):
        with self.assertRaisesRegex(ValueError, "补报须引用原报批次"):
            self.call("submit", config=self.config("A,1", "A,2", filing="补报"))
        with self.assertRaisesRegex(ValueError, "补报须引用本项目原报批次"):
            self.call("submit", config=self.config("B,1", "B,2", filing="补报", origin="0" * 32))

    def test_resubmit_requires_replaced_batch_and_keeps_original_review(self):
        original = self.signed(self.start(self.config("A,1", "A,1", name="原报已签收")))
        self.assertIn(original["review"]["decision"], ("已签收", "附说明签收"))
        with self.assertRaisesRegex(ValueError, "重报须引用被替换批次"):
            self.call("submit", config=self.config("A,3", "A,2", filing="重报"))
        replacement = self.start(
            self.config("A,1", "A,1", name="重报核对", filing="重报", replaces=original["id"])
        )
        self.assertEqual(self.filing(replacement), "重报")
        self.assertEqual(replacement["config"]["replaces"], original["id"])
        self.assertNotEqual(replacement["family"], original["family"])
        kept = self.call("detail", id=original["id"])
        self.assertEqual(kept["review"]["decision"], original["review"]["decision"])
        self.assertEqual(kept["review"]["actor"], "复核乙")
        signed = self.signed(replacement)
        self.assertIn(signed["review"]["decision"], ("已签收", "附说明签收"))
        still = self.call("detail", id=original["id"])
        self.assertEqual(still["review"], kept["review"])

    def test_resubmit_cannot_reuse_original_family_as_retest(self):
        original = self.start(self.config("A,1", "A,2"))
        with self.assertRaisesRegex(ValueError, "重报须另开批次并引用被替换批次"):
            self.call(
                "submit",
                parent=original["id"],
                left=self.source("A,3"),
                filing="重报",
                replaces=original["id"],
            )

    def test_replaced_original_cannot_be_retested_over_acceptance(self):
        original = self.signed(self.start(self.config("A,1", "A,1")))
        self.start(self.config("A,3", "A,2", filing="重报", replaces=original["id"]))
        with self.assertRaisesRegex(ValueError, "该批次已被重报替换"):
            self.call("submit", parent=original["id"], left=self.source("A,4"))
        kept = self.call("detail", id=original["id"])
        self.assertEqual(kept["review"]["decision"], original["review"]["decision"])

    def test_retest_inherits_filing_and_rejects_type_change(self):
        original = self.start(self.config("A,1", "A,2"))
        first = self.start(self.config("B,1", "B,3", filing="补报", origin=original["id"]))
        again = self.again(first, "B,2")
        self.assertEqual(self.filing(again), "补报")
        self.assertEqual(again["config"]["filingSeq"], 1)
        self.assertEqual(again["config"]["origin"], original["id"])
        with self.assertRaisesRegex(ValueError, "复测只允许更换本次材料"):
            self.call("submit", parent=again["id"], left=self.source("B,4"), filing="原报")

    def test_failed_supplement_does_not_reuse_sequence(self):
        original = self.start(self.config("A,1", "A,2"))
        first = self.start(self.config("B,1", "B,2", filing="补报", origin=original["id"]))
        second = self.start(self.config("C,1", "C,2", filing="补报", origin=original["id"]))
        with self.s.db() as db:
            db.execute("UPDATE batch_runs SET state='failed' WHERE id=?", (first["id"],))
        third = self.start(self.config("D,1", "D,2", filing="补报", origin=original["id"]))
        self.assertEqual(first["config"]["filingSeq"], 1)
        self.assertEqual(second["config"]["filingSeq"], 2)
        self.assertEqual(third["config"]["filingSeq"], 3)

    def test_resubmit_uniqueness_follows_replaced_family(self):
        original = self.start(self.config("A,1", "A,2"))
        revised = self.again(original, "A,3")
        self.start(self.config("B,1", "B,2", filing="重报", replaces=revised["id"]))
        with self.assertRaisesRegex(ValueError, "该批次已有重报"):
            self.call("submit", config=self.config("C,1", "C,2", filing="重报", replaces=original["id"]))

    def test_correction_reuse_keeps_supplement_sequence(self):
        original = self.start(self.config("A,1", "A,2"))
        first = self.start(self.config("B,1", "B,3", filing="补报", origin=original["id"]))
        reused = self.start(
            self.config("B,2", "B,4", name="更正基准", filing="补报", origin=original["id"], filingSeq=1)
        )
        self.assertEqual(reused["config"]["filingSeq"], 2)
        kept_config = self.config(
            "B,5", "B,6", name="沿用补报次数", filing="补报", origin=original["id"], filingSeq=1
        )
        with self.s.db() as db:
            db.execute("BEGIN IMMEDIATE")
            key = batches.enqueue(
                db,
                self.p,
                dict(actor="经办甲", config=kept_config),
                reuse_filing=True,
            )
        self.s.workers.submit(batches.execute, self.s, self.p, key)
        kept = self.done(dict(id=key))
        self.assertEqual(kept["config"]["filing"], "补报")
        self.assertEqual(kept["config"]["filingSeq"], 1)
        self.assertEqual(kept["config"]["origin"], original["id"])
        self.assertEqual(first["config"]["filingSeq"], 1)
        bypass = self.done(
            self.call(
                "submit",
                reuseFiling=True,
                config=self.config(
                    "B,7",
                    "B,8",
                    name="外部不得沿用次数",
                    filing="补报",
                    origin=original["id"],
                    filingSeq=1,
                ),
            )
        )
        self.assertEqual(bypass["config"]["filingSeq"], 3)

    def test_correction_reuse_keeps_resubmit_reference(self):
        original = self.start(self.config("A,1", "A,2"))
        replacement = self.start(self.config("B,1", "B,2", filing="重报", replaces=original["id"]))
        kept_config = self.config(
            "B,3", "B,4", name="更正重报基准", filing="重报", replaces=original["id"]
        )
        with self.s.db() as db:
            db.execute("BEGIN IMMEDIATE")
            key = batches.enqueue(
                db, self.p, dict(actor="经办甲", config=kept_config), reuse_filing=True
            )
        self.s.workers.submit(batches.execute, self.s, self.p, key)
        kept = self.done(dict(id=key))
        self.assertEqual(kept["config"]["filing"], "重报")
        self.assertEqual(kept["config"]["replaces"], original["id"])
        self.assertEqual(replacement["config"]["replaces"], original["id"])
        with self.assertRaisesRegex(ValueError, "该批次已有重报"):
            self.call("submit", config=self.config("C,1", "C,2", filing="重报", replaces=original["id"]))

    def test_weekly_report_counts_three_filing_types(self):
        original = self.start(self.config("A,1", "A,2", name="原报批次"))
        supplement = self.start(
            self.config("B,1", "B,2", name="补报批次", filing="补报", origin=original["id"])
        )
        replacement = self.start(
            self.config("C,1", "C,2", name="重报批次", filing="重报", replaces=original["id"])
        )
        day = dt.datetime.fromtimestamp(replacement["completed"], report.CST).date().isoformat()
        out = report.run(
            "weekly",
            dict(start=day, end=day),
            dict(project="验收", tasks=[], batches=batches.report_rows(self.s, self.p)),
        )
        stats = out["reportStats"]
        self.assertEqual(stats["batchOriginal"], 1)
        self.assertEqual(stats["batchSupplement"], 1)
        self.assertEqual(stats["batchResubmit"], 1)
        self.assertIn("原报 1", out["content"])
        self.assertIn("补报 1", out["content"])
        self.assertIn("重报 1", out["content"])
        self.assertIn("第 1 次补报", out["content"])
        self.assertIn(original["id"][:8].upper(), out["content"])
        self.assertEqual(supplement["config"]["filingSeq"], 1)

    def test_dossier_inventory_lists_filing_separately(self):
        original = self.start(self.config("A,1", "A,2", name="原报批次"))
        self.start(self.config("B,1", "B,2", name="补报批次", filing="补报", origin=original["id"]))
        self.start(self.config("C,1", "C,2", name="重报批次", filing="重报", replaces=original["id"]))
        with self.s.db() as db:
            items = [
                item
                for item in dossier_sources.inventory(db, self.p).values()
                if item["kind"] == "batch"
            ]
        summaries = " ".join(item["summary"] for item in items)
        self.assertEqual(len(items), 3)
        self.assertIn("原报", summaries)
        self.assertIn("第 1 次补报", summaries)
        self.assertIn("重报", summaries)

    def test_wire_batch_can_mark_resubmit(self):
        from .test_wire import WireTest

        helper = WireTest()
        helper.s, helper.p, helper.q = self.s, self.p, self.q
        original = helper.execute(helper.plan())
        plan = helper.plan("02,1\n", "02,01\n") | dict(filing="重报", replaces=original["id"])
        replacement = helper.execute(plan)
        self.assertEqual(replacement["config"]["filing"], "重报")
        self.assertEqual(replacement["config"]["replaces"], original["id"])
        kept = helper.call("detail", id=original["id"])
        self.assertEqual(kept["config"].get("filing", "原报"), "原报")
        document, _sheets = handover._format(replacement, True, "")
        with zipfile.ZipFile(io.BytesIO(document)) as doc:
            xml = doc.read("word/document.xml").decode()
        self.assertIn("报文逐字段核对", xml)
        self.assertIn("重报", xml)
        self.assertIn(original["id"][:8].upper(), xml)


if __name__ == "__main__":
    unittest.main()
