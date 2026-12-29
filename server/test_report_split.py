"""核对周报入口拆分后，既有导入路径和合成周报结果保持不变。

作者：张彦龙
"""

import ast
import unittest
from pathlib import Path

from server import progress_report, report, report_blocks, report_docx


ROOT = Path(__file__).resolve().parents[1]


class ReportSplitTests(unittest.TestCase):
    def test_report_keeps_existing_import_surface(self):
        self.assertIs(report.CST, report_docx.CST)
        self.assertIs(report.CJK_FONT, report_docx.CJK_FONT)
        self.assertIs(report._text, report_docx._text)
        self.assertIs(report._docx, report_docx._docx)
        self.assertIs(report._table_block, report_docx._table_block)
        self.assertIs(report.word_package, report_docx.word_package)
        self.assertIs(report._quality_block, report_blocks._quality_block)
        self.assertIs(report._diagnosis_block, report_blocks._diagnosis_block)
        self.assertIs(report._CASE_STEPS, report_blocks._CASE_STEPS)
        self.assertTrue(hasattr(report, "dt"))
        self.assertIs(progress_report.CST, report.CST)
        self.assertIs(progress_report._table_block, report._table_block)

    def test_split_modules_do_not_import_report_entry(self):
        for name in ("server/report_docx.py", "server/report_blocks.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            imported = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    imported.append(node.module)
                elif isinstance(node, ast.Import):
                    imported.extend(alias.name for alias in node.names)
            self.assertNotIn("report", imported)
            self.assertFalse(any(item.endswith(".report") for item in imported))

    def test_synthetic_weekly_report_still_renders_both_formats(self):
        created = int(report.dt.datetime.fromisoformat("2026-12-10T12:00:00+08:00").timestamp())
        result = report.run(
            "weekly",
            {"start": "2026-12-07", "end": "2026-12-13", "owner": "实施小组"},
            {
                "project": "合成演练项目",
                "tasks": [
                    {
                        "id": "T-1",
                        "kind": "detail",
                        "title": "核对合成余额",
                        "agent": "明细比对",
                        "created": created,
                        "status": "done",
                        "summary": "按月末余额核对",
                        "issues": 0,
                        "filename": "detail-1.md",
                        "reviewed": 0,
                        "generated": 0,
                    }
                ],
            },
        )
        self.assertIn("监管报送项目周报", result["content"])
        self.assertIn("合成演练项目", result["content"])
        self.assertIn("核对合成余额", result["content"])
        self.assertTrue(result["docxBase64"])
        self.assertEqual(result["filename"], "weekly-2026-12-13.md")
        self.assertLess(len((ROOT / "server/report.py").read_text(encoding="utf-8").splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
