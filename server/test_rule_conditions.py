"""Condition applicability, matched rechecks and governance of changed classifications."""

from __future__ import annotations

import csv
import io
import unittest
import zipfile

from . import test_govern as gov, test_quality as qa, trace_proof, quality_core, rule_examples, operations

RULE = qa.rule("required_if", "天数", "状态=01", message="逾期天数")
PLAN = qa.config(RULE)
HEAD = "id,天数,状态,机构号\n"
BASE = HEAD + "001,,01,甲\n002,,00,甲\n003,5,01,乙"
MOVED = "状态,机构号,id,天数\n01,乙,003,5\n00,甲,002,\n00,乙,001,"
FIXED = HEAD + "001,7,01,乙\n002,,00,甲\n003,5,01,乙"


class Conditions(unittest.TestCase):
    setUp = qa.Quality.setUp
    start = qa.Quality.start
    source = qa.Quality.source
    prepare = qa.Quality.prepare
    finish = qa.Quality.finish
    call = qa.Quality.call
    close = qa.Quality.close
    open = gov.Governance.open
    sign = gov.Governance.sign
    task = gov.Governance.task
    sync = gov.Governance.sync
    dispatch = gov.Governance.dispatch
    reply = gov.Governance.reply

    def proof(self, run):
        with self.service.db() as db:
            return trace_proof.Proof(db, self.project).one("task", run["id"])["issues"]

    def test_denominator_and_zero_trigger_are_not_success(self):
        a = self.start(BASE, PLAN)
        self.assertEqual(a["summary"]["counts"], [dict(id="A01", checked=2, skipped=1, failed=1)])
        self.assertEqual(a["summary"]["evaluated"], 2)
        b = self.start(HEAD + "001,,00,甲\n002,,1,甲\n003,2,010,乙", PLAN)
        s = b["summary"]
        self.assertEqual((s["issues"], s["unchecked"], s["evaluated"]), (0, 1, 0))
        self.assertFalse(s["coverage"]["chain"])
        self.assertTrue(any("没有触发" in v for v in self.proof(b)))
        c = self.start(FIXED, parent=b["id"])
        self.assertTrue(c["summary"]["coverage"]["covered"])
        self.assertEqual(self.proof(c), [])

    def test_intervening_retest_does_not_forget_conditions(self):
        first = self.start(BASE, PLAN)
        second = self.start(MOVED, parent=first["id"])
        self.assertEqual(second["summary"]["changes"], {"条件未触发": 1})
        hit = self.call("rows", id=second["id"], change="条件未触发")["items"][0]
        original = self.call("inspect", id=second["id"], hit=hit["id"])
        self.assertEqual((original["previous"]["line"], original["current"]["line"]), (2, 4))
        third = self.start(MOVED, parent=second["id"])
        self.assertEqual(third["summary"]["changes"], {})
        self.assertEqual(third["summary"]["conditions"][0]["pending"], [dict(line=4, reason="条件未触发")])
        self.assertIn("历史异常未重验 1", operations.cases(self.service, self.project)[0]["note"])
        for r in [second, third]:
            c = r["summary"]["coverage"]
            self.assertEqual(
                (c["covered"], c["chain"], c["keyChain"], c["conditional"]), (False, False, True, 1)
            )
            self.assertTrue(any("历史异常" in v for v in self.proof(r)))
        with self.assertRaisesRegex(ValueError, "历史异常"):
            self.close(third)
        fixed = self.start(FIXED, parent=third["id"])
        self.assertTrue(fixed["summary"]["coverage"]["covered"])
        self.assertEqual(self.close(fixed), {"changed": 1})
        self.assertEqual(self.proof(fixed), [])
        relapse = self.start(BASE, parent=fixed["id"])
        self.assertEqual(relapse["summary"]["changes"], {"复发": 1})
        self.assertEqual(first["tickets"][0]["id"], relapse["tickets"][0]["id"])

    def test_governance_follows_key_across_branches(self):
        a, [t] = self.open(BASE, PLAN)
        self.reply(a, t)
        b = self.start(MOVED, parent=a["id"])
        self.assertFalse(self.sync(b)["chain"])
        data = self.task(b, t)["proof"]
        self.assertEqual(data["counts"]["skipped"], 1)
        self.assertEqual(self.task(b, t)["advice"]["steps"][0]["title"], "核实触发条件变化")
        self.assertEqual(data["counts"]["moved"], 1)
        self.assertEqual(data["examples"][0]["condition"], "条件未触发")
        self.assertFalse(data["eligible"])
        with self.assertRaisesRegex(ValueError, "覆盖"):
            self.sign(b, t)
        c = self.start(FIXED, parent=b["id"])
        self.assertTrue(self.sync(c)["chain"])
        self.assertEqual(self.task(c, t)["proof"]["counts"]["passed"], 1)
        self.assertEqual(self.sign(c, t)["status"], "已核验")
        self.assertEqual(self.close(c)["changed"], 1)

    def test_ambiguous_and_missing_keys_remain_blocked(self):
        for raw in (BASE.replace("001,,01,甲\n", ""), BASE + "\n001,,01,乙", BASE.replace("001,", " ,")):
            with self.subTest(raw=raw):
                first = self.start(BASE, PLAN)
                gap = self.start(raw, parent=first["id"])
                clean = self.start(FIXED, parent=gap["id"])
                self.assertFalse(clean["summary"]["coverage"]["keyChain"])
                self.assertFalse(clean["summary"]["coverage"]["covered"])
                with self.assertRaisesRegex(ValueError, "覆盖不全"):
                    self.close(clean)

    # Raw inputs stay project-local even for records no longer present in the "hits" index.
    def test_inspect_only_relevant_source_lines(self):
        a = self.start(BASE, PLAN)
        b = self.start(MOVED, parent=a["id"])
        check = dict(id=b["id"], condition="A01", line=4)
        result = self.call("inspect", **check)
        self.assertEqual((result["condition"], result["held"]), ("条件未触发", True))
        self.assertEqual([result[tag]["values"]["状态"] for tag in ("previous", "current")], ["01", "00"])
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.call("inspect", project=self.other, **check)
        for invalid in (
            dict(condition="wrong"),
            dict(line=3),
            dict(line=2),
            dict(line=0),
            dict(line=True),
            dict(line="3"),
            dict(line=400),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.call("inspect", **(check | invalid))
        with self.service.db() as db:
            db.execute("UPDATE quality_runs SET sha='changed' WHERE id=?", (a["id"],))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("inspect", **check)

    def test_multiple_trigger_columns_and_local_exceptions_file(self):
        plan = qa.config(RULE, qa.rule("required_if", "天数", "机构号=丙", id="BR"))
        a = self.start(BASE, plan)
        edited = HEAD + "001,, 01,甲\n002,,00,甲\n003,5,01,乙\n"
        edited += "".join(f"P{i},9,,丙\n" for i in range(20))
        b = self.start(edited, parent=a["id"])
        s = b["summary"]
        self.assertEqual(s["changes"], {"触发值待核": 1})
        one, two = s["conditions"]
        self.assertEqual((one["triggered"], one["inactive"], one["unknown"], one["holds"]), (1, 1, 21, 1))
        self.assertEqual((two["triggered"], two["inactive"], two["unknown"], two["holds"]), (20, 3, 0, 0))
        self.assertEqual((s["unchecked"], s["evaluated"]), (1, 21))
        self.assertEqual(len(one["examples"]), 8)
        last = self.call("inspect", id=b["id"], line=24, condition="A01")
        self.assertEqual(last["current"]["values"]["id"], "P19")
        self.assertFalse(last["held"])
        self.assertIsNone(last["previous"])
        with self.call("download", id=b["id"], confirmed=True).stream as h, zipfile.ZipFile(h) as z:
            with zipfile.ZipFile(io.BytesIO(z.read("测试底稿.xlsx"))) as x:
                self.assertIn("条件覆盖", x.read("xl/workbook.xml").decode())
            data = z.read("触发值待核.csv").decode("utf-8-sig")
            self.assertNotIn("P19", data)
            unknown = list(csv.reader(io.StringIO(data)))
            self.assertEqual((len(unknown), unknown[-1]), (22, ["A01", "24", "触发值待核"]))
            held = list(csv.reader(io.StringIO(z.read("历史异常未重验.csv").decode("utf-8-sig"))))
            self.assertEqual(held[1:], [["A01", "2", "触发值待核"]])

    def test_legacy_receipt_does_not_silently_pass(self):
        a = self.start(BASE, PLAN)
        b = self.start(FIXED, parent=a["id"])
        with self.service.db() as db:
            db.execute(
                "UPDATE quality_runs SET summary=json_remove(summary,'$.conditions','$.coverage.keyChain') WHERE id=?",
                (b["id"],),
            )
        with self.assertRaisesRegex(ValueError, "旧版"):
            self.close(b)
        self.assertTrue(any("旧版" in i for i in self.proof(b)))
        current = self.start(MOVED, parent=b["id"])
        self.assertFalse(current["summary"]["coverage"]["chain"])
        self.assertTrue(current["summary"]["coverage"]["keyChain"])
        self.assertEqual(current["summary"]["conditions"][0]["holds"], 1)

    def test_trigger_value_uncertainty_is_not_a_violation_or_a_pass(self):
        for code in ("", " ", "01 ", " 01", "0\u200b1", "0\u00a01"):
            with self.subTest(code=code):
                a = self.start(FIXED.replace("002,,00,", f"002,,{code},"), PLAN)
                s = a["summary"]
                self.assertEqual((s["unchecked"], s["issues"], s["counts"][0]["checked"]), (1, 0, 2))
                self.assertEqual(s["conditions"][0]["examples"], [3])
                self.assertFalse(s["coverage"]["chain"])
                self.assertTrue(any("触发值待核" in i for i in self.proof(a)))

    def test_definition_and_generated_boundary_checks(self):
        for arg in ("天数=03", "状态= 01", "状态=0\u200b1"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                quality_core.normalize([RULE | dict(arg=arg)], ["天数", "状态"])
        rules = quality_core.normalize([RULE], ["天数", "状态"])
        cases = rule_examples.suite(
            rules, {"A01": [dict(name="不得误判为通过", values={"天数": "", "状态": "00"}, want="通过")]}
        )
        self.assertEqual((cases["total"], cases["failed"]), (6, 1))
        self.assertEqual(
            [c["actual"] for c in cases["items"][0]["cases"]],
            ["通过", "命中", "跳过", "跳过", "跳过", "跳过"],
        )
