"""Adversarial inputs, decimal controls and evidence completeness for data workflows."""

import json
import unittest
from server.analysis_tools import run
from server.findings import collect
from server.mapping_engine import run as etl


class EnhancedDataTests(unittest.TestCase):
    def test_rule_audit_conditions_and_record_trace(self):
        data = (
            "account_id,batch,from_date,end_date,posted,total,part1,part2,flag,name\n"
            "001,A,2024-02-29,2024-03-01,20240229,0.30,0.1,0.2,N,\n"
            "002,A,2024-03-01,2024-02-29,20250229,1.30,0.25,1.04,Y,\n"
            "002,A,2024-03-01,2024-03-01,20240301,2.00,1,1,Y,abcd"
        )
        rules = (
            "id,field,check,arg,message,severity,reference\n"
            "R1,account_id,unique_with,batch,按批次唯一,高,测试条款一\n"
            "R2,from_date,not_after,end_date,日期顺序,中,测试条款二\n"
            "R3,posted,date8,,有效日期,中,测试条款三\n"
            "R4,total,sum,part1|part2,分项合计,高,测试条款四\n"
            "R5,name,required_if,flag=Y,条件必填,低,测试条款五\n"
            "R6,name,length,3,最长三位,低,测试条款六\n"
            "R7,total,range,0.3|1.30,范围,低,测试条款七"
        )
        report = run("compliance", dict(data=data, rules=rules))
        self.assertEqual(report["issues"], 2)
        self.assertEqual(report["sections"][0]["total"], 8)
        self.assertEqual(report["sections"][1]["rows"][0][-2:], ["33.33%", "测试条款一"])
        self.assertIn("part1 + part2 应为 1.29", report["content"])
        tickets = collect("compliance", report)
        self.assertEqual(len(tickets), 8)
        self.assertEqual(tickets[0]["priority"], "高")
        self.assertIn("测试条款五", tickets[5]["evidence"])
        self.assertEqual(tickets[-1]["priority"], "低")

    def test_invalid_rule_parameters(self):
        for rule, arg in [
            ("range", "3|0"),
            ("range", "1e9|100"),
            ("length", "-2"),
            ("unique_with", "x|x"),
            ("required_if", "missing=1"),
            ("required_if", "bad"),
            ("sum", "x|y"),
            ("date8", "a"),
            ("sum", "y|y"),
            ("not_after", "unknown"),
            ("regex", ".*"),
        ]:
            with self.subTest(rule=rule, arg=arg), self.assertRaises(ValueError):
                run(
                    "test",
                    dict(data="x,y\n1,2", rules=f"id,field,check,arg,message\nR,x,{rule},{arg},测试"),
                )

    def test_large_rule_evidence_exceeds_ui_page(self):
        data = "account_id,amt\n" + "\n".join(f"{i},-9" for i in range(1500))
        rules = "id,field,check,arg,message\nA,amt,nonnegative,,规则甲\nB,amt,range,0|1,规则乙"
        result = run("test", dict(data=data, rules=rules))
        self.assertEqual(result["issues"], 1500)
        self.assertEqual(result["sections"][0]["total"], 3000)
        self.assertEqual(len(result["sections"][0]["rows"]), 2000)
        tickets = collect("test", result)
        self.assertEqual(len(tickets), 3000)
        self.assertIn("1500", tickets[-1]["title"])
        self.assertIn("规则乙", tickets[-1]["evidence"])
        self.assertEqual(len(set(c["evidence"] for c in tickets)), 3000)
        del result["_findingData"]
        self.assertEqual(len(collect("test", result)), 3000)

    def test_units_tolerance_and_source_audit(self):
        payload = dict(
            data="org,currency,balance\n01,CNY,0.10\n01,CNY,0.20\n02,CNY,0.05\n03,USD,0",
            east="bank,ccy,amt\n01,CNY,31\n02,CNY,7\n04,USD,0",
            dimensions="org=bank,currency=ccy",
            amount="balance:元=amt:分",
            tolerance="0.01",
        )
        result = run("cross", payload)
        self.assertEqual(result["issues"], 3)
        self.assertEqual(result["rows"][-1], ["01 / CNY", "0.30", "0.31", "-0.01", "容差内"])
        self.assertIn("仅1104", result["content"])
        self.assertIn("仅EAST", result["content"])
        self.assertEqual(result["sections"][1]["total"], 7)
        tickets = collect("cross", result)
        self.assertEqual(len(tickets), 3)
        self.assertTrue(all(c["category"] == "口径问题" for c in tickets))
        self.assertIn("amt", tickets[0]["evidence"])
        other = run(
            "compare",
            dict(
                data="org,balance\n001,0.01",
                history="org,amt\n001,0.000001",
                amount="balance=amt:万元",
                dimensions="org",
            ),
        )
        self.assertEqual(other["issues"], 0)

    def test_reconciliation_invalid_configs(self):
        payload = dict(
            data="org,currency,balance\n01,CNY,0.10",
            history="org,currency,balance\n01,CNY,0.10",
            dimensions="org",
        )
        for change in [
            dict(tolerance="-1"),
            dict(tolerance="0.001"),
            dict(tolerance="1e9"),
            dict(amount="balance:分"),
            dict(amount="balance:千元"),
            dict(amount="balance=missing"),
            dict(dimensions="org,org"),
            dict(dimensions="org=org,currency=org"),
            dict(dimensions="balance=org"),
            dict(history="org,currency,balance\n01,USD,0.10"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                run("compare", payload | change)

    def test_report_dates_must_not_cancel_silently(self):
        report = run(
            "compare",
            dict(
                data="org,balance,as_of\n01,5,2026-11-29",
                history="org,balance,as_of\n01,5,2026-11-30",
                dimensions="org",
            ),
        )
        self.assertEqual(report["issues"], 1)
        self.assertEqual(report["rows"][0][-1], "口径待确认")
        self.assertEqual(collect("compare", report)[0]["category"], "口径问题")

    def test_full_detail_cause_and_workbook_coordinates(self):
        snapshot = json.dumps(
            {
                "format": "mapping-v1",
                "rows": [
                    dict(
                        sheet="目标映射",
                        rowNo=17,
                        targetTable="demo",
                        targetField="balance",
                        targetType="NUMBER(20,2)",
                        sourceTable="ods.demo",
                        sourceField="cent",
                        rule="分转元",
                        sourceType="INTEGER",
                    )
                ],
            }
        )
        payload = dict(
            data="id,balance,ccy\n1,10.00,CNY\n2,14.56,JPY",
            history="id,balance,ccy\n3,22,CNY\n1,0.1,CNY",
            keys="id",
            mapping=snapshot,
        )
        report = run("cause", payload)
        self.assertEqual(report["issues"], 3)
        trace = report["sections"][0]["rows"]
        self.assertEqual(trace[0][:7], ["1", "1", "2", "balance", "10.00", "0.1", "9.90"])
        self.assertEqual(trace[0][9], "目标映射 第 17 行")
        self.assertEqual(report["sections"][2]["total"], 2)
        cases = collect("cause", report)
        self.assertIn("ods.demo.cent", cases[0]["evidence"])
        self.assertIn("JPY", cases[1]["evidence"])
        self.assertIn("-22.00", cases[2]["evidence"])
        with self.assertRaisesRegex(ValueError, "报表比对"):
            run("detail", payload | dict(amount="credit"))

    def test_all_differences_not_just_first_hundred(self):
        for kind in ("detail", "compare"):
            data = "id,balance\n" + "\n".join(f"{i},10.00" for i in range(250))
            history = data.replace(",10.00", ",1.00")
            report = run(kind, dict(data=data, history=history, keys="id", dimensions="id"))
            self.assertEqual(len(report["rows"]), 100)
            self.assertEqual(len(collect(kind, report)), 250)
            del report["sections"]
            self.assertEqual(len(collect(kind, report)), 250)

    def test_etl_column_and_record_defects(self):
        report = etl(
            [
                dict(
                    rowNo=7,
                    sheet="字段",
                    targetField="fixed",
                    targetTable="demo",
                    targetType="CHAR(1)",
                    rule="常量:ABC",
                )
            ],
            250,
        )
        findings = collect("etl", report)
        self.assertEqual(len(findings), 250)
        self.assertTrue(all(item["category"] == "实施问题" for item in findings))
        self.assertIn("250", findings[-1]["evidence"])
        self.assertIn("ABC", findings[-1]["evidence"])

    def test_sections_and_ticket_contract(self):
        for kind in ("test", "compliance", "compare", "cross", "detail", "cause"):
            with self.subTest(kind=kind):
                result = run(kind, {})
                self.assertEqual(result, json.loads(json.dumps(result)))
                for part in result["sections"]:
                    self.assertEqual(set(part), {"title", "columns", "rows", "total"})
                    for row in part["rows"]:
                        self.assertEqual(len(row), len(part["columns"]))
                        self.assertTrue(all(isinstance(value, str) for value in row))
                cases = collect(kind, result)
                self.assertEqual(len(cases), result["issues"])
                self.assertEqual(cases, collect(kind, result))
                for item in cases:
                    self.assertEqual(set(item), {"title", "evidence", "category", "priority"})
                    self.assertLessEqual(len(item["title"]), 140)
                    self.assertLessEqual(len(item["evidence"]), 4000)
                    self.assertIn(item["category"], ("数据问题", "产品问题", "口径问题", "实施问题"))
                    self.assertIn(item["priority"], ("高", "中", "低"))
