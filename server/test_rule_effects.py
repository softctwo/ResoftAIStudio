"""Exercise attestation of changes to parser suggestions, including reuse of a missed case."""

import base64
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from . import (
    mapping_excel,
    rule_effects as effects,
    team,
    test_rulebooks as rb,
    test_rule_compound as rc,
    test_quality as qa,
)


def rule(kind, arg="", field="目标", **more):
    return qa.rule(kind, field, arg, skipBlank=False, level="阻断") | more


class Comparison(unittest.TestCase):
    def compare(self, a, b):
        with TemporaryDirectory() as path:
            return effects.compare(Path(path), a, b)

    def test_changed_inner_enumeration_code_has_regression_witness(self):
        before = rule("enum", "A|B|C")
        after = before | dict(arg="A|X|C")
        result = self.compare(before, after)
        self.assertEqual((result["fewer"], result["more"], result["scope"]), (1, 1, 0))
        self.assertEqual(
            [(v["values"]["目标"], v["before"], v["after"]) for v in result["samples"]],
            [("X", "命中", "通过"), ("B", "通过", "命中")],
        )
        self.assertEqual(self.compare(after, before)["tested"], result["tested"])

    def test_skip_and_exception_effects(self):
        s = rule("enum", "A|B")
        changed = self.compare(s, s | dict(skipBlank=True))
        self.assertEqual((changed["fewer"], changed["more"]), (2, 0))
        self.assertEqual({e["after"] for e in changed["samples"]}, {"空值跳过"})
        ex = rule("required_when", "STATUS=01|02&TYPE=A!WO=Y")
        full = rule("required_when", "STATUS=01|02&TYPE=A")
        change = self.compare(full, ex)
        self.assertTrue(
            any(
                v["before"] == "命中" and v["after"] == "符合例外" and v["values"]["WO"] == "Y"
                for v in change["samples"]
            )
        )
        self.assertGreater(change["scope"] + change["fewer"], 0)
        independent = self.compare(rule("required_if", "STATUS=01"), rule("required_if", "STATUS=02"))
        self.assertGreater(independent["scope"], 0)
        self.assertGreater(independent["more"], 0)
        self.assertGreater(independent["fewer"], 0)

    def test_different_condition_shapes_are_symmetric(self):
        a, b = rule("required_if", "状态=正常"), rule("required_when", "状态=01|02&类型=A!核销标志=Y")
        x, y = self.compare(a, b), self.compare(b, a)
        self.assertEqual(
            (x["tested"], x["fewer"], x["more"], x["scope"]), (y["tested"], y["more"], y["fewer"], y["scope"])
        )

    def test_compound_key_requires_its_whole_group(self):
        r = self.compare(rule("unique_with", "机构"), rule("unique"))
        self.assertEqual(r["more"], 2)
        for sample in r["samples"]:
            self.assertFalse(sample["reusable"])
            self.assertTrue(any(t["目标"] == sample["values"]["目标"] for t in sample["others"]))

    def test_id_only_and_order_changes_are_ignored_but_not_severity(self):
        a = rule("enum", "A|B")
        b = rule("required", id="B")
        self.assertFalse(list(effects.pairs([a, b], [b, a | dict(message="业已确认", id="X")])))
        v = list(effects.pairs([a, b], [a | dict(level="提示", id="新编号")]))
        self.assertEqual(len(v), 2)
        self.assertEqual(v[0][0], a)
        self.assertEqual(v[0][1]["id"], "新编号")
        self.assertEqual(v[1], (b, None))
        self.assertEqual(self.compare(*v[0])["samples"], [])

    def test_dont_guess_an_identity_for_ambiguous_manually_renamed_checks(self):
        v = list(effects.pairs([rule("enum", "A|B"), rule("is", "A", id="B")], [rule("required", id="X")]))
        self.assertEqual(len(v), 3)
        self.assertFalse(any(a and b for a, b in v))

    def test_large_change_is_bounded_and_does_not_copy_a_shortened_value(self):
        result = self.compare(rule("length", "8000"), rule("length", "8100"))
        self.assertGreater(result["fewer"], 0)
        self.assertTrue(
            all(not v["reusable"] and "显示首尾" in v["values"]["目标"] for v in result["samples"])
        )
        many = self.compare(rule("enum", "A"), rule("enum", "|".join(str(i) for i in range(50))))
        self.assertEqual(many["fewer"], 50)
        self.assertEqual(sum(v["kind"] == "减少命中" for v in many["samples"]), 3)


class Review(unittest.TestCase):
    setUp = rb.Workflow.setUp
    base = rb.Workflow.base
    op = rb.Workflow.op
    pin = rb.Workflow.pin
    resolve = rb.Workflow.resolve
    confirmed = rb.Workflow.confirmed

    def draft(self):
        body = self.base()
        body["plan"]["items"][1]["rules"][0]["arg"] = "CNY|EUR|USD"
        return body

    def test_old_and_unchanged_proofs_and_changed_selection(self):
        b = self.base()
        self.assertNotIn("effects", self.op("preview", **b))
        b["plan"]["items"][0]["mode"] = "人工核验"
        b["plan"]["items"][8].update(mode="执行", rules=[rule("required", field="应收利息", id="ADDED")])
        impact = self.op("preview", **b)["effects"]
        self.assertEqual(
            (impact["added"], impact["removed"], impact["modified"], impact["tested"]), (1, 2, 0, 0)
        )
        self.assertEqual(impact["items"][0]["mode"], "人工核验")

    def test_independent_signer_sees_the_frozen_comparison_in_excel_and_word(self):
        b = self.draft()
        proof = self.op("preview", **b)
        self.assertEqual((proof["tests"]["failed"], proof["effects"]["fewer"]), (0, 1))
        row = self.op("submit", self.maker, **self.confirmed(b))
        with self.assertRaises(team.Denied):
            self.resolve("approve", row, self.maker)
        modified = deepcopy(proof["effects"])
        modified["fewer"] = 0
        with (
            patch("server.rule_effects.audit", return_value=modified),
            self.assertRaisesRegex(ValueError, "退回"),
        ):
            self.resolve("approve", row, self.signer)
        self.assertEqual(self.resolve("approve", row, self.signer)["state"], "已发布")
        with patch("server.rule_effects.audit", side_effect=AssertionError("不得重新生成历史样例")):
            loaded = self.op("detail", id=row["id"])
            self.assertEqual(loaded["proof"]["effects"], proof["effects"])
            with self.op("excel", id=row["id"]).stream as f:
                book = mapping_excel.read_workbook("审校.xlsx", base64.b64encode(f.read()).decode())
            sheets = {t["name"]: t["rows"] for t in book["sheets"]}
            self.assertIn("初选口径变化", sheets)
            [_, line] = sheets["差异样例"]
            self.assertIn("EUR", line[5])
            self.assertEqual(line[6:8], ["命中", "通过"])
            with self.op("word", id=row["id"]).stream as f, zipfile.ZipFile(f) as z:
                document = z.read("word/document.xml").decode()
                self.assertIn("原文初选的口径变化", document)
                self.assertIn("CNY|EUR|USD", document)
                self.assertIn("差异样例摘录", document)
                self.assertIn("w:keepNext", document)
                self.assertIn('币种="EUR"', document.replace("&quot;", '"'))
        plan = self.op("use", book=self.pin(row))["plan"]
        self.assertNotIn("effects", plan)

    def test_witness_may_become_a_real_failing_regression(self):
        b = self.draft()
        [r] = self.op("preview", **b)["effects"]["items"]
        key = r["proposed"]["id"]
        b["plan"]["tests"][key] = [
            dict(name="新币种", values=r["result"]["samples"][0]["values"], want="命中")
        ]
        p = self.op("preview", **b)
        self.assertEqual(p["tests"]["failed"], 1)
        with self.assertRaisesRegex(ValueError, "预检仍有待核实"):
            self.op("submit", **self.confirmed(b))
        b["plan"]["items"][1]["rules"][0]["arg"] = "CNY|USD"
        p = self.op("preview", **b)
        self.assertFalse(p["pending"])
        self.assertNotIn("effects", p)

    def test_exception_change_alters_the_digest(self):
        b = self.base(
            dict(source=dict(kind="paste", title="说明", text="第一条 " + rc.TEXT), target=rc.TARGET)
        )
        approved = self.confirmed(b)
        approved["plan"]["items"][0]["rules"][0]["arg"] = rc.EXPR.split("!")[0]
        with self.assertRaisesRegex(ValueError, "重新运行"):
            self.op("submit", **approved)
        p = self.op("preview", **b)
        self.assertGreater(p["effects"]["more"], 0)
