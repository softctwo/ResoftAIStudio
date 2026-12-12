"""Same-period portfolio retests use real sandbox jobs and their evidence."""

import io
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from . import access, reruns, team, materials, test_quality, test_extracts, test_batches, test_cross


class Reruns(unittest.TestCase):
    def make(self, cls):
        case = cls()
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def setUp(self):
        self.q = self.make(test_quality.Quality)
        self.s = self.q.service
        self.p = self.q.project

    def call(self, op, person=None, **data):
        body = dict(op=op, project=self.p, name="日终第二轮", actor="测试经办") | data
        access.guard(self.s, person, "/api/reruns", body)
        return reruns.handle(self.s, body, person)

    def prepare(self, parents, changes):
        data = dict(parents=[p["id"] for p in parents], changes=changes)
        return data | dict(digest=self.call("check", **data)["digest"], confirmed=True)

    def wait(self, group):
        start = time.monotonic()
        while time.monotonic() - start < 6:
            row = self.call("detail", id=group["id"])
            if row["state"] not in reruns.ACTIVE:
                return row
            time.sleep(0.01)
        self.fail("复测超时")

    def pair(self):
        old = self.q.source("id,amt\n01,abc\n02,2.0")
        fix = self.q.source("amt,id\n1,01\n2,02")
        a = self.q.start(old)
        b = self.q.start(old, test_quality.config() | dict(kind="compliance", name="总账合规"))
        return [a, b], {old["id"]: fix["id"]}

    def test_many_plans_one_binding_fixed_preserves_ticket_and_export(self):
        jobs, fix = self.pair()
        self.assertEqual(len(self.call("index")["items"]), 2)
        group = self.wait(self.call("submit", **self.prepare(jobs, fix)))
        self.assertEqual(group["state"], "completed", group)
        self.assertEqual([x["kind"] for x in group["steps"]], ["test", "compliance"])
        for step in group["steps"]:
            self.assertEqual(step["previous"]["risks"], 1)
            self.assertEqual(step["outcome"]["risks"], 0)
            r = self.q.finish(step["child"])
            self.assertEqual(r["config"]["source"]["id"], next(iter(fix.values())))
            self.assertEqual(r["parent"], step["id"])
            self.assertEqual(r["revision"], 2)
            self.assertEqual(r["tickets"][0]["status"], "待复测")
        with self.call("export", id=group["id"]).stream as f, ZipFile(f) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("xl/worksheets/sheet3.xml", z.namelist())
        with self.assertRaises(ValueError):
            self.call("detail", project=self.q.other, id=group["id"])

    def test_validation_scope_and_stale(self):
        jobs, fix = self.pair()
        old = next(iter(fix))
        args = self.prepare(jobs, fix)
        for bad in [
            dict(parents=[]),
            dict(parents=[jobs[0]["id"]] * 2),
            dict(changes={}),
            dict(changes={old: old}),
            dict(changes={old: self.q.source("id,extra\n1,1")["id"]}),
            dict(changes={old: self.q.source("id,amt\n01,2", self.q.other)["id"]}),
            dict(changes={**fix, "unselected": old}),
            dict(changes={old: False}),
        ]:
            with self.assertRaises(ValueError):
                self.call("check", **(args | bad))
        with self.assertRaisesRegex(ValueError, "授权"):
            self.call("submit", **(args | dict(confirmed=False)))
        with self.assertRaisesRegex(ValueError, "清单"):
            self.call("submit", **(args | dict(digest="wrong")))
        self.q.start(dict(id=next(iter(fix.values()))), parent=jobs[0]["id"])
        with self.assertRaisesRegex(ValueError, "新一轮"):
            self.call("submit", **args)

    def test_no_coverage_no_success(self):
        jobs, fix = self.pair()
        group = self.wait(
            self.call("submit", **self.prepare(jobs, {next(iter(fix)): self.q.source("id,amt\n01,1")["id"]}))
        )
        self.assertEqual(group["state"], "attention")
        self.assertTrue(group["steps"][0]["outcome"]["gap"])

    def test_right_locked(self):
        b = self.make(test_batches.BatchTests)
        self.p, self.s = b.p, b.s
        job = b.start(b.config("A,10", "A,11"))
        left = job["config"]["left"]["id"]
        right = job["config"]["right"]["id"]
        new = b.source("A,11\nB,1")["id"]
        for change in ({left: right}, {right: new}, {left: new, right: new}):
            with self.assertRaises(ValueError):
                self.prepare([job], change)
        group = self.wait(self.call("submit", **self.prepare([job], {left: new})))
        self.assertEqual(group["state"], "attention", group)
        second = b.call("detail", id=group["steps"][0]["child"])
        self.assertEqual(second["config"]["right"], job["config"]["right"])
        self.assertEqual(second["config"]["left"]["id"], new)

    def test_many_cross_sources_only_replace_one(self):
        c = self.make(test_cross.Cross)
        self.s, self.p = c.service, c.project
        data = c.pair()
        job = c.start(data)
        fix = {data["bindings"]["A"]["id"]: c.upload(test_cross.LEFT + test_cross.A1 + test_cross.A2)["id"]}
        group = self.wait(self.call("submit", **self.prepare([job], fix)))
        item = group["steps"][0]
        self.assertEqual(item["state"], "ready", item)
        current = c.call("detail", id=item["child"])
        self.assertEqual(current["config"]["plan"], job["config"]["plan"])
        self.assertEqual(current["config"]["inputs"]["B"], job["config"]["inputs"]["B"])

    def test_automatic_upstream_interception_recovery_and_independent_job(self):
        e = self.make(test_extracts.ExtractTests)
        q = self.q
        self.s = q.service = e.s
        self.p = q.project = e.p

        def doc(n):
            return e.upload(
                f"acct_no,branch_no,gl_item,ccy,balance_fen,biz_date\n01,01,interest,cny,{n},20261130"
            )

        old, bad, fix = doc(100), doc("ABC"), doc(102)
        upstream = e.start(**e.prepare(old))
        t = q.start(
            {"id": upstream["output"]["id"]},
            test_quality.config(test_quality.rule(field="balance"), keys=["account_id"]),
        )
        jobs, changes = self.pair()
        bundle = self.prepare([t, upstream, *jobs], changes | {old["id"]: bad["id"]})
        group = self.wait(self.call("submit", **bundle))
        states = [x["state"] for x in group["steps"]]
        self.assertEqual(states, ["blocked", "skipped", "ready", "ready"], group)
        prior = group["steps"][0]["child"]
        recover = self.wait(self.call("submit", **self.prepare([t, dict(id=prior)], {bad["id"]: fix["id"]})))
        etl, test = recover["steps"]
        self.assertEqual(test["state"], "ready", test)
        self.assertEqual(test["inputs"][0]["producer"], prior)
        self.assertEqual(q.finish(test["child"])["config"]["source"]["id"], etl["outcome"]["output"]["id"])

    def test_stop_preserves_files_and_rejects_another_group(self):
        args = self.prepare(*self.pair())
        with patch.object(self.s.workers, "submit"):
            group = self.call("submit", **args)
            with self.assertRaisesRegex(ValueError, "正在执行"):
                self.call("submit", **args)
            with self.assertRaisesRegex(ValueError, "等待"):
                self.call("export", **group)
            with self.assertRaisesRegex(ValueError, "保留"):
                materials.drop(self.s, self.p, next(iter(args["changes"].values())))
            self.call("stop", **group)
        reruns.execute(self.s, self.p, group["id"], None)
        result = self.wait(group)
        self.assertEqual(result["state"], "stopped")
        self.assertTrue(all(x["state"] == "skipped" and not x["child"] for x in result["steps"]))

    def test_interrupt_recovery(self):
        args = self.prepare(*self.pair())
        with patch.object(self.s.workers, "submit"):
            group = self.call("submit", **args)
        with self.s.db() as db:
            reruns.init(db)
        result = self.wait(group)
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(result["steps"][0]["state"], "interrupted")
        self.assertEqual(len(self.call("index")["items"]), 2)

    def test_authorization_at_start_and_during_run(self):
        args = self.prepare(*self.pair())
        with self.s.db() as db:
            uid, _ = team._insert(db, "实际执行者")
            db.execute("INSERT INTO team_roles VALUES(?,?,'tester')", (uid, self.p))
            db.execute("INSERT INTO team_settings VALUES('team','1')")
        reader = team.Principal(uid, "只读", False, {self.p: "reader"})
        author = team.Principal(uid, "实际执行者", False, {self.p: "tester"})
        with self.assertRaises(team.Denied):
            self.call("submit", reader, **args)
        with patch.object(self.s.workers, "submit"):
            group = self.call("submit", author, **args)
        with self.s.db() as db:
            db.execute("UPDATE team_users SET enabled=0 WHERE id=?", (uid,))
        reruns.execute(self.s, self.p, group["id"], author)
        data = self.wait(group)
        self.assertEqual(data["state"], "stopped")
        self.assertEqual(data["actor"], "实际执行者")
        self.assertTrue(all("权限" in x["detail"] and not x["child"] for x in data["steps"]))

    def test_unrelated_failure_isolated_and_no_rollback_of_prior_result(self):
        args = self.prepare(*self.pair())
        with patch.object(self.s.workers, "submit"):
            group = self.call("submit", **args)
        # A separate retest wins the optimistic lock on the first series.
        self.q.start("id,amt\n01,3\n02,1", parent=args["parents"][0])
        reruns.execute(self.s, self.p, group["id"], None)
        record = self.wait(group)
        self.assertEqual([s["state"] for s in record["steps"]], ["failed", "ready"])
        self.assertEqual(record["state"], "attention")
        self.assertFalse(record["steps"][0]["child"])

    def test_stop_while_child_is_running_keeps_result(self):
        args = self.prepare(*self.pair())
        with patch.object(self.s.workers, "submit"):
            group = self.call("submit", **args)
        from . import quality

        original = quality.execute

        def stop_now(*args):
            view = self.call("stop", **group)
            self.assertTrue(view["steps"][0]["child"])
            original(*args)

        with patch.object(quality, "execute", stop_now):
            reruns.execute(self.s, self.p, group["id"], None)
        finished = self.wait(group)
        self.assertEqual(finished["state"], "stopped")
        self.assertEqual([s["state"] for s in finished["steps"]], ["ready", "skipped"])

    def test_mixed_exercise_rejected(self):
        jobs, fix = self.pair()
        from .quality_plan import sample

        demo = sample(2)
        doc = materials.store(self.s, self.p, "另存.csv", len(demo), io.BytesIO(demo))
        with self.assertRaisesRegex(ValueError, "演练"):
            self.prepare(jobs, {next(iter(fix)): doc["id"]})
