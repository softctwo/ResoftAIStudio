"""取数工程包发布台账测试。不连接客户库，不导出 Mapping。"""

import base64
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from . import access, deploy, dossier_sources, mapping_excel, materials, package_release, quality, releases, report, team, workbench


def zipped(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return data.getvalue()


class PackageRelease(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = workbench.Workbench(self.root)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成工程包项目")["id"]
        self.q = self.s.new_project("隔离工程包")["id"]
        self.owner = team.Principal("a", "提交甲", False, {self.p: "owner"})
        self.reviewer = team.Principal("b", "审核乙", False, {self.p: "reviewer"})
        self.reader = team.Principal("c", "查看丙", False, {self.p: "reader"})
        with self.s.db() as db:
            db.execute(
                "INSERT INTO team_users(id,name,normalized,token,created) VALUES(?,?,?,?,1)",
                ("a", "提交甲", "提交甲", "unusable"),
            )
        proc = patch.object(deploy.subprocess, "run")
        self.ssh = proc.start()
        self.addCleanup(proc.stop)
        self.ssh.side_effect = AssertionError("禁止连接远程主机或客户库")
        self.proof = self._proof()

    def api(self, op, person=None, **kw):
        body = dict(project=self.p, op=op, actor="签名") | kw
        access.guard(self.s, person, "/api/releases", body)
        return releases.handle(self.s, body, person)

    def wait(self, key):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if self.s.task(key, self.p)["status"] != "running":
                return self.api("detail", id=key)
            time.sleep(0.01)
        self.fail("执行超时")

    def register(self, version="1.0.0", raw=None, **kw):
        payload = dict(version=version, kind="extract", sample=raw is None, actor="实施甲") | kw
        if raw is not None:
            payload["encoded"] = base64.b64encode(raw).decode()
            payload["sample"] = False
        return self.api("pkgReg", **payload)

    def _proof(self):
        raw = b"id,amt\nA,10.50"
        doc = materials.store(self.s, self.p, "金额.csv", len(raw), io.BytesIO(raw))
        body = dict(
            project=self.p,
            actor="测试",
            source=dict(id=doc["id"]),
            confirmed=True,
            plan=dict(
                keys=["id"],
                name="日终金额",
                rules=[dict(id="R", field="amt", check="money", arg="", message="金额格式")],
            ),
        )
        checked = quality.handle(self.s, dict(op="check", **body))
        key = quality.handle(self.s, dict(op="submit", digest=checked["digest"], **body))["id"]
        for _ in range(300):
            row = quality.handle(self.s, dict(op="detail", project=self.p, id=key))
            if row["state"] == "ready":
                return dict(id=key, kind="task")
            time.sleep(0.01)
        self.fail("未完成测试")

    def plan(self, version="1.0.0", action="发布", member=None):
        key = self.s.submit(
            dict(
                project=self.p,
                jobs=[dict(kind="package", payload=dict(version=version, action=action))],
                release=dict(
                    change="PKG-1",
                    actor="实施甲",
                    scope="登记工程包",
                    fallback="回退上一版",
                    proof=self.proof,
                ),
            ),
            member=member,
        )[0]
        return self.wait(key)

    def confirm(self, row, person=None):
        self.s.confirm(
            row["id"],
            self.p,
            row["preflight"]["previewId"],
            person=person,
            details=dict(actor="确认甲", note="已核对工程包摘要"),
        )
        return self.wait(row["id"])

    def test_register_preflight_confirm_and_rollback(self):
        first = self.register("1.0.0")
        self.assertEqual(first["sha256"], hashlib.sha256(package_release.sample_bytes()).hexdigest())
        self.assertEqual(package_release.sample_bytes(), package_release.sample_bytes())
        second = self.register(
            "1.0.1",
            zipped({"README.md": "合成作业包", "job.sql": "SELECT 1;"}),
            kind="job",
        )
        self.assertNotEqual(first["sha256"], second["sha256"])
        inventory = self.api("pkgList")
        self.assertEqual({item["version"] for item in inventory["items"]}, {"1.0.0", "1.0.1"})
        flags = {item["version"]: item["sample"] for item in inventory["items"]}
        self.assertEqual(flags["1.0.0"], 1)
        self.assertEqual(flags["1.0.1"], 0)
        pre = self.plan("1.0.0")
        self.assertEqual(pre["state"], "waiting")
        self.assertEqual(pre["mode"], "package")
        self.assertEqual(pre["preflight"]["artifact"]["sha256"], first["sha256"])
        self.ssh.assert_not_called()
        done = self.confirm(pre, self.reviewer)
        self.assertEqual(done["state"], "released")
        self.assertEqual(done["receipt"]["version"], "1.0.0")
        self.assertEqual(self.api("pkgList")["current"], "1.0.0")
        with self.s.db() as db:
            sample = next(item for item in dossier_sources._closing(db, self.p) if item["title"] == "package")
        self.assertTrue(sample["sample"])
        nxt = self.confirm(self.plan("1.0.1"), self.reviewer)
        self.assertEqual(nxt["receipt"]["previous"], "1.0.0")
        with self.s.db() as db:
            real = next(item for item in dossier_sources._closing(db, self.p) if item["title"] == "package")
        self.assertFalse(real["sample"])
        pending = self.plan("1.0.1", action="回滚")
        self.assertEqual(pending["state"], "waiting")
        self.assertEqual(pending["version"], "1.0.0")
        rolled = self.confirm(pending, self.reviewer)
        self.assertEqual(rolled["receipt"]["version"], "1.0.0")
        self.assertEqual(self.api("pkgList")["current"], "1.0.0")
        self.assertEqual(self.api("pkgList")["previous"], "1.0.1")
        export = self.api("export", id=rolled["id"])
        book = mapping_excel.read_workbook("release.xlsx", base64.b64encode(export.stream.read()).decode())
        self.assertIn("取数工程包", str(book))
        self.ssh.assert_not_called()

    def test_rejects_secrets_digest_drift_and_cross_project(self):
        with self.assertRaisesRegex(ValueError, "口令"):
            self.register("1.0.0", zipped({"db.txt": 'password="secret"'}))
        with self.assertRaisesRegex(ValueError, "口令"):
            self.register("1.0.0", zipped({"config.json": '{"password": "synthetic-test-secret"}'}))
        with self.assertRaisesRegex(ValueError, "口令"):
            self.register("1.0.0", zipped({"db.ini": "password=synthetic-only".encode("utf-16")}))
        dup = io.BytesIO()
        with zipfile.ZipFile(dup, "w") as archive:
            archive.writestr("db.ini", 'password="hidden"')
            archive.writestr("db.ini", "SELECT 1;")
        with self.assertRaisesRegex(ValueError, "重复文件名"):
            self.register("1.0.0", dup.getvalue())
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("big.txt", "A" * (package_release.MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "解压后超过"):
            self.register("1.0.0", bomb.getvalue())
        with self.assertRaisesRegex(ValueError, "不安全路径"):
            self.register("1.0.0", zipped({"../escape.txt": "合成"}))
        self.register("1.0.0")
        with self.assertRaisesRegex(ValueError, "摘要不同"):
            self.register("1.0.0", zipped({"README.md": "另一份合成包"}))
        path = self.root / self.p / "package-releases" / "1.0.0" / "package.zip"
        path.write_bytes(zipped({"README.md": "已被替换"}))
        blocked = self.plan("1.0.0")
        self.assertEqual(blocked["state"], "blocked")
        self.assertIn("摘要", blocked["summary"])
        self.assertEqual(self.api("pkgList", project=self.q)["items"], [])
        with self.assertRaises(team.Denied):
            self.api("pkgReg", self.reader, version="1.0.2", sample=True)
        self.ssh.assert_not_called()

    def test_team_confirm_requires_another_member(self):
        self.register("1.0.0")
        pre = self.plan(member="a")
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.confirm(pre, self.owner)
        with self.assertRaises(team.Denied):
            self.confirm(pre, self.reader)
        done = self.confirm(pre, self.reviewer)
        self.assertEqual(done["state"], "released")
        self.assertEqual(done["reviewer"], "审核乙")
        self.ssh.assert_not_called()

    def test_confirm_does_not_switch_until_receipt_is_recorded(self):
        self.register("1.0.0")
        pre = self.plan("1.0.0")
        package_release.run(
            "package",
            dict(version="1.0.0", action="发布"),
            dict(
                service=self.s,
                project_id=self.p,
                confirmed=True,
                preview_id=pre["preflight"]["previewId"],
                proof_verified=True,
            ),
        )
        self.assertEqual(self.api("pkgList")["current"], "")
        done = self.confirm(pre, self.reviewer)
        self.assertEqual(done["state"], "released")
        self.assertEqual(self.api("pkgList")["current"], "1.0.0")
        self.ssh.assert_not_called()

    def test_generation_keeps_ssh_alias_package_apart(self):
        self.register("1.0.0")
        self.confirm(self.plan("1.0.0"), self.reviewer)
        with self.s.db() as db:
            self.assertGreater(releases._generation(db, self.p, "package", "package"), 0)
            self.assertEqual(releases._generation(db, self.p, "package", "ssh"), 0)
        self.ssh.assert_not_called()

    def test_weekly_report_restores_package_preflight_and_skips_remote_receipts(self):
        self.register("1.0.0")
        self.confirm(self.plan("1.0.0"), self.reviewer)
        timeline = releases.report_rows(self.s, self.p)
        for event in timeline:
            if event["state"] in ("deploying", "released"):
                event["created"] += 86400
        now = report.dt.datetime.now(report.CST).date()
        ctx = dict(project="验证组", tasks=self.s.tasks(self.p), releaseEvents=timeline)
        old = report.run("weekly", dict(start=now.isoformat(), end=now.isoformat()), ctx)
        self.assertIn("仅完成工程包预检", old["content"])
        self.assertIn("待确认", old["content"])
        self.assertEqual(old["reportStats"]["releaseHealthy"], 0)
        self.assertNotIn("已收到健康回执", old["content"])
        day = (now + report.dt.timedelta(days=1)).isoformat()
        new = report.run("weekly", dict(start=day, end=day), ctx)
        self.assertEqual(new["reportStats"]["releaseHealthy"], 0)
        self.assertIn("取数工程包", new["content"])
        self.ssh.assert_not_called()

    def test_standalone_package_confirm_requires_team_mode(self):
        self.register("1.0.0")
        pre = self.plan("1.0.0")
        self.assertEqual(pre["state"], "waiting")
        with self.assertRaisesRegex(ValueError, "团队模式"):
            self.confirm(pre)
        self.assertEqual(self.api("detail", id=pre["id"])["state"], "waiting")
        self.assertEqual(self.api("pkgList")["current"], "")
        self.ssh.assert_not_called()
