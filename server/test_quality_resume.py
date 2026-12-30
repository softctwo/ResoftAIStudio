"""服务重启后质量测试保留分片并从断点续跑。全部输入为合成数据。作者：张彦龙。"""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from .test_job_wait import await_job
from . import access, materials, quality, quality_core, quality_wire, workbench


def rule(check="money", field="amt", arg="", **opts):
    return dict(id="A01", field=field, check=check, arg=arg, message="核对金额口径") | opts


def config(*rules, keys=None):
    return dict(name="信贷日终", keys=["id"] if keys is None else keys, rules=list(rules) or [rule()])


def sheet(rows):
    lines = ["id,amt"]
    for n in range(1, rows + 1):
        lines.append(f"{n:04d},{'x' if n % 17 == 0 else n}")
    return "\n".join(lines) + "\n"


class QualityResume(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.service = workbench.Workbench(self.root)
        self.addCleanup(lambda: self.service.workers.shutdown(wait=True))
        self.project = self.service.new_project("合成续跑组")["id"]

    def call(self, op, **data):
        body = dict(op=op, actor="测试甲", project=self.project) | data
        access.guard(self.service, None, "/api/quality", body)
        return quality.handle(self.service, body)

    def source(self, raw):
        data = raw.encode()
        item = materials.store(self.service, self.project, "日终.csv", len(data), io.BytesIO(data))
        return {"id": item["id"]}

    def prepare(self, source, plan=None, parent=""):
        body = dict(source=source, parent=parent, confirmed=True)
        if plan is not None or not parent:
            body["plan"] = plan or config()
        return body | dict(digest=self.call("check", **body)["digest"])

    def finish(self, ident):
        return await_job(lambda: self.call("detail", id=ident), timeout=30)

    def reboot(self):
        self.service.workers.shutdown(wait=True)
        self.service = workbench.Workbench(self.root)

    def partial(self, ident):
        return self.root / self.project / "quality" / (ident + ".partial")

    def stored_rows(self, ident):
        path = self.partial(ident)
        if not path.is_file():
            return 0
        with closing(sqlite3.connect(path)) as db:
            try:
                return db.execute("SELECT count(*) FROM records").fetchone()[0]
            except sqlite3.Error:
                return 0

    def interrupt_after(self, ident, mark):
        with self.service.db() as db:
            cfg = json.loads(db.execute("SELECT config FROM quality_runs WHERE id=?", (ident,)).fetchone()[0])
            doc = materials.get(db, self.project, cfg["source"]["id"])
        folder = self.root / self.project / "quality"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = self.partial(ident)

        def progress(step, n):
            if n >= mark:
                raise RuntimeError("模拟进程中断")

        with quality_wire.table(self.service, self.project, doc, cfg) as (headers, records):
            with self.assertRaisesRegex(RuntimeError, "模拟进程中断"):
                quality_core.execute(temp, headers, records, cfg["plan"], progress)
        with self.service.db() as db:
            db.execute(
                "UPDATE quality_runs SET state='running',step='逐行执行规则',processed=? WHERE id=?",
                (mark, ident),
            )

    def interrupt_after_checkpoint(self, ident):
        with self.service.db() as db:
            cfg = json.loads(db.execute("SELECT config FROM quality_runs WHERE id=?", (ident,)).fetchone()[0])
            doc = materials.get(db, self.project, cfg["source"]["id"])
        folder = self.root / self.project / "quality"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = self.partial(ident)
        real = quality_core._mark

        def mark(db, phase, line, total, amount, skipped, extra):
            real(db, phase, line, total, amount, skipped, extra)
            if phase == "scan":
                raise RuntimeError("模拟进程中断")

        with quality_wire.table(self.service, self.project, doc, cfg) as (headers, records):
            with patch.object(quality_core, "_mark", side_effect=mark):
                with self.assertRaisesRegex(RuntimeError, "模拟进程中断"):
                    quality_core.execute(temp, headers, records, cfg["plan"], lambda *_: None)
        with self.service.db() as db:
            db.execute(
                "UPDATE quality_runs SET state='running',step='逐行执行规则',processed=? WHERE id=?",
                (1500, ident),
            )

    def test_restart_resumes_queued_run(self):
        src = self.source("id,amt\n0001,1\n0002,x\n")
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **self.prepare(src))["id"]
        self.assertEqual(self.call("detail", id=ident)["state"], "queued")
        self.reboot()
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["issues"], 1)
        self.assertNotIn("服务重启，测试已中断", result["step"])

    def test_restart_keeps_finished_shards_and_continues(self):
        raw = sheet(6000)
        baseline = self.finish(self.call("submit", **self.prepare(self.source(raw)))["id"])
        self.assertEqual(baseline["state"], "ready", baseline["step"])
        src = self.source(raw)
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **self.prepare(src))["id"]
        self.interrupt_after(ident, 4000)
        kept = self.stored_rows(ident)
        self.assertGreaterEqual(kept, 1500)
        self.reboot()
        resumed = self.call("detail", id=ident)
        self.assertNotEqual(resumed["state"], "failed", resumed["step"])
        self.assertGreaterEqual(resumed["processed"], kept)
        self.assertTrue(self.partial(ident).is_file() or (self.root / self.project / "quality" / (ident + ".sqlite3")).is_file())
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["issues"], baseline["issues"])
        self.assertEqual(result["summary"]["rows"], 6000)

    def test_duplicate_digest_reports_queue_position(self):
        first = self.source(sheet(20))
        second = self.source("id,amt\n0001,1\n")
        with patch.object(self.service.workers, "submit"):
            self.call("submit", **self.prepare(first))
            self.call("submit", **self.prepare(second))
            with self.assertRaisesRegex(ValueError, "排队第 1 位"):
                self.call("submit", **self.prepare(first))
            with self.assertRaisesRegex(ValueError, "排队第 2 位"):
                self.call("submit", **self.prepare(second))

    def test_population_resume_keeps_scope_counts(self):
        raw = "id,asof,org,amt\n" + "\n".join(
            f"{n:04d},20261130,{'0001' if n % 2 else '0002'},{n}" for n in range(1, 8001)
        )
        plan = config() | dict(
            population=dict(
                mode="select",
                field="asof",
                asOf="2026-11-30",
                format="date8",
                groups=[dict(field="org", codes=["0001"], requireAll=True)],
            )
        )
        src = self.source(raw)
        body = dict(source=src, parent="", confirmed=True, plan=plan)
        checked = self.call("check", **body)
        args = body | dict(digest=checked["digest"], populationProof=checked["populationProof"])
        baseline = self.finish(self.call("submit", **args)["id"])
        self.assertEqual(baseline["state"], "ready", baseline["step"])
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **args)["id"]
        self.interrupt_after(ident, 4000)
        self.assertGreaterEqual(self.stored_rows(ident), 1500)
        self.reboot()
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["summary"]["rows"], baseline["summary"]["rows"])
        self.assertEqual(result["summary"]["population"]["included"], baseline["summary"]["population"]["included"])
        self.assertEqual(result["summary"]["population"]["outside"], baseline["summary"]["population"]["outside"])

    def excluded_rows(self, ident):
        folder = self.root / self.project / "quality"
        path = folder / (ident + ".sqlite3")
        if not path.is_file():
            path = self.partial(ident)
        with closing(sqlite3.connect(path)) as db:
            return db.execute("SELECT count(*) FROM excluded").fetchone()[0]

    def complete_partial(self, ident, previous=None, prior=None):
        with self.service.db() as db:
            cfg = json.loads(db.execute("SELECT config FROM quality_runs WHERE id=?", (ident,)).fetchone()[0])
            doc = materials.get(db, self.project, cfg["source"]["id"])
        folder = self.root / self.project / "quality"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = self.partial(ident)
        with quality_wire.table(self.service, self.project, doc, cfg) as (headers, records):
            quality_core.execute(temp, headers, records, cfg["plan"], lambda *_: None, previous, prior)
        with self.service.db() as db:
            db.execute(
                "UPDATE quality_runs SET state='running',step='对照上轮异常',processed=? WHERE id=?",
                (1, ident),
            )

    def test_resume_after_alignment_keeps_persistent_hits(self):
        raw = "id,amt\n0001,x\n0002,2\n"
        first = self.finish(self.call("submit", **self.prepare(self.source(raw)))["id"])
        self.assertEqual(first["issues"], 1)
        src = self.source(raw)
        body = self.prepare(src, parent=first["id"])
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **body)["id"]
        previous = self.root / self.project / "quality" / (first["id"] + ".sqlite3")
        self.complete_partial(ident, previous, first["summary"])
        self.reboot()
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["issues"], 1)
        self.assertEqual(result["summary"]["changes"].get("持续"), 1)

    def test_population_resume_keeps_excluded_evidence(self):
        raw = "id,asof,org,amt\n" + "\n".join(
            f"{n:04d},20261130,{'0001' if n % 2 else '0002'},{n}" for n in range(1, 6001)
        )
        plan = config() | dict(
            population=dict(
                mode="select",
                field="asof",
                asOf="2026-11-30",
                format="date8",
                groups=[dict(field="org", codes=["0001"], requireAll=True)],
            )
        )
        src = self.source(raw)
        body = dict(source=src, parent="", confirmed=True, plan=plan)
        checked = self.call("check", **body)
        args = body | dict(digest=checked["digest"], populationProof=checked["populationProof"])
        baseline = self.finish(self.call("submit", **args)["id"])
        self.assertEqual(baseline["state"], "ready", baseline["step"])
        kept = self.excluded_rows(baseline["id"])
        self.assertEqual(kept, baseline["summary"]["population"]["outside"])
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **args)["id"]
        self.interrupt_after_checkpoint(ident)
        self.assertLess(self.excluded_rows(ident), kept)
        self.reboot()
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(self.excluded_rows(ident), kept)
        self.assertEqual(result["summary"]["population"]["outside"], kept)

    def test_single_resume_after_scan_rebuilds_report_rows(self):
        src = self.source("id,amt\n0001,1\n0002,x\n")
        picked = self.call("singlePreview", source=src | dict(method="table", single=dict(date="2026-11-30")))[
            "sample"
        ]["source"]
        body = dict(source=picked, parent="", confirmed=True, plan=config())
        body["digest"] = self.call("check", **body)["digest"]
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **body)["id"]
        self.complete_partial(ident)
        self.reboot()
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        self.assertEqual(result["summary"]["singleReport"]["rows"], 2)

    def test_duplicate_when_queue_full_still_reports_position(self):
        sources = [self.source(f"id,amt\n{n:04d},1\n") for n in range(1, 7)]
        with patch.object(self.service.workers, "submit"):
            for src in sources:
                self.call("submit", **self.prepare(src))
            with self.assertRaisesRegex(ValueError, "排队第 1 位"):
                self.call("submit", **self.prepare(sources[0]))

    def test_user_stop_is_not_resumed_after_restart(self):
        src = self.source("id,amt\n0001,1\n")
        with patch.object(self.service.workers, "submit"):
            ident = self.call("submit", **self.prepare(src))["id"]
            self.call("stop", id=ident)
        self.assertEqual(self.call("detail", id=ident)["state"], "stopping")
        self.reboot()
        stopped = self.call("detail", id=ident)
        self.assertEqual(stopped["state"], "cancelled")
        self.assertIn("停止", stopped["step"])
        self.assertFalse(self.partial(ident).is_file())
