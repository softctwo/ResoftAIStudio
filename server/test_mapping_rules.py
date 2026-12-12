"""Fictional examples for spreadsheet rule recognition."""

import unittest

from server.mapping_engine import inspect_rows, run
from server.mapping_rules import normalize


def row(rule, **changes):
    return dict(
        dict(
            sheet="字段映射",
            rowNo=6,
            targetTable="RPT_DEMO",
            targetField="DEST",
            targetType="VARCHAR2(32)",
            sourceTable="ODS_DEMO",
            sourceField="SRC",
            sourceType="",
            rule=rule,
        ),
        **changes,
    )


class NormalizeTests(unittest.TestCase):
    def test_direct_and_default(self):
        source = [
            row(
                "默认 当期数据日期转为数字,如20240101\nint(tochar(当期数据日期,'YYYYMMDD'))",
                targetType="INT",
                sourceField="",
                sourceTable="",
                defaultValue="20261231",
                key="PK",
            ),
            row("直取", targetField="COL2", rowNo=7, key="Y"),
            row("默认'X1'，备注", targetField="COL3", rowNo=8, sourceTable="", sourceField=""),
            row("默认“A”--机构编码", targetField="COL4", rowNo=9),
            row("默认 6", targetField="COL5", rowNo=10, targetType="INT"),
            row("留空", targetField="COL6", rowNo=11),
        ]
        canonical = normalize(source)
        self.assertEqual(source[0]["sourceType"], "")
        self.assertEqual(canonical[0]["rule"], "当期日期")
        self.assertEqual(canonical[1]["sourceType"], "VARCHAR2(32)")
        self.assertEqual(inspect_rows(canonical)["issues"], [])
        self.assertEqual(
            run(canonical, 2)["rows"][0], ["20261231", "V0001", "X1", "A", "6", "NULL", "通过"]
        )

    def test_case_subset_and_qualified_names(self):
        for rule in (
            "CASE A.SRC WHEN 'x' THEN 'Z1'\nWHEN 'y' THEN 'Z2' ELSE 'Z0' END",
            "case when SRC = 'x' then 'Z1' when A.SRC='y' then 'Z2' else 'Z0' end",
        ):
            mapping = normalize([row(rule, sourceTable="demo.inputs AS A", sourceField="a.SRC")])
            self.assertEqual(mapping[0]["sourceTable"], "demo.inputs")
            self.assertEqual(mapping[0]["sourceField"], "SRC")
            self.assertEqual(mapping[0]["codes"], {"x": "Z1", "y": "Z2"})
            self.assertEqual(mapping[0]["defaultValue"], "Z0")
            self.assertEqual(run(mapping, 2)["rows"], [["Z1", "通过"], ["Z2", "通过"]])

    def test_alias_issues_and_notes(self):
        mappings = normalize(
            [
                row("直取", sourceTable="A", sourceField="a.ID", filter="部门 = 1"),
                row(
                    "TRIM(A.FIELD)",
                    targetField="name",
                    sourceTable="test.ODS_FOO a",
                    sourceField="A.FIELD",
                    rowNo=7,
                ),
            ]
        )
        self.assertEqual(mappings[0]["sourceTable"], "test.ODS_FOO")
        self.assertEqual(mappings[0]["filter"], "部门 = 1")
        self.assertEqual(mappings[1]["rule"], "TRIM")
        report = inspect_rows(mappings)
        self.assertEqual(report["summary"]["errorCount"], 0)
        self.assertEqual(report["issues"][0]["field"], "filter")
        implicit = normalize([row("直取", sourceField="A.SRC")])
        self.assertEqual(implicit[0]["sourceField"], "SRC")
        self.assertEqual(inspect_rows(implicit)["summary"]["warningCount"], 1)
        for mappings in [
            [row("直取", sourceTable="", sourceField="A.SRC")],
            [row("直取", sourceTable="T1", sourceField="T1.SRC")],
            [row("直取", sourceTable="ODS_FOO AS A", sourceField="B.SRC")],
            [
                row("直取", sourceTable="ODS_FOO AS A"),
                row("直取", sourceTable="ODS_BAR A", targetField="DEST_2"),
            ],
        ]:
            with self.subTest(mappings=mappings), self.assertRaises(ValueError):
                run(normalize(mappings), 1)

    def test_reject_ambiguous_notes(self):
        for text in [
            "",
            "默认空缺时取'0'",
            "默认'X'，若为空则取Y",
            "默认'X'; drop table y",
            "类型复杂另行确认",
            "CASE unknown WHEN 'x' THEN '1' END",
            "CASE SRC WHEN 'x' THEN '1'",
            "CASE SRC WHEN 'x' THEN '1' WHEN 'x' THEN '2' END",
            "CASE WHEN 'x' THEN '1' END",
            "CASE SRC WHEN 'x' THEN '1' ELSE SRC END",
            "CASE SRC WHEN 'x' THEN '1' END + 1",
            "upper(A.SRC)+1",
            "当期数据日期",
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                run(normalize([row(text)]), 1)

    def test_synthetic_types(self):
        for rule, kind in [("分转元", "INTEGER"), ("DATE8", "CHAR(8)"), ("直取", "VARCHAR2(32)")]:
            self.assertEqual(normalize([row(rule)])[0]["sourceType"], kind)
