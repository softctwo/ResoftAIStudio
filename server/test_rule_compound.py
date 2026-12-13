"""Quoted code lists, shared scope decisions, exceptions and auditable rechecks."""

import base64
import csv
import io
import unittest
import zipfile

from . import (
    quality_core,
    quality_plan,
    rule_conditions as state,
    rule_decisions,
    rule_examples,
    test_rulebooks as rb,
    test_quality as qa,
    test_batches as bt,
)

TEXT = "当状态为“01”或“02”且业务类型为“A”时，逾期天数必填，核销标志为“Y”除外。"
EXPR = "STATUS=01|02&TYPE=A!WO=Y"
LABELS = dict(ID="合同号", STATUS="状态", TYPE="业务类型", WO="核销标志", LATE="逾期天数")
EXTRA = [dict(field=k, name=LABELS[k]) for k in ("TYPE", "WO")]
FIELDS = list(LABELS)
RULE = qa.rule("required_when", "LATE", EXPR, message="核实逾期天数")
PLAN = qa.config(RULE, keys=["ID"])
HEADER = ",".join(FIELDS) + "\n"
FIRST = HEADER + "001,01,A,N,\n002,02,A,N,8\n003,02,B,,\n004,02,A,Y,"
EXEMPT = FIRST.replace("001,01,A,N,", "001,01,A,Y,")
REPAIRED = FIRST.replace("001,01,A,N,", "001,01,A,N,7")
TARGET = dict(
    kind="manual",
    name="测试贷款接口",
    columns=[[k, v, "CHAR(10)", "Y" if k == "ID" else "N"] for k, v in LABELS.items()],
)


class Language(unittest.TestCase):
    infer = rb.Parser.infer

    def test_phrase_requires_explicit_codes(self):
        for text in (TEXT, TEXT.replace("且", "并且").replace("或", "、").replace("当", "若")):
            result = self.infer(text, EXTRA)
            [r] = result["rules"]
            self.assertEqual(
                (r["check"], r["field"], r["arg"], r["skipBlank"]), ("required_when", "LATE", EXPR, False)
            )
            self.assertTrue(any("例外" in a for a in result["alerts"]))
        for old, new in [
            ("“02”", "未结清"),
            ("01", "０１"),
            ("01", "0 1"),
            ("且", "或"),
            ("Y", "Y "),
            ("业务类型", "特殊业务"),
            ("Y", "核销"),
            ("除外", "参考"),
            ("02", "01"),
        ]:
            with self.subTest(new=new):
                result = self.infer(TEXT.replace(old, new), EXTRA)
                self.assertFalse(result["rules"])
                self.assertTrue(result["alerts"])

    def test_ambiguous_or_unsupported_terms_do_not_compile(self):
        for arg in (
            "",
            "STATUS=",
            "TYPE=A&TYPE=B",
            "TYPE=A!TYPE=B",
            "LATE=A",
            "TYPE=A!!WO=Y",
            "WO=Y!",
            "TYPE=A||B",
            "TYPE=A|A",
            "WO=Y!missing=1",
            "TYPE= A",
            "TYPE=A OR B",
            "TYPE=A&B=1&C=1&D=1&E=1",
            "TYPE=A!B=1&C=1&D=1",
            "STATUS=" + "|".join(map(str, range(13))),
            "TYPE=A;SELECT",
            "TYPE=A|()",
            "TYPE=A*",
        ):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                quality_core.normalize([RULE | dict(arg=arg)], FIELDS + list("BCDE"))
        with self.assertRaises(ValueError):
            quality_core.normalize([RULE | dict(skipBlank=True)], FIELDS)

    def test_outside_unknown_and_exception_precedence(self):
        f = state.condition(RULE | dict(arg=EXPR + "&OK=1|2"))
        for status, kind, wo, ok, expected in [
            ("01", "A", "Y", "2", state.EXEMPT),
            ("02", "A", "N", "", state.APPLIES),
            ("02", "A", "Y", "", state.UNKNOWN),
            ("", "B", "", "", state.OUT),
            ("01", "A", "", "0", state.APPLIES),
            ("01", "A", " Y", "1", state.UNKNOWN),
            ("01", "A", "Y", "\u200b", state.UNKNOWN),
            ("1", "A", "Y", "1", state.OUT),
            ("", "A", "Y", "1", state.UNKNOWN),
            ("01", "a", "Y", "1", state.OUT),
        ]:
            self.assertEqual(f(dict(STATUS=status, TYPE=kind, WO=wo, OK=ok)), expected)

    def test_rule_xlsx_and_executable_fixtures(self):
        plan = quality_core.normalize([RULE], FIELDS)
        with quality_plan.xlsx(plan).stream as f:
            encoded = base64.b64encode(f.read()).decode()
        self.assertEqual(quality_plan.parse_excel(encoded, FIELDS), plan)
        suite = rule_examples.suite(plan, {})
        self.assertEqual((suite["total"], suite["failed"]), (10, 0))
        self.assertEqual({x["actual"] for x in suite["items"][0]["cases"]}, {"通过", "命中", "跳过"})

    def test_dont_publish_impossible_domains(self):
        for f, k, v, err in [
            ("STATUS", "enum", "00|01", "02"),
            ("WO", "is", "Y", "无法触发"),
            ("WO", "is", "N", "Y"),
        ]:
            with self.assertRaisesRegex(ValueError, err):
                rule_decisions.conflicts(quality_core.normalize([RULE, qa.rule(k, f, v, id="A02")], FIELDS))
        rule_decisions.conflicts(
            quality_core.normalize([RULE, qa.rule("enum", "WO", "Y|N", id="A02")], FIELDS)
        )


class Publication(unittest.TestCase):
    setUp = rb.Workflow.setUp
    base = rb.Workflow.base
    op = rb.Workflow.op
    confirmed = rb.Workflow.confirmed
    pin = rb.Workflow.pin
    source = qa.Quality.source
    call = qa.Quality.call
    finish = qa.Quality.finish

    def test_notice_to_executed_rule(self):
        body = self.base(
            dict(source=dict(kind="paste", title="试行条款 X", text="第一条 " + TEXT), target=TARGET)
        )
        proof = self.op("preview", **body)
        self.assertTrue(any("未配置枚举" in s for s in proof["alerts"]))
        self.assertFalse(proof["pending"])
        book = self.op("submit", **self.confirmed(body))
        pin = self.pin(book)
        plan = self.op("use", book=pin)["plan"]
        self.assertEqual(plan["rules"][0]["arg"], EXPR)
        args = dict(source=self.source(FIRST), book=pin, plan=plan, confirmed=True)
        check = self.call("check", **args)
        r = self.finish(self.call("submit", digest=check["digest"], **args)["id"])
        self.assertEqual((r["issues"], r["summary"]["conditions"][0]["exempt"]), (1, 1))
        self.assertEqual(r["config"]["book"]["digest"], book["digest"])


class Evidence(unittest.TestCase):
    setUp = qa.Quality.setUp
    start = qa.Quality.start
    call = qa.Quality.call
    finish = qa.Quality.finish
    source = qa.Quality.source
    prepare = qa.Quality.prepare
    close = qa.Quality.close

    def test_row_audit_proof_and_denominator(self):
        extra = "\n".join(f"C{i},02,A,Y," for i in range(12))
        a = self.start(REPAIRED + "\n" + extra + "\nK,02,A,,", PLAN)
        summary = a["summary"]
        [s] = summary["conditions"]
        self.assertEqual(
            [s[k] for k in ("triggered", "inactive", "unknown", "exempt", "holds")], [2, 1, 1, 13, 0]
        )
        self.assertEqual(s["exclusions"], list(range(5, 13)))
        self.assertEqual(summary["counts"], [dict(id="A01", checked=2, skipped=15, failed=0)])
        line = self.call("inspect", id=a["id"], line=17, condition="A01")
        self.assertEqual(
            (line["held"], line["condition"], line["current"]["values"]["ID"]), (False, state.EXEMPT, "C11")
        )
        with self.assertRaises(ValueError):
            self.call("inspect", id=a["id"], line=4, condition="A01")
        with self.call("download", id=a["id"], confirmed=True).stream as stream, zipfile.ZipFile(stream) as z:
            for label, n, last in [(state.UNKNOWN, 1, 18), (state.EXEMPT, 13, 17)]:
                rows = list(csv.reader(io.StringIO(z.read(label + ".csv").decode("utf-8-sig"))))
                self.assertEqual((len(rows), rows[-1]), (n + 1, ["A01", str(last), label]))
                self.assertNotIn("C11", str(rows))

    def test_exemption_does_not_clear_past_failures(self):
        a = self.start(FIRST, PLAN)
        b = self.start(EXEMPT, parent=a["id"])
        self.assertEqual(b["summary"]["changes"], {state.EXEMPT: 1})
        c = self.start(EXEMPT, parent=b["id"])
        self.assertEqual(c["summary"]["conditions"][0]["pending"], [dict(line=2, reason=state.EXEMPT)])
        with self.assertRaisesRegex(ValueError, "历史异常"):
            self.close(c)
        d = self.start(REPAIRED, parent=c["id"])
        self.assertEqual(self.close(d), {"changed": 1})


class Batch(unittest.TestCase):
    setUp = bt.BatchTests.setUp
    call = bt.BatchTests.call
    done = bt.BatchTests.done
    upload = bt.BatchTests.upload
    source = bt.BatchTests.source
    config = bt.BatchTests.config
    start = bt.BatchTests.start
    again = bt.BatchTests.again
    items = bt.BatchTests.items
    archive = bt.BatchTests.archive
    confirm = bt.BatchTests.confirm

    def test_exemption_in_batch_and_evidence(self):
        header = "key,amt,state,kind,wo,days"
        rule = bt.rule("required_when", "state=01|02&kind=A!wo=Y", "days")
        a = "A01,15,01,A,N,\nA02,20,02,A,N,3\nA03,0,01,A,Y,"
        b = a.replace("01,A,N,", "01,A,Y,")
        fixed = a.replace("01,A,N,", "01,A,N,7")
        first = self.start(self.config(a, fixed, header, rules=[rule]))
        second = self.again(first, b, header)
        self.assertEqual(second["summary"]["changes"], {"条件待核": 1})
        self.assertEqual(second["summary"]["conditions"][0]["reasons"], {state.EXEMPT: 1})
        args = dict(view="conditions", rule=rule["id"], kind="exempt")
        self.assertEqual([v["line"] for v in self.items(second, **args)], [2, 4])
        self.assertEqual(self.items(second, q="a03", **args)[0]["key"], ["A03"])
        with self.assertRaisesRegex(ValueError, "不可批量"):
            self.confirm(second, "close")
        archive = self.archive(second, "internal", confirmed=True)
        self.assertIn("A03", archive["底稿/符合例外.csv"].decode("utf-8-sig"))
        third = self.again(second, fixed, header)
        self.assertEqual(self.items(third, **args)[0]["line"], 4)
        ready = self.confirm(third, "close")
        self.assertEqual([c["label"] for c in ready["checks"] if c["status"] != "ok"], ["材料独立性"])
        reviewed = self.confirm(
            ready, allowException=True, exception="合成演练材料，源、目标样例均为预期结果，已核对"
        )
        self.assertEqual(reviewed["reviewed"], "附说明签收")
        self.assertNotIn("底稿/符合例外.csv", self.archive(reviewed, note="两侧为演练材料"))
