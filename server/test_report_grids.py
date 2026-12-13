from __future__ import annotations

import base64
import copy
import io
import unittest
from zipfile import ZipFile

from . import (
    test_batches,
    mapping_excel,
    materials,
    grid_sheet,
    grid_example,
    delta_facts,
    delta_files,
    delta_math,
    rerun_plan,
)


class Matrices(unittest.TestCase):
    setUp = test_batches.BatchTests.setUp
    call = test_batches.BatchTests.call
    upload = test_batches.BatchTests.upload
    done = test_batches.BatchTests.done
    archive = test_batches.BatchTests.archive
    confirm = test_batches.BatchTests.confirm

    def fixture(self):
        docs = self.call("gridDemo")
        plan = dict(
            name="余额核对",
            date="2026-09-30",
            org="0017",
            currency="CNY",
            report="EX01",
            units=dict(left="元", right="万元"),
            scheme="历史报送",
            layouts={},
        )
        for k, d in docs.items():
            plan[k] = dict(id=d["id"], sheet=d["sheets"][0]["name"])
            view = self.call("gridInspect", source=plan[k])
            self.assertEqual(view["markers"]["org"]["cell"], "B2")
            self.assertEqual(view["markers"]["date"]["value"], plan["date"])
            self.assertEqual(view["markers"]["unit"]["cell"], "D2")
            self.assertEqual(len(view["options"]), 1)
            self.assertEqual(view["options"][0]["layout"]["area"], "C6:D10")
            plan["layouts"][k] = view["options"][0]["layout"]
        return plan

    def run_grid(self, note="", **req):
        check = self.call("gridCheck", **req)
        return self.done(self.call("gridSubmit", **req, stamp=check["stamp"], confirmed=True, note=note))

    def test_compare_reorder_locations_handover_investigation_and_retest(self):
        plan = self.fixture()
        check = self.call("gridCheck", plan=plan)
        self.assertEqual((check["summary"]["moved"], check["summary"]["matched"]), (10, 10))
        self.assertEqual(check["sources"]["left"]["empty"], 1)
        self.assertFalse(check["summary"]["needsNote"])
        run = self.run_grid(plan=plan, note="表样底稿专属依据")
        self.assertEqual(run["summary"]["reasons"], {"金额差异": 2, "金额无效": 1, "一致": 7})
        self.assertEqual(run["demo"], 4)
        self.assertEqual(len(run["links"]), 2)
        self.assertEqual(run["config"]["grid"]["stamp"], check["stamp"])
        found = self.call("records", id=run["id"], q="个人贷款", filter="diff")
        self.assertEqual(found["total"], 1)
        row = found["items"][0]
        self.assertEqual(
            (row["leftAddr"], row["rightAddr"], row["delta"]), ("余额表!C7", "余额表!D7", "-1000")
        )
        self.assertEqual(row["key"], ["0017", "EX01", "02", "A", "CNY"])
        record = self.call("evidence", id=run["id"], k=row["k"])
        self.assertEqual(record["record"]["leftAddr"], row["leftAddr"])
        origin = self.call("gridTrace", id=run["id"], k=row["k"])
        self.assertEqual(origin["left"]["raw"], "435000")
        self.assertEqual(origin["right"]["addr"], "D7")
        self.assertIn("个人贷款", str(origin["left"]["rows"]))
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.call("gridTrace", id=run["id"], k="[]")
        self.assertEqual(record["sources"]["right"][0]["raw"], "43.6")
        self.assertEqual(self.call("records", id=run["id"], q="余额表!D6", filter="diff")["total"], 1)
        keys = [r["k"] for r in self.call("records", id=run["id"], filter="diff")["items"]]
        with self.s.db() as db:
            self.assertFalse(rerun_plan.catalog(db, self.p)["items"])
            facts = delta_facts.prepare(self.s, db, self.p, dict(run=run["id"], keys=keys), verify=True)
        self.assertTrue(facts["run"]["matrix"])
        self.assertEqual(facts["items"][0]["leftAddr"], "余额表!C7")
        proof = delta_math.compare(facts["items"], {})
        self.assertTrue(proof["nonAdditive"])
        self.assertIsNone(proof["totals"]["net"])
        self.assertIsNone(proof["groups"][0]["totals"]["gross"])
        self.assertIn("余额表!C7", next(iter(delta_files.roundtrip(facts, {}).values()))[1])
        files = self.archive(run, "internal", confirmed=True)
        self.assertIn("余额表!C7", files["底稿/核对全量.csv"].decode())
        self.assertIn("个人贷款 / 期末", files["底稿/表样取值定位.csv"].decode())
        self.assertEqual(len(files["底稿/表样取值定位.csv"].decode().splitlines()), 21)
        for name, data in self.archive(run).items():
            if name.endswith((".xlsx", ".docx")):
                with ZipFile(io.BytesIO(data)) as z:
                    for member in z.namelist():
                        for secret in ("余额表!C7", "个人贷款", "表样底稿专属依据", "0017"):
                            self.assertNotIn(secret.encode(), z.read(member))
        left = dict(id=self.call("gridDemo", repair=True)["left"]["id"], sheet="余额表")
        with self.assertRaisesRegex(ValueError, "通过报表表样"):
            self.call("submit", parent=run["id"], left=left)
        v2 = self.run_grid(parent=run["id"], left=left, plan=dict(date="1900-01-01"))
        self.assertEqual(v2["summary"]["diff"], 0)
        self.assertEqual(v2["summary"]["changes"]["未再检出"], 3)
        self.assertEqual(v2["config"]["right"], run["config"]["right"])
        self.assertEqual(v2["config"]["date"], plan["date"])
        self.assertEqual(self.call("evidence", id=v2["id"], k=row["k"])["prior"]["leftAddr"], "余额表!C7")
        with self.assertRaisesRegex(ValueError, "已有新的复测"):
            self.call("gridCheck", parent=run["id"], left=left)

    def test_stale_approval_identity_and_project_boundary(self):
        plan = self.fixture()
        check = self.call("gridCheck", plan=plan)
        self.assertTrue(check["demo"])
        for key, value in (
            ("org", "17"),
            ("currency", "USD"),
            ("report", "EX02"),
            ("date", "2026-09-29"),
            ("units", dict(left="千元", right="万元")),
        ):
            with self.assertRaisesRegex(ValueError, "与声明"):
                self.call("gridCheck", plan=plan | {key: value})
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.call("gridSubmit", plan=plan | dict(tolerance="1000"), confirmed=True, stamp=check["stamp"])
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.call("gridSubmit", plan=plan, confirmed=1, stamp=check["stamp"])
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.call("gridCheck", plan=plan, project=self.q)
        with self.assertRaisesRegex(ValueError, "独立"):
            self.call("gridCheck", plan=plan | dict(right=plan["left"]))
        doc = self.call("gridDemo")["left"]
        materials.verify(self.s, self.p, doc).write_bytes(b"lost")
        with self.assertRaisesRegex(ValueError, "缺失"):
            self.call("gridSubmit", plan=plan, confirmed=True, stamp=check["stamp"])
        self.assertFalse(self.call("index")["items"])

    def test_sparse_points_single_and_cross_name(self):
        plan = self.fixture()
        plan["layouts"] = dict(
            left=dict(kind="pins", pins="02 A C7 本次名称\n03 B D6 空白"),
            right=dict(kind="pins", pins="02 A D7 历史名称\n04 A D9 新口径"),
        )
        check = self.call("gridCheck", plan=plan)
        self.assertEqual(
            [check["summary"][k] for k in ("matched", "renamed", "leftOnly", "rightOnly")], [1, 1, 1, 1]
        )
        with self.assertRaisesRegex(ValueError, "依据"):
            self.run_grid(plan=plan)
        out = self.run_grid(plan=plan, note="审批单已核对不同表样的指标编码")
        self.assertEqual(out["summary"]["total"], 3)
        for bad in ("02 A C7\n02 A D7", "02 A C7\n03 B C7", "02 A B4", "02 A Z12", "01"):
            other = copy.deepcopy(plan)
            other["layouts"]["left"]["pins"] = bad
            with self.assertRaises(ValueError):
                self.call("gridCheck", plan=other)

    def test_codes_names_money_merge_and_invalid_matrix(self):
        d = dict(
            rows=[
                ["", "", "本币", ""],
                ["行次", "项目", "AA", "BB"],
                ["01", "甲", "0", "13"],
                ["02", "乙", "", "-"],
            ],
            merges=["C1:D1"],
        )
        spec = dict(area="C3:D4", rowCode="A", rowName="B", colCode=2, colName=1)
        self.assertEqual(grid_sheet.extract(d, spec)[1]["01", "BB"], (3, 4, "甲", "本币"))
        for change in (
            dict(area="B3:D4"),
            dict(colCode=3),
            dict(area="C3:C8"),
            dict(rowName="A"),
            dict(colName=2),
            dict(rowCode="*"),
            dict(colName="非数"),
        ):
            with self.assertRaises(ValueError):
                grid_sheet.extract(d, spec | change)
        for merge in ("A3:A4", "B2:C2", "D3:D4"):
            with self.assertRaisesRegex(ValueError, "合并"):
                grid_sheet.extract(d | dict(merges=[merge]), spec)
        d["rows"][3][0] = "01"
        with self.assertRaisesRegex(ValueError, "重复"):
            grid_sheet.extract(d, spec)
        d["rows"][3][0] = ""
        with self.assertRaisesRegex(ValueError, "缺少编码"):
            grid_sheet.extract(d, spec)

    def test_retest_preserves_axis_and_same_workbook_different_sheets(self):
        def sheet(stage):
            b = base64.b64encode(grid_example.example(stage)).decode()
            return mapping_excel.read_workbook("a.xlsx", b)["sheets"][0]

        plan = self.fixture()
        left, right = sheet(1), sheet(0)
        right["name"] = "比较表"
        doc = self.upload(mapping_excel.write_workbook([left, right]), "两侧.xlsx")
        plan.update(
            left=dict(id=doc["id"], sheet=left["name"]), right=dict(id=doc["id"], sheet=right["name"])
        )
        run = self.run_grid(plan=plan)
        self.assertFalse(run["demo"])
        change = sheet(2)
        change["rows"][6][0] = "不同含义"
        replace = self.upload(mapping_excel.write_workbook([change]), "新版.xlsx")
        with self.assertRaisesRegex(ValueError, "名称范围"):
            self.call("gridCheck", parent=run["id"], left=dict(id=replace["id"], sheet="余额表"))
        with self.assertRaisesRegex(ValueError, "锁定工作表"):
            self.call("gridCheck", parent=run["id"], left=plan["right"])
        with self.assertRaisesRegex(ValueError, "分开处理"):
            self.call(
                "gridCheck",
                parent=run["id"],
                left=dict(id=self.call("gridDemo", repair=True)["left"]["id"], sheet="余额表"),
            )

    def test_hidden_underlying_rows_and_preview_limits(self):
        b = io.BytesIO()
        with ZipFile(io.BytesIO(grid_example.example(0))) as z, ZipFile(b, "w") as new:
            for f in z.namelist():
                raw = z.read(f)
                if f.endswith("sheet1.xml"):
                    raw = raw.replace(b'<row r="6"', b'<row hidden="1" r="6"')
                new.writestr(f, raw)
        doc = self.upload(b.getvalue(), "有隐藏.xlsx")
        with self.assertRaisesRegex(ValueError, "隐藏"):
            self.call("gridInspect", source=dict(id=doc["id"], sheet="余额表"))
        plan = self.fixture()
        with self.assertRaisesRegex(ValueError, "超出"):
            self.call("gridInspect", source=plan["left"], start=-1)

    # A partial rectangle can hide a matching subtotal from both sides.
    def test_adjacent_omissions_need_an_explanation(self):
        plan = self.fixture()
        for layout in plan["layouts"].values():
            layout["area"] = "C6:D9"
        info = self.call("gridCheck", plan=plan)
        self.assertEqual(info["sources"]["left"]["outside"], ["B10"])
        self.assertEqual(info["sources"]["right"]["outside"], ["A10"])
        with self.assertRaisesRegex(ValueError, "相邻编码"):
            self.run_grid(plan=plan)
        out = self.run_grid(plan=plan, note="合计行由另一组在报表二中单独核对")
        self.assertIn("表样取值", [x["label"] for x in out["checks"] if x["status"] == "explain"])

    def test_typed_percentage_is_not_a_monetary_amount(self):
        from xml.etree import ElementTree as ET

        data = io.BytesIO()
        with ZipFile(io.BytesIO(grid_example.example(1))) as z, ZipFile(data, "w") as new:
            for f in z.namelist():
                raw = z.read(f)
                if f.endswith("styles.xml"):
                    root = ET.fromstring(raw)
                    root.find("{*}cellXfs")[0].set("numFmtId", "10")
                    raw = ET.tostring(root)
                if f.endswith("sheet1.xml"):
                    root = ET.fromstring(raw)
                    cell = root.find(".//{*}c[@r='C6']")
                    cell.clear()
                    cell.attrib.update(r="C6", s="0", t="n")
                    ET.SubElement(cell, cell.tag[:-1] + "v").text = "0.07"
                    raw = ET.tostring(root)
                new.writestr(f, raw)
        plan = self.fixture()
        left = self.upload(data.getvalue(), "含百分比.xlsx")
        right = self.upload(
            mapping_excel.write_workbook([dict(name="余额表", rows=[["A", "B"], ["1", "2"]])]), "备用.xlsx"
        )
        plan["left"]["id"] = left["id"]
        plan["right"]["id"] = right["id"]
        with self.assertRaisesRegex(ValueError, "C6 是百分比"):
            self.call("gridCheck", plan=plan)
