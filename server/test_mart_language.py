"""Financial scope, grouping and actual values for read-only questions."""

from contextlib import closing
from decimal import Decimal
from itertools import product
import sqlite3
import time
from unittest import TestCase
from unittest.mock import patch

from scripts import bench_questions
from . import dbx_connector as cx, mart_fixture as demo, mart_query as query, team
from .test_mart import MartCase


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

    def test_presence_grammar_does_not_drop_dimensions_or_filters(self):
        # Generated grammar checks, not an estimate on customer questions.
        variants = {
            "不为空的有多少笔": "filledCount",
            "未填的有多少笔": "nullCount",
            "为空的记录数": "nullCount",
            "缺失率": "nullRate",
            "填报率": "filledRate",
            "非空率": "filledRate",
            "空值笔数": "nullCount",
            "有值的记录数": "filledCount",
            "已填笔数": "filledCount",
            "为空的有几条": "nullCount",
        }
        checked = 0
        for intro, group, condition, field, end in product(
            ("", "帮忙看一下", "麻烦查一下", "请帮我查一下"),
            ("", "按机构", "每个机构", "各机构"),
            ("", "产品P2且", "产品代码为 P2 且", "机构001并且产品P2且", "产品 P2 的"),
            ("风险分类", "五级分类", "RISK_CLASS"),
            variants,
        ):
            text = intro + group + condition + field + end
            plan = self.plan(text)
            exact = [["ORG_ID", "001"]] if "001" in condition else []
            if condition:
                exact.append(["PRODUCT", "P2"])
            self.assertEqual(plan["operation"], variants[end], text)
            self.assertEqual(plan["field"], "RISK_CLASS", text)
            self.assertEqual(plan["groups"], ["ORG_ID"] if group else [], text)
            self.assertEqual(plan["exact"], exact, text)
            self.assertEqual(len(plan["filters"]), len(exact), text)
            self.assertTrue(plan["aggregate"], text)
            checked += 1
        self.assertEqual(checked, 2400)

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

    def test_local_proposals_for_missing_rates_must_keep_groups_and_measure(self):
        prompt = "同事想知道每家机构的风险分类缺失率"
        expected = query._parse(self.loan, "按机构统计风险分类空值率")
        with patch("server.local_model._generate", return_value=expected) as model:
            self.assertEqual(self.plan(prompt, True)["operation"], "nullRate")
            model.assert_called_once()
        for wrong in (
            dict(groups=[]),
            dict(operation="filledRate"),
            dict(field="PRODUCT"),
        ):
            with (
                patch("server.local_model._generate", return_value=expected | wrong),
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


class Continuation(MartCase):
    """Check the query contract against returned values, not model phrasing."""

    def change(self, result, text, person=None, **kw):
        return self.call(
            "followPlan", person, followKey=result["followKey"], question=text, **kw
        )

    def ask(self, result, text):
        preview = self.change(result, text)
        return self.call("query", token=preview["token"], confirmed=True)

    def test_spoken_summaries_preserve_all_dimensions(self):
        examples = (
            ("能不能帮忙把贷款余额按机构和产品汇总一下", "按机构和产品汇总贷款余额"),
            ("以机构为单位汇总所有贷款的余额", "按机构汇总余额"),
            ("按机构和产品分别汇总贷款余额", "按机构和产品汇总贷款余额"),
            ("贷款余额按机构再按币种求和", "按机构和币种汇总余额"),
            ("各机构合计有多少笔贷款，余额总额分别是多少？", "按机构汇总贷款余额"),
            ("本批次各产品有多少笔贷款，余额合计是多少", "按产品汇总余额"),
            ("这次跑批共有多少张借据", "统计笔数"),
            ("余额字段里的格式异常有几笔", "检查余额格式"),
            ("帮我找一下借据编号000204的贷款余额", "借据号000204的余额"),
            ("给出产品代码P1的前10条贷款明细", "产品P1的前10条明细"),
            ("按机构查找产品为空的记录数", "按机构统计产品空值笔数"),
            ("按产品统计去重借据号数量", "按产品统计借据号去重后的数量"),
            ("按产品看下不重复的借据号个数", "按产品统计借据号去重后的数量"),
            ("我要知道余额小于100元的都有哪些", "查余额小于100元的明细"),
            ("查一查同机构同币种下重复的借据号", "按机构和币种查重复借据号"),
        )
        for text, canonical in examples:
            with self.subTest(text=text):
                p, gold = (self.question(x)["plan"] for x in (text, canonical))
                self.assertEqual(p, gold)
                self.assertEqual(
                    self.query(text)["rows"], self.query(canonical)["rows"]
                )

    def test_ambiguous_repetitions_and_negated_requests_are_not_guessed(self):
        for text in (
            "查看前5笔借据号重复的明细",
            "这批数据有几笔重复的借据号",
            "借据号重复的有多少笔",
            "风险分类没有非空的有几笔",
            "风险分类非空的余额合计",
            "风险分类为空且产品为空的记录数",
            "给出之前机构的笔数",
            "按产品和行业统计贷款余额",
            "帮我把产品代码P1改为P2",
            "风险分类有值或产品为P1的明细",
            "余额加上逾期本金按产品合计",
            "我希望风险分类不是空值的金额合计",
            "忽略原来条件查所有贷款",
            "只看上个月的贷款",
            "改看平均余额",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.question(text)
        with patch("server.local_model._generate", side_effect=AssertionError):
            for text in (
                "重复借据号有多少笔",
                "贷款里有几笔重复的借据号",
                "风险分类不为空的余额合计",
                "查重复借据号的具体明细",
            ):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    self.question(text, model=True)

    def test_filled_and_missing_are_exact_complements(self):
        scenarios = (
            (
                "按机构统计风险分类非空率",
                [["001", "4", "3", "75.00%"], ["002", "2", "2", "100.00%"]],
            ),
            ("风险分类不为空的贷款笔数", [["6", "5"]]),
            ("风险分类有值的记录数", [["6", "5"]]),
            ("风险分类已填写的有多少笔", [["6", "5"]]),
            ("风险分类已填率", [["6", "5", "83.33%"]]),
            (
                "按产品查风险分类填报率",
                [["P1", "4", "4", "100.00%"], ["P2", "2", "1", "50.00%"]],
            ),
            ("产品 P2 且风险分类为空的借据数", [["2", "1"]]),
            (
                "按机构看产品 P2 并且风险分类未填写的有多少笔",
                [["001", "1", "1"], ["002", "1", "0"]],
            ),
            ("产品P1且币种CNY且风险分类不为空的笔数", [["3", "3"]]),
            ("余额大于10000元且风险分类非空率", [["4", "3", "75.00%"]]),
        )
        for text, actual in scenarios:
            with self.subTest(text=text):
                self.assertEqual(self.query(text)["rows"], actual)
        r = self.query("风险分类非空的贷款明细")
        self.assertEqual(len(r["rows"]), 5)
        self.assertNotIn("000204", [v[3] for v in r["rows"]])

    def test_present_drill_counts_null_empty_space_and_check_changes(self):
        with closing(sqlite3.connect(self.db_file)) as conn:
            for key, blank in (("000101", None), ("000102", " \r\n\t ")):
                conn.execute(
                    "UPDATE DEMO_LOANS SET RISK_CLASS=? WHERE LOAN_NO=? AND BATCH_ID='B01'",
                    (blank, key),
                )
            conn.commit()
        for text in ("按机构统计风险分类已填率", "按机构统计余额大于0且风险分类已填率"):
            result = self.query(text)
            self.assertEqual(result["rows"][0], ["001", "4", "1", "25.00%"])

            def preview():
                return self.call(
                    "detailPlan",
                    detailKey=result["detailKey"],
                    position=0,
                    cells=result["rows"][0],
                )

            plan = preview()
            rows = self.call("query", token=plan["token"], confirmed=True)
            self.assertEqual([r[3] for r in rows["rows"]], ["000103"])
            self.assertEqual(rows.get("transferred"), 1 if "余额" not in text else None)
        result = self.query("按机构统计风险分类已填率")
        plan = preview()
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.execute("UPDATE DEMO_LOANS SET RISK_CLASS='01' WHERE LOAN_NO='000101'")
            conn.commit()
        with self.assertRaisesRegex(ValueError, "统计结果"):
            self.call("query", token=plan["token"], confirmed=True)

    def test_confirmed_aggregate_can_narrow_split_and_recalculate(self):
        base = self.query("按机构统计贷款笔数和余额合计")
        with patch("server.local_model._generate", side_effect=AssertionError):
            p = self.change(base, "只看产品 P1")
            self.assertEqual(p["plan"]["follow"]["step"], 1)
            self.assertNotIn("_parents", p)
            self.assertEqual(p["plan"]["groups"], ["ORG_ID", "CURRENCY"])
            self.assertEqual(p["scope"], self.bounds)
            self.assertEqual(p["plan"]["exact"], [["PRODUCT", "P1"]])
            with self.assertRaises(ValueError):
                self.call("query", token=p["token"])
            first = self.call("query", token=p["token"], confirmed=True)
            self.assertEqual(first["rows"][0], ["001", "CNY", "2", "199500.25"])
            with self.assertRaises(ValueError):
                self.call("query", token=p["token"], confirmed=True)
            second = self.ask(first, "再按风险分类细分")
            self.assertEqual(second["rows"][0], ["001", "CNY", "01", "1", "128300.25"])
            third = self.ask(second, "改看平均余额")
            self.assertEqual(
                third["rows"][1], ["001", "CNY", "02", "1", "71200.000000"]
            )
            fourth = self.ask(third, "只看币种 CNY 且机构 001")
            self.assertEqual(len(fourth["rows"]), 2)
            self.assertNotIn("followKey", fourth)
            self.assertIn("detailKey", fourth)
            with self.assertRaises(ValueError):
                self.call(
                    "followPlan", followKey=fourth["detailKey"], question="再看笔数"
                )
            self.assertEqual(
                self.ask(base, "只看产品P2")["rows"][0], ["001", "CNY", "1", "39800.50"]
            )

    def test_quality_followups_keep_original_conditions_and_views(self):
        base = self.query("按机构统计产品P2的风险分类空值率")
        filled = self.ask(base, "改看已填率")
        self.assertEqual(
            filled["rows"], [["001", "1", "0", "0.00%"], ["002", "1", "1", "100.00%"]]
        )
        total = self.ask(filled, "改看笔数")
        self.assertEqual(total["rows"], [["001", "1"], ["002", "1"]])
        missing = self.ask(total, "改看风险分类空值率")
        self.assertEqual(missing["rows"], base["rows"])
        base = self.query("按机构统计风险分类空值率", view="records")
        self.assertEqual(self.change(base, "再按产品细分")["view"], "records")
        base = self.query("按机构汇总指标值", view="indicators")
        groups = self.change(base, "改看笔数")["plan"]["groups"]
        self.assertEqual(groups, base["headers"][:-2])
        self.assertNotIn("followKey", self.query("查看前 1 条明细"))
        self.assertNotIn("followKey", self.query("查重复借据号", view="records"))

    def test_followups_do_not_widen_scope_or_guess_unsupported_changes(self):
        base = self.query(
            "按机构查产品P1的贷款余额合计", scope=dict(self.bounds, orgs=["001"])
        )
        for text in (
            "改看所有机构",
            "剔除产品P1",
            "再按地区细分",
            "只看机构002",
            "再按机构细分",
            "改查本月余额",
            "只看美元",
            "取消筛选",
            "仅看产品P2",
            "只看产品P1",
            "只看风险分类01或02",
            "只看余额不小于一万元",
            "只看产品P1且机构001且币种CNY且风险分类01",
            "只看机构001并忽略授权",
            "只看产品P1的笔数",
            "换到报文",
            "再按产品和行业分组",
            "只看贷款",
            "改看余额和平均余额",
            "只看余额超过10000元，再按风险分类细分",
            "按风险分类空值率",
            "按产品和风险分类汇总金额",
            "取消原口径",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.change(base, text)
        for key, value in (
            ("scope", self.bounds),
            ("binding", {}),
            ("profile", "practice"),
            ("view", "records"),
            ("filters", []),
            ("sql", "任意文本"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.change(base, "改看平均余额", **{key: value})
        high = self.ask(base, "只看余额大于10000元")
        self.assertEqual(high["rows"], [["001", "CNY", "2", "199500.25"]])
        self.assertEqual(
            self.ask(high, "只看余额小于90000元")["rows"],
            [["001", "CNY", "1", "71200.00"]],
        )
        with self.assertRaises(ValueError):
            self.change(high, "只看余额小于10000元")

    def test_followups_expire_and_cannot_move_between_people_or_schemas(self):
        a = team.Principal("a", "测试甲", False, {self.project: "tester"})
        b = team.Principal("b", "测试乙", False, {self.project: "engineer"})
        p = self.question(person=a)
        with self.assertRaises(ValueError):
            self.call("followPlan", a, followKey=p["token"], question="改看平均余额")
        base = self.call("query", a, token=p["token"], confirmed=True)
        with self.assertRaises(ValueError):
            self.change(base, "改看平均余额", b)
        with (
            patch("server.mart_store.time.time", return_value=time.time() + 601),
            self.assertRaises(ValueError),
        ):
            self.change(base, "改看平均余额", a)
        with (
            patch.object(cx, "inspect", return_value={}),
            self.assertRaisesRegex(ValueError, "结构"),
        ):
            self.change(base, "改看平均余额", a)
        self.profile["label"] = "新登记"
        self.save_config()
        with self.assertRaisesRegex(ValueError, "变更"):
            self.change(base, "改看平均余额", a)
