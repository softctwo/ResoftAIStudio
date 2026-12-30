"""Mapping versions in a disposable workbench, using only synthetic cells."""

import base64
import copy
import io
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import blueprint, mapping_store, workbench


def mapping_book(data, extra=""):
    files = {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": '<workbook xmlns:r="urn:rel"><sheets><sheet name="字段" r:id="key"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="key" Target="/xl/worksheets/tab.xml"/></Relationships>',
        "xl/worksheets/tab.xml": f'<worksheet xmlns="urn:test"><sheetData>{data}</sheetData>{extra}</worksheet>',
    }
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for key, value in files.items():
            archive.writestr(key, value)
    return base64.b64encode(package.getvalue()).decode("ascii")


def mapping_excel_hidden_book():
    return mapping_book(
        '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c></row>'
        '<row r="2" hidden="1"><c r="A2" t="inlineStr"><is><t>旧口径</t></is></c></row>'
    )


def mapping_excel_visible_book():
    return mapping_book(
        '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>ACCT_NO</t></is></c></row>'
    )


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


def two_rows(value="001"):
    book = sample(value)
    book["sheets"][0]["rows"].append(["002", "第二行"])
    return book


def noted(text):
    book = sample()
    book["sheets"].append(
        {
            "name": "说明",
            "target": "",
            "headerRow": 1,
            "rows": [["说明"], [text]],
            "merges": [],
            "freeze": "",
            "hidden": False,
            "widths": [],
        }
    )
    return book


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

    def test_disjoint_rows_merge_and_keep_both_notes(self):
        origin = two_rows()
        self.call("save", book=copy.deepcopy(origin), base=0, note="初稿")
        first = copy.deepcopy(origin)
        first["sheets"][0]["rows"][2][0] = "甲"
        self.call("save", book=first, base=1, note="改第一行")
        second = copy.deepcopy(origin)
        second["sheets"][0]["rows"][3][0] = "乙"
        reply = self.call("save", book=second, base=1, note="改第二行")
        saved = self.call("load")["book"]["sheets"][0]["rows"]
        self.assertEqual(saved[2][0], "甲")
        self.assertEqual(saved[3][0], "乙")
        self.assertEqual(reply["bookVersion"], 3)
        self.assertEqual(reply["merge"]["latest"], 2)
        self.assertIn("改第二行", reply["versions"][0]["note"])
        self.assertIn("改第一行", reply["versions"][0]["note"])
        self.assertIn("V2", reply["versions"][0]["note"])
        self.assertEqual(reply["book"]["sheets"][0]["rows"][2][0], "甲")
        self.assertEqual(reply["book"]["sheets"][0]["rows"][3][0], "乙")

    def test_disjoint_sheets_merge(self):
        origin = noted("说明初稿")
        self.call("save", book=copy.deepcopy(origin), base=0, note="初稿")
        mapping = copy.deepcopy(origin)
        mapping["sheets"][0]["rows"][2][0] = "甲"
        self.call("save", book=mapping, base=1, note="改映射")
        explanation = copy.deepcopy(origin)
        explanation["sheets"][1]["rows"][1][0] = "说明乙"
        reply = self.call("save", book=explanation, base=1, note="改说明")
        saved = self.call("load")["book"]["sheets"]
        self.assertEqual(saved[0]["rows"][2][0], "甲")
        self.assertEqual(saved[1]["rows"][1][0], "说明乙")
        self.assertIn("改映射", reply["versions"][0]["note"])
        self.assertIn("改说明", reply["versions"][0]["note"])

    def test_standard_sheet_rows_merge_without_optional_metadata(self):
        book = dict(name="合成.xlsx", sheets=blueprint.sample())
        self.call("save", book=copy.deepcopy(book), base=0, note="初稿")
        latest = copy.deepcopy(self.call("load")["book"])
        sheet = next(item for item in latest["sheets"] if item["name"] == "字段映射")
        sheet["rows"][1][4] = "合成改第一行"
        self.call("save", book=latest, base=1, note="改第一行")
        proposed = copy.deepcopy(self.call("load", version=1)["book"])
        sheet = next(item for item in proposed["sheets"] if item["name"] == "字段映射")
        sheet["rows"][2][4] = "合成改第二行"
        reply = self.call("save", book=proposed, base=1, note="改第二行")
        saved = next(item for item in reply["book"]["sheets"] if item["name"] == "字段映射")
        self.assertEqual(saved["rows"][1][4], "合成改第一行")
        self.assertEqual(saved["rows"][2][4], "合成改第二行")
        self.assertNotIn("merges", saved)
        self.assertNotIn("target", saved)

    def test_same_row_conflict_does_not_save(self):
        self.call("save", book=two_rows(), base=0, note="初稿")
        self.call("save", book=two_rows("甲"), base=1, note="改甲")
        with self.assertRaisesRegex(ValueError, "无法自动合并"):
            self.call("save", book=two_rows("乙"), base=1, note="改乙")
        current = self.call("load")
        self.assertEqual(current["book"]["sheets"][0]["rows"][2][0], "甲")
        self.assertEqual([item["version"] for item in current["versions"]], [2, 1])
        self.assertEqual(current["versions"][0]["note"], "改甲")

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

    def test_mapping_import_rejects_hidden_rows_and_columns(self):
        hidden_row = mapping_excel_hidden_book()
        with self.assertRaisesRegex(ValueError, "Mapping 工作簿包含隐藏行或列"):
            self.call("read", name="hidden-row.xlsx", encoded=hidden_row)
        hidden_col = mapping_book(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>旧口径</t></is></c></row>',
            '<cols><col min="2" max="2" hidden="1"/></cols>',
        )
        with self.assertRaisesRegex(ValueError, "Mapping 工作簿包含隐藏行或列"):
            self.call("read", name="hidden-col.xlsx", encoded=hidden_col)
        visible = mapping_excel_visible_book()
        imported = self.call("read", name="visible.xlsx", encoded=visible)
        self.assertEqual(imported["sheets"][0]["rows"][1][0], "ACCT_NO")
        codes = mapping_book(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>机构号</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>账号</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>0012</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>1234567890123456</t></is></c></row>'
        )
        sampled = self.call("read", name="codes.xlsx", encoded=codes)
        joined = "".join(sampled["warnings"])
        self.assertIn("抽查前导零与长数字", joined)
        self.assertIn("0012", joined)
        self.assertIn("1234567890123456", joined)
        with self.assertRaisesRegex(ValueError, "前导零"):
            self.call("read", name="legacy.xls", encoded=visible)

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
