"""核对 Mapping 字段设计面板拆出后，入口仍渲染原列表且筛选规则不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MappingDesignSplitTests(unittest.TestCase):
    def test_mapping_entry_uses_extracted_design_panel(self):
        text = (ROOT / "src/Mapping.tsx").read_text(encoding="utf-8")
        self.assertIn("from './MappingDesign'", text)
        self.assertIn("<MappingDesign", text)
        self.assertNotIn('className="mp-results"', text)
        self.assertLess(len(text.splitlines()), 1220)
        panel = (ROOT / "src/MappingDesign.tsx").read_text(encoding="utf-8")
        self.assertIn("export function MappingDesign", panel)
        self.assertIn("新增字段", panel)
        self.assertIn("目标字段", panel)
        self.assertIn("from './mappingDesignFilter'", panel)
        self.assertIn("from './MappingInspect'", panel)
        self.assertFalse((ROOT / "src/mappingDesign.ts").exists())
        self.assertTrue((ROOT / "src/mappingDesignFilter.ts").exists())

    def test_design_filters_keep_original_matching_rules(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/mapping-design.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
