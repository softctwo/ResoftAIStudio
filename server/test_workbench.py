"""HTTP integration tests with isolated storage and no external model or release process."""

import base64
import csv
import hashlib
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from server import app, workbench


class WorkbenchHTTPTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.config = self.root / "test-targets.json"
        stack.enter_context(patch.dict(os.environ, RESOFT_DEPLOY_CONFIG=str(self.config)))
        # Fail closed even when a developer has an actual local model or SSH identity configured.
        stack.enter_context(
            patch.object(workbench.local_model, "_request", side_effect=ValueError("离线测试"))
        )
        self.ssh = stack.enter_context(
            patch.object(workbench.deploy.subprocess, "run", side_effect=AssertionError("禁止调用外部程序"))
        )
        web = self.root / "dist"
        web.mkdir()
        (web / "index.html").write_text("<title>RegPilot</title>", encoding="utf-8")
        stack.enter_context(patch.object(app, "DIST", web))
        self.server = stack.enter_context(app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
        self.server.token = ""
        self.server.workbench = workbench.Workbench(self.root / "data")
        stack.callback(lambda: self.server.workbench.workers.shutdown(wait=True))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        stack.callback(thread.join)
        stack.callback(self.server.shutdown)
        self.fields = workbench.templates()
        self.project = self.call("/api/projects", {"name": "测试项目"})["id"]

    def call(self, path, body=None, expected=200, **headers):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            method = "GET" if body is None else "POST"
            if body is not None and not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
                headers.setdefault("Content-Type", "application/json")
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            raw = response.read()
            self.csp = response.getheader("Content-Security-Policy")
            self.assertEqual(response.status, expected, (path, raw[:500]))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            if response.headers.get_content_type() == "application/json":
                result = json.loads(raw)
                if expected >= 400:
                    self.assertIn("error", result)
                return result
            return raw
        finally:
            connection.close()

    def job(self, kind, **params):
        values = {field["key"]: field["value"] for field in self.fields[kind]}
        return {"kind": kind, "payload": {**values, **params}}

    def submit(self, *jobs, **args):
        return self.call("/api/run", {"project": self.project, "jobs": jobs, **args})["ids"]

    def wait_for_task(self, key):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            task = self.call(f"/api/task?project={self.project}&id={key}")
            if task["status"] != "running":
                return task
            time.sleep(0.02)
        self.fail(f"任务未在截止时间前完成 {key}")

    def test_api_routes_and_payload_validation(self):
        self.assertIn(b"RegPilot", self.call("/"))
        self.assertTrue(self.call("/api/health")["ok"])
        catalog = self.call("/api/state")
        self.assertEqual(catalog["project"], "")
        self.assertEqual(catalog["tasks"], [])
        self.assertEqual(set(catalog["templates"]), set(workbench.NAMES))
        compare = {field["key"]: field["value"] for field in catalog["templates"]["compare"]}
        self.assertEqual(compare.get("data", ""), "")
        self.assertEqual(compare.get("history", ""), "")
        state = self.call("/api/state?project=huadong")
        self.assertEqual(state["project"], "huadong")
        self.assertEqual(set(state["templates"]), set(workbench.NAMES))
        self.assertGreaterEqual(state["volume"]["materialRows"], 10_000_000)
        self.assertGreaterEqual(state["volume"]["materialBytes"], 1024 * 1024 * 1024)
        self.assertGreaterEqual(state["volume"]["materialCols"], 2048)
        self.assertGreaterEqual(state["volume"]["tableFields"], 2048)
        self.assertGreaterEqual(state["volume"]["sceneFields"], 2048)
        self.assertGreaterEqual(state["volume"]["xlsxCols"], 2048)
        self.call("/missing.html", expected=404)
        self.call("/api/unknown", expected=400)
        self.call("/api/projects", b"broken", 400, **{"Content-Type": "application/json"})
        self.call("/api/projects", b"{}", 400, **{"Content-Type": "text/plain"})
        self.call("/api/projects", ["不是对象"], 400)
        self.call("/api/projects", {"name": "测试项目"}, 400)

    def test_local_origin_and_token(self):
        host = f"127.0.0.1:{self.server.server_port}"
        self.call("/api/state", Origin="http://" + host)
        self.call("/api/state", expected=403, Origin="https://other.invalid")
        self.call("/api/tasks", expected=403, Host="other.invalid")
        self.call("/api/tasks", expected=400)
        self.call("/api/cases", expected=400)
        self.call("/api/catalog", expected=400)
        self.call("/api/inventory", expected=400)
        self.server.token = "local-fixture-token-for-http-tests"
        self.call("/api/health", expected=403)
        self.call("/api/projects", {"name": "禁止创建"}, 403, Authorization="Bearer invalid")
        state = self.call("/api/state", Authorization="Bearer " + self.server.token)
        self.assertNotIn("禁止创建", [item["name"] for item in state["projects"]])

    def test_planning_preserves_user_parameters_and_is_side_effect_free(self):
        plans = [
            ("造数 11 条并做监管数据测试", ["etl", "test"], {"count": "11"}),
            ("SSH远程部署应用v1.2.3", ["ssh"], {"version": "1.2.3"}),
            ("回滚本地应用", ["deploy"], {"action": "回滚"}),
        ]
        for prompt, kinds, expected in plans:
            with self.subTest(prompt=prompt):
                result = self.call("/api/plan", {"prompt": prompt, "model": True})
                self.assertEqual(result["kinds"], kinds)
                self.assertEqual(result["values"], expected)
        self.call("/api/plan", {"prompt": "不要部署"}, 400)
        self.assertEqual(self.call(f"/api/tasks?project={self.project}"), [])
        self.ssh.assert_not_called()

    def test_invalid_batch_is_atomic(self):
        for invalid_job in (
            self.job("etl"),
            self.job("ssh"),
            self.job("deploy"),
            {"kind": "test", "payload": {}},
            self.job("test", unexpected="x"),
        ):
            self.call("/api/run", {"project": self.project, "jobs": [self.job("etl"), invalid_job]}, 400)
        self.assertEqual(self.call(f"/api/tasks?project={self.project}"), [])
        self.ssh.assert_not_called()

    def test_conditional_quick_tasks_keep_pending_checks_after_review(self):
        from . import operations, trace_proof

        rules = "id,field,check,arg,message\nD,days,required_if,code=01,天数必填\n"
        (key,) = self.submit(self.job("compliance", data="id,code,days\n001,00,\n002,,5", rules=rules))
        task = self.wait_for_task(key)
        self.assertEqual((task["status"], task["issues"]), ("waiting", 0))
        r = task["result"]
        self.assertEqual(r["sections"][1]["rows"][0][5:8], ["0", "0", "待核"])
        self.assertEqual(r["conditionGaps"][0]["examples"], [2])
        self.assertEqual(r["rows"][0][3], "待核")
        (ticket,) = operations.cases(self.server.workbench, self.project)
        self.assertIn("核对触发范围", ticket["title"])
        self.call("/api/review", dict(project=self.project, id=key))
        with self.server.workbench.db() as db:
            self.assertTrue(
                any("未完整覆盖" in n for n in trace_proof.Proof(db, self.project).one("task", key)["issues"])
            )
        (second,) = self.submit(
            self.job("test", data="id,code,days\n001,00,\n002,01,5\n003,01,", rules=rules)
        )
        r = self.wait_for_task(second)["result"]
        self.assertNotIn("conditionGaps", r)
        self.assertEqual(r["sections"][1]["rows"][0][5:8], ["2", "1", "50.00%"])

    def test_project_separation_review_and_restart(self):
        self.assertEqual(self.call(f"/api/state?project={self.project}")["tasks"], [])
        (key,) = self.submit(self.job("compare"))
        task = self.wait_for_task(key)
        self.assertEqual(task["status"], "waiting")
        self.assertGreater(task["issues"], 0)
        self.call(f"/api/task?project=huadong&id={key}", expected=400)
        self.call("/api/review", {"project": "huadong", "id": key}, 400)
        review = {"project": self.project, "id": key}
        self.call("/api/review", review)
        self.call("/api/review", review, 400)
        self.server.workbench.workers.shutdown(wait=True)
        self.server.workbench = workbench.Workbench(self.root / "data")
        restored = self.wait_for_task(key)
        self.assertEqual(restored["result"], task["result"])
        self.assertEqual(restored["status"], "done")
        self.assertTrue(restored["reviewed"])
        tasks = self.call(f"/api/tasks?project={self.project}")
        self.assertEqual([row["id"] for row in tasks], [key])
        self.assertNotIn("payload", tasks[0])
        self.assertNotIn("result", tasks[0])

    def test_linked_etl_and_tests_with_model_offline(self):
        ids = self.submit(self.job("etl", count="11"), self.job("test"), self.job("compliance"), model=True)
        etl, tests, compliance = map(self.wait_for_task, ids)
        self.assertEqual(etl["status"], "done")
        self.assertIn("modelError", etl["result"])
        generated = etl["result"]["generatedData"]
        self.assertEqual(len(list(csv.DictReader(io.StringIO(generated)))), 11)
        for task in (tests, compliance):
            self.assertIn(task["status"], {"done", "waiting"})
            self.assertEqual(task["batch"], etl["batch"])
            self.assertEqual(task["payload"]["data"], generated)
            self.assertIn("前序 ETL", task["result"]["steps"][0])

    def test_failed_etl_stops_later_steps(self):
        ids = self.submit(self.job("etl", count="0"), self.job("test"))
        first, second = map(self.wait_for_task, ids)
        self.assertEqual([first["status"], second["status"]], ["failed", "failed"])
        self.assertIn("前序步骤失败", second["summary"])
        self.assertEqual(second["result"], {})

    def test_interrupted_release_is_not_replayed_on_restart(self):
        # Simulate shutdown after queuing but before the worker starts.
        with patch.object(self.server.workbench.workers, "submit"):
            (key,) = self.submit(self.job("deploy"))
        self.server.workbench.workers.shutdown(wait=True)
        self.server.workbench = workbench.Workbench(self.root / "data")
        interrupted = self.wait_for_task(key)
        self.assertEqual(interrupted["status"], "failed")
        self.assertIn("中断", interrupted["summary"])
        self.assertFalse((self.server.workbench.root / self.project / "sandbox-app").exists())

    def test_local_release_and_rollback_affect_only_the_selected_project(self):
        active = self.server.workbench.root / self.project / "sandbox-app" / "active.json"
        for version, action, expected in [
            ("1.0.0", "发布", "1.0.0"),
            ("1.0.1", "发布", "1.0.1"),
            ("1.0.1", "回滚", "1.0.0"),
        ]:
            (key,) = self.submit(self.job("deploy", version=version, action=action))
            self.assertEqual(self.wait_for_task(key)["status"], "done")
            self.assertEqual(json.loads(active.read_text("utf-8"))["current"], expected)
            preview = self.call(f"/api/preview?project={self.project}")
            self.assertEqual(preview["version"], expected)
            self.assertIn(f"本地沙箱 · {expected}", preview["html"])
        self.assertFalse((self.server.workbench.root / "huadong" / "sandbox-app").exists())
        self.ssh.assert_not_called()

    def test_preview_is_read_only_and_requires_an_existing_project(self):
        root = self.server.workbench.root / self.project
        for query in (
            "",
            "?project=unknown",
            f"?project={self.project}",
            "?project=huadong&project=unknown",
        ):
            self.call("/api/preview" + query, expected=400)
        self.assertFalse((root / "sandbox-app").exists())
        (key,) = self.submit(self.job("deploy"))
        self.assertEqual(self.wait_for_task(key)["status"], "done")
        self.call("/api/preview?project=huadong", expected=400)
        endpoint = f"/api/preview?project={self.project}"
        self.call(endpoint, {"version": "2.0.0"}, 400)
        self.server.token = "private-preview-token"
        self.call(endpoint, expected=403)
        result = self.call(endpoint, Authorization="Bearer " + self.server.token)
        self.assertEqual(set(result), {"version", "html"})
        self.assertEqual(result["version"], "1.0.0")
        self.assertNotIn(self.server.token, result["html"])
        self.assertIn("connect-src 'none'", result["html"])
        self.assertIn("form-action 'none'", result["html"])
        script = result["html"].split("<script>")[1].split("</script>")[0]
        digest = "sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src '{digest}'", result["html"])
        self.call("/")
        self.assertIn(f"script-src 'self' '{digest}'", self.csp)

    def test_preview_rejects_changed_files_and_untrusted_version_pointers(self):
        (key,) = self.submit(self.job("deploy"))
        self.assertEqual(self.wait_for_task(key)["status"], "done")
        endpoint = f"/api/preview?project={self.project}"
        root = self.server.workbench.root / self.project / "sandbox-app"
        for file in [root / "1.0.0/index.html", root / "1.0.0/health.json", root / "active.json"]:
            original = file.read_bytes()
            file.write_bytes(b"X" * len(original))
            error = self.call(endpoint, expected=400)
            self.assertNotIn("html", error)
            file.write_bytes(original)
        active = root / "active.json"
        active.write_text(json.dumps({"current": "../untrusted"}), "utf-8")
        self.call(endpoint, expected=400)
        active.rename(root / "other.json")
        active.symlink_to("other.json")
        self.call(endpoint, expected=400)

    def test_reports_use_only_current_project_and_exclude_report_jobs(self):
        (key,) = self.submit(self.job("policy"), title="当前项目的监管发文解读")
        self.wait_for_task(key)
        for kind in ("weekly", "delivery"):
            (report_id,) = self.submit(self.job(kind, start="2020-01-01", end="2099-01-01", owner="实施组"))
            report = self.wait_for_task(report_id)
            self.assertEqual(report["status"], "done")
            self.assertTrue(report["has_word"])
            result = report["result"]
            self.assertEqual(len(result["rows"]), 1)
            self.assertIn(key, result["content"])
            self.assertNotIn("华东银行", result["content"])
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["docxBase64"]))) as doc:
                document = doc.read("word/document.xml").decode("utf-8")
                self.assertIn("实施组", document)
                self.assertIn("当前项目的监管发文解读", document)

    def test_missing_target_never_connects(self):
        (key,) = self.submit(self.job("ssh"), confirmed=True)
        task = self.wait_for_task(key)
        self.assertEqual(task["status"], "failed")
        self.assertFalse(task["result"]["canConfirm"])
        self.call("/api/confirm", {"project": self.project, "id": key, "previewId": "unknown"}, 400)
        self.ssh.assert_not_called()

    def test_ssh_preview_is_project_bound_and_confirmation_is_single_use(self):
        package = self.root / "release.jar"
        package.write_bytes(b"test package")
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        known = self.root / "known_hosts"
        known.write_text("test fixture", encoding="utf-8")
        target = {
            "host": "test.invalid",
            "user": "regreport",
            "project": self.project,
            "knownHosts": str(known),
            "artifacts": {"1.0.0": {"file": str(package), "sha256": digest}},
            "requireProof": False,
        }
        self.config.write_text(json.dumps({"targets": {"uat": target}}), encoding="utf-8")
        for file in (package, known, self.config):
            file.chmod(0o600)
        (key,) = self.submit(self.job("ssh"), confirmed=True, previewId="unknown")
        task = self.wait_for_task(key)
        self.assertEqual(task["status"], "waiting")
        self.assertTrue(task["result"]["canConfirm"])
        body = {"id": key, "project": self.project, "previewId": task["result"]["previewId"]}
        self.call("/api/review", body, 400)
        self.call("/api/confirm", {**body, "project": "huadong"}, 400)
        self.call("/api/confirm", {**body, "previewId": "wrong"}, 400)
        self.ssh.assert_not_called()
        self.ssh.side_effect = None
        self.ssh.return_value = subprocess.CompletedProcess(
            ["fake-ssh"],
            0,
            stdout=json.dumps({"status": "healthy", "version": "1.0.0", "sha256": digest}).encode(),
        )
        self.call("/api/confirm", {**body, "actor": "确认甲", "note": "已核对审批单与制品"})
        self.call("/api/confirm", body, 400)
        released = self.wait_for_task(key)
        self.assertEqual(released["status"], "done")
        self.assertFalse(released["result"]["canConfirm"])
        self.ssh.assert_called_once()


if __name__ == "__main__":
    unittest.main()
