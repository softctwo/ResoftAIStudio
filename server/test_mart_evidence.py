"""Real SQLite, isolated project. Batch retests, exact pairing and evidence exports."""

import base64
from contextlib import closing
from copy import deepcopy
import io
import json
import sqlite3
import time
from unittest.mock import patch
from zipfile import ZipFile

from . import dbx_connector as cx, mapping_excel, mart_evidence, mart_recheck, team
from .test_mart import MartCase


def packet(answer):
    return {k: answer[k] for k in ("rows", "headers", "receipt")}


class Evidence(MartCase):
    def update(self, sql, *args):
        with closing(sqlite3.connect(self.db_file)) as db, db:
            db.execute(sql, args)

    def ask(self, parent, text):
        plan = self.call("followPlan", followKey=parent["followKey"], question=text)
        return self.call("query", token=plan["token"], confirmed=True)

    def plan(self, answer, batch="B02"):
        return self.call("recheckPlan", recheckKey=answer["recheckKey"], batch=batch)

    def check(self, answer, batch="B02"):
        p = self.plan(answer, batch)
        return self.call(
            "query", baseline=packet(answer), confirmed=True, token=p["token"]
        )

    def prepare(self, before, after, position=0, **extra):
        return self.call(
            "pairPlan",
            recheckKey=before["recheckKey"],
            baseline=packet(before),
            retest=packet(after),
            position=position,
            **extra
        )

    def pair(self, before, after, position=0):
        p = self.prepare(before, after, position)
        return self.call("pair", token=p["token"], confirmed=True)

    def book(self, *answers, person=None):
        with self.call(
            "queryBook", person, chain=list(map(packet, answers))
        ).stream as stream:
            data = stream.read()
        with ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            for name in z.namelist():
                self.assertNotIn("externalLinks", name)
                if name.startswith("xl/worksheets/"):
                    self.assertNotIn(b"<f>", z.read(name))
        raw = mapping_excel.read_workbook(
            "内部核对.xlsx", base64.b64encode(data).decode()
        )
        return {s["name"]: s["rows"] for s in raw["sheets"]}

    def test_confirmed_comparison_keeps_contract_and_drill_controls(self):
        a = self.query()
        p = self.plan(a)
        self.assertEqual(p["scope"], dict(self.bounds, batch="B02"))
        self.assertIn("B02", p["plan"]["sql"])
        self.assertNotIn("B01", p["plan"]["sql"])
        self.assertEqual(p["previous"], a["id"])
        self.assertNotIn("_parents", p)
        b = self.call("query", baseline=packet(a), token=p["token"], confirmed=True)
        with self.assertRaises(ValueError):
            self.call("query", baseline=packet(a), token=p["token"], confirmed=True)
        self.assertFalse(set(b) & {"followKey", "detailKey", "recheckKey"})
        x = b["comparison"]
        self.assertEqual(
            x["totals"], {"仅原批次": 0, "仅复查批次": 0, "有变化": 1, "无变化": 2}
        )
        self.assertEqual(
            x["rows"][0],
            dict(
                group=["001", "CNY"],
                state="有变化",
                before=["3", "239300.75"],
                after=["4", "242000.75"],
                changes=["1", "2700.00"],
            ),
        )
        plan = self.prepare(a, b)
        self.assertEqual(plan["counts"], [3, 4])
        self.assertEqual(plan["keys"], ["ORG_ID", "LOAN_NO", "CURRENCY"])
        self.assertNotIn("PRODUCT", plan["columns"])
        self.assertNotIn("RISK_CLASS", plan["columns"])
        for batch, sql in zip(["B01", "B02"], plan["sql"]):
            self.assertIn(batch, sql)
            self.assertIn("CNY", sql)
        result = self.call("pair", token=plan["token"], confirmed=True)
        with self.assertRaises(ValueError):
            self.call("pair", token=plan["token"], confirmed=True)
        self.assertEqual(
            result["rows"],
            [
                [
                    "001",
                    "000101",
                    "CNY",
                    "同键变化",
                    "128300.25",
                    "128400.25",
                    "0",
                    "100.00",
                ],
                [
                    "001",
                    "000205",
                    "CNY",
                    "仅复查批次",
                    "未出现",
                    "2600.00",
                    "1",
                    "2600.00",
                ],
            ],
        )
        self.assertEqual(result["contribution"]["matched"], 2)
        self.assertEqual(result["contribution"]["change"], "2700.00")
        with patch.object(cx, "inspect", side_effect=AssertionError), patch.object(
            cx, "read", side_effect=AssertionError
        ):
            tabs = self.book(a, b, result)
        self.assertEqual(len(tabs), 9)
        self.assertEqual(tabs["03-逐笔解释"][1], result["rows"][0])
        self.assertIn("2700.00", tabs["换批差异"][2])
        self.assertEqual(tabs["影响分解"][-1][3], "100.00")
        self.assertEqual(
            [r[3] for r in tabs["取数凭据"][1:]], [x["id"] for x in (a, b, result)]
        )
        self.assertEqual(tabs["取数凭据"][3][4], b["id"])
        with self.service.db() as db:
            log = db.execute(
                "SELECT * FROM mart_log WHERE project=?", (self.project,)
            ).fetchall()
        self.assertEqual(len(log), 3)
        for s in (
            "000101",
            "000205",
            "128300.25",
            "128400.25",
            "LOAN_BAL",
            "SELECT ",
            "按机构",
        ):
            self.assertNotIn(s, str([tuple(r) for r in log]))
        for s in (
            str(self.root),
            a["recheckKey"],
            p["token"],
            b["receipt"]["tag"],
            "SELECT ",
        ):
            self.assertNotIn(s, str(tabs))

    def test_traces_and_branches_are_complete_or_rejected(self):
        root = self.query()
        first = self.ask(root, "只看产品 P1")
        second = self.ask(first, "再按风险分类细分")
        third = self.ask(second, "改看平均余额")
        fourth = self.ask(third, "只看币种 CNY 且机构 001")
        p = self.call(
            "detailPlan",
            detailKey=fourth["detailKey"],
            position=0,
            cells=fourth["rows"][0],
        )
        d = self.call("query", token=p["token"], confirmed=True)
        chain = [root, first, second, third, fourth, d]
        tabs = self.book(*chain)
        self.assertEqual(len(tabs), 10)
        self.assertIn("000101", tabs["06-核对明细"][1])
        self.assertEqual(tabs["问数过程"][-1][1:3], ["5", "2"])
        self.assertIn("PRODUCT = P1", tabs["问数过程"][4][4])
        alternate = self.ask(root, "只看产品 P2")
        self.assertIn("02-追问", self.book(root, alternate))
        for seq in (
            [],
            [root] * 11,
            [first],
            [root, second],
            [root, first, first],
            [root, alternate, second],
            [first, root],
            [root, self.query()],
        ):
            with self.assertRaises(ValueError):
                self.book(*seq)
        for key in ("digest", "previous", "total", "view", "summary", "actor"):
            bad = deepcopy(root)
            bad["receipt"]["facts"][key] = "改动"
            with self.assertRaises(ValueError):
                self.book(bad)
        before = packet(root)
        for bad in (
            dict(before, headers=[]),
            dict(before, rows=before["rows"][::-1]),
            dict(before, receipt={}),
            dict(before, receipt=dict(before["receipt"], tag="猜" * 64)),
            dict(before, extra="字段"),
            None,
            1,
            [],
        ):
            with self.assertRaises(ValueError):
                self.call("queryBook", chain=[bad])
        with patch.object(mart_evidence, "_KEY", b"fresh session"), self.assertRaises(
            ValueError
        ):
            self.book(root)

    def test_retest_is_frozen_per_aggregate_including_follow_ups(self):
        a = self.query("按机构统计产品 P2 且风险分类为空的借据数")
        filled = self.ask(a, "改看已填率")
        b = self.check(filled)
        self.assertEqual(
            b["comparison"]["rows"][0]["changes"], ["1", "2", "100 个百分点"]
        )
        s = self.pair(filled, b)
        self.assertEqual(s["contribution"]["change"], "2")
        self.assertEqual(s["rows"][0][1], "000204")
        self.assertEqual(s["rows"][0][-4:], ["", "03", "0", "1"])
        self.assertIn("〈空字符串〉", self.book(a, filled, b, s)["04-逐笔解释"][1])
        self.assertEqual(self.check(a)["comparison"]["rows"][0]["changes"], ["1", "-1"])
        self.assertEqual(
            self.check(self.query("按机构统计风险分类空值率"))["comparison"]["rows"][0][
                "changes"
            ],
            ["1", "-1", "-25 个百分点"],
        )
        bound = self.query("按机构统计笔数", scope=dict(self.bounds, orgs=["002"]))
        self.assertEqual(self.check(bound)["rows"], [["002", "2"]])
        self.assertEqual(self.pair(bound, self.check(bound))["total"], 0)
        nonexact = self.query("按机构统计余额大于0且风险分类已填率")
        newer = self.check(nonexact)
        self.assertIn("等值", newer["blocked"][0])
        with self.assertRaises(ValueError):
            self.prepare(nonexact, newer)

    def test_aggregate_and_offsetting_changes_do_not_hide_each_other(self):
        self.update(
            "UPDATE DEMO_LOANS SET LOAN_BAL='12000.37' WHERE BATCH_ID='B02' AND LOAN_NO='000106'"
        )
        self.update(
            "UPDATE DEMO_LOANS SET LOAN_BAL='8199.62' WHERE BATCH_ID='B02' AND LOAN_NO='000207'"
        )
        a = self.query(scope=dict(self.bounds, orgs=["002"]))
        b = self.check(a)
        self.assertEqual(b["comparison"]["totals"]["无变化"], 1)
        detail = self.pair(a, b)
        self.assertEqual([row[-1] for row in detail["rows"]], ["0.37", "-0.37"])
        self.assertEqual(detail["contribution"]["change"], "0.00")
        self.assertEqual(detail["contribution"]["matched"], 0)

    def test_capability_scope_expiry_and_preview_identity(self):
        a = team.Principal("a", "甲", False, {self.project: "tester"})
        b = team.Principal("b", "乙", False, {self.project: "engineer"})
        r = team.Principal("r", "丙", False, {self.project: "reviewer"})
        p = self.question(person=a)
        one = self.call("query", a, token=p["token"], confirmed=True, actor="未授权")
        k = one["recheckKey"]
        self.assertEqual(self.book(one, person=a)["取数凭据"][1][1], "甲")
        with self.assertRaises(ValueError):
            self.book(one, person=b)
        with self.assertRaises(team.Denied):
            self.book(one, person=r)
        with self.assertRaises(ValueError):
            self.call("queryBook", project="huadong", chain=[packet(one)])
        for op in ("pairPlan", "pair", "recheckPlan", "queryBook"):
            with self.assertRaises(team.Denied):
                self.call(op, r)
        with self.assertRaises(ValueError):
            self.call("recheckPlan", b, batch="B02", recheckKey=k)
        for extra in [
            dict(batch="B01"),
            dict(batch=""),
            dict(batch="B 02"),
            dict(profile="other"),
            dict(scope=self.bounds),
            dict(view="records"),
            dict(filters=[]),
            dict(model=True),
            dict(day="2026-03-30"),
        ]:
            with self.assertRaises(ValueError):
                self.call("recheckPlan", a, **(dict(batch="B02", recheckKey=k) | extra))
        with patch(
            "server.mart_store.time.time", return_value=time.time() + 601
        ), self.assertRaisesRegex(ValueError, "过期"):
            self.call("recheckPlan", a, batch="B02", recheckKey=k)
        req = self.call("recheckPlan", a, batch="B02", recheckKey=k)
        newer = self.call(
            "query", a, token=req["token"], baseline=packet(one), confirmed=True
        )
        args = dict(
            recheckKey=k, baseline=packet(one), retest=packet(newer), position=0
        )
        with self.assertRaises(ValueError):
            self.call("pairPlan", b, **args)
        pair = self.call("pairPlan", a, **args)
        for who, ok in [(a, False), (b, True), (None, True)]:
            with self.assertRaises(ValueError):
                self.call("pair", who, token=pair["token"], confirmed=ok)
        self.call("pair", a, token=pair["token"], confirmed=True)
        self.config["profiles"][0]["orgs"] = ["001"]
        self.save_config()
        with self.assertRaises(ValueError):
            self.book(one, person=a)
        with self.assertRaises(ValueError):
            self.call("pairPlan", a, **args)

    def test_cannot_substitute_old_result_or_inject_scope(self):
        a = self.query()
        other = self.query()
        b = self.check(a)
        for replacement in (None, packet(other), packet(b), dict(packet(a), rows=[])):
            p = self.plan(a)
            with patch.object(
                cx, "counts", side_effect=AssertionError
            ), self.assertRaises(ValueError):
                self.call(
                    "query", baseline=replacement, token=p["token"], confirmed=True
                )
        for i in (-1, True, "0", 3, 100):
            with self.assertRaises(ValueError):
                self.prepare(a, b, i)
        for field in ("profile", "filters", "batch", "view", "columns", "scope", "key"):
            with self.assertRaises(ValueError):
                self.prepare(a, b, **{field: "other"})
        with self.assertRaises(ValueError):
            self.prepare(a, other)
        with self.assertRaises(ValueError):
            self.prepare(other, b)
        self.assertNotIn("recheckKey", self.query("查重复借据号", "records"))
        self.assertNotIn("recheckKey", self.query("查看前2条明细"))
        self.assertNotIn("recheckKey", self.query("按机构查余额最高的前两笔"))
        q = self.query("按机构和币种统计平均贷款余额")
        v = self.check(q)
        self.assertEqual(v["comparison"]["rows"][0]["changes"], ["1", "-19266.729167"])
        with self.assertRaises(ValueError):
            self.prepare(q, v)
        loc = self.call(
            "detailPlan",
            detailKey=a["detailKey"],
            position=0,
            cells=a["rows"][0],
            split="PRODUCT",
        )
        split = self.call("query", token=loc["token"], confirmed=True)
        self.assertNotIn("recheckKey", split)
        with self.assertRaises(ValueError):
            self.call("recheckPlan", recheckKey=split["detailKey"], batch="B02")

    def test_read_twice_verify_actual_contents_and_reject_bad_keys(self):
        a = self.query()
        b = self.check(a)
        orig = cx.read
        calls = []

        def drift(*args, **kwargs):
            rows = orig(*args, **kwargs)
            if len(calls) == 2:
                rows[0]["LOAN_NO"] = "999"
            calls.append(len(rows))
            return rows

        with patch.object(cx, "read", side_effect=drift), self.assertRaisesRegex(
            ValueError, "两次读取"
        ):
            self.pair(a, b)
        self.assertEqual(calls, [3, 4, 3])
        for code, needle in (("000102", "重复"), (" 000101", "空白"), (None, "空值")):
            self.update(
                "UPDATE DEMO_LOANS SET LOAN_NO=? WHERE BATCH_ID='B02' AND LOAN_BAL='128400.25'",
                code,
            )
            with self.assertRaisesRegex(ValueError, needle):
                self.pair(a, b)
        self.update(
            "UPDATE DEMO_LOANS SET LOAN_NO='000101',LOAN_BAL='0' WHERE BATCH_ID='B02' AND LOAN_BAL='128400.25'"
        )
        with self.assertRaisesRegex(ValueError, "重新计算"):
            self.pair(a, b)
        # The original result remains an immutable baseline for a later comparison.
        self.update("UPDATE DEMO_LOANS SET LOAN_BAL='0' WHERE BATCH_ID='B01'")
        updated = self.check(a)
        self.assertEqual(updated["comparison"]["rows"][0]["before"], ["3", "239300.75"])
        with self.assertRaisesRegex(ValueError, "重新计算"):
            self.pair(a, updated)
        self.update("ALTER TABLE DEMO_LOANS ADD COLUMN extra TEXT")
        self.assertNotIn("extra", self.prepare(a, b)["columns"])
        self.update("ALTER TABLE DEMO_LOANS RENAME COLUMN LOAN_NO TO REPLACED_KEY")
        with self.assertRaisesRegex(ValueError, "变更"):
            self.prepare(a, b)

    def test_empty_and_missing_groups_are_never_implied_zeros(self):
        a = self.query()
        b = self.check(a, "EMPTY")
        self.assertTrue(b["comparison"]["empty"])
        self.assertEqual(b["comparison"]["totals"]["仅原批次"], 3)
        self.assertTrue(
            all(all(c is None for c in r["changes"]) for r in b["comparison"]["rows"])
        )
        with self.assertRaises(ValueError):
            self.prepare(a, b)
        self.assertIn("不能判定一致", str(self.book(a, b)["核对范围"]))
        absent = self.query(scope=dict(self.bounds, batch="EMPTY"))
        self.assertNotIn("followKey", absent)
        with self.assertRaisesRegex(ValueError, "无结果"):
            self.call("followPlan", followKey=absent["recheckKey"], question="改看笔数")
        av = self.check(absent)
        self.assertEqual(av["comparison"]["totals"]["仅复查批次"], 3)
        self.assertTrue(av["comparison"]["empty"])
        more = self.check(absent, "NONE")
        self.assertEqual(more["comparison"]["rows"], [])
        self.assertTrue(more["comparison"]["empty"])
        self.update(
            "UPDATE DEMO_LOANS SET CURRENCY='JPY' WHERE BATCH_ID='B02' AND CURRENCY='USD'"
        )
        shifted = self.check(a)["comparison"]
        self.assertEqual(
            shifted["totals"],
            {"有变化": 1, "仅原批次": 1, "仅复查批次": 1, "无变化": 1},
        )

    def test_exceeds_row_limit_never_compares_or_pairs_partial_groups(self):
        with closing(sqlite3.connect(self.db_file)) as db, db:
            db.executemany(
                "INSERT INTO DEMO_LOANS VALUES(?,?,?,?,?,?,?,?)",
                [
                    (
                        self.bounds["day"],
                        "001",
                        "LONG",
                        str(i),
                        "CNY",
                        "1.15",
                        "02",
                        "P" + str(i),
                    )
                    for i in range(207)
                ],
            )
        a = self.query("按产品统计笔数")
        with self.assertRaisesRegex(ValueError, "部分分组"):
            self.check(a, "LONG")
        clipped = self.query("按产品统计笔数", scope=dict(self.bounds, batch="LONG"))
        self.assertEqual(clipped["total"], 207)
        self.assertNotIn("recheckKey", clipped)
        tab = self.book(clipped)
        self.assertEqual(tab["问数过程"][1][-1], "仅展示前部")
        self.assertEqual(len(tab["01-首次查询"]) - 1, len(clipped["rows"]))
        group = self.query()
        large = self.check(group, "LONG")
        i = next(
            i
            for i, x in enumerate(large["comparison"]["rows"])
            if x["group"] == ["001", "CNY"]
        )
        report = self.pair(group, large, i)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["total"], 210)
        self.assertEqual(len(report["rows"]), 200)
        self.assertEqual(report["contribution"]["change"], "-239062.70")
        self.profile["limit"] = 5
        self.save_config()
        group = self.query()
        large = self.check(group, "LONG")
        self.assertIn("超过", large["blocked"][i])
        with self.assertRaisesRegex(ValueError, "上限"):
            self.prepare(group, large, i)

    def test_blanks_codes_formula_text_and_utf8_survive_excel(self):
        values = [
            "",
            None,
            "=1+1",
            " 01 ",
            "〈数据库 NULL〉",
            "〈空字符串〉",
            "\\token",
            '"hello"',
            " \t",
            "00000000000000001234",
            "风险 🧾",
        ]
        with closing(sqlite3.connect(self.db_file)) as db, db:
            db.executemany(
                "INSERT INTO DEMO_LOANS VALUES(?,?,?,?,?,?,?,?)",
                [
                    (
                        self.bounds["day"],
                        "001",
                        "SPACE",
                        str(i).zfill(5),
                        "CNY",
                        "1.01",
                        code,
                        "P1",
                    )
                    for i, code in enumerate(values)
                ],
            )
        a = self.query("查看前20条明细", scope=dict(self.bounds, batch="SPACE"))
        tab = self.book(a)["01-首次查询"]
        self.assertEqual(
            [r[6] for r in tab[1:]],
            [
                "〈空字符串〉",
                "〈数据库 NULL〉",
                "=1+1",
                '" 01 "',
                "\\〈数据库 NULL〉",
                "\\〈空字符串〉",
                "\\\\token",
                '\\"hello"',
                '" \\t"',
                values[9],
                values[10],
            ],
        )
        self.assertEqual(len({x[6] for x in tab}), len(values) + 1)
        q = self.query("按风险分类统计笔数", scope=dict(self.bounds, batch="SPACE"))
        x = self.check(q)["comparison"]
        self.assertEqual(
            {r["group"][0] for r in x["rows"]}, set(values + ["01", "02", "03"])
        )
        self.assertEqual(x["totals"]["仅原批次"], len(values))

    def test_high_precision_controls_and_percentages(self):
        a, b = (
            "99999999999999999999999999.987654321098",
            "99999999999999999999999999.987654321099",
        )
        for amount, batch in [(a, "PRE"), (b, "POST")]:
            self.update(
                "INSERT INTO DEMO_LOANS VALUES(?,?,?,?,?,?,?,?)",
                self.bounds["day"],
                "001",
                batch,
                "98765432123456789123",
                "CNY",
                amount,
                "01",
                "P1",
            )
        start = self.query(scope=dict(self.bounds, batch="PRE"))
        end = self.check(start, "POST")
        self.assertEqual(
            end["comparison"]["rows"][0]["changes"], ["0", "0.000000000001"]
        )
        pair = self.pair(start, end)
        self.assertEqual(pair["rows"][0][4:], [a, b, "0", "0.000000000001"])
        self.assertIn(b, self.book(start, end, pair)["03-逐笔解释"][1])
        self.assertEqual(
            mart_recheck._delta(
                ["3", "1", "33.33%"], ["6", "2", "33.33%"], "nullRate", 2
            ),
            "0 个百分点",
        )
        self.assertEqual(
            mart_recheck._delta(
                ["3", "1", "33.33%"], ["3", "2", "66.67%"], "filledRate", 2
            ),
            "33.333333 个百分点",
        )
        for left, right, label in ((1, 2, "增加"), (2, 1, "减少")):
            parts = [[str(10**10), str(x), "<0.000001%"] for x in (left, right)]
            self.assertIn(label, mart_recheck._delta(*parts, "nullRate", 2))

    def test_recheck_all_authorized_views_and_followup_filter(self):
        for view in ["loans", "records", "credit", "online", "indicators"]:
            with self.subTest(view=view):
                start = self.query("按机构统计笔数", view=view)
                end = self.check(start)
                self.assertEqual(end["receipt"]["facts"]["view"], view)
                if view == "records":
                    for i, r in enumerate(end["comparison"]["rows"]):
                        if r["group"] == ["002"]:
                            with self.assertRaisesRegex(ValueError, "重复"):
                                self.pair(start, end, i)
                    continue
                self.pair(start, end)
        a = self.query()
        only = self.ask(a, "只看产品 P1")
        other = self.check(only)
        self.assertEqual(other["comparison"]["rows"][0]["changes"], ["0", "100.00"])
        pair = self.pair(only, other)
        self.assertEqual(pair["total"], 1)
        self.assertEqual(pair["rows"][0][1], "000101")
        tabs = self.book(a, only, other, pair)
        self.assertEqual(len(tabs), 10)
        self.assertIn("PRODUCT = P1", tabs["问数过程"][-1][4])
        self.assertEqual(tabs["04-逐笔解释"][0], pair["headers"])
        self.assertNotIn("000205", json.dumps(tabs["04-逐笔解释"]))

    def test_opaque_client_receipt_is_not_query_authority(self):
        result = self.query()
        changed = deepcopy(result)
        changed["receipt"]["tag"] = "0" * 64
        for name in ("query", "pair", "lookup"):
            with self.assertRaises(ValueError):
                self.call(name, token=result["receipt"]["tag"], confirmed=True)
        for name in ("recheckPlan", "pairPlan"):
            with self.assertRaises(ValueError):
                self.call(name, recheckKey=result["receipt"]["tag"], batch="B02")
        self.assertNotIn("sql", result["receipt"]["facts"])
        self.assertNotIn("token", result["receipt"]["facts"])
        with self.assertRaises(ValueError):
            self.book(changed)
        with self.service.db() as db:
            db.execute("DELETE FROM mart_log WHERE id=?", (result["id"],))
        with self.assertRaises(ValueError):
            self.book(result)
