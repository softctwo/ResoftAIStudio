"""现场接入包的安装检查、只读样例、快照演练和验收记录。不安装 dbx，不写凭证明文。

作者：张彦龙
"""

from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import dbx_onsite


class Onsite(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_doctor_without_dbx_points_to_synthetic_fallback(self):
        with patch.object(dbx_onsite.shutil, "which", return_value=None):
            report = dbx_onsite.doctor()
        self.assertFalse(report["available"])
        self.assertIn("合成", report["reason"])
        self.assertFalse(report["storesPlaintextSecrets"])
        self.assertTrue(report["readonly"])

    def test_samples_contain_no_plaintext_secrets(self):
        folder = self.root / "kit"
        result = dbx_onsite.write_samples(folder, "proj-01")
        self.assertFalse(result["storesPlaintextSecrets"])
        blob = ""
        for name in ("sqlite-snapshot.example.json", "dbx-readonly.example.json"):
            blob += (folder / name).read_text(encoding="utf-8")
        lowered = blob.casefold()
        for word in ("password", "passwd", "dsn", "secret"):
            self.assertNotIn(word, lowered)
        sqlite_cfg = json.loads((folder / "sqlite-snapshot.example.json").read_text(encoding="utf-8"))
        self.assertEqual(sqlite_cfg["links"]["memory"]["engine"], "sqlite")
        self.assertTrue(Path(sqlite_cfg["links"]["memory"]["file"]).is_file())

    def test_accept_sqlite_snapshot_covers_find_summary_and_trace(self):
        output = self.root / "accept.json"
        record = dbx_onsite.accept("proj-01", str(output))
        saved = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(saved["result"], "通过")
        self.assertEqual(saved["mode"], "sqlite-snapshot")
        self.assertFalse(saved["storesPlaintextSecrets"])
        ids = {item["id"] for item in saved["checks"]}
        self.assertTrue({"install", "fallback", "find", "preview", "summary", "trace"} <= ids)
        self.assertNotIn("password", output.read_text(encoding="utf-8").casefold())
        self.assertEqual(record["result"], "通过")

    def test_accept_rejects_secret_fields_and_missing_dbx_config(self):
        bad = self.root / "bad.json"
        bad.write_text(
            json.dumps(
                dict(
                    version=1,
                    links=dict(memory=dict(engine="sqlite", file=str(self.root / "x.sqlite3"), password="x")),
                    profiles=[],
                )
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "口令"):
            dbx_onsite.accept("proj-01", str(self.root / "bad-accept.json"), config=str(bad))
        dbx_cfg = dbx_onsite.sample_dbx("proj-01")
        cfg = self.root / "dbx.json"
        cfg.write_text(json.dumps(dbx_cfg), encoding="utf-8")
        with patch.object(dbx_onsite, "locate_dbx", return_value=dict(available=False, binary="", version="", reason=dbx_onsite.FALLBACK)):
            with self.assertRaisesRegex(ValueError, "合成"):
                dbx_onsite.accept("proj-01", str(self.root / "dbx-accept.json"), config=str(cfg))

    def test_accept_uses_generated_sqlite_sample(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        output = self.root / "from-sample.json"
        record = dbx_onsite.accept(
            "proj-01",
            str(output),
            config=str(folder / "sqlite-snapshot.example.json"),
        )
        self.assertEqual(record["result"], "通过")
        self.assertEqual(record["mode"], "sqlite-snapshot")
        ids = {item["id"] for item in record["checks"]}
        self.assertTrue({"find", "preview", "summary", "trace"} <= ids)

    def test_dbx_config_runs_schema_check_when_cli_is_present(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        cfg = folder / "dbx-readonly.example.json"
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        binary = self.root / "dbx"
        state = self.root / "state"
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o700)
        state.mkdir()
        raw["links"]["reporting"]["binary"] = str(binary)
        raw["links"]["reporting"]["state"] = str(state)
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        drilled = dict(
            profile="reporting",
            checks=[
                dict(id="find", ok=True, detail="已按业务名称检索已登记视图和字段"),
                dict(id="preview", ok=True, detail="汇总问句已返回预览 SQL，尚未取数"),
                dict(id="summary", ok=True, detail="确认后已完成只读汇总取数"),
                dict(id="tracePreview", ok=True, detail="单笔追查已返回预览 SQL，尚未取数"),
                dict(id="trace", ok=True, detail="确认后已完成单笔跨层追查"),
            ],
            previewSql="SELECT 1",
        )
        with (
            patch.object(
                dbx_onsite,
                "locate_dbx",
                return_value=dict(
                    available=True,
                    binary=str(binary),
                    version="dbx 0",
                    reason="",
                ),
            ),
            patch.object(dbx_onsite.cx, "check_registration", return_value=[dict(profile="reporting")]),
            patch.object(dbx_onsite, "_sandbox_drill", return_value=drilled),
        ):
            record = dbx_onsite.accept(
                "proj-01", str(self.root / "dbx-ok.json"), config=str(cfg)
            )
        self.assertEqual(record["mode"], "dbx")
        self.assertEqual(record["result"], "通过")
        self.assertTrue(record["dbxAvailable"])

    def test_cli_doctor_and_existing_output(self):
        with patch.object(dbx_onsite.shutil, "which", return_value=None):
            report = dbx_onsite.command(
                dbx_onsite.argparse.Namespace(
                    doctor=True,
                    sample=None,
                    accept=False,
                    binary=None,
                    project=None,
                    config=None,
                    output=None,
                )
            )
        self.assertFalse(report["available"])
        output = self.root / "once.json"
        dbx_onsite.accept("proj-01", str(output))
        with self.assertRaises(FileExistsError):
            dbx_onsite.accept("proj-01", str(output))
        previous = os.environ.get("RESOFT_DBX_CONFIG")
        dbx_onsite.accept("proj-01", str(self.root / "again.json"))
        self.assertEqual(os.environ.get("RESOFT_DBX_CONFIG"), previous)

    def test_accept_uses_authorized_orgs_when_fixture_orgs_are_partial(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        cfg = folder / "sqlite-snapshot.example.json"
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        raw["profiles"][0]["orgs"] = ["001"]
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        record = dbx_onsite.accept(
            "proj-01", str(self.root / "org-accept.json"), config=str(cfg)
        )
        self.assertEqual(record["result"], "通过")

    def test_accept_keeps_only_requested_project_profiles(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        cfg = folder / "sqlite-snapshot.example.json"
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        other = json.loads(json.dumps(raw["profiles"][0]))
        other["project"] = "proj-02"
        raw["profiles"].append(other)
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        record = dbx_onsite.accept(
            "proj-01", str(self.root / "multi-accept.json"), config=str(cfg)
        )
        self.assertEqual(record["result"], "通过")

    def test_trace_fails_when_business_key_is_absent(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        snapshot = folder / "snapshot.sqlite3"
        with closing(sqlite3.connect(snapshot)) as db:
            for table, column in (
                ("DEMO_CREDIT", "BILL_NO"),
                ("DEMO_ONLINE", "LOAN_ID"),
                ("DEMO_LOANS", "LOAN_NO"),
                ("DEMO_RECORDS", "CONTRACT_NO"),
            ):
                db.execute(f'DELETE FROM "{table}" WHERE "{column}"=?', ("000204",))
            db.commit()
        with self.assertRaisesRegex(ValueError, "追查"):
            dbx_onsite.accept(
                "proj-01",
                str(self.root / "miss-accept.json"),
                config=str(folder / "sqlite-snapshot.example.json"),
            )

    def test_accept_uses_configured_dbx_binary_outside_path(self):
        folder = self.root / "kit"
        dbx_onsite.write_samples(folder, "proj-01")
        cfg = folder / "dbx-readonly.example.json"
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        binary = self.root / "dbx"
        state = self.root / "state"
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o700)
        state.mkdir()
        raw["links"]["reporting"]["binary"] = str(binary)
        raw["links"]["reporting"]["state"] = str(state)
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        drilled = dict(
            profile="reporting",
            checks=[dict(id="trace", ok=True, detail="确认后已完成单笔跨层追查")],
            previewSql="SELECT 1",
        )
        with (
            patch.object(dbx_onsite.shutil, "which", return_value=None),
            patch.object(
                dbx_onsite.cx, "check_registration", return_value=[dict(profile="reporting")]
            ),
            patch.object(dbx_onsite, "_sandbox_drill", return_value=drilled),
        ):
            record = dbx_onsite.accept(
                "proj-01", str(self.root / "dbx-bin.json"), config=str(cfg)
            )
        self.assertEqual(record["mode"], "dbx")
        self.assertTrue(record["dbxAvailable"])
