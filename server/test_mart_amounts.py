"""Database-only decimal totals, checked subdivisions and exception-only reads."""

from contextlib import closing
from decimal import Decimal, localcontext
import json
import random
import sqlite3
from unittest.mock import patch

from . import dbx_amount, dbx_connector as cx, mart_query
from .test_mart import MartCase


class Amounts(MartCase):
    def fill(self, values, batch="MONEY"):
        with closing(sqlite3.connect(self.db_file)) as db:
            db.executemany(
                "INSERT INTO DEMO_LOANS VALUES(?,?,?,?,?,?,?,?)",
                (
                    (
                        self.bounds["day"],
                        "001",
                        batch,
                        str(i).zfill(8),
                        "CNY",
                        value,
                        f"0{i % 5 + 1}",
                        f"P{i % 10}",
                    )
                    for i, value in enumerate(values)
                ),
            )
            db.commit()
        return dict(self.bounds, batch=batch)

    @staticmethod
    def choose(parent, index=0, split=""):
        return dict(
            detailKey=parent["detailKey"],
            position=index,
            cells=parent["rows"][index],
            split=split,
        )

    def open(self, parent, index=0, split=""):
        meta = self.call("detailPlan", **self.choose(parent, index, split))
        return self.call("query", token=meta["token"], confirmed=True)

    def test_decimal_oracle_for_mixed_sign_scale_leading_zeros_and_extreme_values(self):
        rng = random.Random(3331)
        values = []
        for i in range(1352):
            length = i % 26 + 1
            places = (i // 26) % 13
            value = str(rng.randrange(10**length)).zfill(length)
            if places:
                value += "." + str(rng.randrange(10**places)).zfill(places)
            values.append(("-" if i % 3 else "") + value)
        big = "9" * 26 + "." + "9" * 12
        with patch.object(
            cx, "read", side_effect=AssertionError("unnecessary detail transfer")
        ):
            for i, data in enumerate(
                [
                    values,
                    [big] * 100,
                    ["-" + big] * 100,
                    [big, "-" + big, "0.000000000001"],
                    ["000.700", "-0.1", "-0.00000"],
                    ["-0"],
                    ["0.0000005"],
                    ["1.0000005", "1.0000025", "1.0000045"],
                ]
            ):
                bounds = self.fill(data, f"AMT{i}")
                with localcontext() as ctx:
                    ctx.prec = 90
                    expected = sum(Decimal(v) for v in data)
                    average = (expected / len(data)).quantize(Decimal("0.000001"))
                for question, value in (
                    ("按机构统计贷款笔数和余额合计", expected),
                    ("按机构计算平均贷款余额", average),
                ):
                    result = self.query(question, scope=bounds)
                    self.assertEqual(
                        result["rows"],
                        [["001", "CNY", str(len(data)), format(value, "f")]],
                    )
                    self.assertEqual(
                        (result["scanned"], result["transferred"]), (len(data), 1)
                    )

    def test_money_format_rejects_invalid_values_without_rounding_or_fallback(self):
        bad = [
            None,
            "",
            " ",
            "\t",
            "1.",
            ".5",
            "+2",
            "1,000.00",
            "1.0\n",
            "1E-9",
            "1.1.1",
            "１２.００",
            "八万",
            "1-2",
            "100元",
            "3.14 ",
            "-+1",
            "0.0000000000001",
            "0" * 27,
            "0\0junk",
        ]
        for i, raw in enumerate(bad):
            bounds = self.fill([raw, "9.99"], f"BAD{i}")
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "检查金额格式"):
                    self.query("贷款余额合计", scope=bounds)
                checked = self.query("按机构检查贷款余额格式", scope=bounds)
                self.assertEqual(checked["rows"], [["001", "2", "1"]])
                if raw and "\0" in raw:
                    with self.assertRaisesRegex(ValueError, "控制符"):
                        self.open(checked)
                    continue
                selected = self.open(checked)
                self.assertEqual((selected["scanned"], selected["transferred"]), (2, 1))
                self.assertEqual(selected["rows"][0][5], raw)
                self.assertEqual(selected["headers"][-1], "格式问题")
                self.assertTrue(selected["rows"][0][-1])
                self.assertEqual(
                    self.query("产品为P1的余额合计", scope=bounds)["rows"],
                    [["CNY", "1", "9.99"]],
                )

    def test_amount_columns_must_be_authorized_before_sql_is_built(self):
        sample = cx.resolve(self.project, "bank")
        view = cx.find(sample, "loans")
        for dialect, needle in (
            ("postgres", "DECIMAL(38,12)"),
            ("mysql", "REGEXP_LIKE"),
            ("sqlite", "AS INTEGER"),
        ):
            profile = sample | dict(
                links={"memory": dict(engine="dbx", dialect=dialect)}
            )
            sql = mart_query.statement(
                profile,
                view,
                self.bounds,
                self.question("按机构统计CURRENCY为CNY的贷款余额合计")["plan"],
            )
            self.assertIn(needle, sql)
            self.assertNotIn("LOAN_NO", sql)
            self.assertIn("COUNT(*) OVER", sql)
            self.assertIn("= 'CNY'", sql)
            self.assertNotIn(" AS REAL", sql)
        cols = [*view["scope"].values(), "CURRENCY"]
        for kwargs in [
            dict(money="HIDDEN", counts=True),
            dict(money="LOAN_BAL", blank="PRODUCT", counts=True),
            dict(money="CURRENCY", counts=True),
            dict(exception=dict(field="HIDDEN", check="format")),
            dict(exception=dict(field="CURRENCY", check="free")),
            dict(audit=True, counts=True),
        ]:
            with self.assertRaises(ValueError):
                cx.select(sample, view, self.bounds, cols, **kwargs)

    def test_do_not_combine_incompatible_operations_or_currency(self):
        for prompt in (
            "按机构检查风险分类格式",
            "按产品检查金额大于0的余额格式",
            "按余额检查余额格式",
            "按机构统计笔数和余额",
            "按机构统计笔数和平均贷款余额",
            "按币种统计账户笔数和风险分类合计",
        ):
            with self.subTest(text=prompt), self.assertRaises(ValueError):
                self.question(prompt)
        expected = self.query()["rows"]
        for text in ("按机构统计贷款笔数及余额合计", "按机构统计贷款余额总和与笔数"):
            self.assertEqual(self.query(text)["rows"], expected)
        self.assertFalse(self.question("余额大于100元的余额合计")["plan"]["aggregate"])
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_LOANS SET CURRENCY='' WHERE LOAN_NO='000102'")
            db.commit()
        with self.assertRaisesRegex(ValueError, "币种"):
            self.query()

    def test_digest_recheck_on_split_and_reject_non_dimensions(self):
        first = self.query()
        for value in (
            "BATCH_ID",
            "LOAN_BAL",
            "LOAN_NO",
            "CURRENCY",
            "ORG_ID",
            "OTHER",
            ["PRODUCT"],
            None,
        ):
            with self.subTest(field=value), self.assertRaises(ValueError):
                self.call("detailPlan", **self.choose(first, split=value))
        payload = self.choose(first, split="PRODUCT")
        with self.assertRaises(ValueError):
            self.call(
                "detailPlan", **(payload | dict(cells=[*payload["cells"][:-1], "1.00"]))
            )
        child = self.call("detailPlan", **payload)
        self.assertTrue(child["plan"]["aggregate"])
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_LOANS SET LOAN_BAL='1.20' WHERE LOAN_NO='000102'")
            db.commit()
        with self.assertRaisesRegex(ValueError, "原分组"):
            self.call("query", token=child["token"], confirmed=True)
        with self.assertRaisesRegex(ValueError, "本人"):
            self.call("query", token=child["token"], confirmed=True)

    def test_large_group_can_be_split_then_checked_and_opened_at_lower_grain(self):
        self.profile["limit"] = 10
        self.save_config()
        bounds = self.fill([str(n) + ".01" for n in range(60)])
        primary = self.query("按机构统计贷款笔数和余额合计", scope=bounds)
        self.assertTrue(primary["canSplit"][0])
        self.assertIn("超过", primary["unavailable"][0])
        with self.assertRaisesRegex(ValueError, "上限"):
            self.open(primary)
        split = self.open(primary, split="PRODUCT")
        self.assertEqual((split["transferred"], split["total"]), (10, 10))
        self.assertEqual(split["rows"][2], ["001", "CNY", "P2", "6", "162.06"])
        self.assertNotIn("PRODUCT", split["splitFields"])
        deeper = self.open(split, 2, split="RISK_CLASS")
        self.assertEqual(deeper["rows"][0], ["001", "CNY", "P2", "03", "6", "162.06"])
        detail = self.open(deeper)
        self.assertEqual(detail["total"], 6)
        self.assertTrue(all(d[-1] == "P2" and d[-2] == "03" for d in detail["rows"]))
        self.assertNotIn("00000052", json.dumps(self.call("index")["logs"]))

    def test_average_recomputed_with_weights_not_mean_of_averages(self):
        first = self.query("按机构统计平均贷款余额")
        child = self.open(first, split="PRODUCT")
        self.assertEqual(
            child["rows"],
            [
                ["001", "CNY", "P1", "2", "99750.125000"],
                ["001", "CNY", "P2", "1", "39800.500000"],
            ],
        )
        self.assertEqual(first["rows"][0][-1], "79766.916667")

    def test_exception_reader_respects_caps_and_rechecks_null_denominator(self):
        self.profile["limit"] = 2
        self.save_config()
        bounds = self.fill(["1.00"] * 27 + [None, "1,200.00"])
        audit = self.query("按机构检查金额格式", scope=bounds)
        with patch.object(
            cx, "read", side_effect=AssertionError("do not transfer ordinary rows")
        ):
            great = self.open(audit)
            self.assertEqual((great["scanned"], great["transferred"]), (29, 2))
            self.assertEqual([r[-1] for r in great["rows"]], ["缺少金额", "含分隔符"])
            nulls = self.query("按机构统计贷款余额空值率", scope=bounds)
            self.assertEqual(self.open(nulls)["transferred"], 1)
        token = self.call("detailPlan", **self.choose(nulls))["token"]
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute(
                "DELETE FROM DEMO_LOANS WHERE BATCH_ID='MONEY' AND LOAN_NO='00000000'"
            )
            db.commit()
        with self.assertRaisesRegex(ValueError, "原分组"):
            self.call("query", token=token, confirmed=True)
        over = self.query("按机构检查贷款余额格式", scope=self.fill(["x"] * 3, "OVER"))
        self.assertIn("超过", over["unavailable"][0])
        with self.assertRaises(ValueError):
            self.open(over)
        with self.assertRaisesRegex(ValueError, "局部"):
            self.open(audit, split="PRODUCT")

    def test_format_drill_stops_when_source_repaired_or_values_are_not_exceptions(self):
        area = self.fill(["1.00", "1E6", "2.00"])
        check = self.query("按机构检查贷款余额格式", scope=area)
        token = self.call("detailPlan", **self.choose(check))["token"]
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("UPDATE DEMO_LOANS SET LOAN_BAL='1' WHERE BATCH_ID='MONEY'")
            db.commit()
        with self.assertRaisesRegex(ValueError, "未检出"):
            self.call("query", token=token, confirmed=True)
        row = dict(ORG_ID="001", LOAN_BAL="13")
        with (
            patch.object(cx, "exceptions", return_value=[row | {"#population": "3"}]),
            self.assertRaisesRegex(ValueError, "不符"),
        ):
            self.open(check)

    def test_bad_precision_or_forged_sql_measures_are_not_returned(self):
        common = {"#rows": 2, "#scale": "2", "#invalid": "0"}
        raw = common | {"#sum": "0.490000000000"}
        self.assertEqual(dbx_amount.read(raw, "postgres"), Decimal("0.49"))
        for bad in (
            {"#scale": "13"},
            {"#sum": "1.00001"},
            {"#sum": "1e4"},
            {"#sum": "1" * 35},
            {"#sum": None},
            {"#invalid": "1"},
        ):
            with self.assertRaises(ValueError):
                dbx_amount.read(raw | bad, "mysql")
        parts = common | {f"#part{i}": "0" for i in range(6)}
        for bad in ({"#part0": "9000000"}, {"#part4": "NaN"}, {"#part5": "42"}):
            with self.assertRaises(ValueError):
                dbx_amount.read(parts | bad, "sqlite")

    def test_group_previews_remain_available_during_wide_and_deep_review(self):
        # More than 12 child groups, with a previously opened root and a
        # sibling query. The bounded pool must keep the active ancestry.
        scope = self.fill([f"{i}.01" for i in range(160)])
        with closing(sqlite3.connect(self.db_file)) as db:
            db.execute("""UPDATE DEMO_LOANS SET PRODUCT='P'||(cast(LOAN_NO as int)%20)
                          WHERE BATCH_ID='MONEY'""")
            db.commit()
        primary = self.query("贷款余额合计", scope=scope)
        products = self.open(primary, split="PRODUCT")
        self.assertEqual(len(products["rows"]), 20)
        roots = [cx.digest(item["detailKey"]) for item in (primary, products)]

        def lifetime():
            with self.service.db() as db:
                return dict(
                    db.execute(
                        "SELECT token,expires FROM mart_permits WHERE token IN (?,?)",
                        roots,
                    )
                )

        original = lifetime()
        self.assertEqual(len(original), 2)
        for i in range(20):
            plan = self.call("detailPlan", **self.choose(products, i, "RISK_CLASS"))
            for entry in roots:
                self.assertNotIn(entry, json.dumps(plan))
            sub = self.call("query", token=plan["token"], confirmed=True)
            self.assertEqual(sub["scanned"], 8)
            if i == 0:
                old = sub
            with self.service.db() as db:
                self.assertLessEqual(
                    db.execute("SELECT COUNT(*) FROM mart_permits").fetchone()[0], 12
                )
        self.assertEqual(original, lifetime())
        self.assertEqual(self.open(primary, split="PRODUCT")["rows"], products["rows"])
        self.assertEqual(self.open(products, 1)["total"], 8)
        with self.assertRaisesRegex(ValueError, "分组已过期"):
            self.open(old)

    def test_expired_parent_during_schema_check_cannot_start_a_new_preview(self):
        parent = self.query()
        original = cx.inspect

        def revoke(*args, **kwargs):
            found = original(*args, **kwargs)
            with self.service.db() as db:
                db.execute(
                    "UPDATE mart_permits SET expires=0 WHERE token=?",
                    (cx.digest(parent["detailKey"]),),
                )
            return found

        with (
            patch.object(cx, "inspect", side_effect=revoke),
            self.assertRaisesRegex(ValueError, "分组已过期"),
        ):
            self.open(parent, split="PRODUCT")
        with self.service.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM mart_permits WHERE kind='query'"
                ).fetchone()[0],
                0,
            )

    def test_rounding_cannot_hide_nonzero_anomalies(self):
        for total, empty, expected in (
            (100_000, 0, "0.00%"),
            (100_000, 2, "0.002%"),
            (100_000, 99999, "99.999%"),
            (4, 1, "25.00%"),
            (10**10, 1, "<0.000001%"),
            (10**10, 10**10 - 1, ">99.999999%"),
            (10, 10, "100.00%"),
        ):
            self.assertEqual(mart_query._rate(empty, total), expected)
