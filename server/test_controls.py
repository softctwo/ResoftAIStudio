"""团队模式下口径复核、问题关闭、任务自审和运行日志的回归测试。作者：张彦龙"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import batches, blueprint, extracts, logbook, mapping_store, materials, operations, team
from . import book_reviews
from . import test_team as fixture
from .test_job_wait import await_job

P = "huadong"


class Controls(unittest.TestCase):
    setUp = fixture.TeamTests.setUp
    http = fixture.TeamTests.http
    member = fixture.TeamTests.member
    exercise = fixture.TeamTests.exercise

    def post(self, path, token, code=200, **body):
        return self.http(path, dict(project=P) | body, token, code)

    def save(self, token, mark="", project=P):
        base = self.http("mapping/load", dict(project=project), token)["versions"]
        book = dict(name=f"口径{mark}.xlsx", sheets=blueprint.sample())
        body = dict(project=project, book=book, base=base[0]["version"] if base else 0, note="调整" + mark)
        return self.http("mapping/save", body, token)["versions"][0]

    def decide(self, token, version, decision="已复核", code=200, **body):
        body = dict(version=version, decision=decision, opinion="已核对来源与过滤", confirmed=True) | body
        return self.post("mapping/review", token, code, **body)

    def store(self, raw, name="材料.csv"):
        return materials.store(self.s, P, name, len(raw), io.BytesIO(raw))

    # 口径版本

    def test_author_cannot_approve_own_version(self):
        _, a = self.member("实施甲", "owner")
        _, b = self.member("复核乙", "reviewer")
        _, c = self.member("实施丙", "engineer")
        v = self.save(a)
        self.assertEqual((v["author"], v["review"]), ("实施甲", "待复核"))
        self.decide(c, v["version"], code=403)
        self.decide(a, v["version"], code=403)
        self.decide(b, v["version"], code=400, confirmed=False)
        self.decide(b, v["version"], code=400, opinion="")
        self.decide(b, v["version"], code=400, decision="随意")
        self.decide(b, 99, code=400)
        done = self.decide(b, v["version"])["versions"][0]
        self.assertEqual((done["review"], done["reviewer"], done["author"]), ("已复核", "复核乙", "实施甲"))
        self.decide(b, v["version"], "已退回", 400)
        with self.s.db() as db:
            event = db.execute(
                "SELECT actor,subject FROM team_events WHERE action='复核工作簿版本'"
            ).fetchall()
        self.assertIn(("复核乙", f"V{v['version']}"), [tuple(r) for r in event])

    def test_later_version_cannot_launder_an_unreviewed_change(self):
        _, a = self.member("负责人甲", "owner")
        _, b = self.member("负责人乙", "owner")
        first, second = self.save(a, "一"), self.save(b, "二")
        # 乙的版本包含甲尚未复核的改动，两人都不能直接批准第二版。
        self.decide(a, second["version"], code=403)
        self.decide(b, second["version"], code=403)
        self.decide(b, first["version"])
        self.decide(a, second["version"])

    def test_returned_version_stays_blocked_and_can_be_decided_again(self):
        _, a = self.member("负责人甲", "owner")
        _, b = self.member("复核乙", "reviewer")
        v = self.save(a)["version"]
        self.decide(b, v, "已退回")
        with self.s.db() as db:
            self.assertIn("已退回", book_reviews.blocker(db, P, v))
        self.decide(b, v)
        with self.s.db() as db:
            self.assertEqual(book_reviews.blocker(db, P, v), "")

    def test_workflow_approval_is_not_inherited_over_an_unreviewed_base(self):
        _, a = self.member("负责人甲", "owner")
        base = self.save(a)["version"]
        book = dict(name="转版.xlsx", sheets=blueprint.sample())
        with self.s.db() as db:
            mapping_store.save_in(db, P, book, base, "转版", author="实施丙", reviewer="专家丁")
            self.assertEqual(mapping_store.versions(db, P)[0]["review"], "待复核")
            db.execute("UPDATE mapping_reviews SET state='已复核' WHERE project=?", (P,))
            mapping_store.save_in(db, P, book, base + 1, "转版", author="实施丙", reviewer="专家丁")
            self.assertEqual(mapping_store.versions(db, P)[0]["review"], "已复核")
            mapping_store.save_in(db, P, book, base + 2, "转版", author="实施丙", reviewer="实施丙")
            self.assertEqual(mapping_store.versions(db, P)[0]["review"], "待复核")

    def test_legacy_version_without_record_needs_review(self):
        _, b = self.member("复核乙", "reviewer")
        _, a = self.member("负责人甲", "owner")
        v = self.save(a)["version"]
        with self.s.db() as db:
            db.execute("DELETE FROM mapping_reviews")
            self.assertIn("待复核", book_reviews.blocker(db, P, v))
        self.decide(b, v)
        with self.s.db() as db:
            self.assertEqual(book_reviews.blocker(db, P, v), "")

    def test_unreviewed_output_can_be_trialled_but_not_sent_to_test(self):
        _, a = self.member("负责人甲", "owner")
        _, b = self.member("复核乙", "reviewer")
        version = self.save(a)["version"]
        common = dict(date="2026-11-30", version=version, scene="S03", confirmed=True)
        demo = self.post("extract", a, op="demo", **common)
        digest = self.post("extract", a, op="review", **common)["digest"]
        source = dict(key="t_ledger", source=dict(id=demo["input"]["id"]))
        key = self.post("extract", a, op="submit", bindings=[source], digest=digest, **common)["id"]
        run = await_job(lambda: self.post("extract", a, op="detail", id=key), extracts.ACTIVE)
        self.assertEqual(run["state"], "ready", run["step"])
        output = run["output"]
        with self.s.db() as db:
            sha = materials.get(db, P, output["id"])["sha"]
        copied = self.store((self.s.root / P / "inputs" / sha).read_bytes(), "换名上传.csv")
        rule = dict(id="A01", field="balance", check="money", arg="", message="核对金额口径")
        plan = dict(name="账户检查", keys=["account_id"], rules=[rule])
        for item in (output, copied):
            body = dict(op="check", source=dict(id=item["id"]), plan=plan, parent="", confirmed=True)
            self.assertIn("待复核", self.post("quality", a, 400, **body)["error"])
        self.decide(b, version)
        for item in (output, copied):
            body = dict(op="check", source=dict(id=item["id"]), plan=plan, parent="", confirmed=True)
            self.assertIn("digest", self.post("quality", a, **body))

    # 问题关闭

    def case(self, token, code=200, **fields):
        body = dict(title="金额不符", category="数据问题", priority="中", owner="实施甲", status="待处理")
        body |= dict(due="", note="", task="", retest="", evidence="", actor="x") | fields
        return self.post("cases", token, code, **body)

    def edit(self, token, ticket, code=200, **fields):
        keys = ("id", "version", "title", "category", "priority", "owner", "task", "retest", "evidence")
        return self.case(token, code, **({k: ticket[k] for k in keys} | fields))

    def check_task(self, token):
        payload = {
            t["key"]: t["value"]
            for t in self.http("state?project=" + P, token=token)["templates"]["compliance"]
        }
        jobs = [dict(kind="compliance", payload=payload)]
        key = self.post("run", token, title="检查", prompt="", jobs=jobs)["ids"][0]
        await_job(lambda: dict(state=self.s.task(key, P)["status"]), ("running",))
        return key

    def test_handler_cannot_close_manual_issue(self):
        _, a = self.member("实施甲", "engineer")
        _, c = self.member("实施丙", "engineer")
        _, d = self.member("测试丁", "tester")
        ticket = self.case(a, owner="实施丙")
        closing = dict(status="已关闭", note="已处理")
        self.edit(a, ticket, 403, **closing)
        self.edit(c, ticket, 403, **closing)
        # 关闭时同时改写责任人也不能绕过。
        self.edit(c, ticket, 403, owner="测试丁", **closing)
        ticket = self.edit(a, ticket, owner="实施丙", status="待复测", note="已修复")
        self.edit(a, ticket, 403, **closing)
        done = self.edit(d, ticket, **closing)
        self.assertEqual(done["closure"], dict(kind="人工核实", reason="", approver="测试丁"))
        # 已关闭的问题补充说明时保留原关闭依据，重新打开后清除。
        noted = self.edit(a, done, status="已关闭", note="补充附件编号")
        self.assertEqual(noted["closure"]["approver"], "测试丁")
        self.assertNotIn("closure", self.edit(a, noted, status="修复中", note="再次出现"))
        self.case(d, 400, **closing)
        # 未分派且没有送复测时，开始修复的人仍算处理人。
        open_ticket = self.edit(
            c, self.case(a, owner="待分派"), owner="待分派", status="修复中", note="处理中"
        )
        self.edit(c, open_ticket, 403, **closing)

    def test_task_issue_requires_clean_later_retest_or_approved_exception(self):
        _, a = self.member("实施甲", "engineer")
        _, b = self.member("复核乙", "reviewer")
        _, d = self.member("测试丁", "tester")
        early, origin = self.check_task(a), self.check_task(a)
        ticket = self.case(a, task=origin, title="人工记录")
        closing = dict(status="已关闭", note="已核实")
        self.assertIn("复测任务", self.edit(d, ticket, 400, **closing)["error"])
        self.assertIn("之后", self.edit(d, ticket, 400, retest=early, **closing)["error"])
        self.assertIn("之后", self.edit(d, ticket, 400, retest=origin, **closing)["error"])
        later = self.check_task(a)
        self.assertEqual(self.edit(d, ticket, retest=later, **closing)["closure"]["kind"], "关联任务复测")
        other = self.case(a, task=origin, title="另一问题")
        self.edit(d, other, 403, exception="客户确认不影响本期", **closing)
        done = self.edit(b, other, exception="客户确认不影响本期", **closing)
        self.assertEqual(
            done["closure"], dict(kind="例外关闭", reason="客户确认不影响本期", approver="复核乙")
        )

    def test_retest_that_still_finds_the_issue_is_rejected(self):
        _, a = self.member("实施甲", "engineer")
        _, d = self.member("测试丁", "tester")
        origin, later = self.check_task(a), self.check_task(a)
        found = [c for c in operations.cases(self.s, P) if c["task"] == origin]
        self.assertTrue(found)
        for ticket in found:
            result = self.edit(d, ticket, 400, retest=later, status="已关闭", note="已核实")
            self.assertIn("仍检出", result["error"])

    def test_batch_issue_uses_latest_batch_and_discloses_exceptions(self):
        _, a = self.member("实施甲", "engineer")
        _, b = self.member("复核乙", "reviewer")
        _, d = self.member("测试丁", "tester")
        run = self.exercise(a)
        ticket = run["links"][0]["ticket"]
        closing = dict(status="已关闭", note="已核实")
        self.edit(a, ticket, 403, **closing)
        self.assertIn("最新批次", self.edit(d, ticket, 400, **closing)["error"])
        self.edit(b, ticket, exception="业务已签认该差异", **closing)
        view = batches.detail(self.s, P, run["id"])
        check = next(c for c in view["checks"] if c["label"] == "问题闭环")
        self.assertIn("1 个为例外关闭", check["note"])

    def test_issue_owner_cannot_close_it_through_bulk_confirmation(self):
        _, a = self.member("负责人甲", "owner")
        _, b = self.member("复核乙", "reviewer")
        _, c = self.member("复核丙", "reviewer")
        run = self.exercise(a)
        for _ in range(2):
            run = self.exercise(a, run["id"])
        waiting = next(x["ticket"] for x in run["links"] if x["ticket"]["status"] == "待复测")
        self.edit(a, waiting, owner="复核乙", status="待复测", note="指定责任人")
        links = batches.detail(self.s, P, run["id"])["links"]
        body = dict(op="close", id=run["id"], note="已核实", confirmed=True)
        body["versions"] = batches.batch_cases.revisions(links)
        self.post("batches", b, 403, **body)
        self.post("batches", c, **body)

    # 任务自审

    def test_submitter_cannot_review_own_exception(self):
        _, a = self.member("负责人甲", "owner")
        _, b = self.member("复核乙", "reviewer")
        key = self.check_task(a)
        self.assertEqual(self.s.task(key, P)["status"], "waiting")
        self.post("review", a, 403, id=key)
        self.assertEqual(self.s.task(key, P)["status"], "waiting")
        self.post("review", b, id=key)
        self.assertEqual(self.s.task(key, P)["status"], "done")

    # 运行日志

    def journal(self):
        handler = logbook.start(self.root)
        self.addCleanup(logbook.stop, handler)
        path = self.root / "logs" / "service.log"
        return lambda: [json.loads(line) for line in path.read_text("utf-8").splitlines()]

    def test_server_error_can_be_traced_without_customer_data(self):
        read = self.journal()
        key, a = self.member("负责人甲", "owner")
        with patch.object(operations, "record", side_effect=RuntimeError("客户张三 6222020001")):
            message = self.case(a, 500)["error"]
        code = message.split("错误编号 ")[1].rstrip("）")
        rows = read()
        error = next(r for r in rows if r.get("code") == code)
        self.assertEqual(error["errors"][0]["type"], "RuntimeError")
        self.assertTrue(any("server/app.py" in line for line in error["errors"][0]["trace"]))
        call = next(r for r in rows if r.get("status") == 500)
        self.assertEqual((call["path"], call["method"], call["member"]), ("/api/cases", "POST", key))
        text = json.dumps(rows, ensure_ascii=False)
        for secret in ("张三", "6222020001", a, self.admin):
            self.assertNotIn(secret, text)

    def test_background_failure_carries_reference(self):
        read = self.journal()
        _, a = self.member("负责人甲", "owner")
        with patch.object(operations, "capture", side_effect=OSError(28, "客户目录")):
            key = self.check_task(a)
        task = self.s.task(key, P)
        self.assertEqual(task["status"], "failed")
        error = next(r for r in read() if r.get("subject") == key)
        self.assertIn(error["code"], task["summary"])
        self.assertEqual(error["errors"][0]["type"], "OSError")
        self.assertNotIn("客户目录", json.dumps(read(), ensure_ascii=False))


class LocalMode(unittest.TestCase):
    """单机工作区不验证身份，保留原有流程。"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s = fixture.workbench.Workbench(Path(folder.name))
        self.addCleanup(self.s.workers.shutdown)

    def review(self, version, actor="复核乙", **body):
        payload = dict(
            project=P,
            version=version,
            decision="已复核",
            opinion="已核对来源与过滤",
            confirmed=True,
            actor=actor,
        )
        payload.update(body)
        return mapping_store.handle(self.s, "review", payload)

    def test_versions_are_usable_and_cannot_be_self_certified(self):
        book = dict(name="单机.xlsx", sheets=blueprint.sample())
        v = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=0, note="首版", actor="实施人员")
        )["bookVersion"]
        with self.s.db() as db:
            self.assertFalse(team.enabled(db))
            self.assertEqual(book_reviews.blocker(db, P, v), "")
            self.assertIn("待复核", book_reviews.export_blocker(db, P, v))
        with self.assertRaisesRegex(ValueError, "自审自发"):
            self.review(v, actor="实施人员")
        done = self.review(v)["versions"][0]
        self.assertEqual((done["review"], done["reviewer"], done["author"]), ("已复核", "复核乙", "实施人员"))
        with self.s.db() as db:
            self.assertEqual(book_reviews.export_blocker(db, P, v), "")

    def test_standalone_prior_author_cannot_approve_later_version(self):
        book = dict(name="单机.xlsx", sheets=blueprint.sample())
        first = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=0, note="首版", actor="实施甲")
        )["bookVersion"]
        second = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=first, note="续改", actor="实施乙")
        )["bookVersion"]
        with self.assertRaisesRegex(ValueError, "自审自发"):
            self.review(second, actor="实施甲")
        with self.s.db() as db:
            self.assertIn("待复核", book_reviews.export_blocker(db, P, second))
            audits = db.execute(
                "SELECT count(*) FROM review_audits WHERE project=? AND kind='mapping'",
                (P,),
            ).fetchone()[0]
        self.assertEqual(audits, 0)
        self.review(first, actor="复核丙")
        self.review(second, actor="实施甲")
        with self.s.db() as db:
            self.assertEqual(book_reviews.export_blocker(db, P, second), "")
            self.assertEqual(mapping_store.versions(db, P)[0]["reviewer"], "实施甲")

    def test_standalone_prior_author_exemption_is_audited(self):
        book = dict(name="单机.xlsx", sheets=blueprint.sample())
        first = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=0, note="首版", actor="实施甲")
        )["bookVersion"]
        second = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=first, note="续改", actor="实施乙")
        )["bookVersion"]
        self.review(second, actor="实施甲", exempt=True, reason="单人值守且已书面说明")
        with self.s.db() as db:
            row = db.execute(
                "SELECT action,actor,reviewer,reason FROM review_audits WHERE project=? AND kind='mapping'",
                (P,),
            ).fetchone()
            self.assertEqual(book_reviews.export_blocker(db, P, second), "")
        self.assertEqual((row["action"], row["actor"], row["reviewer"]), ("豁免", "实施甲", "实施甲"))
        self.assertIn("单人值守", row["reason"])

    def test_standalone_exemption_keeps_mapping_audit(self):
        book = dict(name="单机.xlsx", sheets=blueprint.sample())
        v = mapping_store.handle(
            self.s, "save", dict(project=P, book=book, base=0, note="首版", actor="实施人员")
        )["bookVersion"]
        self.review(v, actor="实施人员", exempt=True, reason="单人值守且已书面说明")
        with self.s.db() as db:
            row = db.execute(
                "SELECT action,reason FROM review_audits WHERE project=? AND kind='mapping'",
                (P,),
            ).fetchone()
            self.assertEqual(book_reviews.export_blocker(db, P, v), "")
        self.assertEqual(row["action"], "豁免")
        self.assertIn("单人值守", row["reason"])

    def test_manual_issue_can_still_be_closed(self):
        body = dict(project=P, title="手工", category="数据问题", priority="中", owner="甲", actor="甲")
        body |= dict(status="待处理", due="", note="", task="", retest="", evidence="")
        t = operations.record(self.s, body)
        body |= dict(id=t["id"], version=t["version"], status="已关闭", note="已核实")
        self.assertEqual(operations.record(self.s, body)["closure"]["kind"], "人工核实")
