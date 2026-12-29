"""核对 P2-1 入口文件行数上限。作者：张彦龙"""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CAPS = {
    "src/main.tsx": 1500,
    "src/Mapping.tsx": 1500,
    "server/report.py": 500,
    "server/mart_query.py": 700,
}


class P2EntrySizeTests(unittest.TestCase):
    def test_entry_files_stay_within_p2_caps(self):
        for name, cap in CAPS.items():
            lines = len((ROOT / name).read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(
                lines,
                cap,
                f"{name} 现为 {lines} 行，超过 P2-1 上限 {cap} 行",
            )


if __name__ == "__main__":
    unittest.main()
