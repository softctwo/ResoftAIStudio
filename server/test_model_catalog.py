"""内置模型清单字段完整，且不把权重文件放进仓库。"""

import unittest
from pathlib import Path

from server.model_catalog import CATALOG, find, items

ROOT = Path(__file__).resolve().parents[1]


class CatalogTest(unittest.TestCase):
    def test_three_cpu_llms_within_4b(self):
        llms = items("llm")
        self.assertGreaterEqual(len(llms), 3)
        for item in llms:
            self.assertTrue(item["params"].endswith("B"))
            size = float(item["params"][:-1])
            self.assertLessEqual(size, 4)
            self.assertEqual(item["license"], "Apache-2.0")
            self.assertTrue(item["redistribute"])
            self.assertEqual(len(item["sha256"]), 64)
            self.assertTrue(item["purpose"])
            self.assertGreater(item["ram_mb"], 0)

    def test_funasr_and_offline_tts_are_listed(self):
        asr = find("funasr-paraformer-zh-small")
        tts = find("sherpa-vits-zh-chaowen")
        self.assertIsNotNone(asr)
        self.assertEqual(asr["engine"], "funasr-sherpa")
        self.assertIsNotNone(tts)
        self.assertTrue(tts["redistribute"])

    def test_weights_are_not_committed(self):
        leaked = list(ROOT.glob("**/*.gguf")) + list(ROOT.glob("**/*.onnx"))
        leaked = [path for path in leaked if ".data" not in path.parts]
        self.assertEqual(leaked, [])
        self.assertIn("llm", CATALOG)
