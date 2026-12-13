"""Direction, precision, evidence, and end-to-end governance of two-column numeric bounds."""

from base64 import b64encode
from decimal import localcontext
from unittest import TestCase
from unittest.mock import patch

from . import (
    data_enhanced,
    local_model,
    quality_core,
    quality_plan,
    rule_examples,
    rule_model,
    rule_parse,
    test_quality as qa,
    test_rulebooks as rb,
)


A = "贷款余额"
B = "授信额度"
TYPE = "DECIMAL(20,2)"
HEADER = ["ID", "BAL", "LIM"]
OPS = {
    "number_le": ["<=", "≤", "不得超过", "应小于等于", "不高于", "不大于", "小于或等于", "不应超过"],
    "number_ge": [">=", "≥", "大于等于", "不得低于", "不应小于", "不小于", "应当不低于", "大于或等于"],
    "number_lt": ["＜", "应当小于", "低于", "少于"],
    "number_gt": [">", "必须大于", "高于", "超过"],
}


def analyze(text, left=A, right=B, x=TYPE, y=TYPE):
    fields = [dict(field="BAL", name=left, type=x), dict(field="LIM", name=right, type=y)]
    clause = dict(text=text, id="P001", dismissed=False)
    clause["hints"] = rule_parse.infer(clause, fields, rule_parse.tokenise(fields))
    return dict(target=dict(fields=fields), items=[clause])


def inference(analysis):
    return analysis["items"][0]["hints"]


class Bounds(TestCase):
    def test_direction_and_review_do_not_depend_on_header_order(self):
        with patch.object(local_model, "_generate") as chat:
            for check, phrases in OPS.items():
                for op in phrases:
                    for left, right, field, arg in [(A, B, "BAL", "LIM"), ("LIM", "BAL", "LIM", "BAL")]:
                        with self.subTest(check=check, op=op, left=left):
                            a = analyze(f"第一条 {left} {op} {right}。")
                            (r,) = inference(a)["rules"]
                            self.assertEqual((r["field"], r["check"], r["arg"]), (field, check, arg))
                            picked = rule_model.advise(a, dict(ref="P001"))
                            self.assertTrue(picked["match"], picked)
                            self.assertEqual(picked["method"], "text")
                            piece = rule_model.readings(a)["items"]["P001"]
                            self.assertEqual(piece["subjects"], [field])
                            self.assertEqual(piece["options"], [check])
            chat.assert_not_called()

    def test_ambiguous_scales_types_and_conditions_are_held(self):
        for left, right, x, y in [
            ("贷款余额（元）", "授信额度（万元）", TYPE, TYPE),
            ("贷款余额（人民币元）", "授信额度（美元）", TYPE, TYPE),
            ("存款利率（%）", "参考利率", TYPE, TYPE),
            ("贷款余额（HKD）", "核定额度（CNY）", TYPE, TYPE),
            ("存款利率", "可用余额", TYPE, TYPE),
            ("合同编号", "授信额度", "BIGINT", TYPE),
            ("到期日期", "核定期限", "NUMERIC(8,0)", "INT"),
            ("交易日期", "到期日", "CHAR(8)", "DATE"),
            (A, B, "FLOAT", "BIGINT"),
            (A, B, TYPE, "NUMBER(39,1)"),
            (A, B, "", TYPE),
            (A, B, TYPE, "VARCHAR(32)"),
            (A, B, "", ""),
        ]:
            with self.subTest(left=left, right=right, x=x, y=y):
                a = analyze("BAL≤LIM。", left, right, x, y)
                self.assertFalse(inference(a)["rules"])
                self.assertTrue(inference(a)["alerts"])
                self.assertFalse(rule_model.readings(a)["items"]["P001"]["options"])
                self.assertEqual(rule_model.advise(a, dict(ref="P001"))["method"], "manual")
        for text in [
            "BAL<=BAL",
            "BAL>=LIM，但特批业务除外",
            "当状态为1时，BAL不得超过LIM",
            "BAL 不晚于 LIM",
            "BAL大于或接近LIM",
            "BAL不超过上期LIM",
            "BAL不得超过LIM的80%",
            "BAL小于LIM或者相等",
            "BAL + 1 <= LIM",
        ]:
            self.assertFalse(inference(analyze(text))["rules"], text)
        for x, y in [("INT", "NUMBER(12)"), ("金额", "NUMERIC(18,2)"), ("BIGINT", "INTEGER")]:
            self.assertEqual(
                inference(analyze("BAL≤LIM。", A + "（元）", B + "（元）", x, y))["rules"][0]["check"],
                "number_le",
            )

    def test_exact_decimal_does_not_round_or_coerce(self):
        low = "9" * 36 + ".97"
        high = "9" * 36 + ".98"
        for code, expected in [
            ("number_le", [True, True, False]),
            ("number_ge", [False, True, True]),
            ("number_lt", [True, False, False]),
            ("number_gt", [False, False, True]),
        ]:
            rule = qa.rule(code, "BAL", "LIM")
            (fn,) = data_enhanced.validate_rules([rule])
            with localcontext() as ctx:
                ctx.prec = 3
                for triples in [
                    [(low, high), ("000002.00", "2"), (high, low)],
                    [("-2", "-1"), ("-0.00", "0"), ("0", "-1")],
                ]:
                    self.assertEqual([fn(0, dict(BAL=x, LIM=y))[0] for x, y in triples], expected)
            for bad in [
                "",
                " ",
                "1 ",
                ".2",
                "2.",
                "NaN",
                "+1",
                "1,000",
                "5%",
                "２０",
                "1e6",
                "9" * 39,
                "0." + "0" * 38,
                "inf",
                "1\n",
            ]:
                for side in ("BAL", "LIM"):
                    ok, reason = fn(0, dict(BAL="0", LIM="0") | {side: bad})
                    self.assertFalse(ok, (side, bad))
                    self.assertIn(side, reason)
            self.assertIn(high, fn(0, dict(BAL=low, LIM=high))[1])

    def test_excel_roundtrip_and_single_table_behavior(self):
        sample = [qa.rule(k, "BAL", "LIM", id="R" + str(i), skipBlank=True) for i, k in enumerate(OPS)]
        rules = quality_core.normalize(sample, HEADER)
        download = quality_plan.xlsx(rules)
        recover = quality_plan.parse_excel(b64encode(download.stream.read()).decode(), HEADER)
        self.assertEqual(recover, rules)
        for skip in (True, False):
            plan = [r | dict(skipBlank=skip) for r in recover]
            suite = rule_examples.suite(plan, {})
            self.assertEqual(suite["failed"], 0, suite)
            self.assertEqual(suite["total"], 32)
            for item in suite["items"]:
                self.assertEqual(sum(c["actual"] == "跳过" for c in item["cases"]), int(skip))
        for arg in ["", "MISSING", "BAL", "BAL|LIM"]:
            with self.assertRaises(ValueError):
                quality_core.normalize([qa.rule("number_ge", "BAL", arg)], HEADER)


class Workflow(TestCase):
    setUp = rb.Workflow.setUp
    op = rb.Workflow.op
    call = rb.Workflow.call
    source = rb.Workflow.source
    base = rb.Workflow.base
    pin = rb.Workflow.pin
    finish = rb.Workflow.finish
    confirmed = rb.Workflow.confirmed

    def test_published_rule_retest_keeps_evidence_even_if_cap_disappears(self):
        target = dict(
            kind="manual",
            name="贷款接口",
            columns=[["ID", "合同号", "CHAR(9)", "Y"], ["BAL", A, TYPE, "N"], ["LIM", B, TYPE, "N"]],
        )
        body = self.base(
            dict(
                source=dict(kind="paste", title="贷款规则演练", text="第一条 贷款余额不得超过授信额度。"),
                target=target,
            )
        )
        book = self.op("submit", **self.confirmed(body))
        self.assertEqual((book["nrules"], book["ncases"]), (1, 8))
        pin = self.pin(book)
        plan = self.op("use", book=pin)["plan"]
        self.assertEqual(plan["rules"][0]["check"], "number_le")
        prev = ""
        for row, n in [("100.01,100", 1), ("100.00,", 1), ("100.00,100", 0)]:
            raw = "ID,BAL,LIM\nA,1,1.00\nB," + row + "\nC,5,6"
            data = dict(source=self.source(raw), plan=plan, confirmed=True)
            data.update(dict(parent=prev) if prev else dict(book=pin))
            proof = self.call("check", **data)
            run = self.finish(self.call("submit", digest=proof["digest"], **data)["id"])
            self.assertEqual((run["state"], run["issues"]), ("ready", n), run["step"])
            self.assertEqual(run["config"]["book"]["digest"], pin["digest"])
            self.assertEqual(len(run["tickets"]), 1)
            prev = run["id"]


class Consistency(TestCase):
    def combined(self, *rows):
        from .rule_decisions import conflicts

        headers = ["A", "B", "C", "D", "E"]
        rules = [qa.rule(op, field, arg, id=f"R{i:02d}") for i, (field, op, arg) in enumerate(rows)]
        conflicts(quality_core.normalize(rules, headers))

    def test_non_strict_cycles_are_valid_but_strict_cycles_are_not(self):
        self.combined(
            ("A", "number_le", "B"),
            ("B", "number_le", "C"),
            ("C", "number_le", "A"),
            ("A", "is", "10"),
            ("B", "is", "10.0"),
        )
        for op in ["number_lt", "number_gt"]:
            with self.assertRaisesRegex(ValueError, "循环比较"):
                self.combined(("A", op, "B"), ("A", "equal", "C"), ("C", "equal", "B"))
        with self.assertRaisesRegex(ValueError, "R02"):
            self.combined(("B", "number_ge", "A"), ("B", "number_le", "C"), ("C", "number_lt", "A"))

    def test_cross_column_fixed_values_and_ranges(self):
        for col1, op, col2 in [("A", "number_lt", "B"), ("B", "number_gt", "A")]:
            with self.assertRaisesRegex(ValueError, "相矛盾"):
                self.combined(
                    ("C", "range", "-1|10"),
                    ("B", "number_le", "C"),
                    ("A", "range", "10|12"),
                    (col1, op, col2),
                )
        self.combined(("A", "range", "10|12"), ("B", "range", "6|10"), ("A", "number_le", "B"))
        with self.assertRaisesRegex(ValueError, "共同允许值"):
            self.combined(
                ("A", "enum", "1|3|5"),
                ("A", "number_ge", "B"),
                ("B", "number_ge", "A"),
                ("B", "enum", "2|4|6"),
            )
        with self.assertRaisesRegex(ValueError, "共同允许值"):
            self.combined(
                ("B", "number_lt", "C"),
                ("A", "number_le", "B"),
                ("A", "is", "1"),
                ("B", "enum", "0|5"),
                ("C", "is", "5"),
            )
        self.combined(
            ("B", "number_le", "C"),
            ("A", "number_le", "B"),
            ("A", "is", "1"),
            ("B", "enum", "0|5"),
            ("C", "is", "5"),
        )
        with self.assertRaisesRegex(ValueError, "日期"):
            self.combined(("A", "number_le", "B"), ("B", "date", ""))
        self.combined(("A", "number_gt", "B"), ("A", "equal", "C"), ("D", "equal", "E"), ("E", "date", ""))

    def test_four_number_bounds_against_enumerated_truth_table(self):
        from random import Random
        from itertools import product
        from operator import le, lt, gt, ge

        rng = Random(440077)
        functions = dict(number_lt=lt, number_le=le, number_gt=gt, number_ge=ge)
        values = [-2, -1, 0, 1, 2]
        fields = "ABCD"
        for _ in range(240):
            choices = {f: rng.sample(values, rng.randint(1, 4)) for f in fields}
            pairs = [(a, k, b) for a in fields for b in fields if a != b for k in functions]
            graph = rng.sample(pairs, rng.randint(1, 8))

            def good(assignment):
                return all(functions[op](assignment[a], assignment[b]) for a, op, b in graph)

            possible = any(good(dict(zip(fields, case, strict=True))) for case in product(*choices.values()))
            rules = graph + [(f, "enum", "|".join(str(x) for x in choices[f])) for f in fields]
            if possible:
                self.combined(*rules)
            else:
                with self.assertRaises(ValueError, msg=str(rules)):
                    self.combined(*rules)
