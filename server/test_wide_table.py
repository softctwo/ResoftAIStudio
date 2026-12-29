"""合成宽表：800 列材料、600 字段目标表与可配置列上限。作者：张彦龙。"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from unittest.mock import patch

from server import analysis_tools, etl_design, mapping_engine, mapping_store, materials, standard_spec, volume_limits, workbench
from server.test_extracts import example
from server.test_mapping_engine import field


def mapping_rows(count):
    rows = [field("id", "id", "直接映射", key="PK", rowNo=1)]
    for n in range(1, count):
        rows.append(field(f"c{n}", f"s{n}", "直接映射", rowNo=n + 1))
    return rows


def standard_rows(count):
    rows = []
    for n in range(count):
        rows.append(
            (
                n + 2,
                [
                    "RPT_WIDE",
                    "合成宽表",
                    "演示",
                    "id" if n == 0 else f"c{n}",
                    "主键" if n == 0 else f"字段{n}",
                    "VARCHAR(32)",
                    "Y" if n == 0 else "N",
                    "Y" if n == 0 else "N",
                ],
            )
        )
    return rows


class WideTableLimits(unittest.TestCase):
    def test_defaults_cover_wide_tables(self):
        self.assertGreaterEqual(volume_limits.table_fields(), 2048)
        self.assertGreaterEqual(volume_limits.scene_fields(), 2048)
        self.assertGreaterEqual(volume_limits.material_cols(), 2048)
        self.assertGreaterEqual(volume_limits.xlsx_cols(), 2048)

    def test_csv_material_accepts_800_headers(self):
        headers = [f"c{n}" for n in range(800)]
        body = ",".join(headers) + "\n" + ",".join("1" for _ in headers) + "\n"
        raw = body.encode()
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成宽表材料")["id"]
                doc = materials.store(service, project, "wide.csv", len(raw), io.BytesIO(raw))
                with materials.table(service, project, doc, {"id": doc["id"]}) as (found, rows):
                    self.assertEqual(found, headers)
                    self.assertEqual(next(rows)[1], ["1"] * 800)
            finally:
                service.workers.shutdown()

    def test_csv_material_rejects_over_configured_cap(self):
        headers = [f"c{n}" for n in range(9)]
        raw = (",".join(headers) + "\n").encode()
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成列上限")["id"]
                doc = materials.store(service, project, "over.csv", len(raw), io.BytesIO(raw))
                with patch.dict(os.environ, {"RESOFT_MATERIAL_MAX_COLS": "8"}):
                    with self.assertRaisesRegex(ValueError, "2 至 8"):
                        with materials.table(service, project, doc, {"id": doc["id"]}):
                            pass
            finally:
                service.workers.shutdown()

    def test_mapping_compiles_600_fields(self):
        rows = mapping_store.prepare(mapping_rows(600))
        result = mapping_engine.inspect_rows(rows)
        self.assertEqual(result["summary"]["errorCount"], 0, result["issues"][:3])
        self.assertEqual(len(result["fields"]), 600)
        ran = mapping_engine.run(rows, 1)
        self.assertEqual(ran["metrics"][1]["value"], "600")

    def test_mapping_preflight_blocks_sqlite_column_limit(self):
        rows = mapping_store.prepare(mapping_rows(volume_limits.sqlite_columns() + 1))
        result = mapping_engine.inspect_rows(rows)
        self.assertGreater(result["summary"]["errorCount"], 0)
        self.assertTrue(any("SQLite 执行上限" in i["message"] for i in result["issues"]))
        with self.assertRaisesRegex(ValueError, "SQLite 执行上限"):
            mapping_engine.run(rows, 1)

    def test_trim_projection_exceeds_sqlite_result_limit(self):
        rows = [field("id", "id", "直接映射", key="PK", rowNo=1)]
        for n in range(1, 1100):
            rows.append(field(f"c{n}", f"s{n}", "去空格", rowNo=n + 1))
        prepared = mapping_store.prepare(rows)
        result = mapping_engine.inspect_rows(prepared)
        self.assertEqual(result["summary"]["errorCount"], 0, result["issues"][:3])
        ran = mapping_engine.run(prepared, 1)
        self.assertEqual(ran["metrics"][1]["value"], "1100")
        _, plans = mapping_engine._compile(prepared)
        self.assertGreater(mapping_engine.projection_width(plans[0]), volume_limits.sqlite_columns())
        with patch.object(volume_limits, "sqlite_columns", return_value=20):
            scene = etl_design.Workbook(example(), 1, "2026-11-30").scene("S01")
        self.assertFalse(scene.info["ready"])
        self.assertTrue(any("联调投影" in i["message"] for i in scene.issues))

    def test_mapping_rejects_over_table_cap(self):
        with patch.object(volume_limits, "table_fields", return_value=8):
            result = mapping_engine.inspect_rows(mapping_rows(9))
        self.assertTrue(any("单表超过 8 个映射字段" in i["message"] for i in result["issues"]))

    def test_standard_accepts_600_fields(self):
        tables = standard_spec.contract(None, standard_rows(600))
        self.assertEqual(len(tables), 1)
        self.assertEqual(len(tables[0]["fields"]), 600)

    def test_analysis_accepts_800_columns(self):
        headers = ["id"] + [f"c{n}" for n in range(799)]
        data = ",".join(headers) + "\n" + ",".join("1" for _ in headers)
        payload = dict(data=data, rules="id,field,check,arg,message\nR,c798,required,,末列非空")
        self.assertEqual(analysis_tools.run("test", payload)["issues"], 0)
