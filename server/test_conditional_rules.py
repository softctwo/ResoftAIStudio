"""条件必填门禁与截取、拼接规则的合成样例。作者：张彦龙"""

import os
import unittest
from unittest.mock import patch

from server import blueprint, etl_design, mapping_engine, mapping_rules
from server.mapping_engine import inspect_rows, run
from server.test_mapping_engine import field


def sample():
    return dict(name="合成工作簿.xlsx", sheets=blueprint.sample())


def mark_required(book, field_id, flag):
    for row in book["sheets"][1]["rows"][1:]:
        if row[1] == field_id:
            row[6] = flag
            return
    raise AssertionError(field_id)


def mark_remark(book, scene, field_id, text):
    for row in book["sheets"][3]["rows"][1:]:
        if row[0] == scene and row[1] == field_id:
            while len(row) < 13:
                row.append("")
            row[12] = text
            return
    raise AssertionError((scene, field_id))


class ConditionalGateTests(unittest.TestCase):
    def test_conditional_required_blocks_by_default(self):
        preview = inspect_rows([field(required="C")])
        self.assertGreaterEqual(preview["summary"]["errorCount"], 1)
        self.assertFalse(preview["sql"])
        self.assertEqual(preview["issues"][0]["severity"], "error")
        self.assertIn("条件必填", preview["issues"][0]["message"])
        with self.assertRaises(ValueError):
            run([field(required="C")], 1)

    def test_conditional_gate_can_warn_instead_of_block(self):
        with patch.dict(os.environ, {"REGPILOT_CONDITIONAL_REQUIRED": "warn"}):
            preview = inspect_rows([field(required="C")])
        self.assertEqual(preview["summary"]["errorCount"], 0)
        self.assertEqual(preview["summary"]["warningCount"], 1)
        self.assertIn("SELECT", preview["sql"])

    def test_configured_trigger_does_not_block_readiness(self):
        preview = inspect_rows([field(required="C", conditionalWhen="cust_type=01")])
        self.assertEqual(preview["summary"]["errorCount"], 0)
        self.assertTrue(preview["sql"])
        self.assertTrue(any("cust_type=01" in item["message"] for item in preview["issues"]))

    def test_exemption_requires_reason_and_keeps_audit(self):
        blocked = inspect_rows([field(required="C", conditionalReason="")])
        self.assertGreaterEqual(blocked["summary"]["errorCount"], 1)
        preview = inspect_rows(
            [field(required="C", conditionalReason="联调阶段先按可空核对，业务确认后再补触发条件")]
        )
        self.assertEqual(preview["summary"]["errorCount"], 0)
        self.assertTrue(preview["sql"])
        audit = preview["summary"]["conditionalAudit"]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["action"], "豁免")
        self.assertIn("联调阶段先按可空核对", audit[0]["reason"])
        self.assertTrue(any(item["severity"] == "warning" for item in preview["issues"]))

    def test_workbook_scene_with_unconfigured_c_is_not_ready(self):
        book = sample()
        mark_required(book, "T02-F02", "C")
        design = etl_design.Workbook(book, 1, "2026-11-30").scene("S03")
        self.assertFalse(design.info["ready"])
        self.assertIn("条件必填", design.info["reason"])
        with self.assertRaisesRegex(ValueError, "条件必填"):
            design.require()

    def test_workbook_exemption_in_remark_restores_ready_and_audit(self):
        book = sample()
        mark_required(book, "T02-F02", "C")
        mark_remark(book, "S03", "T02-F02", "条件必填豁免：合成样例先核机构号来源，触发条件待业务确认")
        design = etl_design.Workbook(book, 1, "2026-11-30").scene("S03")
        self.assertTrue(design.info["ready"], design.issues)
        self.assertTrue(any("豁免" in item["message"] for item in design.issues))


class TransformRuleTests(unittest.TestCase):
    def test_substr_rule_compiles_and_replays(self):
        rows = [
            field("user_id", "cust_id", "直取", key="Y"),
            field("short_id", "cust_id", "截取", defaultValue="1,4", rowNo=6),
        ]
        preview = inspect_rows(rows)
        self.assertEqual(preview["summary"]["errorCount"], 0, preview["issues"])
        self.assertIn("substr", preview["sql"].lower())
        report = run(rows, 3)
        self.assertEqual(report["issues"], 0)
        self.assertEqual(report["rows"][0][1], report["rows"][0][0][:4])

    def test_concat_literal_and_field_compile(self):
        literal = [
            field("user_id", "cust_id", "直取", key="Y"),
            field("tagged", "cust_id", "拼接", defaultValue="-X", rowNo=6),
        ]
        preview = inspect_rows(literal)
        self.assertEqual(preview["summary"]["errorCount"], 0, preview["issues"])
        report = run(literal, 2)
        self.assertEqual(report["issues"], 0)
        self.assertTrue(report["rows"][0][1].endswith("-X"))
        paired = [
            field("user_id", "cust_id", "直取", key="Y"),
            field("joined", "org_code", "拼接", relatedField="cust_id", sourceField="org_code", rowNo=6),
        ]
        preview = inspect_rows(paired)
        self.assertEqual(preview["summary"]["errorCount"], 0, preview["issues"])
        report = run(paired, 2)
        self.assertEqual(report["issues"], 0)
        self.assertEqual(report["rows"][0][1], "0101C000001")

    def test_normalize_accepts_substr_and_concat_expressions(self):
        rows = mapping_rules.normalize(
            [
                field("user_id", "cust_id", "直取", key="Y"),
                field("short_id", "cust_id", "SUBSTR(cust_id,1,4)", rowNo=6),
                field("tagged", "cust_id", "CONCAT(cust_id,'-X')", rowNo=7),
            ]
        )
        self.assertEqual(rows[1]["rule"], "截取")
        self.assertEqual(rows[1]["defaultValue"], "1,4")
        self.assertEqual(rows[2]["rule"], "拼接")
        preview = inspect_rows(rows)
        self.assertEqual(preview["summary"]["errorCount"], 0, preview["issues"])
        self.assertEqual(run(rows, 2)["issues"], 0)

    def test_invalid_substr_and_concat_are_rejected(self):
        for extra in (
            dict(rule="截取", defaultValue="0,4"),
            dict(rule="截取", defaultValue="1"),
            dict(rule="拼接", defaultValue="=1+1"),
            dict(rule="拼接"),
        ):
            preview = inspect_rows([field(**extra)])
            self.assertGreaterEqual(preview["summary"]["errorCount"], 1, extra)
            self.assertFalse(preview["sql"])

    def test_unsupported_rule_still_blocks(self):
        preview = inspect_rows([field(rule="汇率换算")])
        self.assertGreaterEqual(preview["summary"]["errorCount"], 1)
        self.assertIn("截取", preview["issues"][0]["suggestion"])
