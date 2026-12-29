"""目标库作业导出、方言转换和复核限制。全部使用合成数据。作者：张彦龙"""

import csv
import io
import sqlite3
import tempfile
import unittest
import zipfile
from decimal import Decimal

from . import access, book_reviews, compose_practice, etl_design, etl_dialect as dialect, etl_jobs, extracts, mapping_store, materials
from . import test_extracts, workbench
from .test_job_wait import await_job


class JobTests(unittest.TestCase):
    setUp = test_extracts.ExtractTests.setUp
    op = test_extracts.ExtractTests.op

    def test_preview_cites_mapping_rows_and_blocks_incomplete_scene(self):
        preview = self.op("jobPreview", dialect="oracle", scene="S03")
        self.assertEqual(preview["dialect"], "oracle")
        self.assertEqual(preview["keys"], ["account_id", "as_of"])
        text = "\n".join(item["text"] for item in preview["scripts"])
        self.assertIn("字段映射 第", text)
        self.assertIn("口径来源", text)
        self.assertIn("V1", text)
        self.assertTrue(all(item["ok"] for item in preview["checks"].values()))
        with self.assertRaisesRegex(ValueError, "第"):
            self.op("jobPreview", dialect="mysql", scene="S02")

    def test_dialect_literals_and_conversions(self):
        for name in dialect.DIALECTS:
            self.assertIn("''", dialect.literal(name, "a'b") or "")
            quoted = dialect.quote_ident(name, "acct_no")
            self.assertTrue(quoted.startswith(("`", '"')))
            cents = dialect.cents(name, "src.amt")
            date = dialect.date8(name, "src.day")
            self.assertTrue("100" in cents or "0.01" in cents)
            self.assertTrue(
                "DATE" in date.upper()
                or "STR_TO_DATE" in date
                or "SUBSTR" in date
                or "UNIX_TIMESTAMP" in date
            )
        self.assertEqual(dialect.cents("sqlite", "'125050'").count("100"), 2)
        with sqlite3.connect(":memory:") as db:
            large = db.execute("SELECT " + dialect.cents("sqlite", "'9007199254740993'")).fetchone()[0]
            self.assertEqual(large, "90071992547409.93")
            for raw in ("12-34", "--1", "-"):
                self.assertIsNone(db.execute("SELECT " + dialect.cents("sqlite", repr(raw))).fetchone()[0])
            self.assertEqual(db.execute("SELECT " + dialect.cents("sqlite", "'-125050'")).fetchone()[0], "-1250.50")
        self.assertIn("REGEXP_LIKE", dialect.date8("oracle", "d"))
        self.assertIn("DEFAULT NULL ON CONVERSION ERROR", dialect.date8("oracle", "d"))
        self.assertIn("REGEXP", dialect.date8("mysql", "d"))
        self.assertIn("DECIMAL(20,2)", dialect.cents("mysql", "d"))
        upper = type("F", (), {"op": "UPPER", "constant": None, "row": 1})()
        self.assertEqual(dialect.project("sqlite", upper, "s.x", "", False, "2026-11-30"), "UPPER(s.x)")

    def test_sqlite_job_matches_extract_by_business_key(self):
        preview = self.op("jobPreview", dialect="sqlite", scene="S03")
        demo = self.op("demo")
        with self.s.db() as db:
            item = materials.get(db, self.p, demo["input"]["id"])
            stored = (self.s.root / self.p / "inputs" / item["sha"]).read_text(encoding="utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(stored)))
        book = etl_jobs.etl_design.Workbook.load(self.s, self.p, dict(version=1, date="2026-11-30"))
        _, job, _, _ = etl_jobs.build(book, "S03", "sqlite")
        projected = etl_jobs.replay_sqlite(job, {"T_LEDGER": rows, "t_ledger": rows})
        run = extracts.handle(
            self.s,
            dict(
                op="submit",
                project=self.p,
                actor="实施人员",
                date="2026-11-30",
                version=1,
                scene="S03",
                confirmed=True,
                bindings=[dict(key="t_ledger", source=dict(id=demo["input"]["id"]))],
                digest=self.op("review")["digest"],
            ),
        )
        detail = await_job(lambda: self.op("detail", id=run["id"]), extracts.ACTIVE)
        self.assertEqual(detail["state"], "ready", detail.get("step"))
        output = detail["output"]
        with self.s.db() as db:
            item = materials.get(db, self.p, output["id"])
            text = (self.s.root / self.p / "inputs" / item["sha"]).read_text(encoding="utf-8-sig")
        expected = {
            (row["account_id"], row["as_of"]): row for row in csv.DictReader(io.StringIO(text))
        }
        self.assertEqual(set(projected), set(expected))
        for key, row in expected.items():
            got = projected[key]
            self.assertEqual(got["account_id"], row["account_id"])
            self.assertEqual(got["balance"], f"{Decimal(row['balance']):.2f}")
            self.assertEqual(got["as_of"], row["as_of"])
        self.assertEqual(preview["program"], self.op("jobPreview", dialect="sqlite", scene="S03")["program"])
        book = etl_jobs.etl_design.Workbook.load(self.s, self.p, dict(version=1, date="2026-11-30"))
        _, job, files, _ = etl_jobs.build(book, "S01", "sqlite")
        self.assertIn('CAST(\'20261130\' AS INTEGER) AS "as_of"', files["job.sql"])
        projected = etl_jobs.replay_sqlite(
            job,
            {
                "T_CUST": [
                    dict(
                        CUST_ID="C01",
                        CUST_NAME=" 合成客户 ",
                        ID_TYPE="A",
                        ID_NO="ID01",
                        ORG_ID="001",
                        OPEN_DATE="20240102",
                        PHONE=None,
                        CAP_FEN="125050",
                        CCY="cny",
                        IND_CODE="A01",
                        ADDRESS=" 合成地址 ",
                        RISK_LEVEL="L1",
                    )
                ],
                "T_ADDR": [dict(CUST_ID="C01", MOBILE="SYN-MOBILE")],
            },
        )
        row = projected[("C01", "20261130")]
        self.assertEqual(row["cust_name"], "合成客户")
        self.assertEqual(row["id_type"], "01")
        self.assertEqual(row["phone"], "SYN-MOBILE")
        self.assertEqual(row["reg_capital"], "1250.50")
        self.assertEqual(row["currency"], "CNY")
        self.assertEqual(row["open_date"], "2024-01-02")

    def test_package_requires_preview_and_review(self):
        self.assertEqual(access.action("/api/extract", {"op": "jobPackage"})[0], "internal")
        preview = self.op("jobPreview", dialect="mysql", scene="S01")
        text = preview["scripts"][0]["text"]
        self.assertIn("LEFT JOIN", text)
        self.assertIn("s.`CUST_ID` = j1.`CUST_ID`", text)
        self.assertNotIn("s.`cust_id`", text)
        oracle = self.op("jobPreview", dialect="oracle", scene="S01")
        self.assertIn('s."CUST_ID" = j1."CUST_ID"', oracle["scripts"][0]["text"])
        postgres = self.op("jobPreview", dialect="postgres", scene="S03")
        self.assertIn("OPEN p_rows FOR", postgres["scripts"][1]["text"])
        for name, token in (
            ("db2", '"CUST_ID"'),
            ("gauss", '"CUST_ID"'),
            ("dameng", '"CUST_ID"'),
            ("hive", "`CUST_ID`"),
        ):
            other = self.op("jobPreview", dialect=name, scene="S01")
            self.assertEqual(other["dialect"], name)
            self.assertIn(token, other["scripts"][0]["text"])
        preview = self.op("jobPreview", dialect="mysql", scene="S01")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.op("jobPackage", dialect="mysql", scene="S01", confirmed=True, program="nope")
        packed = self.op("jobPackage", dialect="mysql", scene="S01", confirmed=True, program=preview["program"])
        with packed.stream, zipfile.ZipFile(packed.stream) as archive:
            names = set(archive.namelist())
            self.assertTrue({"README.md", "job.sql", "procedure.sql", "contract.csv", "manifest.json"} <= names)
            self.assertIn("映射行", archive.read("contract.csv").decode())
            self.assertIn("字段映射 第", archive.read("job.sql").decode())
            self.assertNotIn("acct_no,branch_no", archive.read("job.sql").decode())

    def test_team_unreviewed_version_can_preview_but_not_download(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        service = workbench.Workbench(temp.name)
        self.addCleanup(service.workers.shutdown)
        project = service.new_project("复核作业组")["id"]
        mapping_store.save(service, project, test_extracts.example(), 0, "首版")
        with service.db() as db:
            db.execute("INSERT OR REPLACE INTO team_settings VALUES('team','1')")
            db.execute(
                "UPDATE mapping_reviews SET state=?, author=? WHERE project=? AND version=?",
                (book_reviews.PENDING, "实施甲", project, 1),
            )
        preview = etl_jobs.handle(
            service, project, dict(version=1, date="2026-11-30", scene="S03", dialect="postgres"), "jobPreview"
        )
        self.assertIn("待复核", preview["reviewNote"])
        with self.assertRaisesRegex(ValueError, "待复核"):
            etl_jobs.handle(
                service,
                project,
                dict(
                    version=1,
                    date="2026-11-30",
                    scene="S03",
                    dialect="postgres",
                    confirmed=True,
                    program=preview["program"],
                ),
                "jobPackage",
            )
        with service.db() as db:
            db.execute(
                "UPDATE mapping_reviews SET state=?, reviewer=?, reviewed=1 WHERE project=? AND version=?",
                (book_reviews.APPROVED, "复核乙", project, 1),
            )
        packed = etl_jobs.handle(
            service,
            project,
            dict(
                version=1,
                date="2026-11-30",
                scene="S03",
                dialect="postgres",
                confirmed=True,
                program=preview["program"],
            ),
            "jobPackage",
        )
        with packed.stream:
            self.assertTrue(packed.stream.read(2) == b"PK")

    def test_composition_and_filter_follow_mapping_plan(self):
        book = etl_design.Workbook(compose_practice.workbook(), 1, compose_practice.DAY)
        with self.assertRaisesRegex(ValueError, "PostgreSQL"):
            etl_jobs.build(book, compose_practice.ID, "mysql")
        data = test_extracts.example()
        data["sheets"][2]["rows"][3][3] = "branch_no = '001'"
        filtered = etl_design.Workbook(data, 1, "2026-11-30")
        _, _, files, _ = etl_jobs.build(filtered, "S03", "oracle")
        self.assertIn('WHERE s."branch_no" = \'001\'', files["job.sql"])
        _, _, mysql, _ = etl_jobs.build(filtered, "S03", "mysql")
        self.assertIn("WHERE s.`branch_no` = '001'", mysql["job.sql"])
        self.assertTrue(etl_jobs.check_sql("sqlite", "SELECT '(' AS note, 'DELETE FROM t' AS hint;")["ok"])
        data = test_extracts.example()
        for row in data["sheets"][3]["rows"]:
            if row[0] == "S01" and row[1] == "T01-F02":
                row[2] = row[3] = row[4] = ""
                row[5] = "常量"
                row[6] = "("
                break
        constant = etl_design.Workbook(data, 1, "2026-11-30")
        _, _, files, meta = etl_jobs.build(constant, "S01", "sqlite")
        self.assertIn("'(' AS \"cust_name\"", files["job.sql"])
        self.assertTrue(meta["checks"]["job.sql"]["ok"])
        for row in data["sheets"][3]["rows"]:
            if row[0] == "S01" and row[1] == "T01-F02":
                row[6] = "DELETE FROM t -- ("
                break
        risky = etl_design.Workbook(data, 1, "2026-11-30")
        _, _, files, meta = etl_jobs.build(risky, "S01", "mysql")
        self.assertIn("'DELETE FROM t -- (' AS `cust_name`", files["job.sql"])
        self.assertTrue(meta["checks"]["job.sql"]["ok"])
