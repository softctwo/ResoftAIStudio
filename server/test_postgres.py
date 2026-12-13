"""The PG package is tied to an authorized project, exact workbook, dictionary set and portable inputs."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from . import access, etl_pg_runner, etl_pgsql, mapping_store, test_extracts


class PackageTests(unittest.TestCase):
    setUp = test_extracts.ExtractTests.setUp
    op = test_extracts.ExtractTests.op

    def test_binding_and_project_scope(self):
        self.assertEqual(access.action("/api/extract", {"op": "pgPackage"})[0], "internal")
        self.assertEqual(access.action("/api/extract", {"op": "pgPreview"})[0], "read")
        preview = self.op("pgPreview")
        self.assertEqual(preview["keys"], ["account_id", "as_of"])
        self.assertEqual(len(preview["views"]), 1)
        self.assertEqual(self.op("pgPreview")["program"], preview["program"])
        with self.assertRaisesRegex(ValueError, "暂不能"):
            self.op("pgPreview", scene="S02")
        for body in [dict(confirmed=False), dict(scene="S01"), dict(date="2026-11-29")]:
            with self.assertRaisesRegex(ValueError, "授权"):
                self.op("pgPackage", program=preview["program"], **body)
        mapping_store.save(self.s, self.q, test_extracts.example(), 0, "首版")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.op("pgPackage", project=self.q, program=preview["program"])

    def test_complete_manifest_no_source_rows_and_tamper_detection(self):
        review = self.op("pgPreview", scene="S01")
        self.assertEqual(len(review["periodRows"]), 1)
        with (
            self.op("pgPackage", program=review["program"], scene="S01").stream as stream,
            zipfile.ZipFile(stream) as z,
        ):
            self.assertEqual(len(z.read("templates/source_1.csv").decode("utf-8-sig").splitlines()), 1)
            self.assertIn("cust_id", z.read("templates/source_2.csv").decode("utf-8-sig"))
            for row in z.read("SHA256SUMS").decode().splitlines():
                digest, filename = row.split("  ")
                self.assertEqual(digest, hashlib.sha256(z.read(filename)).hexdigest())
            for script in review["scripts"]:
                self.assertEqual(script["text"], z.read("sql/" + script["file"]).decode())
            with zipfile.ZipFile(io.BytesIO(z.read("contract.xlsx"))) as workbook:
                self.assertIn(review["views"][0], workbook.read("xl/worksheets/sheet2.xml").decode())
            with tempfile.TemporaryDirectory() as tmp:
                pwd = Path(tmp)
                z.extractall(pwd)
                run = pwd / "scratch"
                run.mkdir()
                meta, config = etl_pg_runner.verify(pwd, run)
                self.assertEqual(meta["program"], review["program"])
                d = etl_pg_runner.compile_design(config, "2024-02-29")
                self.assertEqual(next(f.constant for f in d.plan.fields if f.op == "PERIOD"), "20240229")
                (pwd / "sql/03_transform.sql").write_text("differing review text")
                with self.assertRaisesRegex(ValueError, "摘要"):
                    etl_pg_runner.verify(pwd, run)
                (pwd / "manifest.json").write_text(json.dumps(meta | dict(version=7)))
                with self.assertRaisesRegex(ValueError, "清单"):
                    etl_pg_runner.verify(pwd, run)

    def test_date_filters_use_closed_grammar_and_no_raw_interpolation(self):
        sample = test_extracts.example()
        sample["sheets"][2]["rows"][3][3] = (
            r"biz_date=:day8 AND report_day=:date AND class IN ('can''t','A\B')"
        )
        mapping_store.save(self.s, self.p, sample, 1, "过滤")
        d = self.op("pgPreview", version=2)
        parts = {s["file"]: s["text"] for s in d["scripts"]}
        projection = parts["03_transform.sql"]
        self.assertIn("to_char(p.report_day, 'YYYYMMDD')", projection)
        self.assertIn("to_char(p.report_day, 'YYYY-MM-DD')", projection)
        self.assertIn("'can''t'", projection)
        self.assertNotIn("A\\B", projection)
        self.assertNotIn("T_LEDGER", projection)
        self.assertNotIn("20261130", projection)
        self.assertTrue(parts["run.psql"].endswith("ROLLBACK;\n"))
        self.assertIn("REPEATABLE READ READ ONLY", parts["views.psql"])
        self.assertNotIn("SELECT *", parts["views.psql"])

    def test_text_copy_escape_sequences_and_quoted_literals(self):
        self.assertEqual(etl_pg_runner.encode(""), r"\N")
        self.assertEqual(etl_pg_runner.encode("\\N\t\n\\.a\r"), r"\\N\t\n\\.a\r")
        self.assertEqual(etl_pgsql.literal("L'œuvre"), "'L''œuvre'")
        self.assertNotIn("\n", etl_pgsql.literal("a\nb"))
        self.assertNotIn("\\", etl_pgsql.literal("\\t"))
        with self.assertRaises(ValueError):
            etl_pgsql.literal("\x00")
        with self.assertRaisesRegex(ValueError, "名称"):
            etl_pgsql._identifier("bad name")

    def test_explicit_period_constant_does_not_move_with_report_day(self):
        sample = test_extracts.example()
        sample["sheets"][3]["rows"][27][6] = "20251231"
        mapping_store.save(self.s, self.p, sample, 1, "固定日期")
        d = self.op("pgPreview", version=2, scene="S01")
        self.assertEqual(d["periodRows"], [])
        self.assertIn("20251231", next(v["text"] for v in d["scripts"] if v["file"] == "03_transform.sql"))
