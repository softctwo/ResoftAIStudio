"""Isolated disaster recovery drills, without using the live sandbox."""

import io
from pathlib import Path
import tempfile
import time
import unittest
import zipfile
import warnings

from . import batches, blueprint, extracts, mapping_store, materials, quality, team, vault_io, workbench
from .vault_inventory import DATABASE, Invalid


class Vault(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.temp = Path(d.name)
        self.data = self.temp / "source"
        self.secondary = self.temp / "recovered"
        self.work = self.open(self.data)
        self.project = self.work.new_project("恢复测试")["id"]

    def open(self, path):
        service = workbench.Workbench(path)
        self.addCleanup(service.workers.shutdown)
        return service

    def test_zip_pipe_has_independent_offsets_and_handles_partial_writes(self):
        class WindowsPipe(io.BytesIO):
            def tell(self):
                return 0

            def seek(self, *args):
                raise OSError("not seekable")

            def write(self, data):
                return super().write(data[:197])

        out = WindowsPipe()
        pipe = vault_io._Pipe(out)
        summary = vault_io.backup(self.data, pipe)
        self.assertEqual(pipe.tell(), len(out.getvalue()))
        self.assertEqual(summary, vault_io.restore(io.BytesIO(out.getvalue())))

    def pack(self):
        buf = io.BytesIO()
        summary = vault_io.backup(self.data, buf)
        self.assertEqual(summary, vault_io.restore(buf))
        return summary, buf

    def source(self, name="业务.csv"):
        content = "id,amt\nT1,2\nT2,-1\n".encode()
        obj = materials.store(self.work, self.project, name, len(content), io.BytesIO(content))
        return self.data / self.project / "inputs" / obj["sha"]

    def test_material_dedup_and_no_extraneous_files(self):
        a = self.source()
        self.assertEqual(a, self.source("新文件.csv"))
        (self.data / "before.sqlite3").write_text("private old copy")
        (a.parent / "temporary").write_bytes(b"not a material")
        (self.data / "server.env").write_text("fake only")
        (self.data / "active").symlink_to(self.data / "server.env")
        stats, buf = self.pack()
        self.assertEqual(stats["counts"]["materials"], 2)
        self.assertEqual(stats["files"], 2)
        self.assertEqual(vault_io.restore(buf, self.secondary), stats)
        self.assertEqual(a.read_bytes(), (self.secondary / a.relative_to(self.data)).read_bytes())
        for path in self.secondary.rglob("*"):
            self.assertFalse(path.is_symlink())
            if path.is_file():
                self.assertIn(path.name, {DATABASE, a.name})
        self.assertEqual(vault_io.backup(self.secondary)["counts"], stats["counts"])

    def test_reference_checks_fail_closed_on_missing_corrupt_or_link(self):
        a = self.source()
        raw = a.read_bytes()
        a.write_bytes(b"x" * len(raw))
        with self.assertRaisesRegex(Invalid, "摘要"):
            self.pack()
        a.unlink()
        with self.assertRaisesRegex(Invalid, "缺失"):
            self.pack()
        fixture = self.temp / "external.csv"
        fixture.write_bytes(raw)
        a.symlink_to(fixture)
        with self.assertRaisesRegex(Invalid, "链接"):
            self.pack()

    def test_in_flight_jobs_and_invalid_identifiers_are_rejected(self):
        with self.work.db() as db:
            db.execute("UPDATE tasks SET status='running'")
        with self.assertRaisesRegex(Invalid, "未结束"):
            self.pack()
        with self.work.db() as db:
            db.execute("UPDATE tasks SET status='done'")
            db.execute("INSERT INTO projects VALUES('../bad','输入非法')")
        with self.assertRaisesRegex(Invalid, "无效"):
            self.pack()

    def test_unexpected_ddl_is_not_restored(self):
        with self.work.db() as db:
            db.execute("CREATE VIEW unexpected AS SELECT * FROM projects")
        with self.assertRaisesRegex(Invalid, "数据库对象"):
            self.pack()

    def test_archive_is_constrained_by_db_and_has_no_overwrite(self):
        a = self.source()
        _, buf = self.pack()

        def rewrite(action):
            dest = io.BytesIO()
            with zipfile.ZipFile(buf) as original, zipfile.ZipFile(dest, "w") as out:
                for name in original.namelist():
                    if action == "missing" and name.endswith(a.name):
                        continue
                    raw = original.read(name)
                    if action == "changed" and name.endswith(a.name):
                        raw = b"Z" * len(raw)
                    out.writestr(name, raw)
                if action == "extra":
                    out.writestr("../escape", b"x")
                if action == "duplicate":
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        out.writestr("workspace.json", b"{}")
            return dest

        for reason in ("missing", "changed", "extra", "duplicate"):
            with self.subTest(reason=reason), self.assertRaises(Invalid):
                vault_io.restore(rewrite(reason), self.secondary)
            self.assertFalse(self.secondary.exists())
            self.assertFalse((self.temp / "escape").exists())
            self.assertFalse(list(self.temp.glob(".regpilot-review-*")))
        self.secondary.mkdir()
        with self.assertRaises(Invalid):
            vault_io.restore(buf, self.secondary)
        sentinel = self.secondary / "keep"
        sentinel.write_bytes(b"unchanged")
        with self.assertRaises(Invalid):
            vault_io.restore(buf, self.secondary)
        self.assertEqual(sentinel.read_bytes(), b"unchanged")

    def test_team_recovery_keeps_roles_but_revokes_tokens_sessions_and_pending_dispatch(self):
        key = team.bootstrap(self.data, "初始管理员")
        session = team.login(self.work, key)
        with self.work.db() as db:
            uid, token = team._insert(db, "成员")
            db.execute("INSERT INTO team_roles VALUES(?,?,?)", (uid, self.project, "reader"))
            db.execute(
                """INSERT INTO tasks(id,project,kind,title,status,created,prompt,payload,result)
              VALUES('ssh',?,'ssh','隔离演练','waiting',1,'','{}','{"canConfirm":true}')""",
                (self.project,),
            )
            db.execute(
                """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,
            requester,state,summary,plan,expires) VALUES('ssh',?,'ssh','demo','1.0.0','发布',1,1,'审核人员','agent',
            'waiting','','{}',?)""",
                (self.project, int(time.time()) + 1000),
            )
        stats, buf = self.pack()
        self.assertTrue(stats["counts"]["team"])
        with zipfile.ZipFile(buf) as archive:
            raw = archive.read(DATABASE)
            for secret in (key, token, session):
                self.assertNotIn(team.digest(secret).encode(), raw)
        vault_io.restore(buf, self.secondary)
        with self.work.db() as db:
            self.assertTrue(team._principal(db, session, True))
            self.assertTrue(team._principal(db, key))
            self.assertTrue(team._principal(db, token))
            self.assertEqual(db.execute("SELECT state FROM release_jobs").fetchone()[0], "waiting")
        restored = self.open(self.secondary)
        with restored.db() as db:
            self.assertIsNone(team._principal(db, session, True))
            self.assertIsNone(team._principal(db, key))
            self.assertIsNone(team._principal(db, token))
            self.assertEqual(
                db.execute("SELECT role FROM team_roles WHERE member=?", (uid,)).fetchone()[0], "reader"
            )
            self.assertEqual(db.execute("SELECT state FROM release_jobs").fetchone()[0], "expired")
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id='ssh'").fetchone()[0], "failed")
            self.assertEqual(
                db.execute("SELECT count(*) FROM release_events WHERE state='expired'").fetchone()[0], 1
            )
        rotated = team.bootstrap(self.secondary, rotate=True)
        self.assertTrue(team.login(restored, rotated))

    def test_real_extract_quality_and_reconciliation_evidence_survives(self):
        p = self.project
        mapping_store.save(self.work, p, dict(name="示例.xlsx", sheets=blueprint.sample()), 0, "首版")

        def etl(op, service=self.work, **kw):
            return extracts.handle(
                service,
                dict(
                    project=p,
                    op=op,
                    version=1,
                    scene="S03",
                    date="2026-11-30",
                    confirmed=True,
                    actor="实施甲",
                )
                | kw,
            )

        def qa(op, service=self.work, **kw):
            return quality.handle(service, dict(project=p, op=op, actor="测试甲") | kw)

        demo = etl("demo")["input"]
        eid = etl(
            "submit",
            bindings=[dict(key="t_ledger", source=dict(id=demo["id"]))],
            digest=etl("review")["digest"],
        )["id"]
        q = qa("demo")
        plan = dict(confirmed=True, source=q["preview"]["source"], plan=q["plan"])
        qid = qa("submit", digest=qa("check", **plan)["digest"], **plan)["id"]
        bid = batches.exercise(self.work, "huadong", dict(actor="核对甲"))["id"]
        self.work.workers.shutdown()
        stats, buf = self.pack()
        for kind in ("quality", "reconciliation", "extracts"):
            self.assertEqual(stats["counts"][kind], 1)
        self.assertEqual(stats["counts"]["books"], 1)
        self.assertGreater(stats["counts"]["issues"], 10)
        self.assertEqual(vault_io.restore(buf, self.secondary), stats)
        restored = self.open(self.secondary)
        self.assertEqual(qa("rows", restored, id=qid), qa("rows", id=qid))
        self.assertEqual(etl("records", restored, id=eid), etl("records", id=eid))
        query = dict(project="huadong", op="records", id=bid)
        self.assertEqual(batches.handle(restored, query), batches.handle(self.work, query))
        path = self.data / p / "quality" / (qid + ".sqlite3")
        path.write_bytes(b"wrong proof")
        with self.assertRaisesRegex(Invalid, "测试结果"):
            self.pack()
        self.assertTrue(qa("rows", restored, id=qid))
