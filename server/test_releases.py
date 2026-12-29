"""Regulatory release ledger tests. Every SSH call and service operation is replaced locally."""

import base64
import hashlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from . import (
    access,
    deploy,
    mapping_excel,
    operations,
    quality,
    materials,
    regime,
    releases,
    release_tools,
    team,
    workbench,
)


class ReleaseManager(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = workbench.Workbench(self.root)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成发布项目")["id"]
        self.q = self.s.new_project("隔离组")["id"]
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
        self.configure()
        self.owner = team.Principal("a", "提交甲", False, {self.p: "owner"})
        self.reviewer = team.Principal("b", "审核乙", False, {self.p: "reviewer"})
        self.reader = team.Principal("c", "查看丙", False, {self.p: "reader"})
        with self.s.db() as db:
            db.execute(
                "INSERT INTO team_users(id,name,normalized,token,created) VALUES(?,?,?,?,1)",
                ("a", "提交甲", "提交甲", "unusable"),
            )
        env = patch.dict(os.environ, {"RESOFT_DEPLOY_CONFIG": str(self.config)})
        env.start()
        self.addCleanup(env.stop)
        proc = patch.object(deploy.subprocess, "run")
        self.ssh = proc.start()
        self.addCleanup(proc.stop)
        self.ssh.side_effect = AssertionError("禁止未确认的远程连接")

    def configure(self):
        self.config.write_text(json.dumps(dict(targets=dict(uat=self.target))))
        for file in (self.config, self.known, self.jar):
            file.chmod(0o600)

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

    def plan(self, kind="ssh", member=None, proof=None, **args):
        data = dict(version="1.0.1")
        if kind == "ssh":
            data["target"] = "uat"
        else:
            data["action"] = "发布"
        key = self.s.submit(
            dict(
                project=self.p,
                jobs=[dict(kind=kind, payload=data | args)],
                release=dict(
                    change="CHG-314", actor="实施甲", scope="月末升级", fallback="保留原基线", proof=proof
                ),
            ),
            member=member,
        )[0]
        return self.wait(key)

    def confirm(self, r, person=None):
        self.s.confirm(
            r["id"],
            self.p,
            r["preflight"]["previewId"],
            person=person,
            details=dict(actor="确认甲", note="已核对审批单与制品"),
        )
        return self.wait(r["id"])

    def mock(self, code=0, healthy=True):
        self.ssh.side_effect = None
        output = {"status": "healthy", "version": "1.0.1", "sha256": self.sha} if healthy else {}
        self.ssh.return_value = subprocess.CompletedProcess([], code, stdout=json.dumps(output).encode())

    def test_full_approval_cycle_keeps_both_receipts(self):
        first = self.plan(member="a")
        second = self.plan(member="a")
        self.assertEqual(second["state"], "waiting")
        self.assertEqual(second["actor"], self.owner.name)
        self.assertEqual(second["preflight"]["artifact"]["sha256"], self.sha)
        self.assertEqual(self.api("index")["stats"]["waiting"], 2)
        self.ssh.assert_not_called()
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.confirm(second, self.owner)
        with self.assertRaises(team.Denied):
            self.confirm(second, self.reader)
        with self.assertRaisesRegex(ValueError, "团队"):
            self.confirm(second)
        self.mock()
        result = self.confirm(second, self.reviewer)
        self.ssh.assert_called_once()
        self.assertEqual(result["reviewer"], "审核乙")
        self.assertEqual(
            [r["state"] for r in result["events"]], ["checking", "waiting", "deploying", "released"]
        )
        self.assertEqual(result["preflight"], second["preflight"])
        self.assertEqual(result["receipt"]["sha256"], self.sha)
        self.assertEqual(self.api("detail", id=first["id"])["state"], "expired")
        self.assertEqual(self.api("index")["last"][0]["version"], "1.0.1")
        for r in (first, second):
            with self.assertRaises(ValueError):
                self.confirm(r, self.reviewer)
        self.ssh.assert_called_once()
        export = self.api("export", self.reviewer, id=second["id"])
        xlsx = mapping_excel.read_workbook("release.xlsx", base64.b64encode(export.stream.read()).decode())
        self.assertIn("已核对审批单与制品", str(xlsx))
        self.assertNotIn(self.target["host"], str(xlsx))

    def test_readers_and_cross_project_isolation(self):
        row = self.plan()
        self.assertEqual(self.api("index", project=self.q)["items"], [])
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.api("detail", project=self.q, id=row["id"])
        for op in ("reject", "withdraw", "resolve", "exercise", "kit", "export"):
            with self.assertRaises(team.Denied):
                self.api(op, self.reader, id=row["id"])
        detail = self.api("detail", self.reader, id=row["id"])
        self.assertNotIn("previewId", detail["preflight"])
        safe = releases.safe_task(self.s.task(row["id"], self.p), self.reader)
        self.assertNotIn(self.target["host"], str(safe) + str(detail))
        self.assertIn(self.target["host"], str(self.s.task(row["id"], self.p)))
        self.ssh.assert_not_called()

    def test_rejection_withdrawal_expiry_are_single_use(self):
        for operation, state in [("withdraw", "withdrawn"), ("reject", "rejected"), ("expire", "expired")]:
            row = self.plan(member="a")
            if operation == "expire":
                with self.s.db() as db:
                    db.execute("UPDATE release_jobs SET expires=1 WHERE id=?", (row["id"],))
                with self.assertRaisesRegex(ValueError, "过期"):
                    self.confirm(row, self.reviewer)
            else:
                with self.assertRaises(ValueError):
                    self.api(operation, self.owner, id=row["id"])
                self.api(
                    operation,
                    self.reviewer if operation == "reject" else self.owner,
                    id=row["id"],
                    note="调整上线窗口",
                )
            self.assertEqual(self.api("detail", id=row["id"])["state"], state)
            with self.assertRaises(ValueError):
                self.confirm(row, self.reviewer)
        self.ssh.assert_not_called()

    def test_unknown_status_blocks_duplicate_until_reconciled(self):
        pre = self.plan()
        self.mock(0, False)
        unclear = self.confirm(pre, self.reviewer)
        self.assertEqual(unclear["state"], "uncertain")
        self.assertTrue(unclear["ticket"])
        self.assertEqual(self.api("index")["stats"]["uncertain"], 1)
        other = self.plan()
        with self.assertRaisesRegex(ValueError, "待核实"):
            self.confirm(other, self.reviewer)
        self.ssh.assert_called_once()
        data = dict(id=pre["id"], note="在用版本已由值守复核", result="已核实原版本运行")
        self.api("resolve", self.reviewer, **data)
        with self.assertRaises(ValueError):
            self.api("resolve", self.reviewer, **data)
        ticket = operations.cases(self.s, self.p)[0]
        self.assertEqual(ticket["category"], "实施问题")
        self.assertIn("已由值守复核", ticket["note"])
        self.mock(40)
        self.assertEqual(self.confirm(other, self.reviewer)["state"], "recovered")
        self.assertEqual(self.api("index")["stats"]["uncertain"], 0)
        self.assertEqual(len(operations.cases(self.s, self.p)), 2)

    def test_rehearsal_real_receiver_and_offline_kit(self):
        for scenario, code in [("healthy", 0), ("rollback", 40), ("unknown", 41)]:
            key = self.api("exercise", scenario=scenario)["id"]
            row = self.api("detail", id=key)
            self.assertEqual(row["state"], "drilled")
            self.assertEqual(row["receipt"]["code"], code)
            self.assertEqual(self.s.task(key, self.p)["status"], "done")
            self.assertFalse((self.root / self.p / "sandbox-app").exists())
        with self.api("kit", self.owner).stream as stream, zipfile.ZipFile(stream) as z:
            for f in json.loads(z.read("MANIFEST.json"))["files"]:
                self.assertEqual(hashlib.sha256(z.read(f["name"])).hexdigest(), f["sha256"])
            self.assertEqual(z.read("resoft-release.py"), Path(deploy.__file__).read_bytes())
            content = z.read("sandbox.example.json").decode()
            self.assertIn(self.p, content)
            self.assertNotIn(self.target["host"], content)
            self.assertNotIn(str(self.root), content)
        self.ssh.assert_not_called()

    def test_proof_gate_rechecks_new_revision(self):
        self.target["requireProof"] = True
        self.configure()
        self.assertEqual(self.plan()["state"], "blocked")

        def run(raw, parent=""):
            doc = materials.store(self.s, self.p, "金额.csv", len(raw), io.BytesIO(raw))
            body = dict(
                project=self.p,
                actor="测试",
                parent=parent,
                source=dict(id=doc["id"]),
                confirmed=True,
                plan=dict(
                    keys=["id"],
                    name="日终金额",
                    rules=[dict(id="R", field="amt", check="money", arg="", message="金额格式")],
                ),
            )
            proof = quality.handle(self.s, dict(op="check", **body))
            key = quality.handle(self.s, dict(op="submit", digest=proof["digest"], **body))["id"]
            for _ in range(300):
                row = quality.handle(self.s, dict(op="detail", project=self.p, id=key))
                if row["state"] == "ready":
                    return key
                time.sleep(0.01)
            self.fail("未完成测试")

        first = run(b"id,amt\nA,10.50")
        proof = self.api("proofs")[0]
        self.assertEqual(proof["id"], first)
        pre = self.plan(proof=proof)
        self.assertEqual(pre["state"], "waiting")
        run(b"id,amt\nA,x", first)
        self.assertIn("已有更新", str(self.api("detail", id=pre["id"])["holds"]))
        with self.assertRaisesRegex(ValueError, "已有更新"):
            self.confirm(pre, self.reviewer)
        self.ssh.assert_not_called()

    def test_standalone_self_approve_and_missing_note_are_rejected(self):
        pre = self.plan(member="a")
        self.assertEqual(pre["state"], "waiting")
        with self.assertRaisesRegex(ValueError, "团队模式"):
            self.s.confirm(
                pre["id"],
                self.p,
                pre["preflight"]["previewId"],
                details=dict(actor="实施甲", note="自行批准"),
            )
        self.assertEqual(self.api("detail", id=pre["id"])["state"], "waiting")
        with self.assertRaisesRegex(ValueError, "复核意见"):
            self.s.confirm(
                pre["id"],
                self.p,
                pre["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认甲", note=""),
            )
        self.assertEqual(self.api("detail", id=pre["id"])["state"], "waiting")
        self.ssh.assert_not_called()
        self.mock()
        result = self.confirm(pre, self.reviewer)
        self.assertEqual(result["state"], "released")
        self.assertEqual(result["reviewer"], "审核乙")

    def test_approve_rechecks_sample_catalog(self):
        pre = self.plan()
        self.assertEqual(pre["state"], "waiting")
        regime.handle(
            self.s,
            dict(project=self.p, op="download", kind="standard", catalog="ybt-2.0", tables=["T_1_1"]),
        )
        with self.assertRaisesRegex(ValueError, "示例/非正式口径"):
            self.confirm(pre, self.reviewer)
        self.ssh.assert_not_called()

    def test_plan_drift_and_offline_advice(self):
        pre = self.plan()
        self.jar.write_bytes(b"updated")
        result = self.confirm(pre, self.reviewer)
        self.assertEqual(result["state"], "blocked")
        self.assertIn("摘要", result["summary"])
        self.assertEqual(result["preflight"], pre["preflight"])
        with (
            patch.object(release_tools.local_model, "_generate", return_value={"方向": "范围复核"}) as mocked,
            patch.object(release_tools.local_model, "status", return_value={"model": "fixture"}),
        ):
            answer = self.api("advise", id=result["id"], model=True)
            self.assertEqual(answer["items"][0]["label"], "范围复核")
            for text in (self.target["host"], self.sha, "月末升级", "实施甲", "CHG-314"):
                self.assertNotIn(text, str(mocked.call_args))
        self.ssh.assert_not_called()

    def test_local_release_and_rollback(self):
        first = self.plan("deploy")
        self.assertEqual(first["state"], "verified")
        self.plan("deploy", version="1.0.2")
        revert = self.plan("deploy", action="回滚")
        self.assertEqual(revert["version"], "1.0.1")
        self.assertEqual(revert["receipt"]["previous"], "1.0.2")
        self.assertEqual(len(self.api("index", q="CHG-314")["items"]), 3)
        self.ssh.assert_not_called()

    def test_weekly_reports_restore_preflight_status_on_the_cutoff(self):
        from . import report

        pre = self.plan()
        self.mock()
        self.confirm(pre, self.reviewer)
        timeline = releases.report_rows(self.s, self.p)
        self.assertEqual(releases.report_rows(self.s, self.q), [])
        for event in timeline:
            if event["state"] in ("deploying", "released"):
                event["created"] += 86400
        now = report.dt.datetime.now(report.CST).date()
        ctx = dict(project="验证组", tasks=self.s.tasks(self.p), releaseEvents=timeline)
        old = report.run("weekly", dict(start=now.isoformat(), end=now.isoformat()), ctx)["content"]
        self.assertIn("仅完成本地预检", old)
        self.assertNotIn("已收到健康回执", old)
        day = (now + report.dt.timedelta(days=1)).isoformat()
        new = report.run("weekly", dict(start=day, end=day), ctx)["content"]
        self.assertIn("已收到健康回执", new)
        self.assertNotIn("fixture.example.invalid", old + new)

    def test_restart_does_not_replay_confirmed_ssh(self):
        pending = self.plan()
        with patch.object(self.s.workers, "submit"):
            self.s.confirm(
                pending["id"],
                self.p,
                pending["preflight"]["previewId"],
                person=self.reviewer,
                details=dict(actor="确认甲", note="已核对审批单与制品"),
            )
        with self.s.db() as db:
            releases.init(db)
        row = self.api("detail", id=pending["id"])
        self.assertEqual((row["state"], len(operations.cases(self.s, self.p))), ("uncertain", 1))
        self.assertIn("未自动重发", row["summary"])
        self.ssh.assert_not_called()

    def test_standalone_confirm_requires_team_mode(self):
        pre = self.plan()
        self.assertEqual(pre["state"], "waiting")
        with self.assertRaisesRegex(ValueError, "团队模式"):
            self.confirm(pre)
        self.assertEqual(self.api("detail", id=pre["id"])["state"], "waiting")
        self.ssh.assert_not_called()
        drilled = self.api("exercise", scenario="healthy")["id"]
        self.assertEqual(self.api("detail", id=drilled)["state"], "drilled")
        self.target["project"] = "huadong"
        self.configure()
        key = self.s.submit(
            dict(
                project="huadong",
                jobs=[dict(kind="ssh", payload=dict(version="1.0.1", target="uat"))],
                release=dict(change="CHG-HD", actor="实施甲", scope="演练核对", fallback="保留原基线"),
            )
        )[0]
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if self.s.task(key, "huadong")["status"] != "running":
                break
            time.sleep(0.01)
        else:
            self.fail("演练项目预检超时")
        practice = releases.handle(self.s, dict(project="huadong", op="detail", id=key, actor="签名"))
        self.assertEqual(practice["state"], "waiting")
        with self.assertRaisesRegex(ValueError, "团队模式"):
            self.s.confirm(
                key,
                "huadong",
                practice["preflight"]["previewId"],
                details=dict(actor="确认甲", note="已核对审批单与制品"),
            )
        self.assertEqual(
            releases.handle(self.s, dict(project="huadong", op="detail", id=key, actor="签名"))["state"],
            "waiting",
        )
        self.ssh.assert_not_called()
