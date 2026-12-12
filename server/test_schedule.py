"""Project stage plans and dashboards use independent project permissions and versioned schedules."""

import unittest
from unittest.mock import patch
from . import (
    team,
    schedule,
    operations,
    worklist,
    access,
    report,
    progress_report,
    test_quality,
    test_cross,
    test_extracts,
    test_batches,
    test_customer,
)


class Plans(unittest.TestCase):
    def make(self, cls):
        case = cls()
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def setUp(self):
        self.q = self.make(test_quality.Quality)
        self.s = self.q.service
        self.p = self.q.project
        self.other = self.q.other
        self.owner = team.Principal("a", "负责人", False, {self.p: "owner"})
        self.tester = team.Principal("b", "测试", False, {self.p: "tester", self.other: "reader"})

    def call(self, op, person=None, **data):
        body = dict(project=self.p, op=op, actor="项目组", reason="确认范围", version=0) | data
        access.guard(self.s, person, "/api/schedule", body)
        return schedule.handle(self.s, body, person)

    def fresh(self):
        return self.call("draft", start="2026-11-01", end="2026-12-10")

    def test_version_history_and_optimistic_lock(self):
        initial = self.fresh()
        self.assertEqual(len(initial), 7)
        self.assertEqual(initial[0]["start"], "2026-11-01")
        self.assertEqual(initial[5]["due"], "2026-12-10")
        v = self.call("save", self.owner, items=initial)
        self.assertEqual(v["plan"]["actor"], "负责人")
        with self.assertRaisesRegex(ValueError, "更新"):
            self.call("save", self.owner, items=initial)
        with self.assertRaisesRegex(ValueError, "没有改动"):
            self.call("save", self.owner, items=initial, version=1)
        initial[4].update(status="受阻", owner="报送组", note="勾稽口径待定")
        v = self.call("save", self.owner, items=initial, version=1)
        self.assertEqual(v["metrics"]["blocked"], 1)
        self.assertEqual(self.call("detail", version=1)["items"][4]["status"], "待开始")
        self.assertEqual(len(self.call("history")), 2)
        inbox = worklist.handle(self.s, dict(project=self.p, op="inbox"))["items"]
        self.assertIn("compliance", [r["id"] for r in inbox if r["kind"] == "schedule"])

    def test_reader_project_scope(self):
        initial = self.fresh()
        with self.assertRaises(team.Denied):
            self.call("save", self.tester, items=initial)
        with self.assertRaises(team.Denied):
            self.call("board", self.owner, project=self.other)
        self.call("save", self.owner, items=initial)
        self.assertEqual([r["id"] for r in self.call("portfolio", self.owner)], [self.p])
        self.assertEqual(len(self.call("portfolio", self.tester)), 2)
        self.assertNotIn("勾稽口径", str(self.call("portfolio", self.tester)))
        with self.assertRaises(team.Denied):
            self.call("export", self.tester, project=self.other, version=1)

    def test_reject_invalid_dates_states_and_missing_basis(self):
        for k, v in [
            ("start", "2026-02-29"),
            ("due", "2026-01-01"),
            ("status", "已完成"),
            ("status", "受阻"),
            ("status", "不适用"),
            ("id", "evil"),
            ("criterion", ""),
        ]:
            rows = self.fresh()
            rows[1][k] = v
            with self.assertRaises(ValueError):
                self.call("save", items=rows)
        self.assertEqual(self.call("history"), [])
        rows = self.fresh()
        rows[2].update(status="不适用", start="", due="", note="仅做交接")
        rows[3].update(status="已完成", owner="项目经理", note="已签收")
        stats = schedule.assess(dict(items=rows), "2026-12-09")
        self.assertEqual((stats["done"], stats["total"], stats["soon"], stats["late"]), (1, 6, 1, 4))

    def test_week_cutoff_and_excluded_stages(self):
        items = self.fresh()
        with patch("server.schedule.time.time", return_value=1796572800):
            self.call("save", items=items)
        items[0].update(status="已完成", owner="项目经理", note="审批通过")
        with patch("server.schedule.time.time", return_value=1797177600):
            self.call("save", items=items, version=1)
        ctx = dict(project="演练", tasks=[], activity=progress_report.events(self.s, self.p))
        early = report.run("weekly", dict(start="2026-12-07", end="2026-12-13"), ctx)
        last = report.run("weekly", dict(start="2026-12-14", end="2026-12-20"), ctx)
        self.assertEqual(early["reportStats"]["milestonesDone"], 0)
        self.assertEqual(last["reportStats"]["milestonesDone"], 1)
        self.assertNotIn("审批通过", early["content"])

    def test_activity_latest_and_all_issues(self):
        first = self.q.start("id,amt\n1,a\n")
        self.assertEqual(self.call("board")["activity"]["test"]["tone"], "watch")
        self.q.start("id,amt\n1,99\n", parent=first["id"])
        data = self.call("board")
        self.assertIn("0 次异常", data["activity"]["test"]["text"])
        self.assertGreater(data["issues"]["pending"], 0)
        for i in range(70):
            operations.record(
                self.s,
                dict(
                    project=self.p,
                    title="应优先排查" if not i else "普通问题",
                    category="产品问题",
                    priority="高" if not i else "低",
                    owner="产品组",
                    status="修复中",
                    actor="实施",
                    due="2001-01-01" if not i else "",
                ),
            )
        self.assertIn("应优先排查", [i["title"] for i in self.call("board")["priority"]])

    def test_activity_all_products(self):
        x = self.make(test_cross.Cross)
        x.start(x.pair())
        b = self.make(test_batches.BatchTests)
        b.start(b.config("A,1\n", "A,2\n"))
        e = self.make(test_extracts.ExtractTests)
        e.start(**e.prepare())
        c = self.make(test_customer.CustomerTests)
        c.save()
        for s, p, k in [
            (x.service, x.project, "compliance"),
            (b.s, b.p, "compare"),
            (e.s, e.p, "etl"),
            (c.s, c.p, "policy"),
        ]:
            data = schedule.handle(s, dict(project=p, op="board"))
            self.assertIn(k, data["activity"])
