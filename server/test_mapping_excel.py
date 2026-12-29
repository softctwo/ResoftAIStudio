import base64
import io
import unittest
import zipfile
from xml.etree import ElementTree as ET

from server.mapping_excel import read_csv_sheets, read_workbook, write_workbook


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def workbook(data="", extra="", **parts):
    """Minimal external-style workbook, independent of our exporter."""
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


class MappingWorkbookTests(unittest.TestCase):
    def test_roundtrip_grouped_headers_hidden_sheet_and_layout(self):
        mapping = {
            "name": 'IT "对公" & 贷款',
            "rows": [
                ["贷款明细", "", "", ""],
                ["目标信息", "", "来源信息", ""],
                ["字段", "字段名称", "来源字段", "转换逻辑"],
                ["0012", "金额", "BAL", "  CASE WHEN BAL < 0\r\nTHEN 0 ELSE BAL END  "],
                ["", "", "", ""],
            ],
            "merges": ["A1:D1", "A2:B2", "C2:D2"],
            "widths": [13, 21.5, 34, 44],
            "freeze": "B4",
            "headerRow": 3,
            "hidden": False,
        }
        xlsx = write_workbook(
            [{"name": "码表", "hidden": True, "rows": [["01"]]}, mapping, {"name": "说明", "rows": []}]
        )
        book = read_workbook("工作底稿.XLSX", encode(xlsx))
        self.assertEqual(book["warnings"], [])
        self.assertEqual(book["sheets"][1], mapping)
        self.assertTrue(book["sheets"][0]["hidden"])
        self.assertEqual(book["sheets"][0]["rows"], [["01"]])
        self.assertEqual(book["sheets"][2]["rows"], [])
        with zipfile.ZipFile(io.BytesIO(xlsx)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("xl/styles.xml", archive.namelist())
            view = ET.fromstring(archive.read("xl/workbook.xml")).find("{*}bookViews/{*}workbookView")
            self.assertEqual(view.get("activeTab"), "1")
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
            self.assertEqual(sheet.find("{*}autoFilter").get("ref"), "A3:D5")
            self.assertEqual(sheet.find(".//{*}pane").get("topLeftCell"), "B4")

    def test_all_text_and_defaults_even_on_wide_sheets(self):
        row = (
            ["=1+2", "+SUM(A1)", "-3", "@a", "0000001", "a & b < c"] + [""] * 20 + ["企业统一社会信用代码"]
        )
        raw = write_workbook([{"name": "Mapping", "rows": [row], "headerRow": 1}])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            self.assertIsNone(sheet.find(".//{*}f"))
            self.assertEqual(sheet.find("{*}autoFilter").get("ref"), "A1:AA1")
            for cell in sheet.findall(".//{*}c"):
                if len(cell):
                    self.assertEqual(cell.get("t"), "inlineStr")
        result = read_workbook("test.xlsx", encode(raw))["sheets"][0]
        self.assertEqual(result["rows"], [row])
        self.assertGreater(result["widths"][-1], 18)
        self.assertEqual(result["freeze"], "A2")

    def test_excel_sparse_rows_rich_strings_numeric_ids_and_dates(self):
        data = (
            '<row r="2"><c r="B2" t="s"><v>0</v></c><c r="D2" t="inlineStr">'
            "<is><r><t>数据</t></r><r><t>类型</t></r></is></c></row>"
            '<row r="4"><c s="1"><v>42</v></c><c s="2"><v>61</v></c><c t="b"><v>0</v></c></row>'
        )
        encoded = workbook(
            data,
            '<mergeCells><mergeCell ref="B2:C2"/></mergeCells>',
            **{
                "xl/sharedStrings.xml": "<sst><si><r><t>字段</t></r><r><t>名称</t></r><rPh><t>拼音</t></rPh></si></sst>",
                "xl/styles.xml": '<styleSheet><numFmts><numFmt numFmtId="164" formatCode="000000"/></numFmts>'
                '<cellXfs><xf/><xf numFmtId="164"/><xf numFmtId="14"/></cellXfs></styleSheet>',
            },
        )
        sheet = read_workbook("test.xlsx", encoded)["sheets"][0]
        self.assertEqual(sheet["merges"], ["B2:C2"])
        self.assertEqual(
            sheet["rows"],
            [
                ["", "", "", ""],
                ["", "字段名称", "", "数据类型"],
                ["", "", "", ""],
                ["000042", "1900-03-01", "FALSE", ""],
            ],
        )

    def test_formula_and_link_are_warned_and_not_republished(self):
        encoded = workbook(
            '<row><c><f>2+2</f><v>4</v></c><c><f t="shared" si="0"/><v>12</v></c></row>',
            "<dataValidations/><hyperlinks/>",
            **{
                "xl/worksheets/_rels/tab.xml.rels": '<Relationships><Relationship TargetMode="External" Target="https://example.invalid/"/></Relationships>'
            },
        )
        book = read_workbook("test.xlsx", encoded)
        self.assertEqual(book["sheets"][0]["rows"][0][0], "=2+2")
        for kind in ("共享公式", "外部链接", "数据验证"):
            self.assertIn(kind, "".join(book["warnings"]))
        raw = write_workbook(book["sheets"])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertNotIn("xl/worksheets/_rels/tab.xml.rels", archive.namelist())
            self.assertNotIn(b"example.invalid", archive.read("xl/worksheets/sheet1.xml"))
        reread = read_workbook("test.xlsx", encode(raw))
        self.assertEqual(reread["warnings"], [])
        self.assertEqual(reread["sheets"][0]["rows"], book["sheets"][0]["rows"])

    def test_reject_macro_or_embedded_packages_and_malicious_xml(self):
        for key, content in (
            ("xl/vbaProject.bin", "fake"),
            ("[Content_Types].xml", '<Types><Override ContentType="application/macroEnabled"/></Types>'),
            ("xl/embeddings/a.dat", "fake"),
            (
                "xl/_rels/workbook.xml.rels",
                '<Relationships><Relationship Type="vbaProject"/></Relationships>',
            ),
            ("../a.xml", "<fake/>"),
            ("xl/worksheets/tab.xml", "<!DOCTYPE doc [<!ENTITY block 'text'>]><doc>&block;</doc>"),
            (
                "xl/worksheets/tab.xml",
                "<worksheet><sheetData/><oleObjects><oleObject/></oleObjects></worksheet>",
            ),
        ):
            with self.subTest(part=key), self.assertRaises(ValueError):
                read_workbook("test.xlsx", workbook(**{key: content}))

    def test_malformed_and_oversized_coordinates(self):
        for data in (
            '<row><c r="BZU1"><v>1</v></c></row>',
            '<row r="25001"><c><v>1</v></c></row>',
            '<row><c t="s"><v>999</v></c></row>',
            '<row><c r="B1"/><c r="A1"/></row>',
            '<row r="4"><c r="A5"/></row>',
            '<row r="1"/><row r="1"/>',
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                read_workbook("test.xlsx", workbook(data))
        for name, data in (
            ("test.xls", workbook()),
            ("test.xlsm", workbook()),
            ("test.xlsx", "%"),
            ("bad.xlsx", encode(b"PK\x03\x04")),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_workbook(name, data)

    def test_invalid_export_is_rejected(self):
        valid = {"name": "Sheet", "rows": [["内容"]]}
        for sheets in (
            [],
            [valid] * 201,
            [valid, dict(valid, name="SHEET")],
            [dict(valid, name="test/abc")],
            [dict(valid, hidden=True)],
            [dict(valid, headerRow=2)],
            [dict(valid, freeze="XFD1")],
            [dict(valid, merges=["A1:C2", "B2:B4"])],
            [dict(valid, merges=["B2:A2"])],
            [dict(valid, widths=[float("nan")])],
            [dict(valid, rows=[["\x00"]])],
            [dict(valid, rows=[["1"] * 2049])],
            [dict(valid, rows=[[1]])],
            [dict(valid, rows=[["x" * 32768]])],
        ):
            with self.subTest(keys=list(sheets[0]) if sheets else []), self.assertRaises(ValueError):
                write_workbook(sheets)


class CsvWorkbookTests(unittest.TestCase):
    @staticmethod
    def file(name, text, encoding="utf-8-sig"):
        return dict(name=name + ".csv", encoded=encode(text.encode(encoding)))

    def test_batch_csv_order_encodings_padding_and_quoted_values(self):
        files = [
            self.file("接口目录", '标题\r\n表名,备注,编号\r\n业务表,"a,b""c\r\nd",001\r\n'),
            self.file("DS字典映射", "字典\n编号,值\n01,正常\n", "gb18030"),
            self.file("IT-Mapping", '字段,表达式\n" ID ",=12+3\n\nx,001\n', "utf-8"),
        ]
        book = read_csv_sheets(files)
        self.assertEqual(book["warnings"], [])
        sheets = book["sheets"]
        self.assertEqual([s["name"] for s in sheets], ["接口目录", "DS字典映射", "IT-Mapping"])
        self.assertEqual([s["headerRow"] for s in sheets], [2, 2, 1])
        self.assertEqual(
            sheets[0]["rows"], [["标题", "", ""], ["表名", "备注", "编号"], ["业务表", 'a,b"c\r\nd', "001"]]
        )
        self.assertEqual(sheets[1]["rows"][2], ["01", "正常"])
        self.assertEqual(sheets[2]["rows"][1:], [[" ID ", "=12+3"], ["", ""], ["x", "001"]])
        self.assertTrue(all(s["freeze"] == "C2" and not s["hidden"] for s in sheets))
        reread = read_workbook("Mapping.xlsx", encode(write_workbook(sheets)))
        self.assertEqual(reread["warnings"], [])
        self.assertEqual([s["rows"] for s in reread["sheets"]], [s["rows"] for s in sheets])

    def test_many_csv_tabs_and_large_row_index_survive_export(self):
        files = [self.file(f"表{i}", "a,b\n0,1") for i in range(161)]
        files.append(self.file("大表", "编号,值\n" + "\n" * 18000 + "0001,测试\n"))
        book = read_csv_sheets(files)
        self.assertEqual(len(book["sheets"]), 162)
        reread = read_workbook("Mapping.xlsx", encode(write_workbook(book["sheets"])))
        self.assertEqual(reread["sheets"][-1]["rows"][18001], ["0001", "测试"])

    def test_duplicate_and_unsupported_csv_names_are_disambiguated(self):
        names = ["field", "FIELD", "权益[1]", "A" * 32]
        book = read_csv_sheets([self.file(name, "1") for name in names])
        self.assertEqual([s["name"] for s in book["sheets"]], ["field", "FIELD (2)", "权益_1_", "A" * 31])
        self.assertEqual(len(book["warnings"]), 3)
        self.assertTrue(write_workbook(book["sheets"]))

    def test_reject_bad_batches_or_csv_instead_of_partially_importing(self):
        valid = self.file("字段", "1")
        for files in (
            [],
            [valid] * 201,
            [valid, {"name": "a.xlsx", "encoded": "QQ=="}],
            [valid, {"name": "b.csv", "encoded": encode(b"\xff")}],
            [valid, self.file("坏引号", 'a,b\n"abc,123')],
            [self.file("空表", "")],
            [self.file("太宽", "," * 2048)],
            [self.file("太长", "1\n" * 25001)],
            [self.file("无效字符", "\x00")],
        ):
            with self.subTest(file_count=len(files)), self.assertRaises(ValueError):
                read_csv_sheets(files)


if __name__ == "__main__":
    unittest.main()
