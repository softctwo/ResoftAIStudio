"""Prove quality rules cover the original population even when history and the new file agree."""

from copy import deepcopy
import json
from unittest import TestCase
from zipfile import ZipFile

from . import batches, team, test_quality as qa, test_rulebooks as books, test_wire as wire
from . import test_wire_context as ancestor, test_wire_xml as xml, test_quality_population as scope


class QualityWire(TestCase):
    call = qa.Quality.call
    source = qa.Quality.source
    prepare = qa.Quality.prepare
    start = qa.Quality.start
    finish = qa.Quality.finish
    op = books.Workflow.op
    base = books.Workflow.base
    confirmed = books.Workflow.confirmed
    pin = books.Workflow.pin

    def setUp(self):
        books.Workflow.setUp(self)
        self.w = xml.Xml()
        self.w.p = self.project
        self.w.s = self.service

    def pick(self, batch, side="left"):
        sources = self.call("wireChoices")["items"]
        return next(
            d["source"] for d in sources if d["wire"]["run"] == batch["id"] and d["wire"]["side"] == side
        )

    def book(self):
        input_ = dict(
            source=dict(
                kind="paste",
                title="合成账户核对要求",
                text="第一条 账户号必填。\n第二条 账户余额不得为负数。",
            ),
            target=dict(
                kind="manual",
                name="合成账户明细",
                columns=[["ID", "账户号", "CHAR(12)", "Y"], ["AMT", "账户余额", "DECIMAL(18,2)"]],
            ),
        )
        return self.op("submit", **self.confirmed(self.base(input_)))

    def test_published_rule_detects_shared_error_at_its_source_and_retests_same_family(self):
        text = '<F day="20261130"><r ID="A"><AMT>-1.24</AMT></r><r ID="B"><AMT>9.21</AMT></r><N>2</N></F>'
        plan = self.w.plan(
            b="A,-1.24\nB,9.21",
            header="ID,AMT",
            columns=[wire.column("ID", "key"), wire.column("AMT", "money")],
        )
        plan["left"] = self.w.spec(text)
        batch = self.w.execute(plan)
        self.assertEqual(batch["diff"], 0)
        source = self.pick(batch)
        row = self.book()
        pin = self.pin(row)
        pre = self.call("check", source=source, book=pin)
        self.assertFalse(pre["config"]["demo"])
        first = self.finish(
            self.call("submit", source=source, book=pin, digest=pre["digest"], confirmed=True)["id"]
        )
        self.assertEqual((first["issues"], first["rows"]), (1, 2))
        self.assertEqual(first["config"]["book"]["clauses"][1]["line"], 2)
        hit = self.call("rows", id=first["id"])["items"][0]
        proof = self.call("inspect", id=first["id"], hit=hit["id"])["current"]
        self.assertEqual((proof["line"], proof["values"]["AMT"]), (1, "-1.24"))
        self.assertEqual(first["config"]["wire"]["run"], batch["id"])
        with self.call("download", id=first["id"], confirmed=True).stream as handle, ZipFile(handle) as z:
            cfg = json.loads(z.read("plan.json"))["config"]
            self.assertEqual(cfg["wire"]["sha"], batch["sha"])
            self.assertEqual(cfg["wire"]["record"], "/F/r")
            self.assertEqual(cfg["wire"]["unit"], "元")
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.call("check", source=source, book=self.pin(row, "2026-11-29"))
        next_one = self.w.execute(
            parent=batch["id"], left={"id": self.w.doc(text.replace("-1.24", "1.24"))["id"]}
        )
        self.assertEqual(next_one["diff"], 1)
        retest = self.start(self.pick(next_one), parent=first["id"])
        self.assertEqual(retest["issues"], 0)
        self.assertTrue(retest["summary"]["coverage"]["covered"])
        self.assertEqual(retest["summary"]["changes"], {"本轮未检出": 1})
        self.assertEqual(retest["config"]["book"], first["config"]["book"])

    def test_wire_demo_includes_unmatched_repeated_omitted_and_whole_units(self):
        run = self.w.execute(self.w.call("wireDemo")["plan"])
        src = self.pick(run)
        preview = self.call("wirePreview", source=src)
        self.assertEqual(preview["wire"]["omitted"], ["行号"])
        self.assertEqual(preview["wire"]["unit"], "分")
        self.assertTrue(preview["demo"])
        plan = qa.config(qa.rule("enum", "行号", "X"), keys=["机构号", "合同编号"])
        report = self.start(src, plan)
        n = run["summary"]["profiles"]["left"]["rows"]
        self.assertEqual((report["rows"], report["issues"]), (n, n))
        all_rows = self.call("rows", id=report["id"])["items"]
        self.assertEqual(n, len(all_rows))
        row = next(r for r in all_rows if r["line"] == 1)
        self.assertEqual(
            self.call("inspect", id=report["id"], hit=row["id"])["current"]["values"]["余额分"], "10600"
        )
        with self.assertRaisesRegex(ValueError, "项目规则"):
            self.call("check", book=self.pin(self.book()), source=src)

    def test_fixed_byte_file_keeps_original_lines_and_scope(self):
        batch = self.w.execute(self.w.call("wireDemo", fixed=True)["plan"])
        src = self.pick(batch)
        plan = qa.config(qa.rule("required", "借据号"), keys=["机构号", "借据号"])
        plan["population"] = scope.sample(field="报告日", groups=[])
        check = self.call("check", source=src, plan=plan)
        self.assertEqual(check["population"]["total"], 6)
        self.assertEqual(check["config"]["wire"]["method"], "fixed")
        self.assertEqual(self.call("wirePreview", source=src)["sample"]["rows"][0]["line"], 2)
        run = self.finish(
            self.call(
                "submit",
                source=src,
                plan=plan,
                digest=check["digest"],
                confirmed=True,
                populationProof=check["populationProof"],
            )["id"]
        )
        self.assertEqual((run["state"], run["rows"]), ("ready", 6))
        plan["population"]["asOf"] = "2026-12-31"
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.call("check", source=src, plan=plan)

    def test_nested_parent_fields_are_projected_without_crossing_contract_boundaries(self):
        batch = self.w.execute(ancestor.Context.plan(self.w))
        src = self.pick(batch)
        plan = qa.config(qa.rule("enum", "Name", "一部"), keys=["unit", "contract", "id"])
        result = self.start(src, plan)
        self.assertEqual((result["issues"], result["rows"]), (1, 4))
        hit = self.call("rows", id=result["id"])["items"][0]
        proof = self.call("inspect", id=result["id"], hit=hit["id"])["current"]
        self.assertEqual(
            (proof["line"], proof["values"]["unit"], proof["values"]["Name"]), (4, "002", "二部")
        )
        self.assertEqual(result["config"]["wire"]["keys"], ["unit", "contract", "id"])

    def test_cannot_override_the_pinned_parser_project_identity_side_or_fingerprint(self):
        p = self.w.compare(xml.repeated())
        batch = self.w.execute(p)
        src = self.pick(batch)
        self.assertFalse(self.call("wireChoices", project=self.other)["items"])
        for op in ["wirePreview", "wireChoices"]:
            with self.assertRaises(team.Denied):
                self.call(op, self.reader, source=src)
        with self.assertRaises(ValueError):
            self.call("wirePreview", source=src, project=self.other)
        for patch in [
            dict(header=7),
            dict(delimiter=";"),
            dict(wire=None),
            dict(wire=[]),
            dict(wire=src["wire"] | dict(side="right")),
            dict(wire=src["wire"] | dict(sha="x")),
            dict(id=self.pick(batch, "right")["id"]),
            dict(xml=dict(record="/F")),
        ]:
            with self.assertRaises(ValueError):
                self.call("wirePreview", source=src | patch)
        plan = qa.config(qa.rule("required", "num"))
        submit = self.prepare(src, plan)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.call("submit", **(submit | dict(source=self.pick(batch, "right"))))
        path = batches.result(self.service, self.project, batch["id"])
        with path.open("ab") as fp:
            fp.write(b"invalid")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("submit", **submit)

    def test_cannot_substitute_a_flat_file_same_revision_side_or_new_comparison_for_retest(self):
        p = self.w.compare(xml.repeated())
        original = self.w.execute(p)
        source = self.pick(original)
        plan = qa.config(qa.rule("required", "num"))
        first = self.start(source, plan)
        other = self.w.execute(deepcopy(p))
        for replacement in [
            self.source("id,num\nK1,1"),
            source,
            self.pick(original, "right"),
            self.pick(other),
        ]:
            with self.assertRaisesRegex(ValueError, "报文复测"):
                self.call("check", source=replacement, parent=first["id"])
        flat = self.start(self.source("id,num\nK1,1"), plan)
        with self.assertRaisesRegex(ValueError, "报文复测"):
            self.call("check", source=source, parent=flat["id"])

    def test_return_missing_institution_and_resend_from_same_source_stream(self):
        from .test_scope_returns import Returns

        def original(last):
            return xml.repeated(
                item='<r id="K{i}"><asof>20261130</asof><org>{i}</org><amt>1</amt></r>'
            ).replace("<org>2</org>", f"<org>{last}</org>")

        mapping = self.w.plan(
            header="id,asof,org,amt",
            b="K1,20261130,1,1\nK2,20261130,2,1",
            columns=[
                wire.column("id", "key"),
                wire.column("asof", "day"),
                wire.column("org"),
                wire.column("amt", "money"),
            ],
        )
        mapping["left"] = self.w.spec(original("1"))
        run = self.w.execute(mapping)
        plan = scope.plan(groups=[scope.group("org", "1", "2")])
        ticket = Returns.file(self, source=self.pick(run), plan=plan)
        info = Returns.detail(self, ticket)
        self.assertEqual(info["selected"]["stats"]["groups"][0]["missing"], ["2"])
        body = Returns.args(self, info, raw="id,asof,org,amt\nK1,20261130,1,1\nK2,20261130,2,1")
        with self.assertRaisesRegex(ValueError, "重送"):
            self.call("check", **body)
        run2 = self.w.execute(parent=run["id"], left={"id": self.w.doc(original("2"))["id"]})
        revised = body | dict(source=self.pick(run2))
        test = self.finish(Returns.submit(self, revised))
        self.assertEqual((test["state"], test["issues"], test["rows"]), ("ready", 0, 2))
        self.assertEqual(Returns.detail(self, ticket)["verified"], test["id"])

    def test_baseline_correction_requires_other_file_and_matching_side_contract(self):
        batch = self.w.execute(self.w.compare(xml.repeated()))
        first = self.start(self.pick(batch, "right"), qa.config(qa.rule("enum", "num", "5")))
        new = self.w.execute(self.w.compare(xml.repeated(), flat="K1,5\nK2,5"))
        same = self.w.execute(self.w.compare(xml.repeated()))
        with self.assertRaisesRegex(ValueError, "报文复测"):
            self.call("check", source=self.pick(same, "right"), parent=first["id"])
        verified = self.start(self.pick(new, "right"), parent=first["id"])
        self.assertEqual(verified["issues"], 0)
        self.assertEqual(verified["config"]["wire"]["side"], "right")
