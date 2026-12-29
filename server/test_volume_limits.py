"""体量上限可配置，材料与核对按块流式处理。作者：张彦龙。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import materials, quality, quality_core, volume_limits, workbench
from .test_job_wait import await_job
from .test_quality import config, rule


class VolumeLimits(unittest.TestCase):
    def test_defaults_cover_ten_million_rows(self):
        self.assertGreaterEqual(volume_limits.DEFAULT_MATERIAL_ROWS, 10_000_000)
        self.assertGreaterEqual(volume_limits.DEFAULT_MATERIAL_BYTES, 1024 * 1024 * 1024)
        self.assertGreaterEqual(materials.MAX_RECORDS, 10_000_000)
        self.assertGreaterEqual(materials.MAX_INPUT, 1024 * 1024 * 1024)
        self.assertGreaterEqual(quality_core.MAX_FINDINGS, 10_000_000)
        self.assertGreaterEqual(volume_limits.DEFAULT_TABLE_FIELDS, 2048)
        self.assertGreaterEqual(volume_limits.DEFAULT_SCENE_FIELDS, 2048)
        self.assertGreaterEqual(volume_limits.DEFAULT_MATERIAL_COLS, 2048)
        self.assertGreaterEqual(volume_limits.DEFAULT_XLSX_COLS, 2048)

    def test_invalid_environment_is_rejected(self):
        with patch.dict(os.environ, {"RESOFT_MATERIAL_MAX_ROWS": "0"}):
            with self.assertRaisesRegex(ValueError, "RESOFT_MATERIAL_MAX_ROWS"):
                volume_limits.material_rows()
        with patch.dict(os.environ, {"RESOFT_MATERIAL_MAX_BYTES": "abc"}):
            with self.assertRaisesRegex(ValueError, "RESOFT_MATERIAL_MAX_BYTES"):
                volume_limits.material_bytes()

    def test_environment_override_is_read_at_process_start(self):
        env = os.environ | {
            "RESOFT_MATERIAL_MAX_ROWS": "12",
            "RESOFT_MATERIAL_MAX_BYTES": str(2 * 1024 * 1024),
            "RESOFT_QUALITY_MAX_FINDINGS": "9",
        }
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "from server import materials, quality_core; print(materials.MAX_RECORDS, materials.MAX_INPUT, quality_core.MAX_FINDINGS)",
            ],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), f"12 {2 * 1024 * 1024} 9")

    def test_row_cap_stops_without_truncating(self):
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成体量")["id"]
                body = "id,amt\n" + "".join(f"{i:04d},1.00\n" for i in range(6))
                raw = body.encode()
                doc = materials.store(service, project, "rows.csv", len(raw), io.BytesIO(raw))
                with patch.object(materials, "MAX_RECORDS", 5):
                    with self.assertRaisesRegex(ValueError, "单表上限为 5 条"):
                        with materials.table(service, project, doc, {"id": doc["id"]}) as (_, rows):
                            list(rows)
                with materials.table(service, project, doc, {"id": doc["id"]}) as (_, rows):
                    self.assertEqual(sum(1 for _ in rows), 6)
            finally:
                service.workers.shutdown()

    def test_byte_cap_rejects_before_keeping_partial_file(self):
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成字节")["id"]
                raw = b"id,amt\n0001,1.00\n"
                with patch.object(materials, "MAX_INPUT", 8):
                    with self.assertRaisesRegex(ValueError, "上限"):
                        materials.store(service, project, "big.csv", len(raw), io.BytesIO(raw))
                saved = materials.store(service, project, "ok.csv", len(raw), io.BytesIO(raw))
                self.assertEqual(saved["size"], len(raw))
            finally:
                service.workers.shutdown()

    def test_quality_streams_past_old_preview_chunk(self):
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成分块")["id"]
                lines = ["id,amt"] + [f"{i:04d},1.00" for i in range(1600)]
                raw = ("\n".join(lines) + "\n").encode()
                doc = materials.store(service, project, "chunk.csv", len(raw), io.BytesIO(raw))
                plan = config(rule("money"))
                args = dict(project=project, plan=plan, actor="体量测试", source=dict(id=doc["id"]))
                digest = quality.handle(service, dict(op="check", **args))["digest"]
                key = quality.handle(service, dict(op="submit", confirmed=True, digest=digest, **args))["id"]
                run = await_job(lambda: quality.handle(service, dict(project=project, op="detail", id=key)))
                self.assertEqual(run["state"], "ready", run.get("step"))
                self.assertEqual(run["summary"]["rows"], 1600)
            finally:
                service.workers.shutdown()

    def test_snapshot_matches_process_limits(self):
        snap = volume_limits.snapshot()
        self.assertEqual(snap["materialBytes"], materials.MAX_INPUT)
        self.assertEqual(snap["materialRows"], materials.MAX_RECORDS)
        self.assertEqual(snap["qualityFindings"], quality_core.MAX_FINDINGS)
        self.assertEqual(snap["tableFields"], volume_limits.table_fields())
        self.assertEqual(snap["sceneFields"], volume_limits.scene_fields())
        self.assertEqual(snap["materialCols"], volume_limits.material_cols())
        self.assertEqual(snap["xlsxCols"], volume_limits.xlsx_cols())
        self.assertGreaterEqual(volume_limits.page_cap(snap["qualityFindings"]), 800_000)

    def test_evidence_access_follows_configured_caps(self):
        with tempfile.TemporaryDirectory() as folder:
            service = workbench.Workbench(folder)
            try:
                project = service.new_project("合成证据")["id"]
                raw = "id,天数,状态\n001,,01\n002,,\n".encode()
                doc = materials.store(service, project, "cond.csv", len(raw), io.BytesIO(raw))
                plan = config(rule("required_if", "天数", "状态=01", message="逾期天数"))
                args = dict(project=project, plan=plan, actor="体量测试", source=dict(id=doc["id"]))
                digest = quality.handle(service, dict(op="check", **args))["digest"]
                key = quality.handle(service, dict(op="submit", confirmed=True, digest=digest, **args))["id"]
                run = await_job(lambda: quality.handle(service, dict(project=project, op="detail", id=key)))
                self.assertEqual(run["state"], "ready", run.get("step"))
                hit = quality.handle(service, dict(project=project, op="rows", id=key))["items"][0]["id"]
                proof = quality.handle(service, dict(project=project, op="inspect", id=key, hit=hit))
                self.assertEqual(proof["current"]["values"]["id"], "001")
                opened = quality.handle(
                    service, dict(project=project, op="inspect", id=key, condition="A01", line=3)
                )
                self.assertEqual(opened["current"]["line"], 3)
                with self.assertRaisesRegex(ValueError, "本轮不存在该项证据"):
                    quality.handle(service, dict(project=project, op="inspect", id=key, hit=2_000_001))
                with self.assertRaisesRegex(ValueError, "该行不在本轮触发值待核"):
                    quality.handle(
                        service, dict(project=project, op="inspect", id=key, condition="A01", line=2_000_001)
                    )
                with patch.object(quality_core, "MAX_FINDINGS", 1):
                    with self.assertRaisesRegex(ValueError, "请选择证据行"):
                        quality.handle(service, dict(project=project, op="inspect", id=key, hit=2))
                    with self.assertRaisesRegex(ValueError, "页码无效"):
                        quality.handle(service, dict(project=project, op="rows", id=key, page=2))
                with patch.object(materials, "MAX_RECORDS", 2):
                    with self.assertRaisesRegex(ValueError, "请选择本轮条件规则的待核源行"):
                        quality.handle(
                            service, dict(project=project, op="inspect", id=key, condition="A01", line=3)
                        )
                self.assertGreaterEqual(quality_core.MAX_FINDINGS, 2_000_001)
                self.assertGreaterEqual(materials.MAX_RECORDS, 2_000_001)
            finally:
                service.workers.shutdown()
