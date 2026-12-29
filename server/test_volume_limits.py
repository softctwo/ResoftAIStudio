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
