"""Project dictionary lookup, including the handoff to a real SQLite query."""

from copy import deepcopy
import json
from unittest.mock import patch

from . import dbx_connector as cx, mart_find, mart_query, mart_store, team
from .test_mart import MartCase


class Dictionary(MartCase):
    def setUp(self):
        super().setUp()
        self.refresh()

    def refresh(self):
        self.save_config()
        index = self.call("index")
        self.stamp = index["profiles"][0]["stamp"]
        self.bindings = {
            b["id"]: dict(unit=b["unit"], fields=b["fields"])
            for b in index["drafts"]["bank"]["bindings"]
        }

    def find(self, question, **options):
        return self.call(
            "find",
            **(
                dict(stamp=self.stamp, question=question, bindings=self.bindings)
                | options
            )
        )

    def test_no_connection_or_permit_while_searching(self):
        with (
            patch.object(cx, "inspect", side_effect=AssertionError),
            patch.object(cx, "_call", side_effect=AssertionError),
            patch.object(cx, "read", side_effect=AssertionError),
            patch.object(mart_store, "permit", side_effect=AssertionError),
            patch.object(mart_query, "_model", side_effect=AssertionError),
        ):
            for q in [
                "贷款余额在哪些表？",
                "哪些表同时有借据号和风险分类",
                "在信贷系统中按机构查余额",
                "有哪些表",
                "贷款集市有哪些字段",
            ]:
                result = self.find(q)
                self.assertGreater(len(result["items"]), 0)
                s = json.dumps(result)
                self.assertNotIn(str(self.root), s)
                self.assertNotIn('"token"', s)
                self.assertNotIn('"sql"', s)
            self.assertEqual(self.call("index")["logs"], [])

    def test_project_rights_and_unknown_sources(self):
        reader = team.Principal("r", "项目用户", False, {self.project: "reader"})
        self.assertRaises(team.Denied, self.find, "有哪些表", person=reader)
        outsider = team.Principal("x", "其他项目", False, {"elsewhere": "tester"})
        self.assertRaises(team.Denied, self.find, "找字段 余额", person=outsider)
        tester = team.Principal("t", "测试", False, {self.project: "tester"})
        self.assertEqual(self.find("有哪些表", person=tester)["views"], 5)
        for opts in [
            dict(stamp="old"),
            dict(bindings={"fake": {}}),
            dict(profile="fake"),
            dict(view="forbidden"),
            dict(page=True),
            dict(scope={}),
            dict(link="x"),
            dict(sql="SELECT 1"),
            dict(columns=["OTHER"]),
        ]:
            self.assertRaises(ValueError, self.find, "有哪些表", **opts)
        for text in [
            "【其他项目】按机构统计笔数",
            "在未登记中按机构汇总余额",
            "未知视图有哪些字段",
            "找字段 未知列",
            "未知视图的贷款余额是什么单位",
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.find(text)["items"], [])

    def test_check_one_stamp_through_preview(self):
        self.profile["views"][2]["unit"] = "万元"
        self.save_config()
        with patch.object(cx, "inspect", side_effect=AssertionError):
            self.assertRaisesRegex(ValueError, "字典已变动", self.find, "有哪些表")
            self.assertRaisesRegex(
                ValueError, "字典已变动", self.question, stamp=self.stamp
            )

    def test_exact_identifier_and_titles_and_distinct_roles(self):
        self.assertEqual(self.find("查字典 LOAN_NO")["count"], 1)
        item = self.find("找字段 loan_no")["items"][0]
        self.assertEqual(
            (item["reason"], item["column"], item["role"]),
            ("物理列名", "LOAN_NO", "key"),
        )
        self.assertEqual(self.find("找字段 合同号")["count"], 0)
        self.assertEqual(self.find("找字段 借据编号")["views"], 4)
        self.assertEqual(self.find("找字段 借据号")["views"], 4)
        self.assertEqual(self.find("找字段 账号")["count"], 0)
        self.assertEqual(self.find("找字段 业务键")["views"], 4)
        self.assertEqual(self.find("找字段 业务日期")["views"], 5)
        self.assertEqual(self.find("找字段 CONTRACT_NO")["views"], 1)
        self.assertEqual(self.find("风险分类在哪张表里")["count"], 4)
        self.assertEqual(
            self.find("信贷系统的风险分类字段叫什么")["items"][0]["column"], "RISK_CODE"
        )
        for q in ("查重复合同号", "查重复账号", "查重复 BILL_NO"):
            self.assertRaises(ValueError, self.question, q)
        self.assertEqual(self.question("查重复借据编号")["plan"]["field"], "LOAN_NO")
        self.profile["views"][2]["titles"]["LOAN_NO"] = "合同编号"
        self.refresh()
        self.assertEqual(self.find("找字段 合同号")["views"], 1)
        self.assertEqual(self.find("找字段 借据编号")["views"], 3)
        self.assertEqual(self.question("查重复合同号")["plan"]["field"], "LOAN_NO")
        self.assertRaises(ValueError, self.question, "查重复借据号")

    def test_field_name_on_another_view_never_becomes_a_role_alias(self):
        with (
            patch.object(mart_query, "_model", side_effect=AssertionError),
            patch.object(cx, "inspect", side_effect=AssertionError),
        ):
            for question in (
                "按机构汇总 LOAN_BAL",
                "按 ORG_ID 汇总贷款余额",
                "按机构统计 RISK_CLASS 空值率",
                "查重复 LOAN_NO",
            ):
                for model in (False, True):
                    with self.subTest(question=question, model=model):
                        self.assertRaises(
                            ValueError, self.question, question, "credit", model=model
                        )
        pre = self.question("按 BRANCH 汇总 outstanding_fen", "credit")
        self.assertEqual(pre["plan"]["field"], "OUTSTANDING_FEN")
        self.assertEqual(pre["plan"]["groups"], ["BRANCH", "CCY"])

    def test_a_bound_amount_or_status_may_have_a_different_business_meaning(self):
        source = self.profile["views"][2]
        source["titles"].update(
            LOAN_NO="存款账号", LOAN_BAL="存款余额", RISK_CLASS="冻结状态"
        )
        self.refresh()
        for name in ["贷款余额", "借据号", "风险分类"]:
            self.assertNotIn(
                "loans", {r["id"] for r in self.find(name + "在哪些表")["items"]}
            )
        for q in ["贷款总余额是多少", "按机构汇总贷款余额", "按机构统计风险分类空值率"]:
            self.assertRaises(ValueError, self.question, q)
        for q, col in [
            ("按机构汇总存款余额", "LOAN_BAL"),
            ("查重复存款账号", "LOAN_NO"),
            ("冻结状态空值率", "RISK_CLASS"),
        ]:
            self.assertEqual(self.question(q)["plan"]["field"], col)

    def test_amount_basis_matches_the_plan_not_a_fixed_conversion(self):
        for q in [
            "贷款余额在哪些表",
            "贷款余额是什么单位",
            "请问信贷系统余额单位是什么",
            "信贷系统的金额单位",
            "信贷系统的余额单位是什么",
            "上游系统的贷款余额在哪些表",
        ]:
            with self.subTest(q=q):
                found = self.find(q)
                self.assertEqual(found["items"][0]["unit"], "分")
                self.assertEqual(found["items"][0]["column"], "OUTSTANDING_FEN")
        self.assertEqual(set(self.find("贷款余额的单位是什么")["units"]), {"分", "元"})
        b = deepcopy(self.bindings)
        b["online"]["unit"] = "万元"
        changed = self.find("网贷系统的余额是什么单位", bindings=b)["items"][0]
        self.assertEqual((changed["unit"], changed["source"]), ("万元", "联测口径"))
        self.assertEqual(
            self.find("网贷系统的金额单位", bindings={})["items"][0]["source"],
            "名称推断",
        )
        self.assertEqual(self.find("网贷系统的风险分类单位是什么")["count"], 0)
        b["online"]["fields"]["value"] = "NOT_APPROVED"
        self.assertRaises(ValueError, self.find, "金额单位是什么", bindings=b)

    def test_combined_search_does_not_union_across_views(self):
        for q in [
            "哪些表同时有借据号和风险分类",
            "找字段 借据号、风险分类",
            "借据号与风险分类分别在哪些表？",
        ]:
            with self.subTest(q=q):
                found = self.find(q)
                self.assertEqual(found["views"], 4)
                self.assertEqual(found["count"], 8)
                self.assertEqual([x["matches"] for x in found["items"]], [2] * 8)
        self.assertEqual(self.find("哪些表有指标代码和风险分类")["views"], 0)
        self.assertEqual(self.find("找字段 RISK_GRADE、PRINCIPAL")["views"], 1)
        for q in [
            "找字段",
            "找字段 A、B、C、D、E、F、G",
            "找字段 风险分类、",
            "找表" + "项" * 240,
        ]:
            self.assertRaises(ValueError, self.find, q)

    def test_no_invisible_view_selection_or_dropped_text(self):
        for question in (
            "在源系统中，按机构汇总余额",
            "【上游】按机构汇总余额",
            "从源系统里 按机构汇总余额",
        ):
            rows = self.find(question)
            self.assertEqual(rows["mode"], "route")
            self.assertEqual(rows["question"], "按机构汇总余额")
            self.assertEqual([r["id"] for r in rows["items"]], ["credit", "online"])
        self.assertEqual(self.find("【DEMO_CREDIT】按机构统计笔数")["views"], 1)
        self.assertEqual(self.find("【信贷】按机构统计笔数")["views"], 0)
        self.assertEqual(self.find("找表 信贷")["views"], 1)
        self.profile["views"][1]["label"] = "信贷系统"
        self.refresh()
        rows = self.find("在信贷系统中按机构统计产品 P2 且风险分类为空的借据数")
        self.assertEqual(len(rows["items"]), 2)
        self.assertEqual(
            rows["items"][1]["actions"][0]["text"],
            "按机构统计产品 P2 且风险分类为空的借据数",
        )
        self.assertEqual(self.find("有哪些表", view="online")["count"], 8)

    def test_all_handoffs_match_column_operation_and_approved_projection(self):
        profiles = cx.resolve(self.project, "bank")
        total = 0
        for v in profiles["views"]:
            view = mart_query.with_binding(v, self.bindings[v["id"]])
            rows = self.find(v["table"] + "有哪些字段")["items"]
            self.assertEqual([r["column"] for r in rows], view["columns"])
            for r in rows:
                for action in r["actions"]:
                    intent = mart_query.interpret(view, action["text"], False)
                    plan = mart_query.plan(profiles, view, self.bounds, intent)
                    self.assertFalse(plan["filters"])
                    if r["role"] not in {"day", "org", "batch"}:
                        self.assertIn(r["column"], [plan["field"], *plan["groups"]])
                    self.assertTrue(set(plan["columns"]) <= set(v["columns"]))
                    total += 1
        self.assertGreater(total, 60)

    def test_one_question_two_units_and_approval(self):
        results = []
        for r in self.find("上游的贷款余额是什么单位")["items"]:
            entry = next(a for a in r["actions"] if a["label"] == "分币种汇总")
            preview = self.question(
                entry["text"], r["id"], binding=self.bindings[r["id"]], stamp=self.stamp
            )
            self.assertEqual(preview["plan"]["field"], r["column"])
            self.assertNotIn("rows", preview)
            self.assertRaises(
                ValueError, self.call, "query", token=preview["token"], confirmed=False
            )
            answer = self.call("query", token=preview["token"], confirmed=True)
            cny = next(row[-1] for row in answer["rows"] if row[:2] == ["001", "CNY"])
            results.append((r["id"], r["unit"], cny))
        self.assertEqual(
            results, [("credit", "分", "19960025"), ("online", "元", "42400.50")]
        )

    def test_same_title_in_one_view_keeps_both_and_uses_the_selected_column(self):
        view = self.profile["views"][2]
        view["columns"].append("NEW_RISK")
        view["titles"]["NEW_RISK"] = "风险分类"
        view["fields"]["state"] = "RISK_CLASS"
        self.refresh()
        results = self.find("贷款集市的风险分类字段叫什么")["items"]
        self.assertEqual([r["column"] for r in results], ["RISK_CLASS", "NEW_RISK"])
        for item in results:
            self.assertEqual(item["matches"], 2)
            action = next(a for a in item["actions"] if a["label"] == "查空值率")
            self.assertIn(item["column"], action["text"])

    def test_page_through_every_approved_column(self):
        question = "有哪些字段"
        first = self.find(question)
        self.assertGreater(first["count"], mart_find.PAGE)
        self.assertEqual(len(first["items"]), mart_find.PAGE)
        items = first["items"]
        for page in range(1, (first["count"] - 1) // mart_find.PAGE + 1):
            items.extend(self.find(question, page=page)["items"])
        self.assertEqual(
            [(r["id"], r["column"]) for r in items],
            [(v["id"], c) for v in self.profile["views"] for c in v["columns"]],
        )
        for n in (-1, True, False, 1.5, "1", 900):
            self.assertRaises(ValueError, self.find, question, page=n)
