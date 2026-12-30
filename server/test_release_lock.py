"""同一目标指纹的跨实例发布锁、变更单导出和回退清单。

作者：张彦龙
夹具只用合成主机名、合成 JAR 和合成变更编号。
"""

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from . import access, deploy, mapping_excel, release_lock, releases, team, workbench


class ReleaseTargetLock(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = workbench.Workbench(self.root / "one")
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成发布项目")["id"]
        self.config = self.root / "deploy.json"
        self.known = self.root / "known"
        self.jar = self.root / "synthetic.jar"
        self.known.write_text("synthetic-release-fixture")
        self.jar.write_bytes(b"registered synthetic jar")
        self.sha = hashlib.sha256(self.jar.read_bytes()).hexdigest()
        self.target = dict(
            host="fixture.example.invalid",
            user="release",
            project=self.p,
            knownHosts=str(self.known),
            artifacts={"1.0.1": dict(file=str(self.jar), sha256=self.sha)},
            requireProof=False,
        )
        self.other_target = dict(self.target)
        self.configure()
        self.owner = team.Principal("a", "提交甲", False, {self.p: "owner"})
        self.reviewer = team.Principal("b", "审核乙", False, {self.p: "reviewer"})
        self._member(self.s)
        env = patch.dict(
            os.environ,
            {
                "RESOFT_DEPLOY_CONFIG": str(self.config),
                "RESOFT_DEPLOY_LOCK_DIR": str(self.root / "locks"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        proc = patch.object(deploy.subprocess, "run")
        self.ssh = proc.start()
        self.addCleanup(proc.stop)
        self.ssh.side_effect = AssertionError("禁止未确认的远程连接")

    def _member(self, service):
        with service.db() as db:
            db.execute(
                "INSERT INTO team_users(id,name,normalized,token,created) VALUES(?,?,?,?,1)",
                ("a", "提交甲", "提交甲", "unusable"),
            )

    def configure(self):
        self.config.write_text(json.dumps(dict(targets=dict(uat=self.target, spare=self.other_target))))
        for file in (self.config, self.known, self.jar):
            file.chmod(0o600)

    def api(self, service, op, person=None, **kw):
        body = dict(project=self.p, op=op, actor="签名") | kw
        access.guard(service, person, "/api/releases", body)
        return releases.handle(service, body, person)

    def wait(self, service, key):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if service.task(key, self.p)["status"] != "running":
                return self.api(service, "detail", id=key)
            time.sleep(0.01)
        self.fail("执行超时")

    def plan(self, service, target="uat"):
        key = service.submit(
            dict(
                project=self.p,
                jobs=[dict(kind="ssh", payload=dict(version="1.0.1", target=target))],
                release=dict(change="CHG-314", actor="实施甲", scope="月末升级", fallback="保留原基线"),
            ),
            member="a",
        )[0]
        return self.wait(service, key)

    def confirm(self, service, row, person=None):
        service.confirm(
            row["id"],
            self.p,
            row["preflight"]["previewId"],
            person=person or self.reviewer,
            details=dict(actor="确认甲", note="已核对审批单与制品"),
        )
        return self.wait(service, row["id"])

    def mock(self, code=0, healthy=True, version="1.0.1"):
        self.ssh.side_effect = None
        output = {"status": "healthy", "version": version, "sha256": self.sha} if healthy else {}
        self.ssh.return_value = subprocess.CompletedProcess([], code, stdout=json.dumps(output).encode())

    def peer(self):
        other = workbench.Workbench(self.root / "two")
        self.addCleanup(other.workers.shutdown)
        with other.db() as db:
            db.execute("INSERT INTO projects VALUES (?,?)", (self.p, "合成发布项目"))
        self._member(other)
        return other

    def hold_ssh(self):
        started = threading.Event()
        release = threading.Event()

        def hang(*_args, **_kwargs):
            started.set()
            if not release.wait(5):
                raise AssertionError("发布锁测试等待超时")
            return subprocess.CompletedProcess(
                [], 0, stdout=json.dumps({"status": "healthy", "version": "1.0.1", "sha256": self.sha}).encode()
            )

        self.ssh.side_effect = hang
        return started, release

    def test_second_instance_cannot_publish_same_target_fingerprint(self):
        first = self.plan(self.s)
        peer = self.peer()
        second = self.plan(peer)
        started, release = self.hold_ssh()
        worker = threading.Thread(
            target=lambda: self.s.confirm(
                first["id"],
                self.p,
                first["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认甲", note="已核对审批单与制品"),
            )
        )
        worker.start()
        self.assertTrue(started.wait(3))
        with self.assertRaisesRegex(ValueError, "同一目标"):
            peer.confirm(
                second["id"],
                self.p,
                second["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认乙", note="已核对审批单与制品"),
            )
        self.assertEqual(self.api(peer, "detail", id=second["id"])["state"], "waiting")
        release.set()
        worker.join(5)
        self.assertEqual(self.wait(self.s, first["id"])["state"], "released")
        self.mock()
        done = self.confirm(peer, second)
        self.assertEqual(done["state"], "released")

    def test_uncertain_release_keeps_lock_until_resolved(self):
        first = self.plan(self.s)
        self.mock(0, False)
        held = self.confirm(self.s, first)
        self.assertEqual(held["state"], "uncertain")
        peer = self.peer()
        second = self.plan(peer)
        with self.assertRaisesRegex(ValueError, "同一目标"):
            self.confirm(peer, second)
        self.api(
            self.s,
            "collect",
            self.reviewer,
            id=first["id"],
            observedVersion="1.0.0",
            health="UP",
            sha256="",
            note="只读核对后登记观察",
        )
        self.api(
            self.s,
            "resolve",
            self.reviewer,
            id=first["id"],
            note="值守确认仍为原版本",
            result="已核实原版本运行",
        )
        self.mock()
        done = self.confirm(peer, second)
        self.assertEqual(done["state"], "released")

    def test_same_instance_aliases_share_target_fingerprint(self):
        first = self.plan(self.s, "uat")
        second = self.plan(self.s, "spare")
        started, release = self.hold_ssh()
        worker = threading.Thread(
            target=lambda: self.s.confirm(
                first["id"],
                self.p,
                first["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认甲", note="已核对审批单与制品"),
            )
        )
        worker.start()
        self.assertTrue(started.wait(3))
        with self.assertRaisesRegex(ValueError, "同一目标"):
            self.s.confirm(
                second["id"],
                self.p,
                second["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认乙", note="已核对审批单与制品"),
            )
        release.set()
        worker.join(5)
        self.assertEqual(self.wait(self.s, first["id"])["state"], "released")

    def test_change_ticket_and_rollback_checklist_omit_host(self):
        row = self.plan(self.s)
        self.mock()
        done = self.confirm(self.s, row)
        self.assertEqual(done["change"], "CHG-314")
        steps = " ".join(item["step"] for item in done["rollback"])
        self.assertIn("数据库", steps)
        self.assertIn("调度", steps)
        self.assertIn("人工", steps)
        ticket = self.api(self.s, "ticket", self.reviewer, id=done["id"])
        text = ticket.stream.read().decode("utf-8")
        self.assertIn("CHG-314", text)
        self.assertIn(done["id"], text)
        self.assertNotIn(self.target["host"], text)
        export = self.api(self.s, "export", self.reviewer, id=done["id"])
        xlsx = mapping_excel.read_workbook("release.xlsx", base64.b64encode(export.stream.read()).decode())
        sheet = str(xlsx)
        self.assertIn("CHG-314", sheet)
        self.assertIn("数据库", sheet)
        self.assertIn("调度", sheet)
        self.assertNotIn(self.target["host"], sheet)

    def test_malformed_lock_is_not_treated_as_free(self):
        mark = release_lock.fingerprint("uat")
        folder = Path(os.environ["RESOFT_DEPLOY_LOCK_DIR"])
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / (mark + ".lock")
        path.write_text("{not-json")
        path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "同一目标"):
            release_lock.acquire("uat", "job-a", self.p, "CHG-314")

    def test_concurrent_acquire_keeps_single_holder(self):
        errors = []
        winners = []

        def claim(job):
            try:
                release_lock.acquire("uat", job, self.p, "CHG-314")
                winners.append(job)
            except ValueError as exc:
                errors.append(str(exc))

        workers = [threading.Thread(target=claim, args=(f"job-{i}",)) for i in range(8)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(5)
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(errors), 7)
        self.assertTrue(all("同一目标" in item for item in errors))
        held = release_lock.holder("uat")
        self.assertEqual(held.get("job"), winners[0])

    def test_resolve_releases_original_fingerprint_after_alias_repoint(self):
        first = self.plan(self.s)
        self.mock(0, False)
        held = self.confirm(self.s, first)
        self.assertEqual(held["state"], "uncertain")
        original = held["fingerprint"]
        self.target["host"] = "other.example.invalid"
        self.other_target["host"] = "fixture.example.invalid"
        self.configure()
        self.api(
            self.s,
            "collect",
            self.reviewer,
            id=first["id"],
            observedVersion="1.0.0",
            health="UP",
            sha256="",
            note="只读核对后登记观察",
        )
        self.api(
            self.s,
            "resolve",
            self.reviewer,
            id=first["id"],
            note="值守确认仍为原版本",
            result="已核实原版本运行",
        )
        peer = self.peer()
        second = self.plan(peer, "spare")
        self.mock()
        done = self.confirm(peer, second)
        self.assertEqual(done["state"], "released")
        self.assertEqual(done["fingerprint"], original)
