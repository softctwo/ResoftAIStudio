"""核对 Mapping 保存与验证对话框拆出后，入口仍打开原对话框且启用规则不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MappingDialogsSplitTests(unittest.TestCase):
    def test_mapping_entry_uses_extracted_dialogs(self):
        text = (ROOT / "src/Mapping.tsx").read_text(encoding="utf-8")
        self.assertIn("from './MappingDialogs'", text)
        self.assertIn("<MappingDialogs", text)
        self.assertNotIn("确认保存", text)
        self.assertNotIn("每表造数行数", text)
        self.assertLess(len(text.splitlines()), 1100)
        dialogs = (ROOT / "src/MappingDialogs.tsx").read_text(encoding="utf-8")
        self.assertIn("export function MappingDialogs", dialogs)
        self.assertIn("确认保存", dialogs)
        self.assertIn("每表造数行数", dialogs)
        self.assertIn("from './mappingDialogRules'", dialogs)
        self.assertFalse((ROOT / "src/mappingDialogs.ts").exists())
        self.assertTrue((ROOT / "src/mappingDialogRules.ts").exists())

    def test_dialog_guards_keep_original_enable_rules(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/mapping-dialogs.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
