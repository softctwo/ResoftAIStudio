"""共用主表的过滤条件必须能证明互斥，否则禁止合并导出。"""

from unittest import TestCase

from . import scope_proof


class ScopeProof(TestCase):
    def test_distinct_literals_are_exclusive_and_overlap_shows_a_witness(self):
        exclusive = scope_proof.pair(
            "biz_date=:day8 AND record_type='A'",
            "biz_date=:day8 AND record_type='B'",
            "T_LEDGER",
            "2026-11-30",
        )
        self.assertTrue(exclusive["exclusive"])
        self.assertEqual(exclusive["sample"], [])

        overlap = scope_proof.pair("biz_date=:day8 AND record_type='A'", "biz_date=:day8", "T_LEDGER", "2026-11-30")
        self.assertFalse(overlap["exclusive"])
        shown = {item["field"]: item["value"] for item in overlap["sample"]}
        self.assertEqual(shown["record_type"], "A")
        self.assertEqual(shown["biz_date"], "20261130")

    def test_exclusivity_uses_only_the_configured_report_date(self):
        current = scope_proof.pair("biz_date=:day8", "biz_date='20261031'", "T_LEDGER", "2026-11-30")
        self.assertTrue(current["exclusive"])
        self.assertEqual(current["sample"], [])
        prior = scope_proof.pair("biz_date=:day8", "biz_date='20261031'", "T_LEDGER", "2026-10-31")
        self.assertFalse(prior["exclusive"])
        self.assertEqual(prior["sample"], [dict(field="biz_date", value="20261031")])

    def test_empty_filters_and_unparsed_filters_are_not_proven(self):
        empty = scope_proof.pair("", "", "T_LEDGER", "2026-11-30")
        self.assertFalse(empty["exclusive"])
        self.assertIn("未设过滤", empty["reason"])

        broken = scope_proof.pair("record_type='A'", "金额大于零", "T_LEDGER", "2026-11-30")
        self.assertFalse(broken["exclusive"])
        self.assertIn("无法按精确文本比较核对", broken["reason"])
        self.assertEqual(broken["sample"], [])

    def test_shared_main_table_lists_each_unproven_pair(self):
        scenes = [
            dict(id="S03", where="biz_date=:day8 AND record_type='A'", system="核心", table="T_LEDGER"),
            dict(id="S04", where="biz_date=:day8 AND record_type='B'", system="核心", table="T_LEDGER"),
            dict(id="S05", where="", system="核心", table="T_LEDGER"),
            dict(id="S06", where="biz_date=:day8", system="网贷", table="T_LEDGER"),
        ]
        proof = scope_proof.review(scenes, "2026-11-30")
        self.assertFalse(proof["exclusive"])
        pairs = {(item["left"], item["right"]) for item in proof["overlaps"]}
        self.assertEqual(pairs, {("S03", "S05"), ("S04", "S05")})
        self.assertTrue(all(item["sample"] or "未设过滤" in item["reason"] for item in proof["overlaps"]))
