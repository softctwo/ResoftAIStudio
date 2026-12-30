"""One-key paths use exact, actor-bound reads and do not imply a full-population test."""

from __future__ import annotations
from contextlib import closing
import sqlite3
from unittest.mock import patch

from . import dbx_connector as cx, mart_checks, mart_lookup, mapping_excel, team
from .test_mart import MartCase


class Lookup(MartCase):
    def params(self, question="追查借据号 000204", **change):
        d = self.draft()
        return (
            dict(
                question=question,
                scope=self.bounds,
                view="loans",
                stamp=d["stamp"],
                options=d["options"],
                bindings=[
                    {k: x[k] for k in ("id", "fields", "unit")}
                    for x in d["bindings"]
                    if x["id"] != "indicators"
                ],
            )
            | change
        )

    def lookup(self, question="追查借据号 000204", **change):
        p = self.call("lookupPlan", **self.params(question, **change))
        return self.call("lookup", token=p["token"], confirmed=True)

    def update(self, *statements):
        with closing(sqlite3.connect(self.db_file)) as db:
            with db:
                for s in statements:
                    db.execute(s)

    def test_only_confirmed_exact_key_read_per_selected_view_then_rechecked(self):
        params = self.params()
        with patch.object(cx, "read", wraps=cx.read) as read:
            preview = self.call("lookupPlan", **params)
            self.assertFalse(read.called)
            self.assertEqual(
                [x["id"] for x in preview["bindings"]],
                ["credit", "online", "loans", "records"],
            )
            for v in preview["bindings"]:
                self.assertIn("= '000204'", v["sql"])
                self.assertIn(v["fields"]["key"], v["sql"])
                self.assertIn("LIMIT 101", v["sql"])
            r = self.call(
                "lookup",
                confirmed=True,
                token=preview["token"],
                key="000101",
                scope={},
                bindings=[],
            )
            self.assertEqual(read.call_count, 8)
            self.assertTrue(
                all(x.kwargs["exact"][0][1] == "000204" for x in read.call_args_list)
            )
        self.assertEqual(r["total"], 3)
        self.assertEqual([len(b["rows"]) for b in r["evidence"]], [0, 1, 1, 1])
        pos = r["labels"].index("风险分类")
        self.assertEqual(
            [x["values"][pos] for b in r["evidence"] for x in b["rows"]],
            ["03", "", "99"],
        )
        self.assertEqual(
            [x["changed"] for b in r["evidence"] for x in b["rows"]],
            [[pos], [pos], [pos]],
        )
        self.assertEqual(r["outcome"], "源到集市")
        self.assertEqual(len(r["issues"]), 5)
        self.assertEqual(
            [x["stage"] for x in r["issues"] if x["check"] == "DIFF.state"],
            ["etl", "detail"],
        )
        book = mapping_excel.read_workbook("核对.xlsx", r["workbook"])
        self.assertEqual(len(book["sheets"]), 5)
        self.assertIn(r["digest"], str(book))
        self.assertIn("000204", str(book))
        self.assertNotIn(str(self.db_file), str(book))
        logs = self.call("index")["logs"]
        self.assertEqual(logs[0]["operation"], "跨层追查")
        self.assertEqual(logs[0]["proof"], r["digest"])
        self.assertNotIn(
            "000204", str([(x["view"], x["scope"], x["operation"]) for x in logs])
        )
        self.assertEqual(self.service.tasks(self.project), [])

    def test_amount_direction_duplicate_and_missing_key(self):
        expected = {
            "000101": ("etl", "DIFF.value", "-100.00"),
            "000102": ("detail", "DIFF.value", "-200.00"),
            "000205": ("etl", "LEFT_ONLY", ""),
            "000207": ("detail", "KEY.AMBIGUOUS", ""),
        }
        for key, check in expected.items():
            with self.subTest(key=key):
                r = self.lookup("请帮我追溯业务键" + key + "的加工链路")
                first = r["issues"][0]
                self.assertEqual(
                    (first["stage"], first["check"], first["delta"]), check
                )
                if key == "000207":
                    self.assertEqual(len(r["evidence"][-1]["rows"]), 2)
                if key == "000101":
                    self.assertEqual(r["evidence"][0]["rows"][0]["yuan"], "128400.25")
        self.assertEqual(self.lookup("跨层核对借据编号 000103")["issues"], [])
        for q in ("追查借据号 204", "追踪业务键为NONE"):
            r = self.lookup(q)
            self.assertEqual(r["total"], 0)
            self.assertEqual(r["outcome"], "各层均未命中")
        self.assertEqual(
            self.lookup(scope=self.bounds | dict(orgs=["002"]))["total"], 0
        )
        self.assertEqual(
            self.lookup(scope=self.bounds | dict(batch="B02"))["issues"], []
        )

    def test_cross_view_authority_and_preview_expiration(self):
        a = team.Principal("a", "测试甲", False, {self.project: "tester"})
        b = team.Principal("b", "测试乙", False, {self.project: "engineer"})
        x = self.call("lookupPlan", a, **self.params("追查业务键 000101"))
        t = x["token"]
        for user, op, ok in (
            (b, "lookup", True),
            (a, "lookup", False),
            (a, "query", True),
            (None, "lookup", True),
        ):
            with self.assertRaisesRegex(ValueError, "本人"):
                self.call(op, user, token=t, confirmed=ok)
        self.call("lookup", a, token=t, confirmed=True)
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("lookup", a, token=t, confirmed=True)
        another = self.call("lookupPlan", **self.params())
        with (
            patch("server.mart_store.time.time", return_value=10**12),
            self.assertRaisesRegex(ValueError, "本人"),
        ):
            self.call("lookup", token=another["token"], confirmed=True)

    def test_invalid_requests_never_read_business_rows(self):
        base = self.params()
        entries = base["bindings"]
        with patch.object(cx, "read", side_effect=AssertionError):
            for q in (
                "追查全部业务键",
                "追查借据号 000204 或 000205",
                "追查借据号 000204 的历史报送",
                "追查合同号 000204",
                "追查借据号 " + ("a" * 49),
                "追查借据号 000204 并修改",
                "查重复借据号",
            ):
                with self.subTest(q=q), self.assertRaises(ValueError):
                    self.call("lookupPlan", **(base | dict(question=q)))
            for change in (
                dict(stamp="old"),
                dict(view="indicators"),
                dict(scope=self.bounds | dict(orgs=["003"])),
                dict(bindings=entries[2:3]),
                dict(bindings=[*entries, entries[0]]),
                dict(bindings=[entries[0] | dict(sql="bad"), *entries[1:]]),
                dict(
                    bindings=[
                        entries[0]
                        | dict(
                            fields=entries[0]["fields"] | dict(key="NO_SUCH_COLUMN")
                        ),
                        *entries[1:],
                    ]
                ),
            ):
                with self.assertRaises(ValueError):
                    self.call("lookupPlan", **(base | change))

    def test_verify_entire_read_again_not_just_row_counts(self):
        read = cx.read
        n = 0

        def changed(*args, **kwargs):
            nonlocal n
            n += 1
            rows = read(*args, **kwargs)
            if n == 5:
                rows[0]["CLASS_CODE"] = "03"
            return rows

        with (
            patch.object(cx, "read", side_effect=changed),
            self.assertRaisesRegex(ValueError, "两次"),
        ):
            self.lookup()
        self.assertEqual(self.call("index")["logs"], [])
        p = self.call("lookupPlan", **self.params())
        self.profile["label"] = "重新登记"
        self.save_config()
        with self.assertRaisesRegex(ValueError, "配置已变更"):
            self.call("lookup", confirmed=True, token=p["token"])

    def test_full_current_batch_can_be_larger_than_the_lookup_limit(self):
        self.profile["limit"] = 1
        self.save_config()
        self.assertEqual(self.lookup()["total"], 3)
        with self.assertRaisesRegex(ValueError, "超过 1 行"):
            self.lookup("追查借据号000207")
        with (
            patch.object(mart_lookup, "MAX_MATCHES", 2),
            self.assertRaisesRegex(ValueError, "单键追查"),
        ):
            self.lookup()

    def test_union_is_not_sum_and_same_source_duplicates_do_not_offset(self):
        self.update(
            """INSERT INTO DEMO_ONLINE SELECT '2026-03-31','001','B01','000101','CNY','100.00','01','P1'"""
        )
        self.assertEqual(
            self.lookup("追查业务键000101")["issues"][0]["check"], "KEY.AMBIGUOUS"
        )
        opts = self.params()["options"] | dict(combine="sum")
        r = self.lookup("追查业务键000101", options=opts)
        self.assertEqual(r["issues"][0]["delta"], "-200.00")
        self.update(
            "INSERT INTO DEMO_ONLINE SELECT * FROM DEMO_ONLINE WHERE LOAN_ID='000101'"
        )
        r = self.lookup("追查业务键000101", options=opts)
        self.assertIn("KEY.AMBIGUOUS", [x["check"] for x in r["issues"]])

    def test_reused_number_does_not_color_or_compare_another_agency_currency_or_subkey(
        self,
    ):
        self.update(
            "INSERT INTO DEMO_CREDIT VALUES ('20260331','002','B01','000101','USD','1510','02','P1')",
            "INSERT INTO DEMO_LOANS VALUES ('2026-03-31','002','B01','000101','USD','15.10','02','P1')",
            "INSERT INTO DEMO_RECORDS VALUES ('20260331','002','B01','000101','USD','15.10','02','P1')",
        )
        links = self.params()["bindings"]
        for spec in links:
            spec["fields"]["second"] = spec["fields"].pop("product")
        r = self.lookup("追查借据号 000101", bindings=links)
        self.assertEqual(len(r["issues"]), 1)
        self.assertEqual(r["issues"][0]["key"], "001 / 000101 / P1 / CNY")
        self.assertEqual(r["labels"][2], "附加键")
        self.assertEqual(r["total"], 6)
        for block in r["evidence"]:
            for row in block["rows"]:
                if row["values"][0] == "002":
                    self.assertFalse(row["changed"])
                    self.assertEqual(row["yuan"], "15.10")
        self.assertFalse(r["evidence"][-1]["rows"][0]["changed"])

    def test_extra_role_and_invalid_values_are_visible_without_exposing_other_columns(
        self,
    ):
        self.update(
            "UPDATE DEMO_LOANS SET LOAN_BAL='1.009', PRODUCT='P5' WHERE LOAN_NO='000101'"
        )
        payload = self.params("追踪业务键 000101")
        payload["options"]["extra"] = ["客群代码"]
        for spec in payload["bindings"]:
            spec["fields"]["x1"] = spec["fields"].pop("product")
            spec["fields"].pop("state")
        payload["options"]["states"] = ""
        preview = self.call("lookupPlan", **payload)
        self.assertNotIn("RISK_CLASS", str(preview))
        r = self.call("lookup", token=preview["token"], confirmed=True)
        self.assertIn("VALUE.INVALID", [x["check"] for x in r["issues"]])
        self.assertIn("客群代码", [x["field"] for x in r["issues"]])
        self.assertIsNone(r["evidence"][2]["rows"][0]["yuan"])
        self.assertEqual(
            r["evidence"][2]["rows"][0]["values"][r["labels"].index("余额")], "1.009"
        )

    def test_recheck_rejects_metadata_changes_even_when_rows_match(self):
        p = self.call("lookupPlan", **self.params())
        probe = cx.inspect
        n = 0

        def race(*a, **kw):
            nonlocal n
            n += 1
            if n == 2:
                return {}
            return probe(*a, **kw)

        with (
            patch.object(cx, "inspect", side_effect=race),
            self.assertRaisesRegex(ValueError, "视图结构"),
        ):
            self.call("lookup", confirmed=True, token=p["token"])
        self.assertEqual(self.call("index")["logs"], [])

    def test_non_testers_cannot_see_lookup_preview_or_results(self):
        for role in ("reader", "reviewer", "product", "operator"):
            u = team.Principal("me", "普通用户", False, {self.project: role})
            with self.subTest(role=role), self.assertRaises(team.Denied):
                self.call("lookupPlan", u, **self.params())
            with self.subTest(role=role), self.assertRaises(team.Denied):
                self.call("lookup", u, confirmed=True, token="ignored")

    def test_agent_explains_using_catalog_and_real_projection_only(self):
        sql = """INSERT INTO DEMO_LOANS (LOAN_NO, CURRENCY, LOAN_BAL)
SELECT BILL_NO, CCY, OUTSTANDING_FEN / 100 FROM DEMO_CREDIT
UNION ALL
SELECT LOAN_ID, CURR, PRINCIPAL FROM DEMO_ONLINE"""
        ai = dict(
            bindings=[
                dict(
                    view="loans",
                    role="value",
                    column="LOAN_BAL",
                    reason="虚构主键并自动聚合",
                ),
                dict(view="loans", role="key", column="PRODUCT"),
                dict(view="online", role="value", column="PRINCIPAL"),
            ],
            questions=[],
        )
        with patch("server.mart_agent._prompt", return_value=ai):
            report = self.call(
                "analyze", views=["credit", "online", "loans"], excerpt=sql, model=True
            )
        a, b, c = report["suggestions"]
        self.assertIn("第 1 路第 2 行", a["reason"])
        self.assertIn("第 2 路第 4 行", a["reason"])
        self.assertIn("÷ 100", a["reason"])
        self.assertEqual(b["status"], "角色冲突")
        self.assertNotIn("第 1 路", c["reason"])
        self.assertNotIn("虚构主键", str(report))
        book = mapping_excel.read_workbook("复核.xlsx", report["workbook"])
        self.assertIn("角色冲突", str(book))
        self.assertNotIn("虚构主键", str(book))

    def test_lookup_overflow_does_not_drop_findings(self):
        with patch.object(mart_checks, "MAX_FINDINGS", 1):
            with self.assertRaisesRegex(ValueError, "上限|缩小"):
                self.lookup()
