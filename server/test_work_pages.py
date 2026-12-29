"""核对工作台主区页面拆出后，入口仍挂载原页面且保活规则不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class WorkPagesSplitTests(unittest.TestCase):
    def test_main_entry_uses_extracted_work_pages(self):
        text = (ROOT / "src/main.tsx").read_text(encoding="utf-8")
        self.assertIn("from './WorkPages'", text)
        self.assertIn("<WorkPages", text)
        self.assertNotIn("<HomeDesk", text)
        self.assertNotIn("page === '任务中心'", text)
        self.assertLess(len(text.splitlines()), 1400)
        pages = (ROOT / "src/WorkPages.tsx").read_text(encoding="utf-8")
        self.assertIn("export function WorkPages", pages)
        self.assertIn("<HomeDesk", pages)
        self.assertIn("任务中心", pages)
        self.assertIn("全部智能体", pages)
        self.assertIn("hidden={page !== 'ETL 开发'}", pages)
        self.assertFalse((ROOT / "src/workPages.ts").exists())

    def test_work_pages_keep_original_mounts(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/work-pages.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
