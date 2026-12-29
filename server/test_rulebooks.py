"""Exercise a real three-run audit, applicability windows, attribution, review and counterexamples."""

from __future__ import annotations

import base64
from copy import deepcopy
import time
from unittest import TestCase
from unittest.mock import patch
import zipfile
from xml.etree import ElementTree as ET

from . import (
    access,
    blueprint,
    mapping_excel,
    mapping_store,
    quality_core,
    quality_plan,
    rule_examples,
    rule_parse,
    rulebooks,
    team,
    test_quality,
)


class Parser(TestCase):
    def infer(self, text, extra=None):
        fields = [
            dict(field=code, name=name)
            for code, name in [
                ("ID", "合同号"),
                ("ORG", "机构号"),
                ("CCY", "币种"),
                ("BAL", "余额"),
                ("AMT", "贷款余额"),
                ("STATUS", "状态"),
                ("LATE", "逾期天数"),
                ("OUT", "到期日"),
                ("IN_DATE", "起息日"),
            ]
        ]
        fields.extend(extra or [])
        return rule_parse.infer(dict(text=text, id="P001"), fields, rule_parse.tokenise(fields))

    def test_positive_complete_phrases_resolve_code_and_longest_label(self):
        for text, expected in [
            ("第一条 贷款余额不得为空。", [("AMT", "required", "")]),
            ("合同号不得为空且唯一", [("ID", "required", ""), ("ID", "unique", "")]),
            ("合同号、机构号组合唯一", [("ID", "unique_with", "ORG")]),
            ("机构号、合同号均为必填", [("ORG", "required", ""), ("ID", "required", "")]),
            ("机构号、合同号均不得为空", [("ORG", "required", ""), ("ID", "required", "")]),
            ("币种只能为CNY、USD", [("CCY", "enum", "CNY|USD")]),
            ("到期日格式为 YYYYMMDD", [("OUT", "date8", "")]),
            ("起息日不得晚于到期日", [("IN_DATE", "not_after", "OUT")]),
            ("贷款余额为 DECIMAL(18,2)", [("AMT", "decimal", "18|2")]),
            ("当状态为逾期时，逾期天数必填。", [("LATE", "required_if", "STATUS=逾期")]),
            ("合同号长度不得超过32个字符。", [("ID", "length", "32")]),
            ("逾期天数取值范围为[0,365]", [("LATE", "range", "0|365")]),
            ("贷款余额应等于余额", [("AMT", "equal", "BAL")]),
            ("币种固定为 USD", [("CCY", "is", "USD")]),
            ("ccy固定为CNY", [("CCY", "is", "CNY")]),
        ]:
            with self.subTest(text=text):
                out = self.infer(text)
                self.assertEqual([(r["field"], r["check"], r["arg"]) for r in out["rules"]], expected)

    def test_unsupported_clauses_do_not_become_unconditional_checks(self):
        for text in [
            "余额可不填",
            "余额不得为空，但特殊业务可不填",
            "币种应为CNY或USD以外的码值",
            "币种包括但不限于CNY和USD",
            "币种为CNY、USD等",
            "币种为CNY、USD或按约定填写",
            "币种为CNY，特殊情形除外",
            "币种排除CNY、USD",
            "币种包括CNY、USD",
            "当状态为逾期或未结清时，逾期天数必填",
            "当状态为逾期和欠息时，逾期天数必填",
            "状态等于正常或结清",
            "币种为 CNY USD",
            "逾期天数不得为负数",
            "余额小于100",
            "机构号长度应为6字节",
            "逾期天数介于1至10之间",
            "到期日不得早于上期起息日",
            "ID2不能为空",
            "币种、合同号",
            "若经批准则余额必填",
            "逾期天数在(0,1)",
        ]:
            with self.subTest(text=text):
                x = self.infer(text)
                self.assertFalse(x["rules"], x)
                self.assertTrue(x["alerts"])
        x = self.infer("余额必填", [dict(field="OTHER", name="余额")])
        self.assertFalse(x["rules"])
        self.assertIn("同名字段", x["alerts"][0])

    def test_all_operator_boundaries_come_from_real_engine(self):
        rows = [
            dict(
                id="R" + str(i),
                field="须空列" if k in ("blank", "blank_when") else "主列",
                check=k,
                arg="" if arg == "留空" else arg,
                message=label,
                skipBlank=k
                not in (
                    "blank",
                    "blank_when",
                    "required",
                    "required_if",
                    "required_when",
                    "unique",
                    "unique_with",
                ),
            )
            for i, (k, label, arg, _) in enumerate(quality_plan.TYPES)
        ]
        headers = ["须空列", "主列", *{k for r in rows for k in rule_examples.dependencies(r)}]
        rules = quality_core.normalize(rows, headers)
        suite = rule_examples.suite(rules, {})
        self.assertEqual(suite["failed"], 0)
        self.assertGreaterEqual(suite["total"], 66)
        for x in suite["items"]:
            self.assertGreaterEqual({v["actual"] for v in x["cases"]}, {"通过", "命中"})


class Workflow(TestCase):
    call = test_quality.Quality.call
    finish = test_quality.Quality.finish
    source = test_quality.Quality.source

    def setUp(self):
        test_quality.Quality.setUp(self)
        self.maker = team.Principal("maker", "规则甲", False, {self.project: "engineer"})
        self.signer = team.Principal("signer", "复核乙", False, {self.project: "reviewer"})
        self.reader = team.Principal("reader", "只读", False, {self.project: "reader"})

    def op(self, op, person=None, **kwargs):
        payload = dict(op=op, actor="实施人员", project=self.project) | kwargs
        access.guard(self.service, person, "/api/rulebooks", payload)
        result = rulebooks.handle(self.service, payload, person)
        if op == "submit" and person is None and isinstance(result, dict) and result.get("state") == "待复核":
            return rulebooks.handle(
                self.service,
                dict(
                    op="approve",
                    actor="复核乙",
                    project=self.project,
                    id=result["id"],
                    digest=result["digest"],
                    confirmed=True,
                    note="独立复核通过",
                ),
                None,
            )
        return result

    def base(self, scope=None):
        x = self.op("analyze", input=scope or dict(source=dict(kind="demo"), target=dict(kind="demo")))
        a = x["analysis"]
        plan = deepcopy(x["plan"])
        plan.update(start="2026-01-01", scope="本项目每月末自营在账贷款")
        for d in plan["items"]:
            if d["mode"] == "待核实":
                d["mode"] = "人工核验"
            d.update(ack=True, reason="例外按原文核对，使用单独的缺失检查")
        return dict(
            input=a["source"],
            stamp=a["stamp"],
            series=x["series"],
            revision=0,
            plan=plan,
            note="完成独立业务确认",
        )

    def confirmed(self, body):
        proof = self.op("preview", **body)
        return body | dict(confirmed=True, proof=proof["proof"])

    def pin(self, row, day="2026-11-30"):
        return dict(id=row["id"], digest=row["digest"], day=day)

    def resolve(self, op, row, person=None):
        return self.op(
            op, person, id=row["id"], digest=row["digest"], confirmed=True, note="已核验条文和用例"
        )

    def exercise(self, stage=1):
        return self.call("demo", stage=stage)["preview"]["source"]

    def test_archived_version_provenance_and_stable_tickets_three_rounds(self):
        d = self.base()
        row = self.op("submit", **self.confirmed(d))
        self.assertEqual((row["nrules"], row["ncases"]), (11, 48))
        pin = self.pin(row)
        plan = self.op("use", book=pin)["plan"]
        last = ""
        tickets = set()
        for stage, n in enumerate([10, 2, 0], 1):
            request = dict(source=self.exercise(stage), plan=plan, confirmed=True)
            if not last:
                request["book"] = pin
            else:
                request["parent"] = last
            digest = self.call("check", **request)["digest"]
            run = self.finish(self.call("submit", digest=digest, **request)["id"])
            self.assertEqual((run["state"], run["issues"]), ("ready", n), run["step"])
            self.assertEqual(run["config"]["book"]["digest"], pin["digest"])
            self.assertEqual(run["config"]["book"]["manual"], ["P009", "P012"])
            ids = {x["id"] for x in run["tickets"]}
            self.assertEqual(len(ids), 4)
            if tickets:
                self.assertEqual(tickets, ids)
            else:
                tickets = ids
            last = run["id"]
        self.assertEqual({k["status"] for k in run["tickets"]}, {"待复测"})
        with self.service.db() as db:
            case = db.execute("SELECT content FROM cases WHERE id=?", (next(iter(tickets)),)).fetchone()[0]
            self.assertIn("发文", case)
            self.assertIn(row["id"], case)
        detail = self.op("detail", id=row["id"])
        self.assertEqual([x["issues"] for x in detail["runs"]], [0, 2, 10])
        self.assertEqual({k["state"] for k in detail["runs"][-1]["tickets"].values()}, {"待复测"})
        with self.call("download", id=last, confirmed=True).stream as stream, zipfile.ZipFile(stream) as z:
            raw = z.read(next(k for k in z.namelist() if k.endswith(".xlsx")))
            book = mapping_excel.read_workbook("检查表.xlsx", base64.b64encode(raw).decode())
            self.assertIn("发文对应", [s["name"] for s in book["sheets"]])
            self.assertIn(row["digest"], str(book))
        for op in ("template", "word", "excel"):
            with self.op(op, id=row["id"]).stream as s, zipfile.ZipFile(s) as file:
                for name in file.namelist():
                    if name.endswith(".xml"):
                        ET.fromstring(file.read(name))
                if op == "word":
                    self.assertIn("第四条", file.read("word/document.xml").decode())
                if op == "excel":
                    self.assertIn("测试与当前问题", file.read("xl/workbook.xml").decode())

    def test_operator_separation_workflow_and_scope(self):
        d = self.base()
        first = self.op("save", self.maker, **d)
        self.assertEqual(first["state"], "草稿")
        self.assertEqual(first["author"], "规则甲")
        with self.assertRaisesRegex(ValueError, "其他修订"):
            self.op("save", self.maker, **d)
        draft = d | dict(revision=1)
        next_one = self.op("submit", self.maker, **self.confirmed(draft))
        with self.assertRaises(team.Denied):
            self.resolve("approve", next_one, team.Principal("maker", "改名", True, {}))
        with self.assertRaises(team.Denied):
            self.op("word", self.reader, id=next_one["id"])
        with self.assertRaises(team.Denied):
            self.op("submit", self.reader, **self.confirmed(draft | dict(series="a" * 32, revision=0)))
        with self.assertRaises(team.Denied):
            self.op("detail", self.reader, id=next_one["id"], project=self.other)
        with self.assertRaises(ValueError):
            self.op("detail", id=next_one["id"], project=self.other)
        with self.assertRaisesRegex(ValueError, "已发布"):
            self.op("use", book=self.pin(next_one))
        self.assertEqual(self.resolve("reject", next_one, self.signer)["state"], "已退回")
        next_one = self.op("submit", self.maker, **self.confirmed(draft | dict(revision=2)))
        self.assertEqual(self.resolve("withdraw", next_one, self.maker)["state"], "已撤回")
        next_one = self.op("submit", self.maker, **self.confirmed(draft | dict(revision=3)))
        approved = self.resolve("approve", next_one, self.signer)
        self.assertEqual((approved["reviewer"], approved["state"]), ("复核乙", "已发布"))
        with self.assertRaisesRegex(ValueError, "状态"):
            self.resolve("approve", next_one, self.signer)
        self.assertEqual(self.op("list", self.reader)["reviews"], 0)

    def test_exceptions_and_failed_counterexamples_block_release(self):
        for kind in ("unreviewed", "missing", "wrong", "unanswered"):
            d = self.base()
            first = d["plan"]["items"][0]
            code = first["rules"][0]["id"]
            if kind == "wrong":
                d["plan"]["tests"][code] = [
                    dict(name="业务声称空白可用", values={"合同号": " "}, want="通过")
                ]
            elif kind == "unreviewed":
                first["ack"] = False
            elif kind == "missing":
                d["plan"]["items"][2]["reason"] = ""
            else:
                d["plan"]["items"][-1]["mode"] = "待核实"
            preview = self.op("preview", **d)
            self.assertTrue(preview["pending"])
            with self.assertRaisesRegex(ValueError, "待核实"):
                self.op("submit", **d, proof=preview["proof"], confirmed=True)
        d = self.confirmed(self.base())
        d["plan"]["items"][0]["reason"] = "改动依据"
        with self.assertRaisesRegex(ValueError, "重新运行"):
            self.op("submit", **d)

    def test_rule_consistency_and_no_opaque_expression(self):
        for kind in ("unknown", "same", "duplicate", "enum", "range", "dates"):
            d = self.base()
            part = d["plan"]["items"][1]
            base = part["rules"][0]
            add = base | dict(id="another")
            if kind == "unknown":
                add.update(check="custom", arg="unused")
            if kind == "same":
                add.update(check="equal", arg="币种")
            if kind == "enum":
                add.update(check="is", arg="RMB")
            if kind == "range":
                add.update(field="本金", check="range", arg="-10|-1")
            if kind == "dates":
                add.update(field="起息日", check="date8", arg="")
            part["rules"].append(add)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.op("preview", **d)

    def test_changed_parser_does_not_change_published_plan_or_authorize_old_draft(self):
        d = self.base()
        r = self.op("submit", **self.confirmed(d))
        plan = self.op("use", book=self.pin(r))["plan"]
        with patch("server.rule_parse.infer", return_value=dict(rules=[], alerts=[], related=[], reasons=[])):
            result = self.op("detail", id=r["id"])
            self.assertTrue(result["updated"])
            self.assertFalse(result["stale"])
            self.assertEqual(self.op("use", book=self.pin(r))["plan"], plan)
            with self.assertRaisesRegex(ValueError, "重新研判"):
                self.op("save", **(d | dict(revision=1)))

    def test_reporting_day_prevents_fallback_to_superseded_stopped_book(self):
        d = self.base()
        old = self.op("submit", **self.confirmed(d))
        d["plan"]["start"] = "2026-06-30"
        new = self.op("submit", **self.confirmed(d | dict(revision=1)))
        self.op("use", book=self.pin(old, "2026-06-29"))
        with self.assertRaisesRegex(ValueError, "已由更新版本"):
            self.op("use", book=self.pin(old))
        with self.assertRaisesRegex(ValueError, "适用期"):
            self.op("use", book=self.pin(new, "2026-06-29"))
        self.op("use", book=self.pin(new))
        self.resolve("stop", new)
        for row in (old, new):
            with self.assertRaises(ValueError):
                self.op("use", book=self.pin(row))

    def test_pinned_execution_never_accepts_override_or_demo_as_project_rule(self):
        d = self.base()
        r = self.op("submit", **self.confirmed(d))
        tag = self.pin(r)
        plan = self.op("use", book=tag)["plan"]
        material = self.exercise()
        with self.assertRaisesRegex(ValueError, "合成发文"):
            self.call("check", book=tag, source=self.source("合同号,币种\nC1,CNY"))
        plan["rules"].pop()
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.call("check", book=tag, plan=plan, source=material)
        preview = self.call("check", book=tag, source=material)
        self.resolve("stop", r)
        with self.assertRaisesRegex(ValueError, "停用"):
            self.call("submit", book=tag, source=material, confirmed=True, digest=preview["digest"])

    def test_stored_policy_and_changed_workbook_cannot_be_reviewed_against_old_columns(self):
        raw = dict(name="演练目标.xlsx", sheets=blueprint.sample())
        mapping_store.save(self.service, self.project, raw, 0, "首次")
        cat = self.op("index")
        table = cat["book"]["tables"][0]
        field = next(row[2] for row in raw["sheets"][1]["rows"][1:] if row[0] == table["id"])
        self.service.submit(
            dict(
                project=self.project,
                title="合成发文",
                jobs=[
                    dict(
                        kind="policy",
                        payload=dict(document="第一条 " + field + "不能为空。", mapping="", dictionary=""),
                    )
                ],
            ),
            seed_time=int(time.time()),
        )
        doc = self.op("index")["documents"][0]
        scope = dict(
            source=dict(kind="asset", asset=doc["id"]), target=dict(kind="mapping", id=table["id"], version=1)
        )
        d = self.base(scope)
        self.assertEqual(d["plan"]["items"][0]["rules"][0]["field"], field)
        ask = self.op("submit", self.maker, **self.confirmed(d))
        proof = self.op("detail", id=ask["id"])["proof"]
        self.assertTrue(proof["trace"][0]["item"])
        mapping_store.save(self.service, self.project, raw, 1, "版本变化")
        self.assertIn("工作簿", self.op("detail", id=ask["id"])["stale"])
        with self.assertRaisesRegex(ValueError, "工作簿"):
            self.resolve("approve", ask, self.signer)
        self.assertEqual(self.resolve("reject", ask, self.signer)["state"], "已退回")

    def test_split_paragraphs_keep_exceptions_outside_selected_window(self):
        for content in (
            "余额不得为空；特殊情况可以豁免。",
            "第一条 余额不得为空。\n但是经审批可不填。",
            "余额不得为空。\n除特例外。",
        ):
            scope = dict(
                source=dict(kind="paste", title="净额要求", text=content),
                target=dict(kind="manual", name="余额表", columns=[["AMT", "余额"]]),
                start=1,
                end=1,
            )
            x = self.op("analyze", input=scope)
            self.assertEqual(x["plan"]["items"][0]["mode"], "待核实")
            self.assertIn("P002", x["analysis"]["items"][0]["hints"]["alerts"][0])
        scope["source"]["text"] = "\n".join(["第1条 余额不得为空。"] * 139)
        scope.update(start=121)
        del scope["end"]
        self.assertEqual(len(self.op("analyze", input=scope)["analysis"]["items"]), 19)

    def test_original_text_mapped_by_meaning_and_real_execution_in_isolated_project(self):
        scope = dict(
            source=dict(
                kind="paste", title="授信要求甲", text="第一条 账户号必填。\n第二条 账户余额不得为负数。"
            ),
            target=dict(
                kind="manual",
                name="账户汇总",
                columns=[["ID", "账户号", "CHAR(12)", "Y"], ["AMT", "账户余额", "DECIMAL(18,2)"]],
            ),
        )
        d = self.base(scope)
        row = self.op("submit", **self.confirmed(d))
        doc = self.source("ID,AMT\n0001,-1.24\n0002,9.21")
        pin = self.pin(row)
        with self.assertRaisesRegex(ValueError, "项目规则"):
            self.call("check", source=self.exercise(), book=pin)
        proof = self.call("check", source=doc, book=pin)
        out = self.finish(
            self.call("submit", source=doc, book=pin, digest=proof["digest"], confirmed=True)["id"]
        )
        self.assertEqual((out["issues"], out["rows"], out["demo"]), (1, 2, False))
        self.assertEqual(out["config"]["book"]["clauses"][1]["line"], 2)
        self.assertEqual(self.op("detail", id=row["id"])["runs"][0]["counts"][1]["failed"], 1)
        with self.assertRaises(ValueError):
            self.op("use", project=self.other, book=pin)

    def test_local_hint_cannot_mutate_or_invent_fields(self):
        d = self.base()
        with (
            patch("server.local_model.status", return_value=dict(available=True, model="test")),
            patch("server.local_model._generate") as gen,
        ):
            gen.return_value = {"校验字段": "虚构的源表", "规则类型": "固定值"}
            self.assertFalse(self.op("advise", **d, ref="P001")["field"])
            gen.return_value = {"校验字段": "合同号", "规则类型": "非空"}
            self.assertTrue(self.op("advise", **d, ref="P001")["match"])
            gen.return_value = {"校验字段": "币种", "规则类型": "枚举"}
            self.assertTrue(self.op("advise", **d, ref="P002")["match"])
            self.assertFalse(self.op("advise", **d, ref="P001")["field"])
            gen.reset_mock()
            self.assertFalse(self.op("advise", **d, ref="P009")["field"])
            self.assertFalse(self.op("advise", **d, ref="P012")["field"])
            gen.assert_not_called()
        self.assertFalse(self.op("list")["items"])
