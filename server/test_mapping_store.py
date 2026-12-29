"""Mapping versions in a disposable workbench, using only synthetic cells."""

import base64
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import mapping_store, workbench


def sample(value="001"):
    return {
        "name": "测试底稿.xlsx",
        "sheets": [
            {
                "name": "映射",
                "target": "DEMO_TARGET",
                "headerRow": 2,
                "rows": [["测试字段", "测试字段"], ["编号", "名称"], [value, "样例"]],
                "merges": ["A1:B1"],
                "freeze": "B3",
                "hidden": False,
                "widths": [18, 26],
            }
        ],
    }


class MappingStoreTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.directory = root.name
        offline = patch.object(
            workbench.local_model, "_request", side_effect=AssertionError("禁止外部请求")
        )
        offline.start()
        self.addCleanup(offline.stop)
        self.service = self.open_service()
        self.project = self.service.new_project("版本管理测试")["id"]

    def open_service(self):
        service = workbench.Workbench(self.directory)
        self.addCleanup(service.workers.shutdown, wait=True)
        return service

    def call(self, operation, **body):
        return mapping_store.handle(self.service, operation, {"project": self.project, **body})

    def test_save_fills_merged_cells_from_the_origin(self):
        book = sample()
        book["sheets"][0]["rows"][0] = ["测试字段", ""]
        self.call("save", book=book, base=0)
        self.assertEqual(self.call("load")["book"]["sheets"][0]["rows"][0], ["测试字段", "测试字段"])

    def test_immutable_history_and_restore_across_restart(self):
        self.assertEqual(self.call("load"), {"book": None, "versions": []})
        first = sample()
        reply = self.call("save", book=first, base=0, note="  初稿  ")
        self.assertEqual(reply["versions"][0]["note"], "初稿")
        first["sheets"][0]["rows"][2][0] = "002"
        self.call("save", book=first, base=1, note="修改编号")
        self.service = self.open_service()
        latest = self.call("load")
        self.assertEqual(latest["book"], sample("002"))
        self.assertEqual([item["version"] for item in latest["versions"]], [2, 1])
        historic = self.call("load", version=1)
        self.assertEqual(historic["book"], sample("001"))
        self.call("save", book=historic["book"], base=2, note="恢复初稿")
        self.assertEqual(self.call("load")["book"], sample("001"))
        self.assertEqual(self.call("load", version=2)["book"], sample("002"))
        self.assertEqual([item["version"] for item in self.call("load")["versions"]], [3, 2, 1])

    def test_projects_never_share_history_or_revision_numbers(self):
        other = self.service.new_project("另一项目")["id"]
        self.call("save", book=sample("甲"), base=0)
        self.assertEqual(self.call("load", project=other), {"book": None, "versions": []})
        with self.assertRaises(ValueError):
            self.call("load", project=other, version=1)
        self.call("save", book=sample("乙"), base=0, project=other)
        self.assertEqual(self.call("load", project=other, version=1)["book"], sample("乙"))
        self.assertEqual(self.call("load", version=1)["book"], sample("甲"))
        for operation in ("save", "load", "export"):
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "项目不存在"):
                self.call(operation, project="missing", book=sample(), base=0)

    def test_concurrent_edit_rejects_stale_base_atomically(self):
        self.call("save", book=sample(), base=0)
        barrier = threading.Barrier(2, timeout=5)

        def edit(value):
            barrier.wait()
            try:
                self.call("save", book=sample(value), base=1, note=value)
            except ValueError as exc:
                self.assertIn("新版本", str(exc))
                return None
            return value

        with ThreadPoolExecutor(max_workers=2) as workers:
            winners = [value for value in workers.map(edit, ["甲", "乙"]) if value]
        self.assertEqual(len(winners), 1)
        current = self.call("load")
        self.assertEqual(current["book"], sample(winners[0]))
        self.assertEqual([item["version"] for item in current["versions"]], [2, 1])
        self.assertEqual(self.call("load", version=1)["book"], sample())

    def test_invalid_save_does_not_advance_revision(self):
        self.call("save", book=sample(), base=0)
        for bad in (
            {"rows": [[1]]},
            {"headerRow": 4},
            {"merges": ["A1:B1", "B1:C1"]},
            {"name": "?"},
            {"target": []},
        ):
            book = sample()
            book["sheets"][0].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call("save", book=book, base=1)
        for base in (0, 2, None, True, "1"):
            with self.subTest(base=base), self.assertRaises(ValueError):
                self.call("save", book=sample("002"), base=base)
        self.assertEqual(self.call("load")["book"], sample())
        self.assertEqual(len(self.call("load")["versions"]), 1)

    def test_import_and_export_are_preview_only_until_saved(self):
        encoded = base64.b64encode("编号,值\n001,测试".encode()).decode()
        preview = self.call("read", files=[{"name": "样例.csv", "encoded": encoded}])
        xlsx = self.call("export", sheets=preview["sheets"])
        imported = self.call("read", name="样例.xlsx", encoded=xlsx["encoded"])
        self.assertEqual(imported["sheets"][0]["rows"][1], ["001", "测试"])
        self.assertIsNone(self.call("load")["book"])
        self.call("save", book={"name": "样例.xlsx", "sheets": imported["sheets"]}, base=0)
        self.assertEqual(self.call("load")["book"]["sheets"], imported["sheets"])


if __name__ == "__main__":
    unittest.main()
