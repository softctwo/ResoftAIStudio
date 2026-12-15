"""Financial scope, grouping and actual values for read-only questions."""

from contextlib import closing
from decimal import Decimal
from itertools import product
import sqlite3
from unittest import TestCase
from unittest.mock import patch

from scripts import bench_questions
from . import dbx_connector as cx, mart_fixture as demo, mart_query as query


class Questions(TestCase):
    def setUp(self):
        self.profile = demo.profile("isolated-language")
        self.loan = cx.find(self.profile, "loans")
        self.scope = dict(day=demo.DAY, orgs=demo.ORGS, batch="B01")

    def plan(self, text, model=False, view=None):
        v = view or self.loan
        return query.plan(self.profile, v, self.scope, query.interpret(v, text, model))

    def run_text(self, text, view=None):
        return query.execute(
            self.profile, view or self.loan, self.scope, self.plan(text, view=view)
        )

    def test_fixed_regression_including_unsupported_cases(self):
        report = list(bench_questions.grade())
        self.assertEqual(len(report), 48)
        self.assertEqual([r for r in report if r[1] not in ("命中", "拦截")], [])
        self.assertEqual(sum(r[1] == "拦截" for r in report), 17)

    def test_spoken_phrasing_and_exact_codes(self):
        cases = {
            "能不能看一下本批次按币种分组的记录总数？": [["CNY", "5"], ["USD", "1"]],
            "借据号=000204，看看它的风险分类": [[demo.DAY, "001", "B01", "", "000204"]],
            "贷款余额为负的有几笔": [["0"]],
            "单笔金额为零的笔数": [["0"]],
            "机构号为001且币种为USD的平均贷款余额": [["USD", "1", "3290.000000"]],
            "没有借据号的贷款记录": [],
            "看一眼有多少条数据的五级分类没有填": [["6", "1"]],
            "统计借据号为000102的余额": [
                [demo.DAY, "001", "B01", "71200.00", "000102"]
            ],
            "请统计币种为CNY，五级分类为03的数量": [["0"]],
            "按机构统计产品代码P2的五级分类空白率": [
                ["001", "1", "1", "100.00%"],
                ["002", "1", "0", "0.00%"],
            ],
            "按PRODUCT统计金额>10000的笔数": [["P1", "3"], ["P2", "1"]],
            "余额大于0且余额小于100000且币种CNY的笔数": [["4"]],
            "产品代码为 P1 且贷款余额不低于 71200 元的借据有几笔？": [["2"]],
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(self.run_text(question)["rows"], expected)
        rank = self.run_text("帮我查各机构和币种余额前5名")
        self.assertEqual(rank["total"], 6)
        by_key = self.plan("查询借据号001a_02-5的明细")
        self.assertEqual(by_key["exact"], [["LOAN_NO", "001a_02-5"]])
        wire = cx.find(self.profile, "records")
        self.assertEqual(self.run_text("贷款余额为负的有几笔", wire)["rows"], [["1"]])
        self.assertEqual(
            self.run_text("查询借据号000204的风险分类", wire)["rows"][0][-2], "99"
        )
        self.assertEqual(self.run_text("币种为CNY的贷款余额合计")["scanned"], 5)

    def test_matrix_against_an_independent_record_selection(self):
        with closing(sqlite3.connect(":memory:")) as db:
            demo.populate(db)
            expected = db.execute(
                "SELECT ORG_ID,LOAN_NO,CURRENCY,LOAN_BAL,PRODUCT FROM DEMO_LOANS "
                "WHERE BATCH_ID='B01' AND DATA_DATE=?",
                (demo.DAY,),
            ).fetchall()
        # Every comparison is calculated independently of natural-language parsing.
        cases = 0
        for org, ccy, prod, operator, bound in product(
            demo.ORGS,
            ("CNY", "USD"),
            ("P1", "P2"),
            ("小于", "不大于", "高于", "大于或等于", "等于", "不等于"),
            ("3290.00", "8199.99", "39800.50", "128300.25"),
        ):
            question = f"机构 {org} 且币种为 {ccy} 且产品 {prod} 且余额{operator} {bound} 元的明细"
            keys = []
            for agency, key, currency, amount, kind in expected:
                x, y = Decimal(amount), Decimal(bound)
                compare = {
                    "小于": x < y,
                    "不大于": x <= y,
                    "高于": x > y,
                    "大于或等于": x >= y,
                    "等于": x == y,
                    "不等于": x != y,
                }
                if (agency, currency, kind) == (org, ccy, prod) and compare[operator]:
                    keys.append(key)
            with self.subTest(question=question):
                result = self.run_text(question)
                self.assertEqual([r[3] for r in result["rows"]], sorted(keys))
            cases += 1
        self.assertEqual(cases, 192)

    def test_conditions_cannot_disappear_or_weaken(self):
        for text in (
            "产品为P1且产品为P2的笔数",
            "余额大于30且余额小于等于30的明细",
            "余额等于10.00且余额不等于10的笔数",
            "余额小于等于10且余额大于等于10且余额不等于10的笔数",
            "机构001或机构002的余额合计",
            "机构001且产品P1且币种CNY且余额大于1且余额小于20的明细",
            "按机构汇总超过1万元的金额",
            "产品P1且地区为华北的笔数",
            "哪些产品的贷款余额为负",
            "机构009的余额合计",
            "按性别和机构统计笔数",
            "把风险分类为空的改成01",
            "批次为B02的明细",
            "不计算 P2 的金额",
            "按地区统计风险分类空值率",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.plan(text)
        with patch(
            "server.local_model._generate",
            side_effect=AssertionError("unsupported scope reached model"),
        ):
            for text in (
                "按性别统计笔数",
                "帮我按行业和地区汇总余额",
                "不考虑P2产品的贷款余额总和",
                "统计20260330这天的余额合计",
                "上月汇总余额",
                "查客户近三个月余额",
                "把本次所有金额改成0",
            ):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    self.plan(text, True)

    def test_model_must_preserve_explicit_intent(self):
        prompt = "同事想知道每家机构分别有几条贷款记录？"
        plan = query._parse(self.loan, "按机构统计笔数")
        with patch("server.local_model._generate", return_value=plan.copy()) as model:
            self.assertEqual(self.plan(prompt, True)["groups"], ["ORG_ID"])
            model.assert_called_once()
        for changes in (
            dict(groups=[]),
            dict(groups=["PRODUCT"]),
            dict(groups=["ORG_ID", "CURRENCY"]),
            dict(field="LOAN_BAL", operation="sum"),
            dict(limit=20),
            dict(operation="detail"),
        ):
            with (
                self.subTest(changes=changes),
                patch("server.local_model._generate", return_value=plan | changes),
                self.assertRaises(ValueError),
            ):
                self.plan(prompt, True)

    def test_dialect_specific_sql_uses_only_authorized_exact_codes(self):
        view = self.loan
        base = self.plan("借据号为000204且余额大于200的明细")
        for dialect, match in (
            ("mysql", "utf8mb4_0900_bin"),
            ("postgres", 'COLLATE "C"'),
            ("sqlite", "COLLATE BINARY"),
        ):
            profile = self.profile | dict(
                links=dict(memory=dict(engine="dbx", dialect=dialect))
            )
            sql = query.statement(profile, view, self.scope, base)
            self.assertIn(match, sql)
            self.assertIn("= '000204'", sql)
            self.assertNotIn("> 200", sql)
        for condition in (
            ("LOAN_NO", "xx'"),
            ("NOT_AUTHORIZED", "xx"),
            ("BATCH_ID", "B01"),
        ):
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                cx.select(
                    self.profile, view, self.scope, view["columns"], exact=[condition]
                )
