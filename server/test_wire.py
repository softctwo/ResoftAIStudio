"""Regression coverage for multi-column file comparisons and preservation of evidence."""

from __future__ import annotations
from copy import deepcopy
from base64 import b64encode
from . import delta_lookup, delta_files, mapping_excel
from unittest import TestCase
from unittest.mock import patch

from . import test_batches as common, delta_facts, delta_math, wire_engine


def column(name, kind="text", other=None, **kw):
    return dict(left=name, right=other if other is not None else name, kind=kind, **kw)


class WireTest(TestCase):
    setUp = common.BatchTests.setUp
    call = common.BatchTests.call
    upload = common.BatchTests.upload
    source = common.BatchTests.source
    items = common.BatchTests.items
    archive = common.BatchTests.archive
    done = common.BatchTests.done
    confirm = common.BatchTests.confirm

    def plan(self, a="01,1\n", b="01,01\n", header="id,num", columns=None):
        return dict(
            name="报文比对",
            date="2026-11-30",
            scheme="历史报送",
            units=common.pair("元"),
            left=self.source(a, "本次.csv", header),
            right=self.source(b, "基准.csv", header),
            columns=columns or [column("id", "key"), column("num")],
        )

    def execute(self, plan=None, expected="ready", **body):
        if plan:
            body["plan"] = plan
        checked = self.call("wireCheck", **body)
        return self.done(self.call("wireSubmit", confirmed=True, stamp=checked["stamp"], **body), expected)

    def facts(self, run, rows=None):
        keys = [r["k"] for r in (rows or self.items(run, filter="diff"))]
        with self.s.db() as db:
            return delta_facts.prepare(self.s, db, self.p, dict(run=run["id"], keys=keys), verify=True)

    def test_full_comparison_and_review(self):
        plan = self.call("wireDemo")["plan"]
        sample = self.call("wireInspect", source=plan["left"])
        self.assertEqual(sample["sample"][0]["values"][10], "周转")
        check = self.call("wireCheck", plan=plan)
        self.assertTrue(check["demo"] and check["hasDay"])
        self.assertEqual([check[k] for k in ("count", "fields", "omitted")], [2, 13, 1])
        self.assertEqual(check["keys"][0]["keys"][0], dict(line=1, key=["001", "K001"]))
        run = self.execute(plan)
        key = run["id"]
        self.assertTrue(run["wire"] and run["demo"])
        self.assertEqual((run["total"], run["diff"]), (9, 8))
        stats = self.call("wireStats", id=key)
        self.assertEqual(
            [stats[k] for k in ("paired", "unpaired", "diff", "format", "invalid", "hold")],
            [7, 2, 8, 23, 1, 1],
        )
        data = self.call("wireCells", id=key)
        self.assertEqual(data["total"], 10)
        first = data["items"][0]
        self.assertEqual(
            [first[k] for k in ("ll", "rl", "left", "right", "lv", "rv", "delta")],
            [1, 2, "10600", "100", "106", "100", "6"],
        )
        self.assertEqual(self.call("wireCells", id=key, k=first["k"])["total"], 2)
        self.assertEqual(
            self.call("wireCells", id=key, category="diff", size=2, page=2, index=8)["items"], []
        )
        self.assertEqual(self.call("wireCells", id=key, index=7, category="format")["total"], 6)
        self.assertTrue(any(v["status"] == "block" for v in run["checks"]))
        facts = self.facts(run)
        row = next(x for x in facts["items"] if x["k"] == first["k"])
        self.assertEqual([v["field"] for v in row["changes"]], ["余额分", "状态"])
        self.assertTrue(delta_math.one(row, {"base": "100"})["balanced"])
        mismatch = next(x for x in facts["items"] if x["reason"] == "币种不符")
        self.assertIsNone(mismatch["delta"])
        with self.assertRaisesRegex(ValueError, "币种"):
            delta_math.one(mismatch, {"base": "1"})
        files = self.archive(run, "internal", confirmed=True)
        self.assertIn("规范后一致", files["底稿/报文字段差异与格式.csv"].decode())
        self.assertIn("起息日期", files["底稿/报文无效值定位.csv"].decode())
        self.assertIn("仅用于定位", files["底稿/报文字段核对.csv"].decode())
        self.assertNotIn("底稿/汇总核对.csv", files)
        after = self.execute(parent=key, left={"id": self.call("wireDemo", repair=True)["id"]})
        self.assertEqual(after["diff"], 0)
        self.assertEqual(after["summary"]["wire"]["format"], 36)
        self.assertEqual(after["summary"]["changes"], {"未再检出": 8})
        self.assertEqual(after["config"]["wire"]["columns"], run["config"]["wire"]["columns"])
        self.assertEqual(after["config"]["right"], run["config"]["right"])
        self.assertTrue(any(c["label"] == "字段范围" and c["status"] == "explain" for c in after["checks"]))

    def test_text_only_no_amount_and_no_false_fix(self):
        run = self.execute(self.plan("A,1\nD,9\nC,1\n", "A,01\nC,1\n"))
        self.assertEqual(run["diff"], 2)
        first = self.items(run, filter="属性差异")[0]
        self.assertEqual(first["key"], ["A"])
        self.assertIsNone(first["delta"])
        facts = self.facts(run)
        self.assertTrue(all(r["amountBlocked"] for r in facts["items"]))
        with self.assertRaises(ValueError):
            delta_math.one(facts["items"][0], {"base": "0"})
        self.assertFalse(delta_math.one(facts["items"][0], {})["comparable"])
        with delta_files.template(facts, {}).stream as stream:
            sheets = mapping_excel.read_workbook("核实.xlsx", b64encode(stream.read()).decode())["sheets"]
        sheets[0]["rows"][1][7] = "1"
        with self.assertRaisesRegex(ValueError, "不具备"):
            delta_files.parse(facts, {"data": b64encode(mapping_excel.write_workbook(sheets)).decode()})
        sheets[0]["rows"][1][7] = ""
        sheets[0]["rows"][1][11] = "状态字典 A-1"
        reviewed = delta_files.parse(
            facts, {"data": b64encode(mapping_excel.write_workbook(sheets)).decode()}
        )
        self.assertEqual(len(reviewed["changed"]), 1)
        independent = self.source("A,100\nD,200\n")
        cfg = dict(
            source=independent,
            keys=["key"],
            amount="amt",
            kind="base",
            unit="元",
            reportDay="2026-11-30",
            fixed="CNY",
            basis="独立底稿金额",
        )
        with self.s.db() as db:
            scan = delta_lookup.compare(self.s, db, self.p, facts, cfg)
        self.assertTrue(all(x.get("error") == "原项不可比" and "value" not in x for x in scan["rows"]))
        next_run = self.execute(parent=run["id"], left=self.source("A,01\nC,1\n", header="id,num"))
        self.assertEqual(next_run["summary"]["changes"], {"已移除": 1, "未再检出": 1})
        with self.s.db() as db:
            proof = delta_facts.compare_later(self.s, db, self.p, facts)
            self.assertFalse(proof["clear"])
            self.assertEqual(proof["counts"]["移除待核实"], 1)

    def test_large_decimals_and_raw_text(self):
        columns = [
            column("id", "key"),
            column("num", "number"),
            column("trim", "trim"),
            column("code", "upper"),
            column("money", "money"),
            column("pn"),
        ]
        plan = self.plan(
            '001,999999999999999999999999.00000001,"  x ",abc,10050,1\n',
            "001,999999999999999999999999,x,ABC,100.50,01\n",
            "id,num,trim,code,money,pn",
            columns,
        )
        plan["units"] = common.pair("分", "元")
        run = self.execute(plan)
        rows = self.call("wireCells", id=run["id"])["items"]
        self.assertEqual([c["delta"] for c in rows], ["0.00000001", None])
        self.assertEqual(
            [c["left"] for c in self.call("wireCells", id=run["id"], category="format")["items"]],
            ["  x ", "abc", "10050"],
        )
        self.assertEqual(self.items(run)[0]["key"], ["001"])

    def test_required_blank_invalid_unpaired_and_repeated(self):
        col = [column("id", "key"), column("num", "calendar", required=True)]
        run = self.execute(
            self.plan(
                "01,\n02,20260229\n02,20261130\n,20261130\n04,20261131\n",
                "01,\n02,20261130\n,20261130\n",
                columns=col,
            )
        )
        self.assertEqual(run["summary"]["profiles"]["left"]["invalid"], 3)
        self.assertEqual(run["summary"]["wire"]["invalid"], 1)
        self.assertEqual(run["summary"]["wire"]["columns"][0]["leftBad"], 3)
        self.assertEqual(run["summary"]["wire"]["unpaired"], 3)
        self.assertEqual(run["diff"], 4)
        self.assertEqual(
            {r["reason"] for r in self.items(run)}, {"主键缺失", "主键重复", "基准缺失", "报文字段无效"}
        )
        with self.assertRaises(ValueError):
            self.confirm(run, exception="仍需核实", decision="通过")

    def test_unknown_malformed_or_stale_coverage(self):
        plan = self.plan()
        token = self.call("wireCheck", plan=plan)["stamp"]
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("wireSubmit", plan=plan | {"date": "2026-11-29"}, stamp=token, confirmed=True)
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("wireSubmit", plan=plan, stamp=token)
        for col in (
            [column("id"), column("num")],
            [column("id", "key")] * 2,
            [column("id", "key"), column("num", "omit")],
            [column("id", "key"), column("col")],
            [column("id", "key"), column("num", "value")],
        ):
            with self.subTest(col=col), self.assertRaises(ValueError):
                self.call("wireCheck", plan=plan | dict(columns=col))
        with self.assertRaisesRegex(ValueError, "独立"):
            self.call("wireCheck", plan=plan | dict(right=plan["left"]))
        with self.assertRaises(ValueError):
            self.call("wireCheck", plan=plan, project=self.q)
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call("wireCheck", plan=plan | dict(right=self.call("wireDemo")["plan"]["right"]))

    def test_retest_must_lock_original_contract(self):
        plan = self.plan()
        run = self.execute(plan)
        key = run["id"]
        with self.assertRaisesRegex(ValueError, "原报文结构"):
            self.call("submit", parent=key, left=run["config"]["left"])
        for extra in [
            dict(left=plan["left"]),
            dict(plan=plan),
            dict(left=plan["left"], right=plan["right"]),
            dict(left=plan["left"] | dict(header=2)),
            dict(left=self.source("01,1\n", header="num,id")),
        ]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.call("wireCheck", parent=key, **extra)
        for extras in [
            dict(index=0),
            dict(index=1.0),
            dict(k="missing"),
            dict(category="other"),
            dict(project=self.q),
        ]:
            with self.subTest(extras=extras), self.assertRaises(ValueError):
                self.call("wireCells", id=key, **extras)

    def test_headerless_custom_separators_and_line_numbers(self):
        raw = '0001|+|"甲"|+||+|\r\n0002|+|甲|+|2|+|\r\n'
        doc = self.upload(raw.encode("gb18030"), "报文.dat")
        spec = dict(id=doc["id"], method="plain", sep="|+|", terminated=True, names=["合同", "名称", "期数"])
        s = self.call("wireInspect", source=spec)
        self.assertEqual(s["sample"][0], dict(line=1, values=["0001", '"甲"', ""]))
        for v in (
            dict(terminated=False),
            dict(sep=""),
            dict(names=["a", "A", "b"]),
            dict(names=["a", "b"]),
            dict(names=["a", "", "c"]),
        ):
            with self.subTest(v=v), self.assertRaises(ValueError):
                self.call("wireInspect", source=spec | v)
        s = self.call("wireInspect", source=self.source('001,"A\nB"\n002,C\n', header="id,num"))
        self.assertEqual([x["line"] for x in s["sample"]], [2, 4])

    def test_date_or_currency_cannot_be_hidden(self):
        plan = self.plan(
            "1,20261130,CNY\n",
            "1,20261129,CNY\n",
            "id,报告日,ccy",
            [column("id", "key"), column("报告日", "day"), column("ccy", "currency")],
        )
        for i in (1, 2):
            p = deepcopy(plan)
            p["columns"][i]["kind"] = "text"
            with self.assertRaises(ValueError):
                self.call("wireCheck", plan=p)
        self.assertIn("报告日", self.execute(plan, expected="failed")["step"])
        cfg = self.plan(
            "A,1,CNY\nA,1,USD\n",
            "A,2,CNY\nA,3,USD\n",
            "id,num,ccy",
            [column("id", "key"), column("num", "money"), column("ccy", "key")],
        )
        run = self.execute(cfg)
        self.assertEqual({d["currency"] for d in self.facts(run)["items"]}, {"CNY", "USD"})

    def test_excess_marks_late_failure_no_partial_findings(self):
        plan = self.plan("A,2\nB,2\n", "A,1\nB,1\n")
        with patch.object(wire_engine, "MAX_MARKS", 1):
            run = self.execute(plan, expected="failed")
        self.assertEqual(run["links"], [])
        self.assertFalse(run["summary"])
        with self.assertRaises(ValueError):
            self.call("wireStats", id=run["id"])
