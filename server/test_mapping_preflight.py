"""Wide-sheet input checks must stay independent from blind prediction."""

import copy
import csv
from pathlib import Path
import tempfile
from unittest import TestCase, mock
import zipfile

from scripts import mapping_preflight
from scripts.mapping_lab import reference
from . import blueprint, mapping_excel


def sample():
    cols = ["过滤条件", "源系统", "表英文名称", "字段英文名称", "字段中文名称", "加工逻辑"]
    head = ["编号", "字段名称", "中文名称"] + cols + [s + ".1" for s in cols]
    left = ["", "合成甲", "FACILITY", "a.no", "授信编号", "直取"]
    right = ["", "合成乙", "NOTE", "note_no", "借据编号", "直取"]
    rows = [
        head,
        ["1", "ref", "业务编号", *left, *right],
        ["", "", "", *left, *right[:3], "new_id", "新增编号", "=1+1"],
        ["2"],
        [],
        ["", "", "", *left[:3], "X_TABLE.unknown"],
        ["3", "ref2", "次编号", *left[:3], "no", "协议编号", "直取", *right[:3], "Z_OTHER.no"],
    ]
    return dict(
        sheets=[dict(name="额度", rows=rows), dict(name="其他", rows=[["补充资料"]])],
        warnings=[],
    )


def sheets(data):
    return {p["name"]: p["rows"][1:] for p in mapping_preflight.inspect(data)}


class WideAudit(TestCase):
    def test_unbound_rows_do_not_fill_the_previous_target(self):
        data = sample()
        original = copy.deepcopy(data)
        with mock.patch("scripts.mapping_lab.predict.run", side_effect=AssertionError):
            got = sheets(data)
        self.assertEqual(data, original)
        self.assertEqual(got["页签清点"][0][5:10], ["2", "2", "4", "3", "2"])
        self.assertEqual(got["页签清点"][1][1], "未识别为目标页")
        orphan = got["未挂接原行"]
        self.assertEqual([r[1] for r in orphan], ["3", "3", "4", "6"])
        self.assertEqual([r[8] for r in orphan], ["已在来源定义中", "含未收录列", "仅留编号", "表列限定冲突"])
        self.assertEqual(orphan[1][2:7], ["ref", "2", "合成乙", "NOTE", "new_id"])
        self.assertFalse(orphan[-1][2])
        self.assertNotIn("new_id", {r[2] for r in got["来源定义"]})
        self.assertEqual({r[2] for r in got["来源定义"]}, {"no", "note_no"})

    def test_implicit_prefix_separate_from_wrong_qualifier(self):
        problems = sheets(sample())["待核来源"]
        self.assertEqual(
            [(i[1], i[2], i[7]) for i in problems],
            [("2", "1", "列前缀未显式声明"), ("7", "2", "表列限定冲突")],
        )

    def test_names_and_key_presence_require_support(self):
        s = sheets(sample())["来源定义"]
        row = next(r for r in s if r[2] == "no")
        self.assertEqual(row[4], "")
        self.assertIn("中文名冲突", row[7])
        self.assertIn("主键未知", row[7])
        self.assertTrue(all(s in row[8] for s in ("授信编号", "协议编号")))

    def test_csv_and_xlsx_generate_inert_private_review_with_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            csvfile = base / "额度.csv"
            with csvfile.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows(sample()["sheets"][0]["rows"])
            xlsx = base / "额度.xlsx"
            xlsx.write_bytes(mapping_excel.write_workbook(sample()["sheets"][:1]))
            outputs = []
            for src in [csvfile, xlsx]:
                target = base / src.suffix[1:]
                before = src.read_bytes()
                result = mapping_preflight.generate(src, target)
                self.assertEqual(src.read_bytes(), before)
                with self.assertRaises(FileExistsError):
                    mapping_preflight.generate(src, target)
                self.assertEqual(len(list(target.iterdir())), 1)
                with zipfile.ZipFile(result) as f:
                    xml = f.read("xl/worksheets/sheet2.xml")
                    self.assertIn(b"=1+1", xml)
                    self.assertNotIn(b"<f>", xml)
                outputs.append(reference.read(result)[0]["sheets"])
            self.assertEqual(outputs[0], outputs[1])

    def test_compact_sheet_captures_missing_target_even_without_filter(self):
        data = dict(
            sheets=[
                dict(
                    name="单路",
                    rows=[
                        ["目标字段", "源系统", "源表", "源字段"],
                        ["编号", "合成甲", "NOTE", "note_no"],
                        ["", "合成甲", "NOTE", "special_no"],
                    ],
                )
            ],
            warnings=[],
        )
        result = sheets(data)
        self.assertEqual(result["未挂接原行"][0][3:7], ["1", "合成甲", "NOTE", "special_no"])
        self.assertEqual(len(result["来源定义"]), 1)

    def test_no_reference_is_distinct_from_an_explicit_blank(self):
        data = sample()
        data["sheets"][0]["rows"] = data["sheets"][0]["rows"][:1] + [["1", "ref", "编号"]]
        self.assertEqual(sheets(data)["页签清点"][0][1], "无明确对照")
        data["sheets"][0]["rows"][-1].extend(["", "", "", "", "", "置空"])
        result = sheets(data)
        self.assertEqual(result["页签清点"][0][1], "可对照")
        self.assertEqual(result["来源定义"], [])

    def test_standard_book_rejected_without_fake_orphan_counts(self):
        with self.assertRaisesRegex(ValueError, "原始宽表"):
            mapping_preflight.inspect(dict(sheets=blueprint.sheets(blueprint.empty()), warnings=[]))

    def test_merged_coordinates_are_visible_without_filling_any_source(self):
        data = sample()
        data["sheets"][0]["merges"] = ["B2:B4", "C2:C4", "E2:E3"]
        report = sheets(data)
        self.assertEqual([r[9] for r in report["未挂接原行"]], ["B2:B4、C2:C4"] * 3 + [""])
        self.assertEqual(report["页签清点"][0][5:9], ["2", "2", "4", "3"])
        self.assertEqual(len(report["来源定义"]), 2)

    def test_long_lists_split_at_safe_sheet_boundary(self):
        output = list(mapping_preflight.pages("测试", "值 注释", [["A", "B"]] * 20_001, [10, 10]))
        self.assertEqual([(s["name"], len(s["rows"])) for s in output], [("测试", 20_001), ("测试-2", 2)])
