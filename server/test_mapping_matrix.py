"""Target-first review of existing Mapping drafts, including ambiguous and unsaved cells."""

from copy import deepcopy
from unittest import TestCase

from . import blueprint as bp, mapping_matrix as matrix, mapping_excel, access, team


class Matrix(TestCase):
    def setUp(self):
        self.book = dict(name="多场景工作稿.xlsx", sheets=bp.sample())
        self.req = dict(book=self.book, date="2026-11-30", table="T02")
        self.scenes = self.book["sheets"][2]["rows"]
        self.links = self.book["sheets"][3]["rows"]

    def read(self, **kw):
        return matrix.handle("matrix", self.req | kw)

    def add(self, rows):
        return matrix.handle("matrixAdd", self.req | dict(rows=rows))

    def excel(self, **kw):
        result = matrix.handle("matrixSheet", self.req | kw)
        return mapping_excel.read_workbook("内部矩阵.xlsx", result["encoded"])["sheets"]

    def test_single_source_and_missing_col(self):
        a = self.read()
        self.assertEqual(a["stats"]["ready"], 1)
        self.assertEqual(a["stats"]["gaps"], 0)
        self.assertEqual(a["fields"][0]["cells"][0]["lines"], [len(self.links) - 5])
        self.links.pop()
        self.assertEqual(self.read()["fields"][-1]["cells"][0]["flags"], ["缺映射行"])
        self.links.append(self.links[-1])
        cell = self.read()["fields"][-2]["cells"][0]
        self.assertEqual(len(cell["lines"]), 2)
        self.assertIn("重复映射", cell["flags"])

    def test_add_on_copy_keeps_every_existing_sheet_and_reference(self):
        old = deepcopy(self.book)
        items = [[k, k, "as_of=:date", "专员"] for k in ["CREDIT", "SMALL", "ONLINE"]]
        new = self.add(items)
        self.assertEqual(old, self.book)
        self.assertEqual(new["sheets"][3]["rows"][:-18], self.links)
        self.assertEqual(new["sheets"][4:], old["sheets"][4:])
        a = self.read(book=new)
        self.assertEqual((a["stats"]["ready"], a["stats"]["gaps"], len(a["branches"])), (1, 18, 4))
        self.assertEqual(a["stats"]["variants"], 6)
        self.assertTrue(all(not any(row[2:]) for row in new["sheets"][3]["rows"][-18:]))

    def test_distinguishes_systems_but_flags_coincident_scope(self):
        self.scenes.extend(
            [["S04", "T02", "信贷", "biz_date=:day8", "业务岗"], ["S05", "T02", "网贷", "", "外部组"]]
        )
        for r in self.links[-6:]:
            self.links.extend([["S04", *r[1:]], ["S05", r[1], "网贷", *r[3:]]])
        a = self.read()
        self.assertEqual(a["stats"]["coverage"], 2)
        self.assertIn("全量分支", str(a["branches"][0]["alerts"]))
        self.assertFalse(a["branches"][2]["alerts"])
        self.assertEqual(a["systems"], ["核心", "网贷"])
        self.assertEqual(a["stats"]["variants"], 6)
        self.assertFalse(a["stats"]["exclusive"])
        self.assertTrue(any("重叠样例" in alert or "未设过滤" in alert for alert in a["branches"][0]["alerts"]))

    def test_exclusive_filters_on_a_shared_table_can_be_proven(self):
        self.scenes[3][3] = "biz_date=:day8 AND record_type='A'"
        self.scenes.append(["S04", "T02", "代理", "biz_date=:day8 AND record_type='B'", "代理组"])
        for r in self.links[-6:]:
            self.links.append(["S04", *r[1:]])
        a = self.read()
        self.assertTrue(a["stats"]["exclusive"])
        self.assertEqual(a["overlaps"], [])
        self.assertIn("共用主表", str(a["branches"][0]["alerts"]))

    def test_same_named_table_across_systems_without_roles_needs_review(self):
        self.links[-1][2] = "网贷"
        row = self.read()["branches"][0]
        self.assertFalse(row["ready"])
        self.assertEqual(len(row["sources"]), 2)
        self.assertIn("跨系统同名表", str(row["alerts"]))

    def test_prose_is_a_clue_only_and_export_not_reimported_as_mapping(self):
        self.links[-2][12] = "需核实是否先 SUM(流水)"
        a = self.read()
        self.assertEqual(a["stats"]["hints"], 1)
        self.assertEqual(a["stats"]["gaps"], 0)
        self.assertTrue(a["fields"][-2]["cells"][0]["hint"])
        excel = self.excel()
        self.assertEqual([s["name"] for s in excel], ["场景矩阵", "范围与边界", "待核实清单", "工作簿依据"])
        self.assertIn("明细唯一键", str(excel[2]))
        self.assertEqual(len(bp.convert(dict(sheets=excel, warnings=[]))["sheets"]), 4)

    def test_wide_target_splits_across_sheets(self):
        new = self.add([["A" + str(i), "补访", "", "负责人"] for i in range(36)])
        excel = self.excel(book=new)
        self.assertEqual(len(excel), 7)
        self.assertEqual(excel[3]["rows"][0][-1], "A35 · 补访")
        self.assertEqual(len(excel[4]["rows"]), 38)

    def test_no_duplicate_or_overwrite_and_permission(self):
        for group in [
            [["A", "信贷", "", ""]],
            [["s03", "自营", "", "业务部"]],
            [["A", "甲", "", "经办"], ["a", "乙", "", "经办"]],
            [],
        ]:
            with self.subTest(group=group), self.assertRaises(ValueError):
                self.add(group)
        with self.assertRaises(ValueError):
            self.read(table="unknown")
        viewer = team.Principal("v", "查看", False, {"p": "viewer"})
        for endpoint in ["matrixAdd", "matrixSheet"]:
            with self.assertRaises(team.Denied):
                access.guard(None, viewer, "/api/mapping/" + endpoint, dict(project="p"))
