"""Business-scope checks over the same supported grammar used by source ETL."""

from __future__ import annotations
from contextlib import closing
from itertools import product
import base64
import random
import sqlite3
from unittest import TestCase
from . import etl_runtime, mapping_excel, predicate_audit as logic, test_meetings, team

DAY = "2026-11-30"


def compare(a, b):
    return logic.audit(logic.Filter(a, "LOAN"), logic.Filter(b, "LOAN"), DAY)


class PredicateSets(TestCase):
    def test_real_boundaries_nulls_date_formats_and_contradictions(self):
        equal = [
            ("a='A' AND b IS NOT NULL", "WHERE S.B IS NOT NULL AND LOAN.A IN ('A','A')"),
            ("a NOT IN('01','09')", "a<>'09' AND a!='01'"),
            ("a='A''B'", "a IN ('A''B')"),
            ("a=''", "A is null AND A<>''"),
            ("a is not null", "a<>''"),
            ("D=:date AND D<>:day8", "D=:DATE"),
            ("D in (:date,:day8)", "D IN(:day8,:date,:date)"),
            ("", ""),
            ("a='x' and a='y'", "B IS NULL AND B IS NOT NULL"),
        ]
        for a, b in equal:
            with self.subTest(a=a, b=b):
                self.assertEqual(compare(a, b)["state"], "条件等价")
        self.assertFalse(compare("", "a='x' and a='y'")["possible"])
        self.assertTrue(compare("", "a=:date AND a='2026-11-30'")["possible"])
        self.assertEqual(compare("a='A'", "a='a'")["state"], "增减并存")
        x = compare("code='01'", "CODE IN ('01','1')")
        self.assertEqual(x["state"], "范围扩大")
        self.assertEqual(x["examples"][0]["values"][0]["value"], "1")
        x = compare("a IS NOT NULL", "a<>'01'")
        self.assertEqual(x["state"], "范围缩小")
        self.assertEqual(x["examples"][0]["kind"], "漏纳入")
        x = compare("A<>'Z'", "")
        self.assertTrue(x["examples"][0]["now"])
        self.assertEqual(compare("A is not null", "")["examples"][0]["values"][0]["value"], None)
        changed = compare("d=:date", "d='2026-11-30'")
        self.assertEqual(changed["state"], "增减并存")
        self.assertTrue(all(v["day"] != DAY for v in changed["examples"]))
        changed = compare("d=:DAY8", "d=:DAY8 AND d != '20280102'")
        self.assertEqual(changed["examples"][0]["day"], "2028-01-02")
        self.assertEqual(changed["examples"][0]["values"][0]["value"], "20280102")

    def test_no_unknown_identifier_or_terminal_sql_accepted(self):
        for v in [
            "A BETWEEN '1' AND '3'",
            "A='3' OR B='2'",
            "B = 001",
            "cast(B AS int) = '1'",
            "OTHER.C = '1'",
            "A = :day",
        ]:
            with self.subTest(v=v), self.assertRaises(ValueError):
                compare("", v)

    def test_matches_an_independent_enumeration_of_actual_sql_for_400_seeded_pairs(self):
        rng = random.Random(2047)
        tokens = ["'X'", "'01'", "'1'", "''", "'2026-11-30'", "'20261231'", ":date", ":day8"]

        def make():
            clauses = []
            for _ in range(rng.randint(0, 5)):
                k = rng.choice(("A", "B"))
                op = rng.choice(("=", "!=", "<>", "NOT IN", "IN", "IS NULL", "IS NOT NULL"))
                if "IN" in op:
                    op += " (" + ",".join(rng.sample(tokens, rng.randint(1, 4))) + ")"
                elif "NULL" not in op:
                    op += " " + rng.choice(tokens)
                clauses.append(k + " " + op)
            return " AND ".join(clauses)

        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE LOAN(A TEXT, B TEXT)")
            dates = [DAY, "2026-12-31", "2027-01-31"]
            domain = [None, "X", "01", "1", "Z", *dates, *(x.replace("-", "") for x in dates)]
            db.executemany("INSERT INTO LOAN VALUES(?,?)", product(domain, repeat=2))

            def matches(raw, day):
                where = etl_runtime.predicate(raw, "LOAN", day)[0] or "1"
                return {(day, r[0]) for r in db.execute("SELECT rowid FROM LOAN s WHERE " + where)}

            for _ in range(400):
                a, b = make(), make()
                result = compare(a, b)
                original = set().union(*(matches(a, d) for d in dates))
                current = set().union(*(matches(b, d) for d in dates))
                tags = {v["kind"] for v in result["examples"]}
                self.assertEqual("漏纳入" in tags, bool(original - current), (a, b, result))
                self.assertEqual("多纳入" in tags, bool(current - original), (a, b, result))
                self.assertEqual(result["possible"], bool(current), (a, b, result))


class Review(TestCase):
    setUp = test_meetings.Meeting.setUp
    complete = test_meetings.Meeting.complete
    op = test_meetings.Meeting.op
    analyze = test_meetings.Meeting.analyze
    approve = test_meetings.Meeting.approve

    def acknowledge(self, d, result):
        d["plan"]["boundary"] = dict(
            stamp=result["stamp"],
            channel="补访纪要",
            reference="补充记录 06",
            reason="产品范围经业务重新核实，另有补充纪要",
            confirmed=True,
        )

    def test_scope_change_needs_evidence_and_cannot_bypass_review_by_changing_the_request(self):
        d = self.complete()
        pred = d["plan"]["predicate"].replace("= 'SELF'", "IN ('SELF','AGENT')")
        d["plan"]["predicate"] = pred
        comparison = self.op("rangeReview", self.eng, **d)
        self.assertFalse(comparison["resolved"])
        self.assertEqual(comparison["cases"], 1)
        self.assertEqual(comparison["records"][0]["line"], 4)
        self.assertIn("AGENT", str(comparison["records"][0]["examples"]))
        with self.assertRaisesRegex(ValueError, "筛选口径"):
            self.op("submit", self.eng, **self.approve(d))
        self.acknowledge(d, comparison)
        old = self.approve(d)
        d["plan"]["predicate"] = pred + " AND BRANCH_ID IS NOT NULL"
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.op("preview", self.eng, **d)
        d["plan"]["predicate"] = pred
        key = next(iter(d["plan"]["topics"]))
        prior = d["plan"]["topics"][key]
        d["plan"]["topics"][key] += "；仅限对公业务"
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.op("rangeReview", self.eng, **d)
        d["plan"]["topics"][key] = prior
        d["plan"]["boundary"]["reason"] = "另行修改复核说明须重审"
        with self.assertRaisesRegex(ValueError, "预检结果"):
            self.op("submit", self.eng, **old)
        with self.op("rangeExcel", self.eng, **d).stream as f:
            sheets = mapping_excel.read_workbook("case.xlsx", base64.b64encode(f.read()).decode())["sheets"]
            self.assertEqual(len(sheets), 3)
            self.assertIn("多纳入", str(sheets[2]))
        reader = team.Principal("z", "只读", False, {self.p: "reader"})
        with self.assertRaises(team.Denied):
            self.op("rangeExcel", reader, **d)
        pending = self.op("submit", self.eng, **self.approve(d))
        signed = self.op(
            "sign", self.reviewer, **(pending | dict(note="另行核实资料", confirmed=True, acceptImpact=True))
        )
        r = self.op("detail", id=signed["id"])
        self.assertTrue(r["impact"]["boundary"]["resolved"])
        with self.op("excel", id=signed["id"]).stream as f:
            sheets = mapping_excel.read_workbook("case.xlsx", base64.b64encode(f.read()).decode())["sheets"]
            self.assertEqual(sheets[-1]["name"], "范围反例")
            self.assertIn("补充记录 06", str(sheets[0]))

    def test_conflicting_passages_are_separate_and_impossible_selection_cannot_be_waived(self):
        self.input["text"] += "\n筛选条件：以客户经理最终的统计口径为准。"
        d = self.complete()
        d["plan"]["picks"][-1]["refs"] = [14]
        d["plan"]["predicate"] = "BUSINESS_TYPE='SELF' AND BUSINESS_TYPE='AGENT'"
        view = self.op("rangeReview", **d)
        self.assertEqual(view["explicit"], 2)
        self.assertEqual(view["records"][1]["state"], "人工解释")
        self.assertTrue(view["blocks"])
        self.acknowledge(d, view)
        with self.assertRaisesRegex(ValueError, "互斥"):
            self.op("submit", **self.approve(d))

    def test_qualifying_the_main_table_preserves_the_contract(self):
        d = self.complete()
        d["plan"]["predicate"] = "ODS_LOAN.LEDGER_DAY = :date AND s.BUSINESS_TYPE IN ('SELF')"
        result = self.op("preview", **d)
        self.assertTrue(result["summary"]["ready"])
        self.assertTrue(result["boundary"]["resolved"])
        self.assertEqual(result["boundary"]["records"][0]["state"], "条件等价")
        d["plan"]["predicate"] = "OTHER.LEDGER_DAY = :date"
        result = self.op("rangeReview", **d)
        self.assertFalse(result["resolved"])
        with self.assertRaisesRegex(ValueError, "主表"):
            self.op("preview", **d)

    def test_switching_to_all_rows_cannot_silently_drop_an_explicit_filter(self):
        d = self.complete()
        d["plan"].update(predicate="", allRows=True)
        view = self.op("rangeReview", **d)
        self.assertTrue(view["required"])
        self.assertTrue(view["records"][0]["examples"][0]["now"])
        with self.assertRaisesRegex(ValueError, "筛选口径"):
            self.op("submit", **self.approve(d))
