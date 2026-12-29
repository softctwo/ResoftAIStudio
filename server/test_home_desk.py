"""核对工作台首页拆出后，入口仍渲染原页面且附件分流不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HomeDeskSplitTests(unittest.TestCase):
    def test_main_entry_uses_extracted_home_desk(self):
        text = (ROOT / "src/main.tsx").read_text(encoding="utf-8")
        pages = (ROOT / "src/WorkPages.tsx").read_text(encoding="utf-8")
        self.assertIn("from './WorkPages'", text)
        self.assertIn("<WorkPages", text)
        self.assertIn("from './HomeDesk'", pages)
        self.assertIn("<HomeDesk", pages)
        self.assertNotIn("AI 实施助手", text)
        self.assertLess(len(text.splitlines()), 1400)
        home = (ROOT / "src/HomeDesk.tsx").read_text(encoding="utf-8")
        self.assertIn("export function HomeDesk", home)
        self.assertIn("AI 实施助手", home)
        self.assertIn("项目研判", home)
        self.assertIn("from './homeAttach'", home)
        self.assertFalse((ROOT / "src/homeDesk.ts").exists())
        self.assertTrue((ROOT / "src/homeAttach.ts").exists())

    def test_home_attachments_keep_original_routes(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/home-desk.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
