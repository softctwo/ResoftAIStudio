"""All SSH, systemctl and health operations in these tests are fakes."""

import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import deploy


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.context = {"project": "测试项目", "project_id": "uat-1", "workdir": str(self.root)}
        config = self.root / "deploy.json"
        env = patch.dict(os.environ, {"RESOFT_DEPLOY_CONFIG": str(config)})
        env.start()
        self.addCleanup(env.stop)
        self.config = config
        # Patch the process path before any code path that can invoke SSH.
        self.fake = self.root / "fake-ssh"
        ssh = patch.object(deploy, "SSH", str(self.fake))
        ssh.start()
        self.addCleanup(ssh.stop)
        self.fake.write_text(
            """#!/usr/bin/env python3
import hashlib, sys, json
from pathlib import Path
assert sys.argv[-5:-2] == ["/usr/bin/python3", "/usr/local/libexec/resoft-release.py", "--receive"]
assert "StrictHostKeyChecking=yes" in sys.argv and "BatchMode=yes" in sys.argv
assert sys.argv[1:4] == ["-F", "/dev/null", "-T"]
assert "ForwardAgent=no" in sys.argv and "PreferredAuthentications=publickey" in sys.argv
assert hashlib.sha256(sys.stdin.buffer.read()).hexdigest() == sys.argv[-1]
Path(__file__).with_suffix(".called").write_text("called")
print(json.dumps({"version":sys.argv[-2],"sha256":sys.argv[-1],"status":"healthy"}))
""",
            "utf-8",
        )
        self.fake.chmod(0o700)
        self.called = self.fake.with_suffix(".called")
        self.jar = self.root / "sample.jar"
        self.jar.write_bytes(b"jar-test-artifact")
        self.digest = hashlib.sha256(self.jar.read_bytes()).hexdigest()
        known = self.root / "hosts"
        known.write_text("test fixture", "utf-8")
        self.target = {
            "host": "uat.example.invalid",
            "port": 2222,
            "user": "regreport",
            "knownHosts": str(known),
            "project": "uat-1",
            "artifacts": {"1.0.0": {"file": str(self.jar), "sha256": self.digest}},
            "requireProof": False,
        }
        self.configure()

    def configure(self):
        self.config.write_text(json.dumps({"targets": {"uat": self.target}}), "utf-8")
        self.config.chmod(0o600)
        self.jar.chmod(0o600)
        (self.root / "hosts").chmod(0o600)

    def test_local_deploy_and_rollback(self):
        result = deploy.run("deploy", {}, self.context)
        self.assertEqual(result["issues"], 0)
        app = self.root / "sandbox-app"
        state = app / "active.json"
        self.assertIn("1.0.0", (app / "1.0.0/index.html").read_text("utf-8"))
        with self.assertRaisesRegex(ValueError, "暂无"):
            deploy.run("deploy", {"action": "回滚"}, self.context)
        for _ in range(2):
            deploy.run("deploy", {"version": "1.0.1"}, self.context)
        self.assertEqual(json.loads(state.read_text()), {"current": "1.0.1", "previous": "1.0.0"})
        deploy.run("deploy", {"action": "回滚"}, self.context)
        self.assertEqual(json.loads(state.read_text())["current"], "1.0.0")
        (app / "1.0.1/index.html").write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            deploy.run("deploy", {"action": "回滚"}, self.context)
        self.assertEqual(json.loads(state.read_text())["current"], "1.0.0")

    def test_invalid_input_and_lock(self):
        for kind, payload in [
            ("deploy", {"version": "../file"}),
            ("ssh", {"target": "x;exit"}),
            ("ssh", {"version": "1.0.0;exit"}),
            ("deploy", {"action": "other"}),
        ]:
            with self.assertRaises(ValueError):
                deploy.run(kind, payload, self.context)
        with deploy._locked(self.root / "sandbox-app"), self.assertRaisesRegex(ValueError, "已有"):
            deploy.run("deploy", {}, self.context)

    def test_missing_config_fail_closed(self):
        del os.environ["RESOFT_DEPLOY_CONFIG"]
        result = deploy.run("ssh", {}, self.context)
        self.assertFalse(result["canConfirm"])
        self.assertEqual(result["issues"], 1)
        with self.assertRaisesRegex(ValueError, "已阻止"):
            deploy.run("ssh", {}, dict(self.context, confirmed=True))
        self.assertFalse(self.called.exists())

    def test_default_require_proof_blocks_without_evidence(self):
        self.target.pop("requireProof", None)
        self.configure()
        preview = deploy.run("ssh", {}, self.context)
        self.assertFalse(preview["canConfirm"])
        self.assertIn("测试证据", str(preview))

    def test_preview_then_explicit_confirm(self):
        with self.assertRaisesRegex(ValueError, "预检记录缺失"):
            deploy.run("ssh", {}, dict(self.context, confirmed=True))
        preview = deploy.run("ssh", {"confirmed": True}, dict(self.context, confirmed="true"))
        self.assertTrue(preview["canConfirm"])
        self.assertFalse(self.called.exists())
        context = dict(self.context, confirmed=True, preview_id=preview["previewId"])
        receipt = deploy.run("ssh", {}, context)
        self.assertTrue(self.called.exists())
        self.assertFalse(receipt["canConfirm"])
        self.assertIn("健康检查通过", receipt["summary"])

    def test_config_changes_and_modified_artifact(self):
        preview = deploy.run("ssh", {}, self.context)
        context = dict(self.context, confirmed=True, preview_id=preview["previewId"])
        self.target["host"] = "other.example.invalid"
        self.configure()
        with self.assertRaisesRegex(ValueError, "变更"):
            deploy.run("ssh", {}, context)
        self.jar.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "摘要不匹配"):
            deploy.run("ssh", {}, context)
        self.assertFalse(self.called.exists())

    def test_only_allowed_project_and_host(self):
        for key, value in [("project", "other-project"), ("host", "-oProxyCommand=cmd"), ("user", "root")]:
            with patch.dict(self.target, {key: value}):
                self.configure()
                self.assertFalse(deploy.run("ssh", {}, self.context)["canConfirm"])
        self.assertFalse(self.called.exists())

    def test_no_success_without_receipt(self):
        self.fake.write_text("#!/bin/sh\nexit 0\n", "utf-8")
        preview = deploy.run("ssh", {}, self.context)
        context = dict(self.context, confirmed=True, preview_id=preview["previewId"])
        with self.assertRaisesRegex(ValueError, "回执"):
            deploy.run("ssh", {}, context)

    @patch.object(deploy, "_receive")
    @patch.object(deploy, "_trusted_file")
    def test_forced_command_rejects_other_operations(self, file, receive):
        file.return_value = self.config
        receive.return_value = 40
        command = " ".join([*deploy.RECEIVER, "1.0.0", self.digest])
        with patch.object(deploy.sys, "argv", ["receiver", "--forced"]):
            for value in ["other", command + " x", " " + command]:
                with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": value}):
                    self.assertEqual(deploy._main(), 2)
            receive.assert_not_called()
            with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": command}):
                self.assertEqual(deploy._main(), 40)
            receive.assert_called_once()

    @patch.object(deploy, "_restart_and_check", side_effect=[True, False, True])
    def test_receiver_changes_release_and_rolls_back(self, restart):
        config = {"healthPort": 18080, "versions": {"1.0.0": self.digest}}
        remote = self.root / "remote"
        jar = self.jar.read_bytes()
        self.assertEqual(deploy._receive(remote, config, "1.0.0", self.digest, io.BytesIO(jar)), 0)
        new = b"bad build"
        digest = hashlib.sha256(new).hexdigest()
        config["versions"]["1.0.1"] = digest
        self.assertEqual(deploy._receive(remote, config, "1.0.1", digest, io.BytesIO(new)), 40)
        self.assertEqual((remote / "current.jar").read_bytes(), jar)
        self.assertEqual(restart.call_count, 3)

    @patch.object(deploy, "_restart_and_check")
    def test_receiver_rejects_unknown_or_corrupt_release(self, restart):
        config = {"healthPort": 18080, "versions": {"1.0.0": self.digest}}
        remote = self.root / "remote"
        for version in ["1.0.1", "1.0.0"]:
            with self.assertRaises(ValueError):
                deploy._receive(remote, config, version, self.digest, io.BytesIO(b"corrupted"))
        self.assertFalse((remote / "current.jar").exists())
        restart.assert_not_called()

    @patch.object(deploy, "_systemctl")
    @patch.object(deploy, "_restart_and_check", return_value=False)
    def test_failure_on_first_release_removes_link(self, restart, control):
        config = {"healthPort": 18080, "versions": {"1.0.0": self.digest}}
        remote = self.root / "remote"
        with self.jar.open("rb") as stream:
            self.assertEqual(deploy._receive(remote, config, "1.0.0", self.digest, stream), 41)
        control.assert_called_once_with("stop")
        restart.assert_called_once_with(18080)
        self.assertFalse((remote / "current.jar").is_symlink())

    @patch.object(deploy, "_systemctl", return_value=True)
    @patch.object(deploy.http.client, "HTTPConnection")
    def test_health_endpoint_without_network(self, connection, control):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"status":"UP"}'
        self.assertTrue(deploy._restart_and_check(18080))
        control.assert_called_once_with("restart")
        connection.assert_called_once_with("127.0.0.1", 18080, timeout=1)
        connection.return_value.request.assert_called_once_with("GET", "/actuator/health")


if __name__ == "__main__":
    unittest.main()
