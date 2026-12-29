"""核对工作台入口拆出导航配置后，页面顺序与导入路径保持不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MainSplitTests(unittest.TestCase):
    def test_main_entry_imports_navigation_config(self):
        text = (ROOT / "src/main.tsx").read_text(encoding="utf-8")
        self.assertIn("from './nav'", text)
        self.assertIn("extraNav", text)
        self.assertIn("navIcons", text)
        self.assertIn("pages", text)
        self.assertNotIn("const pages = [", text)
        self.assertNotIn("const navIcons = [", text)
        self.assertNotIn("navIcons.push(", text)
        helper = (ROOT / "src/nav.ts").read_text(encoding="utf-8")
        self.assertIn("export const pages", helper)
        self.assertIn("export const navIcons", helper)
        self.assertIn("export const extraNav", helper)

    def test_navigation_config_keeps_sidebar_order(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/nav.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
