"""Verify role boundaries via the same HTTP routes as the desktop and web clients."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from . import app, batches, team, workbench


class TeamTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, RESOFT_OLLAMA_PORT="0", RESOFT_DEPLOY_CONFIG=""))
        self.admin = team.bootstrap(self.root, "管理员甲")
        self.s = workbench.Workbench(self.root)
        stack.callback(self.s.workers.shutdown)
        self.p = self.s.new_project("隔离项目乙")["id"]
        server = stack.enter_context(app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler))
        server.workbench = self.s
        server.token = "ignored-shared-value"
        self.port = server.server_port
        self.origin = "http://127.0.0.1:" + str(self.port)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        stack.callback(thread.join)
        stack.callback(server.shutdown)

    def http(self, path, body=None, token=None, code=200, cookie="", origin=None, raw=False):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {
            "Content-Type": "application/octet-stream" if raw else "application/json",
            "Origin": origin or self.origin,
        }
        if token:
            headers["Authorization"] = "Bearer " + token
        if cookie:
            headers["Cookie"] = cookie
        try:
            data = body if raw or body is None else json.dumps(body).encode()
            conn.request("GET" if body is None else "POST", "/api/" + path, body=data, headers=headers)
            r = conn.getresponse()
            self.cookie = r.getheader("Set-Cookie", "")
            value = r.read()
            self.assertEqual(r.status, code, (path, value[:180]))
            return (
                json.loads(value) if r.getheader("Content-Type", "").startswith("application/json") else value
            )
        finally:
            conn.close()

    def member(self, name, role, project="huadong"):
        result = self.http(
            "team", dict(project=project, op="add", name=name, grants={project: role}), self.admin
        )
        return result["id"], result["token"]

    def exercise(self, token, parent=""):
        info = self.http(
            "batches", dict(project="huadong", actor="伪造名称", op="exercise", parent=parent), token
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            item = batches.detail(self.s, "huadong", info["id"])
            if item["state"] not in batches.RUNNING:
                self.assertEqual(item["state"], "ready")
                return item
            time.sleep(0.01)
        self.fail("演练处理超时")

    def test_existing_shared_credential_does_not_continue_granting_access(self):
        self.assertTrue(team.configured(self.root))
        self.assertTrue(self.http("state", code=401)["login"])
        self.http("state", token="ignored-shared-value", code=401)
        state = self.http("state", token=self.admin)
        self.assertTrue(state["session"]["admin"])
        self.assertNotIn(self.admin, json.dumps(state))
        with self.assertRaisesRegex(ValueError, "已启用"):
            team.bootstrap(self.root, "管理员丙")
        new = team.bootstrap(self.root, rotate=True)
        self.http("state", token=self.admin, code=401)
        self.http("state", token=new)

    def test_reference_context_has_only_library_bootstrap_and_authorized_projects(self):
        _, token = self.member("资料核对", "tester", self.p)
        self.http("reference-context", code=401)
        context = self.http("reference-context", token=token)
        self.assertEqual(set(context), {"project", "projects", "session", "model"})
        self.assertEqual(context["project"], "")
        opened = self.http("reference-context?project=" + self.p, token=token)
        self.assertEqual(opened["project"], self.p)
        self.assertEqual(opened["session"]["name"], "资料核对")
        self.assertEqual(context["session"]["name"], "资料核对")
        self.assertEqual(context["session"]["role"], "")
        self.assertEqual(context["session"]["permissions"], [])
        self.assertEqual([p["id"] for p in context["projects"]], [self.p])
        self.assertEqual(set(context["model"]), {"available"})
        self.assertNotIn(token, json.dumps(context))
        for suffix in ["huadong", self.p + "&project=huadong", "missing"]:
            self.http("reference-context?project=" + suffix, token=token, code=403)

    def test_independent_member_grants_and_current_scope(self):
        key, token = self.member("测试工程师", "tester", self.p)
        state = self.http("state?project=huadong", token=token)
        self.assertEqual([p["id"] for p in state["projects"]], [self.p])
        self.assertEqual(state["project"], self.p)
        self.assertNotIn("accept", state["session"]["permissions"])
        for path in ["tasks", "catalog", "inventory", "cases", "preview", "task"]:
            self.http(path + "?project=huadong", token=token, code=403)
        for path in [
            "knowledge",
            "case-list",
            "issues",
            "case-detail",
            "mapping/load",
            "mapping/read",
            "run",
            "batches",
            "batches/export",
            "extract",
            "customer",
        ]:
            self.http(
                path,
                dict(
                    project="huadong", op="list" if path == "knowledge" else "index", jobs=[dict(kind="test")]
                ),
                token,
                403,
            )
        self.http("batches/upload?project=huadong&name=d.csv", b"a,b\n1,2", token, 403, raw=True)
        self.http("projects", dict(name="未授权项目"), token, 403)
        self.http("team", dict(project=self.p, op="events"), token, 403)
        self.http("team", dict(project=self.p, op="add"), token, 403)
        members = self.http("team", dict(project=self.p, op="status"), token)
        self.assertFalse(members["members"])
        self.http(
            "team",
            dict(project=self.p, op="grants", id=key, version=1, grants={"huadong": "reader"}),
            self.admin,
        )
        self.http("tasks?project=" + self.p, token=token, code=403)
        self.http("tasks?project=huadong", token=token)
        self.http("team", dict(project=self.p, op="grants", id=key, version=1, grants={}), self.admin, 400)

    def test_diagnosis_separates_authors_and_cross_project_outputs(self):
        _, writer = self.member("归因提报人", "reviewer", self.p)
        _, peer = self.member("项目复核员", "reviewer", self.p)
        _, read = self.member("项目查看人", "reader", self.p)
        _, another = self.member("其他项目成员", "engineer", "huadong")
        case = self.http(
            "cases",
            dict(
                project=self.p,
                title="重复键",
                category="产品问题",
                owner="内部负责人",
                priority="高",
                status="待处理",
                evidence="私有内容",
            ),
            writer,
        )

        def call(op, token, status=200, **kw):
            return self.http(
                "diagnosis",
                dict(project=self.p, op=op, actor="冒签", confirmed=True, comment="已核实") | kw,
                token,
                status,
            )

        data = dict(
            title="内部汇总重复",
            theme="重复与粒度",
            layer="报送产品",
            owner="甲",
            reason="一对多",
            impact="两张表",
            solution="按版本匹配",
            proof="回核业务键",
            prevention="检查维度唯一性",
        )
        call("submit", read, 403, items=[case], data=data)
        key = call("submit", writer, items=[case], data=data)["id"]
        call("detail", another, 403, id=key)
        call("approve", writer, 400, id=key, version=1)
        call("withdraw", peer, 400, id=key, version=1)
        call("approve", peer, id=key, version=1)
        self.assertEqual(call("detail", read, id=key)["actor"], "项目复核员")
        call("export", read, 403, id=key, version=2)
        draft = call("proposal", writer, id=key, version=2, kind="产品需求")
        inbox = self.http("collaboration", draft | dict(op="submit", project=self.p, confirmed=True), writer)
        decision = dict(
            project=self.p, op="resolve", decision="发布", id=inbox["id"], confirmed=True, comment="已审核"
        )
        self.http("collaboration", decision, writer, 400)
        self.http("collaboration", decision, peer)
        desk = self.http("collaboration", dict(project="huadong", op="products"), another)
        self.assertEqual(desk["items"][0]["evidence"], 1)
        for secret in ("内部负责人", "内部汇总重复", "私有内容", case["id"], key):
            self.assertNotIn(secret, str(desk))

    def test_issue_import_and_bulk_team_boundaries(self):
        _, writer = self.member("台账负责人", "tester", self.p)
        _, reader = self.member("查阅人", "reader", self.p)
        _, product = self.member("研发成员", "product", self.p)

        def call(op, token, status=200, **args):
            return self.http(
                "issues", dict(op=op, actor="冒名", project=self.p, confirmed=True) | args, token, status
            )

        raw = "ID,描述摘要,类别\n01,复核日期,数据\n".encode()
        doc = self.http("batches/upload?project=" + self.p + "&name=ledger.csv", raw, writer, raw=True)
        payload = dict(
            source=dict(id=doc["id"]),
            tracker="测试回访",
            bind=dict(external="ID", title="描述摘要", category="类别"),
        )
        for op in ("preview", "submit", "bulk", "export"):
            call(op, reader, 403, **payload)
        digest = call("preview", writer, **payload)["digest"]
        call("submit", writer, digest=digest, **payload)
        self.assertEqual(call("index", reader)["imports"][0]["actor"], "台账负责人")
        item = self.http("case-list", dict(project=self.p), writer)["items"][0]
        call("bulk", writer, items=[item], change=dict(owner="数据组"))
        history = self.http("case-detail", dict(id=item["id"], project=self.p), reader)["history"]
        self.assertEqual([e["actor"] for e in history], ["台账负责人"] * 2)
        call("history", reader, id=item["id"])
        call("export", product, 403)
        self.assertTrue(call("export", writer)[:2] == b"PK")

    def test_requirements_authors_cannot_sign_their_own_work(self):
        _, writer = self.member("条款提报人", "reviewer")
        _, peer = self.member("验收人", "reviewer")
        _, other = self.member("其他机构", "engineer", self.p)

        def call(op, user, status=200, **body):
            return self.http(
                "requirements",
                dict(project="huadong", op=op, actor="冒名", confirmed=True, **body),
                user,
                status,
            )

        doc = call("index", writer)["items"][0]
        item = call("matrix", writer, asset=doc["id"])["items"][0]
        self.http("requirements", dict(project=self.p, op="detail", id=item["id"]), other, 400)
        data = call("detail", writer, id=item["id"])["details"]
        data.update(category="不适用", due="2027-01-10", owner="业务负责人", conclusion="仅为标题")
        call("submit", writer, id=item["id"], version=1, details=data)
        current = call("detail", writer, id=item["id"])
        self.assertEqual(current["actor"], "条款提报人")
        self.assertFalse(current["canReview"])
        body = dict(id=item["id"], version=current["version"], note="已复核原文")
        call("review", writer, 400, **body)
        self.assertEqual(call("review", peer, **body)["state"], "不适用")
        self.assertEqual(call("detail", peer, id=item["id"])["actor"], "验收人")

    @patch.dict(os.environ, RESOFT_LIBRARY_KEY_FILE="")
    def test_library_http_requires_distinct_reviewer_and_checks_export_role(self):
        from . import library_packet

        _, author = self.member("接收人", "engineer")
        _, reviewer = self.member("复核人", "reviewer")
        _, reader = self.member("查阅人", "reader")
        payload = dict(
            title="原币分组",
            kind="解决方案",
            area="明细核对",
            context="多种原币",
            solution="先按原币币种分组",
            acceptance="不同原币分别汇总",
            rules="",
        )
        row = dict(origin="a" * 64, revision=5, entry=payload)
        raw, digest, _ = library_packet.pack([row])
        inbound = dict(project="huadong", op="inspect", encoded=base64.b64encode(raw).decode())
        self.http("library", inbound, reader, 403)
        plan = self.http("library", inbound, author)
        self.assertEqual(plan["digest"], digest)
        self.http(
            "library",
            inbound
            | dict(
                op="receive", token=plan["token"], confirmed=True, origins=[row["origin"]], actor="伪造人"
            ),
            author,
        )
        history = self.http("library", dict(project="huadong", op="history"), reader)
        self.assertEqual(history[0]["actor"], "接收人")
        self.assertEqual(history[0]["items"][0]["state"], "待复核")
        pending = self.http("collaboration", dict(project="huadong", op="inbox"), reviewer)[0]
        self.assertEqual(pending["exchange"]["digest"], digest)
        decision = dict(
            project="huadong",
            op="resolve",
            id=pending["id"],
            decision="发布",
            confirmed=True,
            comment="已核实",
        )
        self.http("collaboration", decision, author, 403)
        item = self.http("collaboration", decision, reviewer)["item"]
        selection = dict(project="huadong", op="preview", selected=[dict(id=item, version=1)])
        self.http("library", selection, author, 403)
        preview = self.http("library", selection, reviewer)
        saved = self.http(
            "library", selection | dict(op="export", confirmed=True, token=preview["token"]), reviewer
        )
        self.assertEqual(saved, json.loads(raw))

    def test_readonly_cannot_mutate_project_data(self):
        _, user = self.member("只读人员", "reader")
        for route, body in (
            ("cases", {}),
            ("mapping/save", {}),
            ("intake", dict(op="books")),
            *(
                ("requirements", dict(op=op))
                for op in ("save", "submit", "assign", "review", "return", "reopen", "reuse", "export")
            ),
            ("mapping/export", {}),
            ("knowledge", {"op": "publish"}),
            *(("extract", dict(op=op)) for op in ("demo", "submit", "stop", "close", "package", "download")),
            *(
                ("customer", dict(op=op))
                for op in ("preview", "save", "issue", "proposal", "adopt", "export")
            ),
            ("batches", dict(op="exercise")),
            ("batches", dict(op="stop")),
            ("batches", dict(op="submit")),
            ("run", dict(jobs=[dict(kind="test")])),
            ("run", dict(jobs=[dict(kind="ssh")])),
            ("review", {}),
            ("confirm", {}),
            ("batches/export", dict(scope="internal")),
            ("batches/export", dict(scope="client")),
        ):
            self.http(route, dict(project="huadong") | body, user, 403)
        self.assertEqual(self.http("batches", dict(project="huadong", op="index"), user)["items"], [])
        self.http("not-registered", dict(project="huadong"), user, 403)
        self.http("batches", dict(project="huadong", op="unrecognized"), user, 403)

    def test_authority_forces_real_identity_and_does_not_put_values_in_audit(self):
        _, user = self.member("成员甲", "engineer")
        form = dict(
            project="huadong",
            actor="管理员甲",
            owner="测试员",
            title="合成问题",
            note="内部验证信息",
            evidence="客户证据样例",
            category="产品问题",
            priority="中",
            status="待处理",
        )
        saved = self.http("cases", form, user)
        self.assertEqual(saved["actor"], "成员甲")
        self.assertEqual(saved["history"][0]["actor"], "成员甲")
        logs = self.http("team", dict(project="huadong", op="events"), self.admin)
        self.assertEqual(logs["items"][0]["actor"], "成员甲")
        self.assertEqual(logs["items"][0]["subject"], saved["id"])
        data = json.dumps(logs, ensure_ascii=False)
        self.assertNotIn("内部验证信息", data)
        self.assertNotIn(user, data)
        self.assertNotIn("客户证据样例", data)

    def test_credential_rotation_revocation_and_browser_logout(self):
        key, token = self.member("成员乙", "tester")
        self.http("session", dict(op="login", token=token), origin="https://external.invalid", code=403)
        self.http("session", dict(op="login", token=token))
        self.assertIn("HttpOnly", self.cookie)
        self.assertIn("SameSite=Strict", self.cookie)
        cookie = self.cookie.split(";", 1)[0]
        self.assertNotIn(token, cookie)
        self.assertTrue(self.http("state", cookie=cookie)["session"]["browser"])
        self.http("state", cookie=cookie, origin="https://external.invalid", code=401)
        self.http("session", dict(op="logout"), cookie=cookie)
        self.http("state", cookie=cookie, code=401)
        self.http("session", dict(op="login", token=token))
        cookie = self.cookie.split(";", 1)[0]
        response = self.http("team", dict(project="huadong", id=key, version=1, op="rotate"), self.admin)
        fresh = response["token"]
        self.http("state", token=token, code=401)
        self.http("state", cookie=cookie, code=401)
        self.http("state", token=fresh)
        self.http("team", dict(project="huadong", op="disable", id=key, version=2), self.admin)
        self.http("state", token=fresh, code=401)
        reenabled = self.http("team", dict(project="huadong", op="enable", id=key, version=3), self.admin)
        self.http("state", token=fresh, code=401)
        self.http("state", token=reenabled["token"])
        with self.s.db() as db:
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM team_users WHERE token IN (?,?,?)", (token, fresh, reenabled["token"])
                ).fetchone()
            )

    def test_session_timeout_and_maximum_count(self):
        _, token = self.member("成员丙", "reader")
        for _ in range(10):
            self.http("session", dict(op="login", token=token))
        cookie = self.cookie.split(";", 1)[0]
        with self.s.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM team_sessions").fetchone()[0], 8)
            db.execute("UPDATE team_sessions SET expires=0")
        self.http("state", cookie=cookie, code=401)

    def test_acceptance_owner_cannot_impersonate_second_reviewer(self):
        _, owner = self.member("负责人甲", "owner")
        _, reviewer = self.member("复核乙", "reviewer")
        _, tester = self.member("测试人员丙", "tester")
        run = self.exercise(owner)
        self.assertEqual(run["actor"], "负责人甲")
        self.http("batches/export", dict(project="huadong", id=run["id"], scope="client"), tester, 403)
        run = self.exercise(owner, run["id"])
        run = self.exercise(owner, run["id"])
        body = dict(
            id=run["id"],
            project="huadong",
            op="close",
            actor="伪造复核人",
            note="演练确认",
            confirmed=True,
            versions=batches.batch_cases.revisions(run["links"]),
        )
        # 批次经办人不能自行确认复测，由另一位复核人关闭。
        self.http("batches", body, owner, 403)
        self.http("batches", body, reviewer)
        run = batches.detail(self.s, "huadong", run["id"])
        body.update(op="review", versions=batches.batch_cases.revisions(run["links"]))
        self.http("batches", body, tester, 403)
        self.http("batches", body, owner, 400)
        self.http("batches", body, reviewer)
        self.assertEqual(batches.detail(self.s, "huadong", run["id"])["review"]["actor"], "复核乙")

    def test_no_same_identity_ssh_confirmation_even_for_owner(self):
        key, owner = self.member("负责人甲", "owner")
        _, reviewer = self.member("复核乙", "reviewer")
        with self.s.db() as db:
            db.execute("INSERT INTO team_submission VALUES('test-task',?,'huadong')", (key,))
        with patch.object(self.s, "confirm") as confirm:
            self.http("confirm", dict(id="test-task", project="huadong"), owner, 403)
            confirm.assert_not_called()
            self.http("confirm", dict(id="test-task", project="huadong", previewId="only-a-stub"), reviewer)
            confirm.assert_called_once()
            self.assertEqual(confirm.call_args.args, ("test-task", "huadong", "only-a-stub"))
            self.assertEqual(confirm.call_args.kwargs["person"].name, "复核乙")

    def test_invalid_grant_or_name_is_rejected(self):
        self.member("Research", "reader")
        for grants, name in [
            ({}, "成员"),
            ({"huadong": "admin"}, "成员"),
            ({"missing": "tester"}, "成员"),
            ({"huadong": "reader"}, "research"),
            ({"huadong": "tester"}, "A\nB"),
        ]:
            self.http("team", dict(project="huadong", op="add", name=name, grants=grants), self.admin, 400)

    def test_review_is_attributed_and_only_product_staff_control_the_global_schedule(self):
        _, submitter = self.member("提报人", "reviewer")
        _, approver = self.member("复核人", "reviewer")
        _, lead = self.member("项目负责人", "owner")
        _, product = self.member("产品经理", "product", self.p)
        _, reader = self.member("查阅成员", "reader", self.p)
        payload = dict(
            project="huadong",
            actor="假冒署名",
            confirmed=True,
            kind="产品需求",
            title="金额精度",
            context="转换后精度不足",
            area="校验平台",
            solution="统一精度转换",
            acceptance="验证小数",
            status="待评估",
        )
        self.http("knowledge", payload | dict(op="publish"), approver, 400)
        key = self.http("collaboration", payload | dict(op="submit"), submitter)["id"]
        self.http("collaboration", dict(project="huadong", op="inbox"), reader, 403)
        self.assertEqual(self.http("collaboration", dict(project=self.p, op="inbox"), reader), [])
        review = dict(
            project="huadong",
            id=key,
            confirmed=True,
            decision="发布",
            comment="内部记录",
            actor="伪造",
            op="resolve",
        )
        self.http("collaboration", review, submitter, 400)
        link = self.http("collaboration", review, approver)["item"]
        approved = self.http("collaboration", dict(project="huadong", op="inbox"), approver)[0]
        self.assertEqual((approved["author"], approved["reviewer"]), ("提报人", "复核人"))
        move = dict(
            id=link,
            op="move",
            confirmed=True,
            version=1,
            priority="P2",
            status="已排期",
            owner="制度研发组",
            note="纳入计划",
            due="2027-01-08",
            release="1.1",
        )
        self.http("collaboration", move | dict(project="huadong"), lead, 403)
        self.http("collaboration", move | dict(project=self.p), reader, 403)
        self.http("collaboration", move | dict(project=self.p), product)
        for op in ("trialOptions", "trialRecord"):
            self.http("collaboration", dict(project=self.p, op=op, id=link, version=2), reader, 403)
            self.http("collaboration", dict(project="huadong", op=op, id=link, version=2), product, 403)
        self.http("collaboration", dict(project=self.p, op="trialRecord", id=link, version=2), product, 403)
        info = self.http("collaboration", dict(project=self.p, op="products"), reader)
        self.assertEqual(info["items"][0]["status"], "已排期")
        for name in ("提报人", "复核人", "内部记录", "huadong", "伪造"):
            self.assertNotIn(name, str(info))

    def test_clean_team_bootstrap_does_not_add_sample_tasks_on_restart(self):
        path = self.root / "new-organization"
        team.bootstrap(path, "新管理员", initial="独立验收项目")
        for _ in range(2):
            service = workbench.Workbench(path)
            try:
                projects = service.projects()
                self.assertEqual([p["name"] for p in projects], ["独立验收项目"])
                self.assertEqual(service.tasks(projects[0]["id"]), [])
            finally:
                service.workers.shutdown()

    def test_worklist_is_scoped_and_returns_titles_not_evidence(self):
        _, user = self.member("交付成员", "tester")
        _, other = self.member("他组成员", "reader", self.p)
        body = dict(project="huadong", op="inbox")
        self.http("worklist", body, other, 403)
        self.assertEqual(self.http("worklist", body | dict(project=self.p), other)["items"], [])
        self.assertFalse(self.http("worklist", dict(project=self.p, op="badge"), other)["active"])
        row = self.http(
            "cases",
            dict(
                project="huadong",
                title="项目内部专用条目",
                evidence="正文不可见",
                owner="待跟进人",
                status="待处理",
                priority="高",
                category="数据问题",
                due="2020-01-12",
            ),
            user,
        )
        selected = self.http("worklist", body | dict(q="待跟进人"), user)["items"]
        self.assertEqual(selected[0]["id"], row["id"])
        self.assertEqual(selected[0]["action"], "已逾期")
        self.assertNotIn("正文不可见", str(selected))
        for q in ("正文不可见", "项目内部专用条目"):
            self.assertEqual(
                self.http("worklist", dict(project=self.p, op="search", q=q), other)["items"], []
            )
        self.assertEqual(
            self.http("worklist", dict(project="huadong", op="search", q="正文不可见"), user)["items"], []
        )
        fields = self.http("worklist", dict(project="huadong", op="search", q="id"), user)["items"]
        self.assertTrue(any(item["kind"] == "field" for item in fields))
        batch = self.exercise(user)
        pending = self.http("worklist", body, user)["items"]
        self.assertTrue(any(i["id"] == batch["id"] and i["kind"] == "batch" for i in pending))

    def test_team_return_independent_signoff_and_private_timeline(self):
        from . import materials, test_quality_population as exercise
        import io

        _, lead = self.member("测试组长", "owner", self.p)
        _, reviewer = self.member("独立复核", "reviewer", self.p)
        _, read = self.member("项目观察", "reader", self.p)
        _, remote = self.member("另一项目负责人", "owner", "huadong")

        def send(op, credential=lead, status=200, **args):
            return self.http(
                "quality", dict(project=self.p, op=op, actor="请求中的姓名") | args, credential, status
            )

        def put(text):
            b = text.encode()
            item = materials.store(self.s, self.p, "临时样本.csv", len(b), io.BytesIO(b))
            return dict(id=item["id"])

        data = dict(source=put(exercise.BAD), plan=exercise.plan())
        checked = send("check", **data)
        request = dict(
            **data,
            token=checked["returnToken"],
            owner="取数岗",
            note="需核实机构清单和报告日",
            due="2026-11-30",
            confirmed=True,
        )
        send("scopeFile", read, 403, **request)
        key = send("scopeFile", **request)["id"]
        send("scopeDetail", remote, 403, id=key)
        before = send("scopeDetail", read, id=key)
        self.assertEqual(before["selected"]["actor"], "测试组长")
        pack = dict(id=key, token=before["token"], confirmed=True, revision=1)
        send("scopePack", read, 403, **pack)
        self.assertTrue(send("scopePack", **pack).startswith(b"PK"))
        retry = dict(
            plan=data["plan"], source=put(exercise.GOOD), scopeRetry=dict(ticket=key, token=before["token"])
        )
        verified = send("check", **retry)
        run = send(
            "submit",
            **retry,
            digest=verified["digest"],
            populationProof=verified["populationProof"],
            confirmed=True,
        )
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            after = send("scopeDetail", reviewer, id=key)
            if not after["active"]:
                break
            time.sleep(0.03)
        self.assertEqual(after["verified"], run["id"])
        sign = dict(
            decision=after["decision"],
            id=key,
            token=after["token"],
            confirmed=True,
            category="实施问题",
            note="已核实同一批次和原送测范围",
            basis="SIT-119",
        )
        send("scopeResolve", lead, 403, **sign)
        send("scopeResolve", read, 403, **sign)
        closed = send("scopeResolve", reviewer, **sign)
        self.assertEqual(closed["history"][0]["actor"], "独立复核")
        self.assertEqual(len(send("detail", id=run["id"])["tickets"]), 1)
