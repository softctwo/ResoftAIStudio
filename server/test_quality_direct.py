"""First delivery: no old file yet, validate original messages without a synthetic baseline."""

import json
from unittest import TestCase
from zipfile import ZipFile

from . import team, test_quality as qa, test_quality_wire as wire, test_wire_xml as xml
from . import test_quality_population as scope, test_scope_returns as returns, wire_sample


class Direct(TestCase):
    setUp = wire.QualityWire.setUp
    call = qa.Quality.call
    source = qa.Quality.source
    prepare = qa.Quality.prepare
    start = qa.Quality.start
    finish = qa.Quality.finish
    op = wire.QualityWire.op
    base = wire.QualityWire.base
    confirmed = wire.QualityWire.confirmed
    book = wire.QualityWire.book
    pin = wire.QualityWire.pin

    def pick(self, spec, date="2026-11-30"):
        return self.call("singlePreview", source=spec | dict(single=dict(date=date)))["sample"]["source"]

    def message(self, records, **opts):
        return self.w.spec(
            '<F day="20261130">\n'
            + "\n".join(f'<r ID="{k}"><AMT>{v}</AMT></r>' for k, v in records)
            + f"\n<N>{len(records)}</N></F>",
            **opts,
        )

    def test_rulebook_before_history_and_index_on_both_revisions(self):
        src = self.pick(self.message([("A", "-1.24"), ("B", "8.12")]))
        book = self.pin(self.book())
        review = self.call("check", source=src, book=book)
        self.assertEqual(review["singleReport"]["rows"], 2)
        self.assertEqual(review["singleReport"]["controls"]["count"]["value"], "2")
        first = self.finish(
            self.call("submit", book=book, source=src, digest=review["digest"], confirmed=True)["id"]
        )
        self.assertEqual((first["rows"], first["issues"]), (2, 1), first["step"])
        self.assertEqual(first["summary"]["singleReport"], review["singleReport"])
        hit = self.call("rows", id=first["id"])["items"][0]
        detail = self.call("inspect", id=first["id"], hit=hit["id"])["current"]
        reader = self.call("inspect", self.reader, id=first["id"], hit=hit["id"], showOriginal=True)[
            "current"
        ]
        self.assertEqual(reader["values"], detail["values"])
        self.assertNotIn("original", reader)
        self.assertEqual(detail["original"]["start"], 2)
        self.assertEqual(detail["original"]["fields"][1]["path"], "/F/r/AMT")
        self.assertNotIn("value", detail["original"]["fields"][1])
        self.assertEqual(detail["values"]["AMT"], "-1.24")
        src2 = self.pick(self.message([("B", "8.12"), ("A", "1.24")]))
        second = self.start(src2, parent=first["id"])
        self.assertEqual(second["issues"], 0)
        self.assertEqual(second["config"]["book"], first["config"]["book"])
        hit = self.call("rows", id=second["id"])["items"][0]
        proof = self.call("inspect", id=second["id"], hit=hit["id"])
        for k, n, value in [("previous", 1, "-1.24"), ("current", 2, "1.24")]:
            self.assertEqual(proof[k]["line"], n)
            self.assertEqual(proof[k]["original"]["start"], n + 1)
            self.assertEqual(proof[k]["values"]["AMT"], value)
        with self.service.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM batch_runs WHERE project=?", (self.project,)).fetchone()[0],
                0,
            )
        with self.call("download", id=second["id"], confirmed=True).stream as handle, ZipFile(handle) as z:
            plan = json.loads(z.read("plan.json"))
            self.assertEqual(plan["config"]["source"]["xml"]["paths"], ["/F/r/@ID", "/F/r/AMT"])
            self.assertEqual(plan["summary"]["singleReport"]["controls"]["day"]["value"], "20261130")

    def test_file_tail_checked_beyond_preview_and_pinned_day(self):
        plan = qa.config(qa.rule("required", "num"))
        for data, reason in [
            (xml.repeated(11, count="10"), "声明"),
            (xml.repeated(11, header='day="20261129"'), "报告日"),
        ]:
            src = self.pick(self.w.spec(data))
            with self.assertRaisesRegex(ValueError, reason):
                self.call("check", source=src, plan=plan)
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.pick(self.w.spec(xml.repeated()), "2026-02-29")
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.call(
                "check",
                source=self.pick(self.message([("A", "-5"), ("B", "9")])),
                book=self.pin(self.book(), "2026-11-29"),
            )

    def test_fixed_padding_evidence_and_layout_drift(self):
        spec = self.w.call("wireDemo", fixed=True)["plan"]["left"]
        src = self.pick(spec)
        plan = qa.config(qa.rule("enum", "客户类型", "小微"), keys=["机构号", "借据号"])
        run = self.start(src, plan)
        self.assertEqual((run["rows"], run["issues"]), (6, 1))
        self.assertEqual([c["rows"] for c in run["summary"]["singleReport"]["controls"]], [6, 6])
        hit = self.call("rows", id=run["id"])["items"][0]
        proof = self.call("inspect", id=run["id"], hit=hit["id"])["current"]
        field = proof["original"]["fields"][2]
        self.assertEqual(
            (proof["line"], field["start"], field["end"], field["raw"]), (6, 12, 21, "一般企业  ")
        )
        self.assertEqual(proof["values"]["客户类型"], "一般企业")
        with self.call("download", id=run["id"], confirmed=True).stream as handle, ZipFile(handle) as z:
            self.assertIsNone(z.testzip())
        src["fixed"]["fields"][2]["pad"] = "keep"
        with self.assertRaisesRegex(ValueError, "单份报文复测"):
            self.call("check", source=src, parent=run["id"])
        fail = wire_sample.fixed_sample(1).replace(b"T20261130000006", b"T20261130000009")
        altered = self.w.upload(fail, "invalid.dat")
        with self.assertRaisesRegex(ValueError, "笔"):
            self.call(
                "check", source=spec | dict(id=altered["id"], single=dict(date="2026-11-30")), plan=plan
            )

    def test_custom_separator_never_assumes_a_header_or_scales_money(self):
        spec = self.w.call("wireDemo")["plan"]["left"]
        src = self.pick(spec)
        run = self.start(src, qa.config(qa.rule("enum", "行号", "x"), keys=["机构号", "合同编号"]))
        self.assertEqual(run["rows"], run["issues"])
        self.assertTrue(run["config"]["demo"])
        row = next(r for r in self.call("rows", id=run["id"])["items"] if r["line"] == 1)
        proof = self.call("inspect", id=run["id"], hit=row["id"])["current"]
        self.assertEqual(proof["values"]["余额分"], "10600")
        self.assertNotIn("original", proof)
        with self.call("download", id=run["id"], confirmed=True).stream as handle, ZipFile(handle) as z:
            self.assertIsNone(z.testzip())

    def test_inherited_branch_codes_missing_scope_and_recheck(self):
        def data(last):
            return self.pick(
                self.w.spec(
                    '<F day="20261130">\n<u org="01">\n<r id="A"><amt>5</amt></r>\n</u>\n'
                    + f'<u org="{last}">\n<r id="A"><amt>-1</amt></r>\n</u>\n<N>2</N></F>',
                    record="/F/u/r",
                    inherit=["/F/u/@org"],
                )
            )

        plan = qa.config(qa.rule("nonnegative"), keys=["org", "id"]) | dict(
            population=scope.sample(field="", asOf="", groups=[scope.group("org", "01", "02")])
        )
        ticket = returns.Returns.file(self, source=data("01"), plan=plan)
        info = returns.Returns.detail(self, ticket)
        body = returns.Returns.args(self, info) | dict(source=data("02"))
        run = self.finish(returns.Returns.submit(self, body))
        self.assertEqual((run["state"], run["issues"]), ("ready", 1), run["step"])
        self.assertEqual(run["summary"]["singleReport"]["rows"], 2)
        hit = self.call("rows", id=run["id"])["items"][0]
        proof = self.call("inspect", id=run["id"], hit=hit["id"])["current"]
        self.assertEqual(proof["values"]["org"], "02")
        self.assertEqual(proof["original"]["start"], 6)
        self.assertEqual(proof["original"]["fields"][-1]["line"], 5)

    def test_preview_submission_scope_and_parser_binding(self):
        raw = self.w.spec(xml.repeated())
        src = self.pick(raw)
        with self.assertRaises(team.Denied):
            self.call("singlePreview", self.reader, source=src)
        for arg in [
            dict(project=self.other),
            dict(source=raw),
            dict(source=src | dict(single=[])),
            dict(source=src | dict(wire={})),
        ]:
            with self.assertRaises(ValueError):
                self.call("singlePreview", **(dict(source=src) | arg))
        plan = qa.config(qa.rule("nonnegative", "num"))
        checked = self.prepare(src, plan)
        replacement = self.pick(self.w.spec(xml.repeated(3)))
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.call("submit", **(checked | dict(source=replacement)))
        run = self.start(src, plan)
        flat = self.source("id,num\nK1,1\nK2,2\n")
        for s in [
            flat,
            self.pick(self.w.spec(xml.repeated(3), count="")),
            self.pick(flat | dict(method="table")),
        ]:
            with self.assertRaisesRegex(ValueError, "单份报文复测"):
                self.call("check", parent=run["id"], source=s)
        run2 = self.start(flat, plan)
        with self.assertRaisesRegex(ValueError, "单份报文复测"):
            self.call("check", parent=run2["id"], source=src)
