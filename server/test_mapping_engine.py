"""Mapping compiler integration tests using fictional, reproducible data."""

import csv
import io
import json
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from server.analysis_tools import run as analyze
from server.mapping_engine import inspect_rows, run


def field(target="user_id", source="cust_id", rule="直接映射", dtype="VARCHAR2(32)", **extra):
    return dict(
        dict(
            sheet="映射",
            rowNo=5,
            targetTable="reg.customers",
            targetField=target,
            targetType=dtype,
            sourceTable="ods.person",
            sourceField=source,
            sourceType="VARCHAR2(32)",
            rule=rule,
        ),
        **extra,
    )


class MappingEngineTests(unittest.TestCase):
    def test_replay_join_and_composite_key(self):
        items = [
            field("data_date", "", "当期日期", "INT", sourceTable="", defaultValue="20261130", key="PK"),
            field(key="Y", rowNo=6),
            field(
                "address",
                "home_addr",
                "表达式",
                expression="TRIM(home_addr)",
                sourceTable="ods.address",
                rowNo=7,
            ),
            field(
                "contact",
                "phone",
                "优先级",
                relatedTable="ods.address",
                relatedField="mobile",
                joinKey="cust_id",
                relatedKey="person_no",
                rowNo=8,
            ),
            field(
                "kind",
                "cust_type",
                "字典转换",
                "CHAR(2)",
                codes={"a": "01", "b": "02"},
                dictionary="测试",
                rowNo=9,
            ),
            field("opened", "open_dt", "日期转换", "DATE", sourceType="CHAR(8)", rowNo=10),
            field("amount", "amt", "分转元", "NUMBER(20,4)", sourceType="NUMBER(20,0)", rowNo=11),
            field("note", "", "常量", sourceTable="", defaultValue="O'Brien", rowNo=12),
            field("optional", "", "NULL", sourceTable="", rowNo=13),
        ]
        preview = inspect_rows(items)
        self.assertEqual(
            preview["summary"],
            dict(
                rowCount=9,
                targetCount=1,
                sourceCount=2,
                errorCount=0,
                warningCount=0,
                conditionalAudit=[],
            ),
        )
        self.assertIn('LEFT JOIN "ods.address"', preview["sql"])
        self.assertIn('TRIM(j1."home_addr")', preview["sql"])
        self.assertIn('COALESCE(s."phone", j1."mobile")', preview["sql"])
        report = run(items, 150)
        self.assertEqual(report, json.loads(json.dumps(report)))
        self.assertEqual(report["issues"], 0)
        self.assertEqual(len(report["rows"]), 100)
        self.assertEqual(report["verification"][4]["checked"], 150)
        self.assertEqual(report["rows"][0][3], "00010000001")
        self.assertEqual(report["rows"][1][3], "00020000002")
        self.assertEqual(report["rows"][0][4:9], ["01", "2024-02-29", "0.00", "O'Brien", "NULL"])
        self.assertEqual(report["rows"][1][4:7], ["02", "2024-03-01", "0.09"])
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(report["content"])
            actual = db.execute('SELECT * FROM "reg.customers"').fetchall()
            self.assertEqual(actual[0][0], 20261130)
            self.assertEqual(len(actual), 150)
            csv_rows = list(csv.reader(io.StringIO(report["generatedData"])))
            self.assertEqual(
                csv_rows[1:], [[str(c) if c is not None else "" for c in row] for row in actual]
            )

    def test_multiple_targets_and_const_only(self):
        rows = [
            field(sourceTable="reg.customers"),
            field("固定", "", "常量:CNY", sourceTable="", targetTable="currency"),
            field(
                "report_date",
                "",
                "当期日期",
                "DATE",
                defaultValue="20240229",
                sourceTable="",
                targetTable="currency",
            ),
        ]
        result = run(rows, 3)
        self.assertEqual(result["issues"], 0)
        self.assertEqual(result["tables"][1]["rows"], [["CNY", "2024-02-29", "通过"]] * 3)
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(result["content"])
            self.assertEqual(db.execute("SELECT count(*) FROM currency").fetchone(), (3,))

    def test_reject_bad_input_before_execution(self):
        for invalid in [
            dict(sourceField='A"; DROP TABLE users;--'),
            dict(targetTable="sqlite_master"),
            dict(rule="表达式", expression="upper(cust_id) || random()"),
            dict(rule="TRIM(no_such_field)"),
            dict(rule="常量", defaultValue="=10/2"),
            dict(rule="当期日期", defaultValue="20250229"),
            dict(rule="字典转换", codes={1: "abc"}),
            dict(rule="优先级", relatedTable="ods.contact", relatedField="mobile", joinKey="id"),
            dict(rule="优先级", relatedTable="ods.contact", relatedField="mobile"),
            dict(
                rule="优先级",
                relatedTable="ods.person",
                relatedField="mobile",
                joinKey="id",
                relatedKey="id",
            ),
            dict(rule="NULL", required="Y"),
            dict(rule="CENTS", sourceType="TEXT"),
            dict(rule="CENTS", sourceType="INTEGER", targetType="NUMBER(10,1)"),
            dict(rule="TRIM", sourceType="INTEGER"),
            dict(targetType="VARCHAR2(30); select 1"),
            dict(required="unknown"),
        ]:
            row = field(**invalid)
            with self.subTest(row=row):
                status = inspect_rows([row])
                self.assertTrue(status["summary"]["errorCount"])
                self.assertFalse(status["sql"])
                for problem in status["issues"]:
                    self.assertTrue(problem["message"] and problem["suggestion"] and problem["field"])
                    self.assertEqual((problem["sheet"], problem["rowNo"]), ("映射", 5))
                with self.assertRaises(ValueError):
                    run([row], 1)

    def test_literals_never_treated_as_expressions(self):
        payload = "other'; DROP TABLE v; --"
        rows = [
            field("x", rule="常量", defaultValue=payload),
            field("y", rule="字典转换", codes={payload: "ok"}),
        ]
        report = run(rows, 1)
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("create table v (a)")
            db.executescript(report["content"])
            self.assertEqual(db.execute('SELECT * FROM "reg.customers"').fetchone(), (payload, "ok"))
            self.assertEqual(db.execute("SELECT count(*) FROM v").fetchone(), (0,))

    def test_multirow_conflicts(self):
        join = dict(
            rule="优先级", relatedTable="ods.other", relatedField="backup", joinKey="id", relatedKey="ref"
        )
        for rows in [
            [field(), field("USER_ID")],
            [field(), field("other", sourceType="CHAR(5)")],
            [field(), field("other", sourceTable="ods.contact")],
            [field(**join), field("other", **{**join, "relatedKey": "other"})],
        ]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                run(rows, 2)

    def test_bounded_and_warning_inputs(self):
        with patch.dict(os.environ, {"REGPILOT_CONDITIONAL_REQUIRED": "block"}):
            conditional = inspect_rows([field(required="C")])
        self.assertEqual(conditional["summary"]["errorCount"], 1)
        self.assertIn("触发字段", conditional["issues"][0]["suggestion"])
        for count in (0, -1, 501, 1.2, True, "1", None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                run([field()], count)
        with self.assertRaises(ValueError):
            run([], 2)
        warning = inspect_rows([field(rule="", targetType="", sourceType="")])
        self.assertEqual(warning["summary"]["warningCount"], 3)
        self.assertIn("SELECT", warning["sql"])

    def test_duplicate_primary_and_type_failures_count_bad_records_once(self):
        rows = [
            field("x", rule="常量:xx", key="PK"),
            field("bad_number", rule="常量:n", targetType="INT"),
            field("too_long", rule="常量:abc", targetType="CHAR(2)"),
            field("amount", rule="常量:1.234", targetType="DECIMAL(8,2)"),
            field("day", rule="常量:2025-02-29", targetType="DATE"),
            field("empty", rule="常量:''", required="Y"),
        ]
        report = run(rows, 3)
        self.assertEqual(report["issues"], 3)
        self.assertEqual(report["passKind"], "fixture")
        self.assertEqual(report["passLabel"], "")
        self.assertTrue(all(check["failed"] == 3 for check in report["verification"]))
        self.assertEqual(report["verification"][0]["reason"], "主键重复")
        self.assertEqual(report["verification"][-1]["reason"], "必填字段为空")

    def test_sandbox_pass_is_a_synthetic_fixture_not_project_material(self):
        report = run([field()], 2)
        self.assertEqual(report["issues"], 0)
        self.assertEqual(report["passKind"], "fixture")
        self.assertEqual(report["passLabel"], "合成夹具通过")
        self.assertIn("合成夹具通过", report["summary"])
        self.assertNotIn("项目材料通过", report["summary"])

    def test_g01_legacy_test_and_compliance(self):
        rows = [
            field("account_id", "acct_no", "TRIM"),
            field("org_code", "branch_no", "COPY"),
            field("item_code", "gl_item", "UPPER"),
            field("currency", "ccy", "UPPER"),
            field("balance", "balance_fen", "balance_fen/100", "DECIMAL(18,2)", sourceType="INTEGER"),
            field("as_of", "biz_date", "DATE8", "DATE", sourceType="CHAR(8)"),
        ]
        report = run(rows, 150)
        for kind in ("test", "compliance"):
            self.assertEqual(analyze(kind, {"data": report["generatedData"]})["issues"], 0)

    def test_source_reuse_and_case(self):
        rows = [field("lowered", "tag", "LOWER"), field("original", "tag", "直取")]
        self.assertEqual(run(rows, 1)["rows"], [["v0001", "V0001", "通过"]])
