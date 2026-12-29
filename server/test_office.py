import base64
import csv
import io
import unittest
import zipfile

from server.office import convert


def package(parts):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for key, value in {"[Content_Types].xml": "<Types/>", **parts}.items():
            archive.writestr(key, value)
    return base64.b64encode(result.getvalue()).decode()


def book(rows, **parts):
    return package(
        {
            "xl/workbook.xml": '<workbook xmlns:r="urn:refs"><sheets><sheet state="hidden" r:id="s1"/>'
            '<sheet r:id="s2"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="s2" Target="/xl/worksheets/sheet2.xml"/>'
            '<Relationship Id="s1" Target="worksheets/sheet1.xml"/></Relationships>',
            "xl/worksheets/sheet1.xml": "<worksheet><sheetData><row><c><v>404</v></c></row></sheetData></worksheet>",
            "xl/worksheets/sheet2.xml": f'<worksheet xmlns="urn:test"><sheetData>{rows}</sheetData></worksheet>',
            "xl/sharedStrings.xml": "<sst><si><r><t>00</t></r><r><t>12</t></r></si></sst>",
            **parts,
        }
    )


class OfficeTests(unittest.TestCase):
    def test_sparse_width_and_serialized_text_limits(self):
        text = convert("wide.xlsx", book('<row><c r="BZT1"><v>2048</v></c></row>'))
        self.assertEqual(next(csv.reader(io.StringIO(text))), [""] * 2047 + ["2048"])
        with self.assertRaisesRegex(ValueError, "2048"):
            convert("wide.xlsx", book('<row><c r="BZU1"><v>2049</v></c></row>'))
        with self.assertRaisesRegex(ValueError, "200000"):
            convert(
                "wide.xlsx", book("".join(f'<row><c r="SR{i}"><v>1</v></c></row>' for i in range(1, 420)))
            )
        with self.assertRaisesRegex(ValueError, "1500"):
            convert("tall.xlsx", book("<row><c><v>1</v></c></row>" * 1502))

    def test_word_runs_and_table(self):
        xml = (
            '<w:document xmlns:w="urn:word"><w:body><w:p><w:r><w:t>第一</w:t></w:r>'
            "<w:r><w:t>条</w:t><w:br/><w:t>必填</w:t></w:r></w:p><w:tbl><w:tr>"
            "<w:tc><w:p><w:r><w:t>字段</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>代码</w:t></w:r></w:p></w:tc>"
            "</w:tr></w:tbl></w:body></w:document>"
        )
        self.assertEqual(
            convert("发文.DOCX", package({"word/document.xml": xml})), "第一条\n必填\n字段\t代码"
        )

    def test_first_visible_sheet_keeps_leading_zeroes_and_empty_columns(self):
        rows = (
            '<row><c r="A1" t="inlineStr"><is><t>ID</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>name,title</t></is></c>'
            '<c r="C1" t="str"><v>amount</v></c></row>'
            '<row><c r="A2" t="s"><v>0</v></c><c r="C2"><v>1.20</v></c></row>'
        )
        text = convert("表.xlsx", book(rows))
        self.assertEqual(
            list(csv.reader(io.StringIO(text))), [["ID", "name,title", "amount"], ["0012", "", "1.20"]]
        )

    def test_no_formulas_or_links(self):
        with self.assertRaisesRegex(ValueError, "纯值"):
            convert("a.xlsx", book("<row><c><f>2+2</f><v>4</v></c></row>"))
        with self.assertRaisesRegex(ValueError, "纯值"):
            convert(
                "a.xlsx",
                book(
                    "<row><c><v>3</v></c></row>",
                    **{
                        "xl/worksheets/sheet1.xml": "<worksheet><f>2+2</f></worksheet>",
                    },
                ),
            )
        for key, part in (
            ("xl/vbaProject.bin", "a"),
            ("xl/other.xml", "<script/>"),
            ("_rels/.rels", '<Relationships><Relationship TargetMode="External"/></Relationships>'),
            ("[Content_Types].xml", '<Types><Override ContentType="application/macroEnabled"/></Types>'),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "宏"):
                convert("a.xlsx", book("<row><c><v>2</v></c></row>", **{key: part}))

    def test_encrypted_archive_is_rejected(self):
        raw = bytearray(base64.b64decode(package({"word/document.xml": "<doc/>"})))
        raw[raw.index(b"PK\x01\x02") + 8] |= 1
        with self.assertRaisesRegex(ValueError, "加密"):
            convert("protected.docx", base64.b64encode(raw).decode())

    def test_limits_and_invalid_documents(self):
        for name, data in [
            ("a.docm", "AA=="),
            ("a.xlsx", "bad*"),
            ("a.xlsx", "A" * 3000000),
            ("a.docx", package({"word/document.xml": "abc"})),
            ("a.docx", package({"word/document.xml": "<!DOCTYPE a [<!ENTITY e 'x'>]><a>&e;</a>"})),
            ("a.docx", package({"word/document.xml": "x" * 6000000})),
            (
                "a.docx",
                package(
                    {
                        "word/document.xml": "<document><body><p><t>"
                        + "a" * 200001
                        + "</t></p></body></document>"
                    }
                ),
            ),
            ("a.xlsx", book('<row><c r="XFD1"><v>1</v></c></row>')),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                convert(name, data)


if __name__ == "__main__":
    unittest.main()
