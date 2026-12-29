"""SQLite 与可选 PostgreSQL 的分页取数和导出。不连接客户库。作者：张彦龙"""

from __future__ import annotations

import csv
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import dbx_connector as cx, sql_dialect as sql


def _profile(path, limit):
    return dict(
        id="bank",
        project="proj-01",
        label="合成快照",
        vendor="合成",
        demo=False,
        orgs=["001"],
        limit=limit,
        links=dict(memory=dict(engine="sqlite", file=str(path), dialect="sqlite")),
        views=[
            dict(
                id="loans",
                layer="source",
                label="贷款明细",
                link="memory",
                schema="",
                table="loans",
                dateFormat="YYYY-MM-DD",
                unit="元",
                columns=["DATA_DATE", "ORG_ID", "BATCH_ID", "LOAN_ID", "LOAN_BAL"],
                scope=dict(day="DATA_DATE", org="ORG_ID", batch="BATCH_ID"),
                fields=dict(key="LOAN_ID", value="LOAN_BAL"),
            )
        ],
    )


class Runtime(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "batch.sqlite3"
        with sqlite3.connect(self.db) as con:
            con.execute(
                "CREATE TABLE loans(DATA_DATE TEXT, ORG_ID TEXT, BATCH_ID TEXT, LOAN_ID TEXT, LOAN_BAL TEXT)"
            )
            con.executemany(
                "INSERT INTO loans VALUES (?,?,?,?,?)",
                [("2026-03-31", "001", "B03", f"L{i:05d}", "1.00") for i in range(2500)],
            )
        self.bounds = dict(day="2026-03-31", orgs=["001"], batch="B03")

    def test_sqlite_pages_beyond_default_preview_and_exports(self):
        profile = _profile(self.db, 3000)
        rows = cx.read(profile, profile["views"][0], self.bounds)
        self.assertEqual(len(rows), 2500)
        out = self.root / "loans.csv"
        written = cx.export_csv(profile, profile["views"][0], self.bounds, out)
        self.assertEqual(written, 2500)
        with out.open(encoding="utf-8") as src:
            self.assertEqual(sum(1 for _ in csv.DictReader(src)), 2500)

    def test_configured_cap_stops_without_partial_conclusion(self):
        profile = _profile(self.db, 1000)
        with self.assertRaisesRegex(ValueError, "超过 1000 行"):
            cx.read(profile, profile["views"][0], self.bounds)
        kept = self.root / "kept.csv"
        kept.write_text("prior\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "超过 1000 行"):
            cx.export_csv(profile, profile["views"][0], self.bounds, kept)
        self.assertEqual(kept.read_text(encoding="utf-8"), "prior\n")

    def test_postgres_pagination_when_local_instance_exists(self):
        psql = shutil.which("psql")
        if not psql or not os.environ.get("PGDATABASE"):
            self.skipTest("本机没有隔离 PostgreSQL，跳过集成核对")
        sql_text = sql.paginate("postgres", "SELECT 1 AS n", 10, 0)
        result = subprocess.run(
            [psql, "-X", "-q", "-t", "-A", "-c", sql_text],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "1")
