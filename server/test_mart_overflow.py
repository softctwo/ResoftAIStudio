"""合成联测在异常证据超限时仍保存阶段计数和抽样。"""

from __future__ import annotations

import json
from unittest import TestCase
from unittest.mock import patch

from . import mart_checks, mart_fixture as f
from .test_mart import MartCase


class Overflow(MartCase):
    def capped(self, raw=None, limit=3):
        raw = raw or self.draft()
        raw["name"] = "合成超限联测"
        with patch.object(mart_checks, "MAX_FINDINGS", limit):
            status = self.execute(raw, ready=False)
        return raw, status

    def test_overflow_keeps_counts_samples_and_org_resume(self):
        raw, status = self.capped()
        self.assertEqual("done", status["state"], status["step"])
        result = self.call("result", id=status["id"])
        overflow = result["overflow"]
        self.assertEqual(3, status["issues"])
        self.assertLessEqual(len(result["items"]), 3)
        self.assertGreater(overflow["extra"], 0)
        self.assertEqual(3, overflow["saved"])
        self.assertEqual([["001"], ["002"]], overflow["splits"])
        self.assertTrue(any(s["issues"] for s in result["stages"]))
        self.assertGreater(sum(s["issues"] for s in result["stages"]), 3)
        self.assertIn("抽样", " ".join(result["events"]))
        self.assertIn("按机构", " ".join(result["events"]))
        self.assertNotIn("未保存局部结论", status["step"])

    def test_overflow_export_and_ticket_stay_incomplete(self):
        _, status = self.capped()
        self.assertEqual("done", status["state"], status["step"])
        result = self.call("result", id=status["id"])
        with self.call("export", id=status["id"], structured=True).stream as stream:
            receipt = json.load(stream)
        self.assertEqual(result["overflow"]["extra"], receipt["results"]["overflow"]["extra"])
        with self.call("export", id=status["id"]).stream as stream:
            book = stream.read()
        self.assertEqual(b"PK", book[:2])
        self.assertIn("抽样", json.dumps(receipt["results"]["events"], ensure_ascii=False))
        group = result["items"][0]["group"]
        with self.assertRaisesRegex(ValueError, "抽样|拆分"):
            self.call(
                "ticket",
                id=status["id"],
                digest=status["digest"],
                group=group,
                category="数据问题",
                confirmed=True,
            )
        self.assertEqual([], [t for t in self.service.tasks(self.project) if "联测" in t.get("title", "")])

    def test_overflow_is_not_parent_of_later_complete_run(self):
        raw, status = self.capped()
        self.assertEqual("done", status["state"], status["step"])
        later = self.execute(raw)
        self.assertFalse(later["run"]["parent"])
        self.assertFalse(later.get("overflow"))
        self.assertEqual(14, later["run"]["issues"])

    def test_overflow_does_not_block_ticketing_prior_complete_run(self):
        raw = self.draft()
        complete = self.execute(raw)
        group = next(t["group"] for t in complete["items"] if t["issues"])
        _, overflow = self.capped(raw)
        self.assertEqual("done", overflow["state"], overflow["step"])
        ticket = self.call(
            "ticket",
            id=complete["run"]["id"],
            digest=complete["run"]["digest"],
            group=group,
            category="数据问题",
            confirmed=True,
        )
        self.assertTrue(ticket["id"])
        with self.assertRaisesRegex(ValueError, "抽样|拆分"):
            self.call(
                "ticket",
                id=overflow["id"],
                digest=overflow["digest"],
                group=group,
                category="数据问题",
                confirmed=True,
            )

    def test_complete_run_under_cap_has_no_overflow(self):
        result = self.execute(self.draft())
        self.assertEqual(14, result["run"]["issues"])
        self.assertFalse(result.get("overflow"))
        self.assertEqual("已完成", result["run"]["step"])

    def test_size_cap_also_saves_sample(self):
        raw = self.draft()
        raw["name"] = "合成体积超限联测"
        with patch.object(mart_checks, "MAX_EVIDENCE", 80):
            status = self.execute(raw, ready=False)
        self.assertEqual("done", status["state"], status["step"])
        result = self.call("result", id=status["id"])
        self.assertGreater(result["overflow"]["extra"], 0)
        self.assertLessEqual(result["overflow"]["saved"], 14)
        self.assertTrue(result["stages"])

    def test_overflow_keeps_aligned_trace_rows(self):
        _, status = self.capped()
        result = self.call("result", id=status["id"])
        self.assertTrue(any(item["rows"] for item in result["items"]))
        self.assertEqual(0, result["overflow"].get("traces", 0))

    def test_trace_cap_records_omitted_aligned_rows(self):
        raw = self.draft()
        raw["name"] = "合成沿途取值超限联测"
        with patch.object(mart_checks, "MAX_TRACE", 80):
            status = self.execute(raw, ready=False)
        self.assertEqual("done", status["state"], status["step"])
        result = self.call("result", id=status["id"])
        self.assertTrue(result["overflow"])
        self.assertGreater(result["overflow"].get("traces", 0), 0)
        self.assertTrue(any(item["additional"] for item in result["items"]))
        self.assertIn("沿途取值", " ".join(result["events"]))
        with self.call("export", id=status["id"], structured=True).stream as stream:
            receipt = json.load(stream)
        self.assertEqual(result["overflow"]["traces"], receipt["results"]["overflow"]["traces"])
        with self.call("export", id=status["id"]).stream as stream:
            book = stream.read()
        self.assertEqual(b"PK", book[:2])

    def history_for(self, orgs):
        history = {}
        for layer in ("report", "wire"):
            headers, rows = f.historical(layer, orgs)
            body = "\n".join([",".join(headers), *(",".join(r) for _, r in rows)])
            doc = self.material(body, layer + "-" + "-".join(orgs) + ".csv")
            history[layer] = self.historical(layer, dict(id=doc["id"]))
        return history

    def test_history_overflow_requires_org_scoped_history_to_resume(self):
        raw = self.draft("history")
        raw["name"] = "合成历史超限联测"
        with patch.object(mart_checks, "MAX_FINDINGS", 3):
            status = self.execute(raw, ready=False)
        self.assertEqual("done", status["state"], status["step"])
        result = self.call("result", id=status["id"])
        narrowed = result["draft"]
        narrowed["scope"] = {**narrowed["scope"], "orgs": ["001"]}
        blocked = self.execute(narrowed, ready=False)
        self.assertEqual("failed", blocked["state"])
        self.assertIn("机构", blocked["step"])
        narrowed["history"] = self.history_for(["001"])
        later = self.execute(narrowed, ready=False)
        self.assertEqual("done", later["state"], later["step"])


class OverflowUnit(TestCase):
    def test_issue_counts_continue_after_sample_cap(self):
        audit = mart_checks.Audit(
            dict(options=dict(extra=[]), bindings=[], mode="first", history={})
        )
        with patch.object(mart_checks, "MAX_FINDINGS", 1):
            audit.issue("mart", "A", ("001", "K1"), "bal", "合成异常一")
            audit.issue("mart", "B", ("002", "K2"), "bal", "合成异常二")
        self.assertEqual(1, len(audit.issues))
        self.assertEqual(2, audit.stages["mart"]["issues"])
        self.assertEqual(1, audit.extra)
        self.assertTrue(audit.overflow)
