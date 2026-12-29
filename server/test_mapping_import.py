"""真实 Mapping 工作簿导入：列上限、合并回填、公式缓存、多行表头与流式读取。"""

import base64
import io
import os
import unittest
import zipfile
from unittest.mock import patch

from server import blueprint, mapping_excel
from server.mapping_excel import read_workbook, write_workbook


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def workbook(data="", extra="", **parts):
    """最小外部工作簿，不依赖本仓库导出器。"""
    files = {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": '<workbook xmlns:r="urn:rel"><sheets><sheet name="字段" r:id="key"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="key" Target="/xl/worksheets/tab.xml"/></Relationships>',
        "xl/worksheets/tab.xml": f'<worksheet xmlns="urn:test"><sheetData>{data}</sheetData>{extra}</worksheet>',
        **parts,
    }
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for key, value in files.items():
            archive.writestr(key, value)
    return encode(package.getvalue())


def wide_row(width, last="尾列"):
    cells = []
    for index in range(1, width + 1):
        value = last if index == width else f"C{index}"
        cells.append(f'<c r="{mapping_excel._label(index)}1" t="inlineStr"><is><t>{value}</t></is></c>')
    return "<row r=\"1\">" + "".join(cells) + "</row>"


class MappingImportTests(unittest.TestCase):
    def test_default_column_limit_accepts_2048_and_rejects_the_next(self):
        accepted = read_workbook("wide.xlsx", workbook(wide_row(2048)))
        self.assertEqual(len(accepted["sheets"][0]["rows"][0]), 2048)
        self.assertEqual(accepted["sheets"][0]["rows"][0][-1], "尾列")
        with self.assertRaisesRegex(ValueError, "2048 列"):
            read_workbook("wide.xlsx", workbook(wide_row(2049)))

    def test_column_limit_is_configurable(self):
        with patch.dict(os.environ, {"REGPILOT_XLSX_MAX_COLS": "120"}):
            sheet = read_workbook("wide.xlsx", workbook(wide_row(120)))["sheets"][0]
            self.assertEqual(len(sheet["rows"][0]), 120)
            with self.assertRaisesRegex(ValueError, "120 列"):
                read_workbook("wide.xlsx", workbook(wide_row(121)))
        sheet = read_workbook("wide.xlsx", workbook(wide_row(80)), max_cols=80)["sheets"][0]
        self.assertEqual(sheet["rows"][0][-1], "尾列")
        with self.assertRaisesRegex(ValueError, "80 列"):
            read_workbook("wide.xlsx", workbook(wide_row(81)), max_cols=80)

    def test_merged_cells_are_filled_from_the_origin(self):
        encoded = workbook(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>贷款明细</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>目标信息</t></is></c>'
            '<c r="C2" t="inlineStr"><is><t>来源信息</t></is></c></row>'
            '<row r="3"><c r="A3" t="inlineStr"><is><t>字段名称</t></is></c>'
            '<c r="B3" t="inlineStr"><is><t>中文名称</t></is></c>'
            '<c r="C3" t="inlineStr"><is><t>源字段</t></is></c>'
            '<c r="D3" t="inlineStr"><is><t>加工逻辑</t></is></c></row>',
            '<mergeCells><mergeCell ref="A1:D1"/><mergeCell ref="A2:B2"/><mergeCell ref="C2:D2"/></mergeCells>',
        )
        sheet = read_workbook("merge.xlsx", encoded, fill_merges=True)["sheets"][0]
        self.assertEqual(sheet["rows"][0], ["贷款明细"] * 4)
        self.assertEqual(sheet["rows"][1], ["目标信息", "目标信息", "来源信息", "来源信息"])
        self.assertEqual(sheet["merges"], ["A1:D1", "A2:B2", "C2:D2"])
        sheet["rows"][0][0] = "新标题"
        mapping_excel._fill_merges(sheet["rows"], sheet["merges"], 1024)
        self.assertEqual(sheet["rows"][0], ["新标题"] * 4)

    def test_formula_uses_cached_value_and_warns_when_cache_is_missing(self):
        encoded = workbook(
            '<row r="1">'
            '<c r="A1"><f>2+2</f><v>4</v></c>'
            '<c r="B1" t="str"><f>CONCAT("源","字段")</f><v>源字段</v></c>'
            '<c r="C1"><f t="shared" si="0"/><v>12</v></c>'
            '<c r="D1"><f>VLOOKUP(A1,码表,2,FALSE)</f></c>'
            "</row>"
        )
        book = read_workbook("formula.xlsx", encoded, formula_cache=True)
        self.assertEqual(book["sheets"][0]["rows"][0], ["4", "源字段", "12", ""])
        joined = "".join(book["warnings"])
        self.assertIn("缓存值", joined)
        self.assertIn("D1", joined)
        self.assertNotIn("=2+2", str(book["sheets"][0]["rows"]))
        self.assertNotIn("=VLOOKUP", str(book["sheets"][0]["rows"]))
        empty = read_workbook(
            "empty-cache.xlsx",
            workbook('<row r="1"><c r="A1"><f>2+2</f><v/></c><c r="B1" t="str"><f>""</f><v/></c></row>'),
            formula_cache=True,
        )
        self.assertEqual(empty["sheets"][0]["rows"][0], ["", ""])
        self.assertIn("A1", "".join(empty["warnings"]))
        self.assertNotIn("B1 公式单元格缺少缓存值", "".join(empty["warnings"]))

    def test_header_scan_depth_is_configurable_and_multirow_names_are_combined(self):
        rows = [["说明", "", "", ""]] * 30
        rows.append(["目标信息", "", "来源信息", ""])
        rows.append(["字段名称", "中文名称", "源字段", "加工逻辑"])
        rows.append(["ACCT_NO", "账号", "acct_no", "直取"])
        raw = {
            "sheets": [
                {
                    "name": "贷款明细",
                    "rows": rows,
                    "merges": ["A31:B31", "C31:D31"],
                }
            ],
            "warnings": [],
        }
        # 合并回填后的分组行，模拟导入结果。
        raw["sheets"][0]["rows"][30] = ["目标信息", "目标信息", "来源信息", "来源信息"]
        shallow = {
            "sheets": [dict(raw["sheets"][0], rows=[list(row) for row in raw["sheets"][0]["rows"]])],
            "warnings": [],
        }
        missed = blueprint.convert(shallow, header_scan=24)
        self.assertNotIn("目标字段", {sheet["name"] for sheet in missed["sheets"]})
        found = blueprint.convert(raw, header_scan=40)
        names = {sheet["name"] for sheet in found["sheets"]}
        self.assertIn("目标字段", names)
        source = next(sheet for sheet in found["sheets"] if sheet["name"] == "贷款明细")
        self.assertEqual(source["headerRow"], 32)
        self.assertEqual(
            source["headerNames"],
            ["目标信息/字段名称", "目标信息/中文名称", "来源信息/源字段", "来源信息/加工逻辑"],
        )
        fields = next(sheet for sheet in found["sheets"] if sheet["name"] == "目标字段")
        self.assertEqual(fields["rows"][1][2], "ACCT_NO")

    def test_header_beyond_default_scan_is_found_when_depth_increases(self):
        rows = [["封面"]] * 30
        rows.append(["字段名称", "中文名称", "源字段"])
        rows.append(["CUST_ID", "客户号", "cust_id"])
        sheet = {"name": "客户", "rows": rows}
        self.assertIsNone(blueprint._head(sheet, scan=24))
        head = blueprint._head(sheet, scan=40)
        self.assertEqual(head[0], 30)
        self.assertEqual(head[1][:3], ["字段名称", "中文名称", "源字段"])
        self.assertEqual(blueprint.combined_headers(sheet, head[0], scan=40)[:3], ["字段名称", "中文名称", "源字段"])

    def test_mapping_import_rejects_hidden_rows_and_columns(self):
        hidden_row = workbook(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c></row>'
            '<row r="2" hidden="1"><c r="A2" t="inlineStr"><is><t>旧口径</t></is></c></row>'
        )
        hidden_col = workbook(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>旧口径</t></is></c></row>',
            '<cols><col min="2" max="2" hidden="1"/></cols>',
        )
        visible = workbook(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>ACCT_NO</t></is></c></row>'
        )
        hint = "Mapping 工作簿包含隐藏行或列，请取消隐藏后核对并重新导入"
        with self.assertRaisesRegex(ValueError, "Mapping 工作簿包含隐藏行或列"):
            read_workbook("hidden-row.xlsx", hidden_row, visible_only=True, hidden_error=hint)
        with self.assertRaisesRegex(ValueError, "Mapping 工作簿包含隐藏行或列"):
            read_workbook("hidden-col.xlsx", hidden_col, visible_only=True, hidden_error=hint)
        with self.assertRaisesRegex(ValueError, "反馈表包含隐藏行或列"):
            read_workbook("hidden-row.xlsx", hidden_row, visible_only=True)
        kept = read_workbook("hidden-row.xlsx", hidden_row)
        self.assertEqual(kept["sheets"][0]["rows"][1], ["旧口径"])
        shown = read_workbook("visible.xlsx", visible, visible_only=True)
        self.assertEqual(shown["sheets"][0]["rows"][1], ["ACCT_NO"])

    def test_rejects_legacy_or_encrypted_books_with_save_as_checklist(self):
        encoded = workbook(
            '<row r="1"><c r="A1" t="inlineStr"><is><t>字段名称</t></is></c></row>'
        )
        for name in ("mapping.xls", "mapping.xlsm", "mapping.xlsb"):
            with self.subTest(name=name), self.assertRaises(ValueError) as raised:
                read_workbook(name, encoded)
            message = str(raised.exception)
            self.assertIn("另存", message)
            self.assertIn("打开密码", message)
            self.assertIn("前导零", message)
            self.assertIn("长数字", message)
            self.assertIn("隐藏", message)
        with self.assertRaises(ValueError) as encrypted:
            read_workbook("mapping.xlsx", encode(b"\xd0\xcf\x11\xe0encrypted"))
        text = str(encrypted.exception)
        self.assertIn("加密", text)
        self.assertIn("前导零", text)
        self.assertIn("长数字", text)

    def test_mapping_import_samples_leading_zeros_and_long_numbers(self):
        encoded = workbook(
            '<row r="1">'
            '<c r="A1" t="inlineStr"><is><t>机构号</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>账号</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>金额</t></is></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="inlineStr"><is><t>0012</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>1234567890123456</t></is></c>'
            '<c r="C2"><v>12.5</v></c>'
            "</row>"
        )
        plain = read_workbook("codes.xlsx", encoded)
        self.assertEqual(plain["sheets"][0]["rows"][1], ["0012", "1234567890123456", "12.5"])
        self.assertFalse(any("抽查" in item for item in plain["warnings"]))
        sampled = read_workbook("codes.xlsx", encoded, sample_identifiers=True)
        joined = "".join(sampled["warnings"])
        self.assertIn("抽查前导零与长数字", joined)
        self.assertIn("字段!A2=0012", joined)
        self.assertIn("字段!B2=1234567890123456", joined)
        scientific = read_workbook(
            "sci.xlsx",
            workbook('<row r="1"><c r="A1" t="inlineStr"><is><t>1.23456789012346E+15</t></is></c></row>'),
            sample_identifiers=True,
        )
        self.assertIn("字段!A1=1.23456789012346E+15", "".join(scientific["warnings"]))
        small = read_workbook(
            "small.xlsx",
            workbook('<row r="1"><c r="A1" t="inlineStr"><is><t>1e2</t></is></c></row>'),
            sample_identifiers=True,
        )
        self.assertNotIn("科学计数", "".join(small["warnings"]))

    def test_worksheet_xml_is_read_without_loading_the_whole_tree(self):
        rows = [["字段名称", "中文名称"]] + [[f"F{i}", f"名称{i}"] for i in range(1, 2500)]
        encoded = encode(write_workbook([{"name": "大表", "rows": rows, "headerRow": 1}]))
        original = mapping_excel._xml

        def guarded(archive, name):
            if "/worksheets/" in name or name.startswith("xl/worksheets/"):
                raise AssertionError("工作表不应整页载入内存")
            return original(archive, name)

        with patch.object(mapping_excel, "_xml", side_effect=guarded):
            book = read_workbook("large.xlsx", encoded)
        self.assertEqual(len(book["sheets"][0]["rows"]), 2500)
        self.assertEqual(book["sheets"][0]["rows"][-1], ["F2499", "名称2499"])
        self.assertTrue(mapping_excel.STREAM_WORKSHEETS)


if __name__ == "__main__":
    unittest.main()
