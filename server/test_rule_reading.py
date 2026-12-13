"""Review classifications with roles kept separate from the executable rule and human decisions."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import (
    local_model,
    rule_model,
    rule_scope,
    rule_parse,
    team,
    test_rule_compound as sample,
    test_rulebooks as suite,
)


class Review(TestCase):
    setUp = suite.Workflow.setUp
    op = suite.Workflow.op
    base = suite.Workflow.base

    def test_conditional_split_is_offline_and_bound_to_original_text(self):
        d = self.base(
            dict(
                source=dict(kind="paste", title="演练例外", text="第一条 " + sample.TEXT),
                target=sample.TARGET,
            )
        )
        d["plan"]["items"][0]["rules"][0]["arg"] = "STATUS=42"
        with patch.object(local_model, "status") as status, patch.object(local_model, "_generate") as ask:
            readings = self.op("readings", self.maker, **d)
            item = readings["items"]["P001"]
            advice = self.op("advise", self.maker, **d, ref="P001")
            status.assert_not_called()
            ask.assert_not_called()
        self.assertEqual(item["fields"], ["LATE"])
        self.assertEqual(item["options"], ["required_when"])
        self.assertEqual(item["clauses"][1], dict(role="要求", text="[LATE]必填"))
        self.assertEqual(item["clauses"][2], dict(role="例外", text="[WO]为“Y”除外"))
        self.assertNotIn("STATUS=42", str(readings))
        self.assertIn("[STATUS]为“01”或“02”且[TYPE]为“A”", item["clauses"][0]["text"])
        self.assertEqual(advice["method"], "text")
        self.assertEqual(advice["subjects"], ["LATE"])
        self.assertTrue(advice["match"])
        with self.assertRaises(team.Denied):
            self.op("readings", self.reader, **d)
        with self.assertRaisesRegex(ValueError, "重新研判"):
            self.op("readings", self.maker, **(d | dict(stamp="old")))
        self.assertEqual(self.op("list")["items"], [])

    def test_uncoded_exception_and_cross_period_stay_manual(self):
        d = self.base()
        with patch.object(local_model, "_generate") as asked:
            evidence = self.op("readings", self.maker, **d)["items"]
            exception = evidence["P009"]
            self.assertEqual(exception["clauses"][-1]["role"], "例外")
            self.assertFalse(exception["options"])
            for key in ("P009", "P012"):
                reply = self.op("advise", self.maker, **d, ref=key)
                self.assertEqual(reply["method"], "manual")
                self.assertFalse(reply["field"])
            asked.assert_not_called()

    def test_multi_obligation_retains_unchecked_pairs_and_does_not_leak_any_answers(self):
        d = self.base()
        with (
            patch.object(local_model, "status", return_value=dict(available=True, model="local")),
            patch.object(
                local_model, "_generate", return_value={"校验字段": "合同号", "规则类型": "唯一"}
            ) as asked,
        ):
            result = self.op("advise", self.maker, **d, ref="P001")
        self.assertTrue(result["match"])
        self.assertEqual(result["others"], [dict(field="合同号", check="required")])
        self.assertEqual(result["method"], "model")
        self.assertEqual(set(result["options"]), {"unique", "required"})
        raw = str(asked.call_args)
        for secret in ["DQ-", "币种", "贷款余额", "本项目每月末", "skipBlank", "arg", "阻断"]:
            self.assertNotIn(secret, raw)

    def test_source_structure_independent_of_initial_field_and_type(self):
        a = self.op("analyze", input=dict(source=dict(kind="demo"), target=dict(kind="demo")))["analysis"]
        b = deepcopy(a)
        b["items"][4]["hints"]["rules"][0].update(field="状态", check="required")
        before = rule_scope.advise(a, dict(ref="P005"))
        later = rule_scope.advise(b, dict(ref="P005"))
        self.assertTrue(before["match"])
        self.assertFalse(later["match"])
        self.assertEqual(before["field"], later["field"])
        self.assertEqual(before["check"], later["check"])
        self.assertEqual(later["field"], "逾期天数")
        self.assertEqual(rule_model.readings(a), rule_model.readings(b))

    def test_no_field_match_does_not_reuse_old_subjects(self):
        a = self.op("analyze", input=dict(source=dict(kind="demo"), target=dict(kind="demo")))["analysis"]
        a["items"][1]["text"] = "无关的一段允许代码为 A 或 B。"
        with patch.object(local_model, "_generate") as asked:
            result = rule_scope.advise(a, dict(ref="P002"))
            self.assertEqual(result["method"], "manual")
            asked.assert_not_called()

    def test_format_noise_in_the_business_name_never_decides_the_operator(self):
        fields = [
            dict(field="X", name="金额日期"),
            dict(field="Y", name="批次号"),
            dict(field="Z", name="原始金额"),
        ]
        encounters = rule_parse.tokenise(fields)
        for text, expected in [
            ("金额日期为YYYYMMDD。", "date8"),
            ("金额日期为YYYY-MM-DD。", "date"),
            ("金额日期数据类型为ＮＵＭＥＲＩＣ（１６，２）。", "decimal"),
        ]:
            with self.subTest(text):
                c = dict(id="T", text=text, dismissed=False)
                c["hints"] = rule_parse.infer(c, fields, encounters)
                self.assertTrue(c["hints"]["rules"])
                with patch.object(local_model, "_generate") as asked:
                    answer = rule_scope.advise(dict(items=[c], target=dict(fields=fields)), dict(ref="T"))
                    self.assertEqual(
                        (answer["method"], answer["field"], answer["check"]), ("text", "X", expected)
                    )
                    asked.assert_not_called()

    # Numeric and date comparisons share symbols but not their validation grammar.
    def test_date_order_requires_compatible_date_columns(self):
        def infer(left, right, op):
            fields = [
                dict(field="AX", name=left[0], type=left[1]),
                dict(field="BY", name=right[0], type=right[1]),
            ]
            return rule_parse.infer(dict(id="T", text=f"AX {op} BY。"), fields, rule_parse.tokenise(fields))

        for op in ("<=", "≤", "应小于等于", "不大于", "不晚于"):
            with self.subTest(op=op):
                eligible = infer(("交易日期", "CHAR(10)"), ("终止日期", "DATE"), op)
                (r,) = eligible["rules"]
                self.assertEqual((r["check"], r["arg"]), ("not_after", "BY"))
                for left, right in [
                    (("交易金额", "DECIMAL(12,2)"), ("核准限额", "DECIMAL(12,2)")),
                    (("开始日期", "CHAR(8)"), ("结束日期", "CHAR(8)")),
                    (("交易时点", "DATETIME"), ("到期日", "DATE")),
                    (("放款日", "DATE"), ("余额", "CHAR(20)")),
                    (("发放日期（YYYYMMDD）", ""), ("放款日期", "")),
                ]:
                    result = infer(left, right, op)
                    self.assertEqual(result["rules"], [])
                    self.assertIn("日期格式", str(result["alerts"]))
        self.assertFalse(infer(("来源值", ""), ("上限值", ""), "<=")["rules"])

    def test_sum_operand_noise_and_zero_floor_need_no_model(self):
        fields = [
            dict(field=key, name=name) for key, name in [("X", "业务金额"), ("Z", "本金"), ("Y", "利息")]
        ]
        for statement, kind in [
            ("业务金额必须等于本金、利息之和。", "sum"),
            ("业务金额不小于0。", "nonnegative"),
        ]:
            clause = dict(id="T", text=statement, dismissed=False)
            clause["hints"] = rule_parse.infer(clause, fields, rule_parse.tokenise(fields))
            with patch.object(local_model, "_generate") as ask:
                result = rule_scope.advise(dict(target=dict(fields=fields), items=[clause]), dict(ref="T"))
                self.assertEqual((result["check"], result["field"], result["method"]), (kind, "X", "text"))
                ask.assert_not_called()
