"""合成台账导出：Excel 超限时给出行数，CSV 压缩包可完整导出。作者：张彦龙。"""

from __future__ import annotations

import csv
import io
import json
import tempfile
import time
import unittest
import zipfile
from uuid import uuid4

from . import issues, workbench


class TestIssueExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = workbench.Workbench(temp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成台账导出")["id"]

    def op(self, op, **data):
        return issues.handle(self.s, dict(project=self.p, op=op, confirmed=True, actor="测试员") | data)

    def seed(self, n):
        now = int(time.time())
        rows = []
        for i in range(n):
            title = f"合成问题{i:05d}"
            content = dict(
                title=title,
                category="数据问题",
                task="",
                owner="测试员",
                priority="中",
                status="待处理",
                due="",
                note="",
                evidence="合成证据",
                retest="",
                actor="测试员",
                history=[
                    dict(
                        time=now,
                        actor="测试员",
                        title=title,
                        category="数据问题",
                        owner="测试员",
                        status="待处理",
                        priority="中",
                        due="",
                        note="",
                        retest="",
                    )
                ],
            )
            rows.append((uuid4().hex, self.p, 1, now, now, json.dumps(content, ensure_ascii=False)))
        with self.s.db() as db:
            db.executemany("INSERT INTO cases VALUES(?,?,?,?,?,?)", rows)

    def download(self, **kw):
        stream = self.op("export", **kw).stream
        with stream:
            return stream.read()

    def test_small_ledger_keeps_excel_and_lists_sheet_rows(self):
        self.seed(3)
        info = self.op("exportInfo", filters={}, expected=3)
        self.assertTrue(info["excelOk"])
        self.assertEqual(info["count"], 3)
        sheets = {row["name"]: row["rows"] for row in info["sheets"]}
        self.assertEqual(sheets["问题台账"], 3)
        self.assertEqual(sheets["处理历史"], 3)
        book = self.download(filters={}, expected=3)
        self.assertTrue(book.startswith(b"PK"))

    def test_twenty_thousand_rows_offer_csv_zip_with_counts(self):
        self.seed(20000)
        info = self.op("exportInfo", filters={}, expected=20000)
        self.assertFalse(info["excelOk"])
        sheets = {row["name"]: row for row in info["sheets"]}
        self.assertEqual(sheets["问题台账"]["rows"], 20000)
        self.assertEqual(sheets["处理历史"]["rows"], 20000)
        self.assertTrue(sheets["问题台账"]["overflow"])
        self.assertTrue(sheets["处理历史"]["overflow"])
        self.assertIn("问题台账 20000 行", info["reason"])
        self.assertIn("处理历史 20000 行", info["reason"])
        self.assertIn("8000", info["reason"])
        self.assertFalse(sheets["来源快照"]["overflow"])
        self.assertFalse(sheets["测试命中"]["overflow"])
        self.assertFalse(sheets["知识与研发"]["overflow"])
        with self.assertRaisesRegex(ValueError, "问题台账 20000 行"):
            self.download(filters={}, expected=20000, format="xlsx")
        with zipfile.ZipFile(io.BytesIO(self.download(filters={}, expected=20000, format="zip"))) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["count"], 20000)
            ledger = list(csv.reader(io.StringIO(archive.read("02_问题台账.csv").decode())))
            history = list(csv.reader(io.StringIO(archive.read("03_处理历史.csv").decode())))
            self.assertEqual(len(ledger) - 1, 20000)
            self.assertEqual(len(history) - 1, 20000)
            titles = {row[2] for row in ledger[1:]}
            self.assertEqual(titles, {f"合成问题{i:05d}" for i in range(20000)})
            names = {entry["name"] for entry in manifest["files"]}
            self.assertEqual(
                names,
                {
                    "01_导出范围.csv",
                    "02_问题台账.csv",
                    "03_处理历史.csv",
                    "04_来源快照.csv",
                    "05_测试命中.csv",
                    "06_知识与研发.csv",
                },
            )

    def test_character_budget_marks_package_once(self):
        now = 1
        evidence = "证" * 4000
        rows = []
        for i in range(1800):
            title = f"长证据{i:04d}"
            content = dict(
                title=title,
                category="数据问题",
                task="",
                owner="测试员",
                priority="中",
                status="待处理",
                due="",
                note="",
                evidence=evidence,
                retest="",
                actor="测试员",
                history=[
                    dict(
                        time=now,
                        actor="测试员",
                        title=title,
                        category="数据问题",
                        owner="测试员",
                        status="待处理",
                        priority="中",
                        due="",
                        note="",
                        retest="",
                    )
                ],
            )
            rows.append((uuid4().hex, self.p, 1, now, now, json.dumps(content, ensure_ascii=False)))
        with self.s.db() as db:
            db.executemany("INSERT INTO cases VALUES(?,?,?,?,?,?)", rows)
        info = self.op("exportInfo", filters={}, expected=1800, actor="测试员")
        self.assertFalse(info["excelOk"])
        sheets = {row["name"]: row for row in info["sheets"]}
        self.assertTrue(sheets["问题台账"]["overflow"])
        self.assertFalse(sheets["来源快照"]["overflow"])
        self.assertFalse(sheets["测试命中"]["overflow"])
        self.assertIn("整包超出 Excel 字符容量", info["reason"])
        self.assertNotIn("来源快照 超出", info["reason"])
