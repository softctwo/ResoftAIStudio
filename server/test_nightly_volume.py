"""夜间体量基准的配置、阈值和报告测试。只使用合成小负载。"""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NightlyVolume(unittest.TestCase):
    def run_nightly(self, *extra):
        return subprocess.run(
            [sys.executable, "scripts/nightly-volume.py", *extra],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_smoke_profile_records_rows_time_and_limits(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        report_path = Path(folder.name) / "volume.json"
        proc = self.run_nightly("--profile", "smoke", "--report", str(report_path))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["passed"])
        self.assertEqual([item["name"] for item in report["benches"]], ["dictionary", "quality", "wire"])
        for item in report["benches"]:
            self.assertGreater(item["rows"], 0)
            self.assertGreaterEqual(item["seconds"], 0)
            self.assertGreater(item["limitSeconds"], 0)
            self.assertTrue(item["ok"])
            self.assertLess(item["rows"], 1000000)

    def test_nightly_profile_stays_below_million_rows(self):
        spec = importlib.util.spec_from_file_location("nightly_volume", ROOT / "scripts/nightly-volume.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        nightly = module.PROFILES["nightly"]
        self.assertEqual({item["name"] for item in nightly}, {"dictionary", "quality", "wire"})
        self.assertTrue(all(item["rows"] < 1000000 for item in nightly))
        self.assertTrue(all(item["limit"] > 0 for item in nightly))

    def test_over_limit_marks_the_bench_failed(self):
        spec = importlib.util.spec_from_file_location("nightly_volume", ROOT / "scripts/nightly-volume.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        item = dict(module.PROFILES["smoke"][1])
        item["limit"] = 0
        result = module.run_one(item, 30)
        self.assertEqual(result["exitCode"], 0)
        self.assertFalse(result["ok"])
        self.assertGreater(result["seconds"], 0)

    def test_timeout_and_stderr_are_kept_in_the_report(self):
        spec = importlib.util.spec_from_file_location("nightly_volume", ROOT / "scripts/nightly-volume.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        timed = module.run_one(
            dict(
                name="quality",
                rows=20,
                limit=30,
                command=["-c", "import time; time.sleep(2)"],
            ),
            0.2,
        )
        self.assertTrue(timed["timedOut"])
        self.assertFalse(timed["ok"])
        failed = module.run_one(
            dict(
                name="quality",
                rows=20,
                limit=30,
                command=["-c", "import sys; print('progress'); print('boom', file=sys.stderr); raise SystemExit(1)"],
            ),
            10,
        )
        self.assertEqual(failed["exitCode"], 1)
        self.assertIn("progress", failed["output"])
        self.assertIn("boom", failed["output"])

    def test_workflow_is_optional_and_not_on_pull_requests(self):
        text = (ROOT / ".github/workflows/nightly-volume.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch", text)
        self.assertIn("schedule", text)
        self.assertNotIn("pull_request", text)
        self.assertIn("scripts/nightly-volume.py", text)
        doc = (ROOT / "docs/nightly-volume.md").read_text(encoding="utf-8")
        self.assertIn("字典基准最多支持 100000 个字段", doc)
        self.assertNotIn("百万行字典", doc)
