"""核对 Mapping 入口拆分后，工作簿汇总与既有导入路径保持不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MappingSplitTests(unittest.TestCase):
    def test_mapping_entry_reexports_book_helpers(self):
        text = (ROOT / "src/Mapping.tsx").read_text(encoding="utf-8")
        self.assertIn("from './mappingBook'", text)
        self.assertIn("export type { Book } from './mappingBook'", text)
        self.assertIn("export { encodeFile } from './mappingBook'", text)
        self.assertNotIn("export async function encodeFile", text)
        self.assertNotIn("export type Book =", text)
        self.assertLess(len(text.splitlines()), 1600)
        helper = (ROOT / "src/mappingBook.ts").read_text(encoding="utf-8")
        self.assertIn("export function mappingCanonical", helper)
        self.assertIn("export async function encodeFile", helper)

    def test_mapping_book_helpers_keep_synthetic_workbook_behavior(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/mapping-book.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
