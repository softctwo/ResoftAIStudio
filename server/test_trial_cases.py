"""Isolated test fixtures. Project-style examples are still entirely synthetic."""

from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch
from . import dossier_sources, project_board, team, operations, test_close_support, test_meeting_trials as t, trial_cases


class Issues(TestCase):
    def setUp(self):
        t.Verification.setUp(self)
        test_close_support.enable_team(self.s)
        first = deepcopy(self.input)
        self.fixture = self.inspect(self.complete())
        self.input = first
        self.input["title"] = "月末表验收"
        self.input["table"]["table"] = "RPT_UNIT_TEST"

    def sample(self, d):
        with self.op("trialTemplate", self.eng, **d).stream as f:
            meta = t.read(f.read())[0]["rows"]
        sample = deepcopy(self.fixture)
        sample["schema"]["target"]["table"] = meta[4][1]
        sample["schema"]["stamp"] = meta[5][1]
        return sample

    op = t.Verification.op
    complete = t.Verification.complete
    inspect = t.Verification.inspect
    approve = t.Verification.approve
    analyze = t.Verification.analyze
    run_case = t.Verification.run_case

    def customer(self, d):
        x = self.sample(d)
        x["data"].update(owner="业务确认人", basis="独立编制的验收底稿 S-16")
        index = next(i for i, f in enumerate(x["schema"]["sources"][0]["fields"]) if f[0] == "NOTE_NO")
        x["data"]["inputs"][0][0]["values"][index] = "09000998"
        x["data"]["cases"][0]["values"][0] = "09000998"
        return x

    def list(self):
        return operations.overview(self.s, self.p)["cases"]

    def review(self, trial, key):
        return self.op("trialCheck", self.reviewer, trialId=trial["header"]["id"], ticket=key)

    def decide(self, trial, key, action, preview=None):
        x = preview or self.review(trial, key)
        return dict(
            trialId=trial["header"]["id"],
            ticket=key,
            token=x["token"],
            confirmed=True,
            decision=action,
            owner="实施丙" if x["card"]["owner"] == "待分派" else x["card"]["owner"],
            category=x["card"]["category"],
            basis="测试纪要 19",
            note="已经核实对应变更证据和历史适用范围",
        )

    def switch(self, d):
        correct = d["plan"]["predicate"]
        d["plan"]["predicate"] = correct.replace("= 'SELF'", "IN ('SELF','AGENT')")
        return correct

    def test_same_cases_recur_no_generic_close_or_self_sign(self):
        d = self.complete()
        data = self.customer(d)
        original = self.switch(d)
        first = self.run_case(d, **t.encode(data))
        self.assertFalse(first["header"]["demo"])
        self.assertEqual(first["header"]["state"], "未通过")
        (case,) = self.list()
        self.assertEqual(case["trialRef"]["topic"], "取数范围")
        self.assertNotIn("09000998", str(case))
        self.assertIn("A04", case["evidence"])
        key = case["id"]
        failed = self.review(first, key)
        self.assertIn("尚未通过", str(failed["reasons"]))
        self.run_case(d, **t.encode(data))
        self.assertEqual([x["id"] for x in self.list()], [key])
        updated = self.list()[0]
        with self.assertRaisesRegex(ValueError, "验算问题"):
            operations.record(
                self.s, updated | dict(project=self.p, status="已关闭", actor="实施", note="默认操作")
            )
        d["plan"]["predicate"] = original
        passed = self.run_case(d, **t.encode(data))
        self.assertEqual(self.list()[0]["status"], "待复测")
        pending = self.approve(d)
        with self.assertRaisesRegex(ValueError, "未核实的验算问题"):
            self.op("submit", self.eng, **pending)
        x = self.review(passed, key)
        self.assertEqual([h["amount"] for h in x["trace"]], [1, 1, 0])
        self.assertEqual(x["choices"], ["原样复测"])
        decision = self.decide(passed, key, "原样复测", x)
        other = team.Principal("x", "同一账号", False, {self.p: "reviewer"})
        with self.assertRaises(team.Denied):
            self.op("trialResolve", other, **decision)
        with self.assertRaises(ValueError):
            self.op("trialCheck", project=self.q, trialId=first["header"]["id"], ticket=key)
        with self.assertRaisesRegex(ValueError, "所选结论"):
            self.op("trialResolve", self.reviewer, **(decision | dict(decision="样例更正")))
        with self.assertRaisesRegex(ValueError, "处理人"):
            self.op("trialResolve", self.reviewer, **(decision | dict(owner="待分派")))
        done = self.op("trialResolve", self.reviewer, **decision)
        self.assertEqual(done["items"][0]["owner"], "实施丙")
        self.assertEqual(done["items"][0]["review"]["actor"], "复核乙")
        self.assertEqual(done["summary"]["repeat"], 1)
        self.assertEqual(done["summary"]["pending"], 0)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("trialResolve", self.reviewer, **decision)
        with self.assertRaisesRegex(ValueError, "预检结果"):
            self.op("submit", self.eng, **pending)
        self.assertEqual(self.list()[0]["status"], "已关闭")
        closed = operations.case_list(self.s, dict(project=self.p, q=key))["items"][0]
        self.assertEqual(closed["closure"]["kind"], "验算复核")
        overview = operations.overview(self.s, self.p)
        with self.s.db() as db:
            opened = dossier_sources.ledger(db, self.p)[1]
            board = project_board.indicators(db, self.p)
        self.assertFalse(any(row["id"] == key for row in opened))
        self.assertEqual(overview["caseStats"]["high"], 0)
        self.assertEqual(board["high"], 0)
        with self.s.db() as db:
            db.execute("BEGIN IMMEDIATE")
            raw = json.loads(db.execute("SELECT content FROM cases WHERE id=?", (key,)).fetchone()[0])
            raw.pop("closure", None)
            db.execute("UPDATE cases SET content=? WHERE id=?", (json.dumps(raw, ensure_ascii=False), key))
            opened = dossier_sources.ledger(db, self.p)[1]
            board = project_board.indicators(db, self.p)
        self.assertFalse(any(row["id"] == key for row in opened))
        self.assertEqual(board["high"], 0)
        self.assertEqual(operations.overview(self.s, self.p)["caseStats"]["high"], 0)
        self.switch(d)
        fourth = self.run_case(d, **t.encode(data))
        (case,) = self.list()
        self.assertEqual(case["id"], key)
        self.assertEqual(case["status"], "修复中")
        self.assertIn("再次触发", case["note"])
        self.assertEqual(len(self.review(fourth, key)["history"]), 1)
        d["plan"]["predicate"] = original
        fixed = self.run_case(d, **t.encode(data))
        self.op("trialResolve", self.reviewer, **self.decide(fixed, key, "原样复测"))
        pending = self.op("submit", self.eng, **self.approve(d))
        self.op("sign", self.reviewer, **(pending | dict(confirmed=True, acceptImpact=True, note="核实变更")))
        final = self.op("detail", id=pending["id"])
        self.assertEqual(final["impact"]["trialCases"]["pending"], 0)
        from . import meeting_trials

        with self.op("excel", id=pending["id"]).stream as f:
            snapshot = next(s["rows"] for s in t.read(f.read()) if s["name"] == "验算问题快照")
        self.assertIn("测试纪要 19", snapshot[1])
        self.assertNotIn("09000998", str(snapshot))
        with self.s.db() as db:
            meeting_trials.verify(db, self.p, final)
            db.execute("UPDATE trial_case_reviews SET digest='damaged'")
            with self.assertRaisesRegex(ValueError, "结案依据"):
                meeting_trials.verify(db, self.p, final)

    def test_expectation_edit_and_stale_version_and_protected_history(self):
        d = self.complete()
        current = self.customer(d)
        old = deepcopy(current)
        old["data"]["cases"][0]["values"][2] = "12345.67"
        first = self.run_case(d, **t.encode(old))
        (record,) = self.list()
        key = record["id"]
        self.assertNotIn("12345.67", str(record))
        self.assertEqual(record["trialRef"]["topic"], "字段取值")
        self.run_case(d, **t.encode(current))
        x = self.review(first, key)
        self.assertEqual(x["changes"]["edited"], ["A01"])
        self.assertNotIn("原样复测", x["choices"])
        decision = self.decide(first, key, "样例更正", x)
        operations.record(
            self.s, record | dict(project=self.p, actor="项目经理", category="产品问题", owner="研发甲")
        )
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("trialResolve", self.reviewer, **decision)
        response = self.op("trialResolve", self.reviewer, **self.decide(first, key, "样例更正"))
        self.assertEqual(response["summary"]["changed"], 1)
        self.assertEqual(response["items"][0]["review"]["number"], 2)
        self.assertEqual(self.list()[0]["category"], "产品问题")
        self.assertEqual(self.list()[0]["owner"], "研发甲")
        self.assertTrue(any("变更结案" in x for x in self.op("preview", **d)["risk"]))
        with self.s.db() as db:
            db.execute("UPDATE trial_case_reviews SET digest='invalid'")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("preview", **d)

    def test_practice_kept_separate_omitted_scenarios_cannot_count_as_fixed(self):
        d = self.complete()
        original = self.switch(d)
        self.run_case(d, **t.encode(self.sample(d)))
        self.assertFalse(self.list())
        data = self.customer(d)
        first = self.run_case(d, **t.encode(data))
        ticket = self.list()[0]["id"]
        d["plan"]["predicate"] = original
        self.run_case(d, **t.encode(self.sample(d)))
        self.assertIn("内置演练", str(self.review(first, ticket)["reasons"]))
        del data["data"]["cases"][3]
        del data["data"]["inputs"][0][3]
        revised = self.run_case(d, **t.encode(data))
        self.assertEqual(revised["header"]["state"], "通过")
        x = self.review(first, ticket)
        self.assertEqual(x["changes"]["removed"], ["A04"])
        self.assertNotIn("原样复测", x["choices"])
        self.assertFalse(x["changes"]["supplemented"])
        with self.assertRaisesRegex(ValueError, "未核实"):
            self.op("submit", self.eng, **self.approve(d))

    def test_coverage_and_category_preservation(self):
        d = self.complete()
        current = self.customer(d)
        old = deepcopy(current)
        for i in [4, 3]:
            del old["data"]["cases"][i]
            del old["data"]["inputs"][0][i]
        first = self.run_case(d, **t.encode(old))
        self.assertEqual(first["header"]["state"], "待补例")
        ticket = self.list()[0]
        self.assertEqual(ticket["trialRef"]["topic"], "样例覆盖")
        self.run_case(d, **t.encode(current))
        review = self.review(first, ticket["id"])
        self.assertEqual(review["choices"], ["补充样例"])
        self.assertEqual(review["changes"]["added"], ["A04", "A05"])
        self.op("trialResolve", self.reviewer, **self.decide(first, ticket["id"], "补充样例"))
        self.run_case(d, **t.encode(self.sample(d)))
        with self.assertRaisesRegex(ValueError, "合成演练"):
            self.op("submit", self.eng, **self.approve(d))

    def test_status_cutoff_and_clean_weekly_evidence(self):
        from . import progress_report
        from datetime import date, datetime
        from .report import CST

        def stamp(n):
            return int(datetime(2026, 11, n, 12, 0, tzinfo=CST).timestamp())

        d = self.complete()
        initial = self.customer(d)
        wrong = deepcopy(initial)
        wrong["data"]["cases"][1]["values"][0] = "000000"
        with patch("time.time", return_value=stamp(1)):
            trial = self.run_case(d, **t.encode(wrong))
        key = self.list()[0]["id"]
        with patch("time.time", return_value=stamp(4)):
            self.run_case(d, **t.encode(initial))
            self.op("trialResolve", self.reviewer, **self.decide(trial, key, "样例更正"))
        with patch("time.time", return_value=stamp(8)):
            self.run_case(d, **t.encode(wrong))
        events = progress_report.events(self.s, self.p)
        self.assertNotIn("09000998", str(events))
        self.assertNotIn("测试纪要", str(events["trialCases"]))

        def at(left, right):
            blocks, stats = [], {}
            progress_report.append(events, date(2026, 11, left), date(2026, 11, right), blocks, [], stats)
            self.assertNotIn("测试纪要", str(blocks))
            return stats["trialCases"]

        self.assertEqual(at(1, 2), dict(opened=1, repeat=0, changed=0, reopened=0, pending=1))
        self.assertEqual(at(2, 7), dict(opened=0, repeat=0, changed=1, reopened=0, pending=0))
        self.assertEqual(at(8, 9), dict(opened=0, repeat=0, changed=0, reopened=1, pending=1))

    def test_mixed_faults_rollback_and_group_counts(self):
        d = self.complete()
        data = self.customer(d)
        self.switch(d)
        data["data"]["cases"][0]["values"][2] = "12345.67"
        data["data"]["cases"][-1]["reason"] = "源代码无对应值"
        with patch("server.meetings.save", side_effect=ValueError("归档失败")):
            with self.assertRaisesRegex(ValueError, "归档失败"):
                self.run_case(d, **t.encode(data))
        self.assertFalse(self.list())
        first = self.run_case(d, **t.encode(data))
        self.assertEqual(first["header"]["number"], 1)
        self.assertEqual(set(trial_cases.groups(first)), {"取数范围", "异常拦截", "字段取值"})
        self.assertEqual(len(self.list()), 3)
        self.assertEqual(self.op("trialCases", trialId=first["header"]["id"])["summary"]["sets"], 1)
