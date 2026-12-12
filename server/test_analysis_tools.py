"""Offline integration and validation tests for the nine analysis tools."""

import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing

from server.analysis_tools import run, templates


class AnalysisTests(unittest.TestCase):
    def test_sample_contract(self):
        expected = {
            "policy": 0,
            "metadata": 1,
            "etl": 0,
            "test": 1,
            "compare": 5,
            "detail": 7,
            "cause": 7,
            "compliance": 2,
            "cross": 4,
        }
        self.assertEqual(set(templates()), set(expected))
        for kind, fields in templates().items():
            with self.subTest(kind=kind):
                payload = {field["key"]: field["value"] for field in fields}
                report = run(kind, payload, {"project": "demo"})
                self.assertEqual(report["issues"], expected[kind])
                for key in ("summary", "metrics", "columns", "rows", "content", "filename", "steps"):
                    self.assertTrue(report[key], key)
                for row in report["rows"]:
                    self.assertEqual(len(row), len(report["columns"]))
                    self.assertTrue(all(isinstance(value, str) for value in row))
                self.assertEqual(report, json.loads(json.dumps(report)))

    def test_policy_keeps_source_line_and_escapes_markdown(self):
        document = "项目说明\n\n于2026年12月3日前提交变更报告。<html>![附件](link)"
        report = run("policy", {"document": document})
        self.assertEqual(report["rows"][1][0], "第 3 行")
        self.assertIn("时限与交付", report["rows"][1][1])
        self.assertEqual(report["rows"][1][3], "2026年12月3日")
        self.assertNotIn("<html>", report["content"])
        self.assertNotIn("![附件]", report["content"])

    def test_metadata_flags_missing_and_mismatched_fields(self):
        dictionary = "field,type,label,nullable\nacct_no,INTEGER,账户,否"
        report = run("metadata", {"dictionary": dictionary})
        self.assertEqual(report["issues"], 6)
        self.assertIn("类型不符", report["rows"][0][-1])
        self.assertIn("字典缺失", report["rows"][1][-1])

    def test_etl_sql_replay_and_downstream_checks(self):
        result = run("etl", {"count": "150"})
        csv_rows = list(csv.reader(io.StringIO(result["generatedData"])))
        self.assertEqual(len(csv_rows), 151)
        self.assertEqual(len(result["rows"]), 100)
        self.assertEqual(csv_rows[2][4], "0.09")
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(result["content"])
            replayed = db.execute("SELECT * FROM g01_detail").fetchall()
            self.assertEqual([list(row) for row in replayed], csv_rows[1:])
        for kind in ("test", "compliance"):
            self.assertEqual(run(kind, {"data": result["generatedData"]})["issues"], 0)

    def test_etl_custom_transform_and_reused_source(self):
        mapping = (
            "source,target,transform,type\n"
            "code,lower_code,LOWER,TEXT\ncode,original,COPY,TEXT\n"
            "biz,as_of,DATE8,TEXT\nbiz,date_code,COPY,TEXT"
        )
        report = run("etl", {"mapping": mapping, "count": "1"})
        self.assertEqual(report["rows"], [["v0001", "V0001", "2026-11-30", "20261130", "通过"]])

    def test_etl_rejects_invalid_mapping_and_bad_counts(self):
        for row in (
            "a,b,SQL,TEXT",
            "a,b,CENTS,TEXT",
            "a,b,COPY,REAL",
            "a,b,TRIM,INTEGER",
            "a,b,COPY,TEXT\nc,B,COPY,TEXT",
            "a,b,COPY,TEXT\na,c,COPY,INTEGER",
            "a; select 1,b,COPY,TEXT",
            "a,b);--,COPY,TEXT",
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                run("etl", {"mapping": "source,target,transform,type\n" + row})
        for count in ("0", "501", "-3", "x", 1, None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                run("etl", {"count": count})

    def test_data_failures_are_deduplicated(self):
        data = (
            "account_id,org_code,balance,as_of\n"
            "AC0001,0101,3.00,2024-02-29\n"
            "AC0001,,NaN,2025-02-29\n"
            "AC0002,0102,4.00,2026-06-30"
        )
        report = run("test", {"data": data})
        self.assertEqual(report["issues"], 2)
        self.assertEqual(report["rows"][1][4], "2")
        self.assertEqual(report["rows"][-1][4], "1")
        self.assertIn("T02 异常记录序号　1, 2", report["content"])

    def test_configurable_rule_checks(self):
        data = "from,to\nCNY,CNY\nUSD,EUR\nEUR,EUR"
        rules = (
            "id,field,check,arg,message\nA,from,enum,CNY|USD,可选币种\n"
            "B,from,equal,to,币种一致\nC,to,is,CNY,人民币"
        )
        result = run("compliance", {"data": data, "rules": rules})
        self.assertEqual([r[4] for r in result["rows"]], ["1", "1", "2"])
        self.assertEqual(result["issues"], 2)
        for row in ("A,to,other,,未知", "A,to,equal,missing,缺列", "A,to,enum,,缺参数"):
            with self.assertRaises(ValueError):
                run("test", {"data": data, "rules": "id,field,check,arg,message\n" + row})

    def test_decimal_aggregate_and_zero_missing(self):
        payload = {
            "data": "org,balance\n01,0.10\n01,0.20\n02,0",
            "history": "balance,org\n0.3,01\n0.00,03",
            "dimensions": "org",
        }
        report = run("compare", payload)
        self.assertEqual(report["issues"], 2)
        self.assertEqual(report["rows"][-1], ["01", "0.30", "0.30", "0.00", "一致"])
        self.assertEqual(report["rows"][0][-1], "仅初始化")
        self.assertEqual(report["rows"][1][-1], "仅历史报送")
        for invalid in ("", "NaN", "Infinity", "100.002", "1e3", " ", "1_000"):
            with self.assertRaises(ValueError):
                run("compare", {**payload, "data": f"org,balance\n01,{invalid}"})

    def test_cross_regime_includes_reporting_date(self):
        header = "org_code,item_code,currency,balance,as_of\n"
        data = header + "0101,A01,CNY,100.10,2026-11-30"
        east = header + "0101,A01,CNY,100.10,2026-11-29"
        self.assertEqual(run("cross", {"data": data, "east": east})["issues"], 2)

    def test_detail_handles_composite_keys_duplicates_and_order(self):
        a = "org,id,balance\n01,X,10.0\n02,X,30.0"
        b = "balance,org,id\n30.00,02,X\n10,01,X"
        self.assertEqual(run("detail", {"data": a, "history": b, "keys": "org,id"})["issues"], 0)
        with self.assertRaisesRegex(ValueError, "主键重复"):
            run("detail", {"data": a, "history": b, "keys": "id"})
        with self.assertRaisesRegex(ValueError, "列名不一致"):
            run("detail", {"data": a, "history": "id,value\nX,10", "keys": "id"})

    def test_diagnosis_reports_sign_unit_and_mapping(self):
        result = run("cause", {})
        self.assertIn("金额相差 100 倍", result["content"])
        self.assertIn("金额等额反向", result["content"])
        self.assertIn("balance_fen → balance (CENTS)", result["content"])
        self.assertIn("仅历史存在", result["content"])

    def test_bad_csv_and_input_limits(self):
        for data in (
            "a,a\nx,y",
            "a,b\nx",
            "a\n" + "x" * 257,
            "a\n" + "x\n" * 1501,
            'a\n"bad',
            "a\n",
            "a\n\x00",
            "a\n\udfff",
            "X" * 200001,
        ):
            with self.assertRaises(ValueError):
                run("test", {"data": data})
        with self.assertRaises(ValueError):
            run("unknown", {})


if __name__ == "__main__":
    unittest.main()
