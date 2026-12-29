"""核对 Mapping 字段配置面板拆出后，入口仍渲染原面板且编辑补丁不变。

作者：张彦龙
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class MappingInspectSplitTests(unittest.TestCase):
    def test_mapping_entry_uses_extracted_inspector(self):
        text = (ROOT / "src/Mapping.tsx").read_text(encoding="utf-8")
        design = (ROOT / "src/MappingDesign.tsx").read_text(encoding="utf-8")
        self.assertIn("from './MappingDesign'", text)
        self.assertIn("<MappingDesign", text)
        self.assertIn("from './MappingInspect'", design)
        self.assertIn("<MappingInspect", design)
        self.assertNotIn("function inspectorPanel", text)
        self.assertLess(len(text.splitlines()), 1220)
        panel = (ROOT / "src/MappingInspect.tsx").read_text(encoding="utf-8")
        self.assertIn("export function MappingInspect", panel)
        self.assertIn("字段配置", panel)
        self.assertIn("取数建议", panel)
        self.assertIn("from './mappingInspectEdits'", panel)
        self.assertFalse((ROOT / "src/mappingInspect.ts").exists())
        self.assertTrue((ROOT / "src/mappingInspectEdits.ts").exists())

    def test_inspector_patches_keep_original_edit_behavior(self):
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "--test", "scripts/mapping-inspect.test.mjs"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
