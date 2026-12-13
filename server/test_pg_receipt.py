"""Exercise both matched output and blocked evidence from a synthetic, project-scoped external report."""

from __future__ import annotations
import csv
import io
import json
import unittest
import zipfile
from . import access, materials, operations, pg_receipt, pg_contents, test_extracts


class ReceiptTests(unittest.TestCase):
    setUp = test_extracts.ExtractTests.setUp
    op = test_extracts.ExtractTests.op
    start = test_extracts.ExtractTests.start
    prepare = test_extracts.ExtractTests.prepare
    done = test_extracts.ExtractTests.done

    def package(self, export=True):
        preview = self.op("pgPreview")
        if export:
            self.op("pgPackage", program=preview["program"]).stream.close()
        return preview

    def receipt(self, preview, doc, rows=1, blocked=False):
        return dict(
            format="regpilot.pg.receipt.v1",
            projectKey=pg_receipt.identity(self.p),
            scene="S03",
            version=1,
            program=preview["program"],
            metaTag="",
            workbook=self.op("review")["digest"],
            date="2026-11-30",
            completed="2026-12-12T00:00:00+00:00",
            pgVersion="160016",
            sourceMode="files",
            sources=[dict(file="source_1.csv", sha="d" * 64, rows=rows)],
            projected=rows,
            excluded=0,
            verified=0 if blocked else rows,
            postgresIssues=3 if blocked else 0,
            referenceIssues=3 if blocked else 0,
            findings=dict(
                sourcePositions=3 if blocked else 0,
                relatedKeys=0,
                engineDifferences=0,
                checkItems=3 if blocked else 0,
            ),
            state="blocked" if blocked else "matched",
            hashes={"triage.csv": doc["sha"], "issues.csv": "e" * 64}
            if blocked
            else {"output.csv": doc["sha"]},
        )

    def table(self, rows, triage=False):
        header = (
            pg_contents.TRIAGE
            if triage
            else ["account_id", "org_code", "item_code", "currency", "balance", "as_of"]
        )
        dest = io.StringIO(newline="")
        csv.writer(dest, quoting=csv.QUOTE_ALL).writerows([header, *rows])
        content = dest.getvalue().encode("utf-8-sig")
        return materials.store(
            self.s, self.p, "triage.csv" if triage else "output.csv", len(content), io.BytesIO(content)
        )

    def verify(self, r, doc):
        args = dict(receipt=json.dumps(r), material=doc["id"])
        proof = self.op("pgCheck", **args)
        return proof, args | dict(token=proof["token"], note="联调专网交接")

    def output(self, *rows):
        return self.table(rows or [["0007", "001", "A", "CNY", "-1.23", "2026-11-30"]])

    def blocked(self):
        return self.table(
            [
                ["T_LEDGER", "3", "组合主键", "主键重复", "1", "1", "双方均检出"],
                ["T_LEDGER", "4", "组合主键", "主键重复", "1", "1", "双方均检出"],
                ["T_LEDGER", "5", "balance", "分值不是有效的 18 位以内整数", "1", "1", "双方均检出"],
            ],
            True,
        )

    def test_check_package_before_csv(self):
        doc = self.output()
        r = self.receipt(self.package(), doc)
        proof = self.op("pgCheck", receipt=json.dumps(r), envelopeOnly=True)
        self.assertEqual(proof, dict(existing=False, file="output.csv", sha=doc["sha"]))
        self.assertEqual(self.op("pgList")["items"], [])
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("pgCheck", receipt=json.dumps(r), envelopeOnly=True, project=self.q)
        args = self.verify(r, doc)[1]
        key = self.op("pgRegister", **args)["id"]
        self.assertEqual(
            self.op("pgCheck", receipt=json.dumps(r), envelopeOnly=True), dict(existing=True, id=key)
        )

    def test_exact_local_output_and_immutable_project_link(self):
        src = self.op("demo")["input"]
        local = self.start(**self.prepare(src))
        doc = local["output"]
        preview = self.package()
        receipt = self.receipt(preview, doc, 12)
        receipt["sources"][0]["sha"] = src["sha"]
        proof, args = self.verify(receipt, doc)
        self.assertEqual(proof["summary"]["status"], "同源一致")
        self.assertEqual(proof["summary"]["local"]["id"], local["id"])
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("pgRegister", **args, confirmed=False)
        record = self.op("pgRegister", **args)
        self.assertFalse(record["existing"])
        self.assertEqual(self.op("pgRegister", **args)["id"], record["id"])
        self.assertEqual(len(self.op("pgList")["items"]), 1)
        self.assertEqual(self.op("pgList", project=self.q)["items"], [])
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("pgDetail", project=self.q, id=record["id"])
        with self.op("pgReview", id=record["id"]).stream as s, zipfile.ZipFile(s) as z:
            self.assertEqual(set(z.namelist()), {"receipt.json", "回执核对.xlsx", "SHA256SUMS"})
            self.assertEqual(json.loads(z.read("receipt.json")), receipt)

    def test_blocked_links_existing_by_same_input_and_sorted_line_reasons(self):
        src = self.op("demo", invalid=True)["input"]
        local = self.start("blocked", **self.prepare(src))
        doc = self.blocked()
        r = self.receipt(self.package(), doc, 13, True)
        r["sources"][0]["sha"] = src["sha"]
        p, args = self.verify(r, doc)
        self.assertEqual((p["summary"]["status"], len(p["groups"])), ("同源一致", 2))
        key = self.op("pgRegister", **args)["id"]
        links = self.op("pgDetail", id=key)["groups"]
        self.assertTrue(all(g["ticket"]["reused"] for g in links))
        self.assertEqual({g["ticket"]["id"] for g in links}, {c["id"] for c in local["tickets"]})
        attempt = self.op("pgIssue", id=key, positions=[0, 1], owner="乙", category="实施问题")
        self.assertEqual(attempt["created"], 0)
        self.assertEqual(len(operations.cases(self.s, self.p)), 2)
        with self.op("pgReview", id=key).stream as s, zipfile.ZipFile(s) as z:
            self.assertIn("triage.csv", z.namelist())

    def test_unmatched_copy_cannot_claim_source_verification_and_tickets_are_unique(self):
        doc = self.blocked()
        r = self.receipt(self.package(False), doc, 13, True)
        p, args = self.verify(r, doc)
        self.assertIsNone(p["summary"]["issuer"])
        self.assertEqual(p["summary"]["status"], "仅核对附件")
        key = self.op("pgRegister", **args)["id"]
        owner = dict(id=key, owner="乙", category="产品问题")
        first = self.op("pgIssue", positions=[0, 1], **owner)
        self.assertEqual(first["created"], 2)
        self.assertEqual(self.op("pgIssue", positions=[0, 1], **owner)["created"], 0)
        for bad in [[0, 0], [2], [-1], [False], []]:
            with self.assertRaisesRegex(ValueError, "组"):
                self.op("pgIssue", positions=bad, **owner)
        cases = operations.case_list(self.s, dict(project=self.p, channel="pg"))
        self.assertEqual(cases["total"], 2)
        self.assertTrue(all(item["pgRef"]["id"] == key for item in cases["items"]))
        with self.assertRaisesRegex(ValueError, "使用|保留"):
            materials.drop(self.s, self.p, doc["id"])
        with self.assertRaisesRegex(ValueError, "有权"):
            self.op("pgReview", confirmed=False, id=key)

    def test_weekly_and_dossier_use_registration_cutoff_and_latest_proof(self):
        from unittest.mock import patch
        from . import dossier_sources, progress_report, report

        def item():
            with self.s.db() as db:
                found = [v for v in dossier_sources.inventory(db, self.p).values() if v["kind"] == "pg"]
                self.assertEqual(len(found), 1)
                self.assertEqual(dossier_sources.check_files(self.s, db, self.p, found), 1)
                return found[0]

        doc = self.output()
        project = self.package()
        r = self.receipt(project, doc)
        with patch("server.pg_registry.time.time", return_value=1796572800):
            self.op("pgRegister", **self.verify(r, doc)[1])
        first = item()
        self.assertFalse(first["blocks"])
        self.assertTrue(first["warnings"])
        src = self.op("demo", invalid=True)["input"]
        triage = self.blocked()
        r = self.receipt(project, triage, 13, True)
        r["sources"][0]["sha"] = src["sha"]
        with patch("server.pg_registry.time.time", return_value=1797177600):
            self.op("pgRegister", **self.verify(r, triage)[1])
        later = item()
        self.assertTrue(later["blocks"])
        self.assertTrue(later["sample"])
        self.assertEqual(first["key"], later["key"])
        self.assertNotEqual(first["digest"], later["digest"])
        with self.s.db() as db:
            self.assertTrue(materials.is_exercise(db, self.p, triage["sha"]))
            self.assertFalse(materials.is_exercise(db, self.q, triage["sha"]))
        ctx = dict(project="回执测试", tasks=[], activity=progress_report.events(self.s, self.p))
        early = report.run("weekly", dict(start="2026-12-07", end="2026-12-13"), ctx)
        late = report.run("weekly", dict(start="2026-12-14", end="2026-12-20"), ctx)
        self.assertEqual(early["reportStats"]["pgReturns"], 1)
        self.assertEqual(early["reportStats"]["pgAttachmentOnly"], 1)
        self.assertEqual(early["reportStats"]["pgExercises"], 0)
        self.assertEqual(late["reportStats"]["pgExercises"], 1)
        self.assertEqual(late["reportStats"]["pgReturns"], 0)
        self.assertNotIn("联调专网交接", early["content"])
        self.assertNotIn(doc["sha"], early["content"])

    def test_date_mismatch_is_explained(self):
        src = self.op("demo")["input"]
        self.start(**self.prepare(src))
        doc = self.output()
        r = self.receipt(self.package(), doc)
        r["date"] = "2026-12-01"
        r["sources"][0]["sha"] = src["sha"]
        info = self.verify(r, doc)[0]["summary"]
        self.assertEqual(info["status"], "仅核对附件")
        self.assertIn("2026-11-30", info["gap"])

    def test_same_source_but_different_result_triggers_followup(self):
        src = self.op("demo")["input"]
        output = self.output()
        r = self.receipt(self.package(), output)
        r["sources"][0].update(sha=src["sha"], rows=12)
        r["excluded"] = 11
        _, args = self.verify(r, output)
        self.start(**self.prepare(src))
        with self.assertRaisesRegex(ValueError, "核验依据"):
            self.op("pgRegister", **args)
        proof, args = self.verify(r, output)
        self.assertEqual(proof["summary"]["status"], "同源不符")
        self.assertEqual(proof["groups"][0]["reason"], "同源结果不一致")

    def test_output_file_real_structure_and_content_rechecks(self):
        package = self.package()
        normal = ["001", "01", "A", "CNY", "0", "2026-11-30"]
        for rows, msg in [
            ([normal, normal], "重复"),
            ([normal[:3] + ["abcd", *normal[4:]]], "长度"),
            ([normal[:-1] + [""]], "主键为空"),
            ([normal[:-1] + ["2025-02-29"]], "日期时间"),
        ]:
            doc = self.output(*rows)
            with self.assertRaisesRegex(ValueError, msg):
                self.verify(self.receipt(package, doc, len(rows)), doc)
        good = self.output()
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.verify(self.receipt(package, good), self.blocked())
        with self.assertRaisesRegex(ValueError, "实际行数"):
            self.verify(self.receipt(package, good, 2), good)

    def test_envelope_and_scope_fail_closed(self):
        doc = self.output()
        r = self.receipt(self.package(), doc)
        for change in [
            dict(format="v9"),
            dict(projectKey="0" * 64),
            dict(workbook="a" * 64),
            dict(program="a" * 64),
            dict(more="x"),
            dict(completed="2026-10-01"),
            dict(state="ok"),
            dict(verified=True),
            dict(referenceIssues=1),
            dict(sources=[]),
            dict(excluded=10),
            dict(sources=[dict(file="X", rows=1, sha="1" * 64)]),
        ]:
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                self.verify(r | change, doc)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("pgCheck", material=doc["id"], receipt='{"state":"blocked",' + json.dumps(r)[1:])
        self.assertEqual(access.action("/api/extract", dict(op="pgRegister"))[0], "batch")
        self.assertEqual(access.action("/api/extract", dict(op="pgIssue"))[0], "issue")
        self.assertEqual(access.action("/api/extract", dict(op="pgReview"))[0], "internal")
