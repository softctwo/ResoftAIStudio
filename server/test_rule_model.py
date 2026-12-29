"""The local classifier receives a minimal question and cannot stamp a draft."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from . import rule_model, rule_parse, rule_scope, test_rulebooks, team


class Checks(unittest.TestCase):
    setUp = test_rulebooks.Workflow.setUp
    base = test_rulebooks.Workflow.base
    op = test_rulebooks.Workflow.op

    def test_payload_excludes_all_draft_answers_unrelated_fields_and_context(self):
        d = self.base()
        d["plan"]["scope"] = "这是客户内部复核事项"
        d["plan"]["items"][1]["reason"] = "保留手工依据"
        d["plan"]["items"][1]["rules"][0]["arg"] = "ZZZ"
        with (
            patch("server.local_model.status", return_value={"available": True, "model": "fixture"}),
            patch(
                "server.local_model._generate", return_value={"校验字段": "币种", "规则类型": "枚举"}
            ) as ask,
        ):
            v = self.op("advise", self.maker, **d, ref="P002")
            self.assertTrue(v["match"])
            self.assertEqual(v["columns"], 1)
            _, data, fields, *_ = ask.call_args.args
            self.assertEqual(data["候选字段"], {"币种": "币种"})
            self.assertIn("枚举", fields["规则类型"]["enum"])
            self.assertIn("未知", fields["校验字段"]["enum"])
            for secret in ["ZZZ", "手工依据", "内部复核", "贷款余额", "DQ-"]:
                self.assertNotIn(secret, str(ask.call_args))
            self.assertEqual(self.op("list")["items"], [])
            with self.assertRaises(team.Denied):
                self.op("advise", self.reader, **d, ref="P002")
            with self.assertRaisesRegex(ValueError, "重新研判"):
                self.op("advise", **(d | dict(stamp="other")), ref="P002")
            ask.assert_called_once()

    def test_only_grounded_choices_returned(self):
        d = self.base()
        with (
            patch("server.local_model.status", return_value={"available": True, "model": "fixture"}),
            patch("server.local_model._generate") as ask,
        ):
            for f, label in [
                ("合同号", "枚举"),
                ("币种", "日期先后"),
                ("币种", []),
                ([], "枚举"),
                ("未知", "枚举"),
                ("币种", "未知"),
            ]:
                ask.return_value = {"校验字段": f, "规则类型": label}
                v = self.op("advise", **d, ref="P002")
                self.assertEqual((v["field"], v["check"], v["match"]), ("", "", False))
            ask.return_value = {"校验字段": "币种", "规则类型": "固定值"}
            v = self.op("advise", **d, ref="P002")
            self.assertEqual((v["field"], v["check"], v["match"]), ("币种", "is", False))

    def test_skip_before_accessing_model_and_no_partial_passage(self):
        a = self.op("analyze", input=dict(source=dict(kind="demo"), target=dict(kind="demo")))["analysis"]
        with patch("server.local_model.status") as status, patch("server.local_model._generate") as ask:
            for text in [
                "币种只能为 CNY、USD。" + "尾" * 1000,
                "电话 １２３４５６７８９０１",
                "user@example.invalid",
            ]:
                b = deepcopy(a)
                b["items"][1]["text"] = text
                result = rule_scope.advise(b, dict(ref="P002"))
                self.assertIn("未发送", result["reason"])
                self.assertNotIn(text, result["reason"])
            b = deepcopy(a)
            b["items"][0]["dismissed"] = True
            self.assertIn("未发送", rule_scope.advise(b, dict(ref="P001"))["reason"])
            self.assertIn("未发送", rule_scope.advise(a, dict(ref="P009"))["reason"])
            self.assertIn("未发送", rule_scope.advise(a, dict(ref="P012"))["reason"])
            status.assert_not_called()
            ask.assert_not_called()

    def test_options_are_clues_not_decisions(self):
        self.assertEqual({code for _, code, _ in rule_model.SIGNALS}, set(rule_parse.WHY))
        self.assertGreaterEqual(
            set(rule_model.options("若状态为A时，余额必填，分类为B除外").values()),
            {"required", "required_when", "required_if"},
        )
        self.assertEqual(rule_model.options("此处请人工复核"), {})
        self.assertIn("decimal", rule_model.options("金额类型为ＮＵＭＥＲＩＣ（１２，２）").values())
