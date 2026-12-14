"""Disambiguate optional and prohibited values, including exception-only apparent fixes."""

from __future__ import annotations
import base64
from itertools import product
import unittest

from . import (
    data_enhanced,
    diagnosis_patterns,
    quality_core,
    quality_pairing,
    quality_plan,
    rule_blank_lab,
    rule_conditions as cond,
    rule_decisions,
    rule_exclusions,
    rule_model,
    rule_scope,
    team,
    test_govern as gov,
    test_quality as qa,
    test_rulebooks as rb,
    test_rule_compound as rc,
)

BLANK = qa.rule("blank", "F", message="应留空")
WHEN = qa.rule("blank_when", "F", "S=01|02&T=A!X=Y", message="条件禁填")
NEED = qa.rule("required_when", "F", "S=01|03&T=A!Z=Y", id="M2", message="必须有值")
HEAD = ["F", "S", "T", "X", "Z"]
LAB = dict(source=dict(kind="demo", example="blank"), target=dict(kind="demo", example="blank"))


class Phrases(unittest.TestCase):
    infer = rb.Parser.infer

    def test_negative_sense_and_true_mandates(self):
        for word in [
            "禁填",
            "应当置空",
            "必须为空",
            "应为空值",
            "必须留空",
            "不得填报",
            "不允许填写",
            "禁止取值",
            "不得有值",
        ]:
            with self.subTest(word=word):
                [r] = self.infer("第一条 贷款余额" + word + "。")["rules"]
                self.assertEqual(
                    (r["field"], r["check"], r["arg"], r["skipBlank"]), ("AMT", "blank", "", False)
                )
        for word in ["不应为空", "不得为空", "不能为空", "不可为空", "不允许为空", "必须填写", "须有值"]:
            with self.subTest(word=word):
                [r] = self.infer("合同号" + word)["rules"]
                self.assertEqual(r["check"], "required")

    def test_ambiguous_language_does_not_turn_into_a_prohibition(self):
        for phrase in [
            "合同号可不填",
            "合同号不必填报",
            "合同号无需填报",
            "合同号不适用",
            "合同号允许为空",
            "合同号应为空或按合同填报",
            "合同号不得填报0",
            "合同号必须为空，另有规定除外",
            "合同号原则上留空",
            "合同号为“空”",
            "合同号禁止填写其他字符",
            "若币种为 C NY 时，合同号必须留空",
            "当币种为ＣＮＹ时合同号不得填报",
            "当状态为“01”时合同号可不填报",
            "当状态为“01”时合同号不得填报，否则必须填写",
            "当状态为“01”或“02”时，合同号不得填写；另依特别规定",
            "合同号不得为空或填写0",
            "当币种为“ CNY”时合同号必须为空",
            "当币种为“CNY”且状态为在途时，合同号应为空",
        ]:
            with self.subTest(text=phrase):
                hints = self.infer(phrase)
                self.assertFalse(hints["rules"])
                self.assertTrue(hints["alerts"])

    def test_complete_clauses_and_quoted_conditions(self):
        for text, arg in [
            ("当状态为01时，逾期天数不得填报。", "STATUS=01"),
            ("若状态为“02”时，则逾期天数应为空。", "STATUS=02"),
            (rc.TEXT.replace("必填", "必须为空"), rc.EXPR),
        ]:
            [r] = self.infer(text, rc.EXTRA)["rules"]
            self.assertEqual(
                (r["field"], r["check"], r["arg"], r["skipBlank"]), ("LATE", "blank_when", arg, False)
            )
        a = rule_scope.build(None, "example", LAB)
        for ref, expected in [("P005", "blank_when"), ("P006", "required_if"), ("P007", "blank")]:
            result = rule_model.advise(a, dict(ref=ref))
            self.assertEqual((result["check"], result["match"], result["method"]), (expected, True, "text"))
        self.assertEqual(rule_model.advise(a, dict(ref="P008"))["method"], "manual")

    def test_neighboring_exception_stays_on_hold(self):
        result = rule_scope.build(
            None,
            "example",
            dict(
                source=dict(
                    kind="paste", title="合成条款", text="第一条 逾期天数必须留空；但另有规定的除外。"
                ),
                target=rc.TARGET,
            ),
        )
        self.assertFalse(result["items"][0]["hints"]["rules"])
        self.assertIn("相邻", result["items"][0]["hints"]["alerts"][0])


class Scope(unittest.TestCase):
    def test_exact_input_and_descriptions(self):
        for rule in (BLANK, WHEN):
            test = data_enhanced.validate_rules([rule])[0]
            for value in ("", "0", " ", "　", "\t", "\u200b", "NULL", "空", "∅", "0.00", "-", "a"):
                rec = dict(F=value, S="01", T="A", X="N")
                self.assertEqual(test(0, rec)[0], value == "")
                self.assertEqual(cond.explain(rule, rec)["failed"], value != "")
        for x, t, s, expected in [
            ("Y", "A", "02", cond.EXEMPT),
            (" Y", "A", "02", cond.UNKNOWN),
            ("N", "B", "02", cond.OUT),
            ("N", "A", "2", cond.OUT),
            ("", "B", "02", cond.OUT),
            ("N", "A", "", cond.UNKNOWN),
            ("N", "A", "02", cond.APPLIES),
        ]:
            rec = dict(S=s, T=t, X=x, F="0")
            note = cond.explain(WHEN, rec)
            self.assertEqual(
                (note["scope"], note["failed"]), (expected, True if expected == cond.APPLIES else None)
            )
            self.assertEqual(note["target"], "字符 0")

    def test_conflict_rejected_on_both_admission_paths(self):
        for check, arg in [
            ("required", ""),
            ("required_if", "S=02"),
            ("required_when", NEED["arg"]),
            ("enum", "01|02"),
            ("is", "01"),
            ("money", ""),
            ("date", ""),
            ("range", "0|5"),
            ("number_lt", "T"),
            ("sum", "S|T"),
            ("decimal", "16|2"),
        ]:
            pair = [WHEN, NEED | dict(check=check, arg=arg)]
            for fn in [lambda: quality_core.normalize(pair, HEAD), lambda: rule_decisions.conflicts(pair)]:
                with (
                    self.subTest(check=check),
                    self.assertRaisesRegex(ValueError, "禁填与.*冲突.*A01 和 M2.*S=0[12]"),
                ):
                    fn()
        for r in [WHEN, BLANK]:
            with self.assertRaisesRegex(ValueError, "跳过空值"):
                quality_core.normalize([r | dict(skipBlank=True)], HEAD)
        with self.assertRaisesRegex(ValueError, "不应填写参数"):
            quality_core.normalize([BLANK | dict(arg="0")], HEAD)

    def test_disjoint_conditions_and_optional_formats(self):
        for r in [
            NEED | dict(arg="T=B"),
            NEED | dict(arg="X=Y"),
            NEED | dict(check="required_if", arg="S=03"),
            NEED | dict(arg="T=A!S=01|02"),
            NEED | dict(check="enum", arg="0|1", skipBlank=True),
        ]:
            rule_decisions.conflicts(quality_core.normalize([r, WHEN], HEAD))
        rule_decisions.conflicts(
            quality_core.normalize([BLANK, qa.rule("enum", "F", "CNY|USD", id="E", skipBlank=True)], HEAD)
        )
        with self.assertRaisesRegex(ValueError, "全部允许值"):
            rule_decisions.conflicts([WHEN, qa.rule("is", "X", "Y", id="X")])
        with self.assertRaisesRegex(ValueError, "不在本版"):
            rule_decisions.conflicts([WHEN, qa.rule("enum", "S", "01|03", id="S")])

    def test_intersections_agree_with_independent_enumeration(self):
        choices = [
            "S=0",
            "S=1|2",
            "S=0&T=0",
            "S=0|1!X=0",
            "X=0!S=0&T=0",
            "T=1|2!X=0&Z=1",
            "S=1!X=1&Z=0",
            "Z=0!T=1",
            "S=1!X=0",
            "T=0!X=1",
            "T=2!S=2|1",
        ]
        for domain in [("0", "1"), ("0", "1", "2"), ("1",)]:
            domains = {name: set(domain) for name in "STXZ"}
            universe = [dict(zip("STXZ", row, strict=True)) for row in product(domain, repeat=4)]
            for left, right in product(choices, repeat=2):
                a, b = WHEN | dict(arg=left), NEED | dict(arg=right)
                f, g = cond.condition(a), cond.condition(b)
                expected = any(f(r) == g(r) == cond.APPLIES for r in universe)
                witness = rule_exclusions.overlap(a, b, domains)
                self.assertEqual(witness is not None, expected, (a, b, domain))
                if witness is not None:
                    sample = dict.fromkeys(domains, domain[0]) | witness
                    self.assertEqual((f(sample), g(sample)), (cond.APPLIES, cond.APPLIES))
        self.assertEqual(rule_exclusions.overlap(WHEN, NEED, {})["X"], "非{Y}")

    def test_excel_and_wire_renaming_preserve_exception_and_no_skip(self):
        rules = quality_core.normalize([BLANK | dict(id="A02"), WHEN], HEAD)
        with quality_plan.xlsx(rules).stream as file:
            encoded = base64.b64encode(file.read()).decode()
        self.assertEqual(quality_plan.parse_excel(encoded, HEAD), rules)
        names = quality_pairing.Names(
            dict(
                wire=dict(columns=[dict(left=f, right="IF_" + f, kind="match") for f in HEAD]),
                units=dict(left="元", right="元"),
                keys=[],
                value={},
            )
        )
        self.assertEqual(names.rule(WHEN), WHEN | dict(field="IF_F", arg="IF_S=01|02&IF_T=A!IF_X=Y"))


class Publishing(unittest.TestCase):
    setUp = rb.Workflow.setUp
    op = rb.Workflow.op
    base = rb.Workflow.base
    confirmed = rb.Workflow.confirmed
    resolve = rb.Workflow.resolve
    pin = rb.Workflow.pin
    finish = rb.Workflow.finish
    call = rb.Workflow.call
    source = rb.Workflow.source
    close = qa.Quality.close

    def test_linked_reviews_integrity_raw_values_and_real_retest(self):
        proposal = self.base(LAB)
        draft = self.op("submit", self.maker, **self.confirmed(proposal))
        with self.assertRaises(team.Denied):
            self.resolve("approve", draft, self.maker)
        row = self.resolve("approve", draft, self.signer)
        self.assertEqual((row["nrules"], row["ncases"], row["demo"]), (8, 42, True))
        pin = self.pin(row)
        version = self.op("use", book=pin)
        self.assertEqual(version["book"]["example"], "blank")
        self.assertEqual(version["book"]["manual"], ["P008"])
        plan = version["plan"]
        rid = next(r["id"] for r in plan["rules"] if r["check"] == "blank_when")
        past = ""
        original = set()
        for stage, n in enumerate((6, 0, 0), 1):
            data = self.call("demo", example="blank", stage=stage)
            payload = dict(source=data["preview"]["source"], plan=plan, confirmed=True)
            payload.update(dict(parent=past) if past else dict(book=pin))
            stamp = self.call("check", **payload)["digest"]
            run = self.finish(self.call("submit", digest=stamp, **payload)["id"])
            self.assertEqual(
                (run["state"], run["issues"], run["config"]["demo"]), ("ready", n, True), run["step"]
            )
            summary = run["summary"]
            self.assertEqual(run["config"]["book"]["digest"], pin["digest"])
            past = run["id"]
            ids = {ticket["id"] for ticket in run["tickets"]}
            if stage == 1:
                original = ids
                self.assertEqual(len(ids), 4)
                self.assertEqual(summary["conditions"][0]["unknown"], 1)
                rows = self.call("rows", id=past, rule=rid)["items"]
                self.assertEqual({r["actual"] for r in rows}, {"0", " ", "ORG04"})
                for hit in rows:
                    sample = self.call("inspect", id=past, hit=hit["id"])["current"]
                    self.assertTrue(sample["decision"]["failed"])
                with self.service.db() as db:
                    cases = list(diagnosis_patterns.source(db, self.project))
                self.assertEqual(sum(diagnosis_patterns.classify(v)[0] == "禁填字段带值" for v in cases), 2)
            if stage == 2:
                self.assertFalse(summary["coverage"]["covered"])
                self.assertEqual(summary["coverage"]["conditional"], 2)
                for line, status in [(2, cond.OUT), (3, cond.EXEMPT)]:
                    with self.assertRaises(ValueError):
                        self.call("inspect", id=past, condition=rid, line=line, project=self.other)
                    evidence = self.call("inspect", id=past, condition=rid, line=line)
                    self.assertTrue(evidence["held"])
                    self.assertEqual(evidence["current"]["decision"]["scope"], status)
                    self.assertIsNone(evidence["current"]["decision"]["failed"])
                    self.assertTrue(evidence["previous"]["decision"]["failed"])
                with self.assertRaisesRegex(ValueError, "历史异常"):
                    self.close(run)
            if stage == 3:
                self.assertTrue(summary["coverage"]["covered"])
                self.assertEqual(self.close(run)["changed"], 4)
            self.assertEqual(ids, original)

    def test_no_mix_and_no_rule_inversion_on_publication(self):
        with self.assertRaisesRegex(ValueError, "配套"):
            self.op("analyze", input=LAB | dict(target=dict(kind="demo")))
        with self.assertRaisesRegex(ValueError, "合成"):
            self.op(
                "analyze",
                input=dict(
                    source=dict(kind="paste", title="粘贴", text=rule_blank_lab.TEXT), target=rc.TARGET
                ),
            )
        good = self.base(LAB)
        bad = good["plan"]["items"][5]["rules"][0]
        bad["arg"] = "客户类别=02"
        with self.assertRaisesRegex(ValueError, "客户类别=02"):
            self.op("preview", **good)
        blocked = self.op("preview", traceConflicts=True, **good)
        self.assertEqual(list(blocked), ["conflict"])
        self.assertEqual(blocked["conflict"]["target"], "机构识别码")
        self.assertIn("客户类别=02", blocked["conflict"]["scope"])
        self.assertIn(bad["id"], blocked["conflict"]["rules"])
        with self.assertRaisesRegex(ValueError, "客户类别=02"):
            self.op("submit", traceConflicts=True, confirmed=True, proof="no", **good)
        self.assertFalse(self.op("list")["items"])
        version = self.pin(self.op("submit", **self.confirmed(self.base(LAB))))
        extra = self.source(rule_blank_lab.sample(1).decode("utf-8-sig") + "\n")
        with self.assertRaisesRegex(ValueError, "合成发文"):
            self.call("check", book=version, source=extra)
        with self.assertRaisesRegex(ValueError, "演练"):
            self.call("demo", stage=True, example="blank")


class Resolution(unittest.TestCase):
    setUp = qa.Quality.setUp
    start = qa.Quality.start
    prepare = qa.Quality.prepare
    call = qa.Quality.call
    source = qa.Quality.source
    finish = qa.Quality.finish
    close = qa.Quality.close
    dispatch = gov.Governance.dispatch
    open = gov.Governance.open
    sync = gov.Governance.sync
    task = gov.Governance.task
    reply = gov.Governance.reply
    sign = gov.Governance.sign

    def test_prohibited_advice_guard_and_recurrence(self):
        raw = "id,机构号,S,T,X,F\n001,01,01,A,N,0\n002,01,02,A,N,\n"
        first, [order] = self.open(raw, qa.config(WHEN))
        self.assertIn(
            "检查不适用字段为何带值", [a["title"] for a in self.task(first, order)["advice"]["steps"]]
        )
        self.reply(first, order)
        gap = self.start(raw.replace("N,0", "Y,0"), parent=first["id"])
        self.assertFalse(self.sync(gap)["chain"])
        proof = self.task(gap, order)["proof"]
        self.assertFalse(proof["eligible"])
        self.assertEqual(proof["examples"][0]["condition"], cond.EXEMPT)
        with self.assertRaises(ValueError):
            self.sign(gap, order)
        fixed = self.start(raw.replace("N,0", "N,"), parent=gap["id"])
        self.assertTrue(self.sync(fixed)["chain"])
        self.assertEqual(self.sign(fixed, order)["status"], "已核验")
        self.assertEqual(self.close(fixed)["changed"], 1)
        again = self.start(raw, parent=fixed["id"])
        self.assertEqual(again["summary"]["changes"], {"复发": 1})
        self.assertEqual(first["tickets"][0]["id"], again["tickets"][0]["id"])


class PolicyLink(unittest.TestCase):
    def test_mapping_warning_targets_payload_only(self):
        from . import policy_enhanced

        payload = dict(
            mapping="source,target,type,transform,required\nsource_id,identifier,TEXT,COPY,Y\nsource_typ,business_type,TEXT,COPY,Y",
            dictionary="field,label,type,nullable\nsource_id,机构编码,TEXT,否\nsource_typ,业务类型,TEXT,否",
        )
        for text in (
            "机构编码不得填报。",
            "当业务类型为“A”时，机构编码应为空。",
            "当业务类型为“A”时机构编码必须留空。",
        ):
            with self.subTest(text=text):
                result = policy_enhanced.run("policy", dict(document=text, **payload))
                self.assertEqual(
                    [v["target"] for v in result["warnings"] if v["code"] == "blank_conflict"], ["identifier"]
                )
                self.assertEqual(
                    [v["target"] for v in result["impact"] if "禁填" in v["constraints"]], ["identifier"]
                )
        for text in ["机构编码可不填报。", "机构编码不应为空。", "机构编码字段不得填报0。"]:
            result = policy_enhanced.run("policy", dict(document=text, **payload))
            self.assertNotIn("禁填", result["clauses"][0]["constraints"])
            self.assertNotIn("blank_conflict", [v["code"] for v in result["warnings"]])
