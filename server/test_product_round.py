"""Real material and quality runs on disposable projects, plus pre-0.27 compatibility."""

import json
from unittest.mock import patch
from . import mapping_excel, worklist, test_collaboration, test_quality
from .test_operations import ProjectTests


class Acceptance(ProjectTests):
    act = test_collaboration.CollaborationTests.act
    draft = test_collaboration.CollaborationTests.draft
    approve = test_collaboration.CollaborationTests.approve
    advance = test_collaboration.CollaborationTests.advance
    source = test_quality.Quality.source
    call = test_quality.Quality.call
    prepare = test_quality.Quality.prepare
    finish = test_quality.Quality.finish
    start = test_quality.Quality.start

    def setUp(self):
        super().setUp()
        self.key = self.approve(self.draft())
        self.advance(self.key, 1, "已排期")
        self.advance(self.key, 2, "研发中")

    def offer(self, **fields):
        self.advance(
            self.key, 3, "待验收", **(dict(policy="proof", criteria=["校验金额", "检查唯一性"]) | fields)
        )
        self.ref = dict(id=self.key, version=4)

    def row(self, **fields):
        return self.act("products", **fields)["items"][0]

    def accept(self, stamp=None):
        return self.advance(self.key, 4, "已验收", roundStamp=stamp or self.row()["round"]["stamp"])

    def submit(self, trial=None, state="通过", v=0, **more):
        return self.act(
            "feedback", **self.ref, feedbackVersion=v, trial=trial, state=state, note="项目私有备注", **more
        )

    def options(self, **fields):
        return self.act("trialOptions", **self.ref, **fields)["items"]

    def run_check(self, parent="", amt="15.12"):
        return self.start(
            "id,amt\n001," + amt + "\n",
            parent=parent,
            plan=None if parent else test_quality.config() | dict(name="本地私有日终"),
        )

    def form(self, candidate=None):
        row = candidate or self.options()[0]
        return dict(
            build="3.1",
            environment="用户验收",
            verified=True,
            results=[dict(state="通过", key=row["key"], digest=row["digest"]) for _ in range(2)],
        )

    def test_new_participation_requires_every_project_and_optimistic_version(self):
        self.offer(policy="all", criteria=[])
        self.submit()
        first = self.row()["round"]
        self.assertTrue(first["ready"])
        self.act("signal", **self.ref, project=self.other)
        self.assertEqual(self.row()["round"]["pending"], 1)
        with self.assertRaisesRegex(ValueError, "全部"):
            self.accept(first["stamp"])
        self.submit(project=self.other)
        with self.assertRaisesRegex(ValueError, "更新"):
            self.accept(first["stamp"])
        second = self.row()["round"]
        self.submit(project=self.other, v=1)
        with self.assertRaisesRegex(ValueError, "更新"):
            self.accept(second["stamp"])
        self.accept()
        self.assertEqual(self.row()["round"]["decision"], "已验收")

    def test_private_evidence_aggregation_and_frozen_totals_after_completion(self):
        self.offer()
        self.act("signal", **self.ref, project=self.other)
        for p in (self.project, self.other):
            with patch.object(self, "project", p):
                runner = self.run_check()
                self.assertFalse(self.options()[0]["blocks"])
                trial = self.form()
                self.submit(trial)
        row = self.row()
        self.assertEqual((row["passed"], row["round"]["criteria"][0]["passed"]), (2, 2))
        local = mapping_excel.read_workbook("回访底稿.xlsx", self.act("trialRecord", **self.ref)["encoded"])
        self.assertIn("本地私有日终", str(local))
        self.assertIn("项目私有备注", str(local))
        self.assertNotIn(runner["id"], str(local))
        self.assertNotIn(runner["id"], str(row))
        self.assertNotIn(trial["results"][0]["digest"], str(row))
        self.assertEqual(row["comments"][0]["trial"]["environment"], "用户验收")
        self.accept()
        self.act("signal", id=self.key, version=5, project=self.service.new_project("虚拟示例丙组")["id"])
        with patch.object(self, "project", self.other):
            self.run_check(runner["id"], amt="非法")
        after = self.row()["round"]
        self.assertEqual(
            (after["passed"], after["scope"], after["newProjects"], after["stale"]), (2, 2, 1, 0)
        )
        data = mapping_excel.read_workbook("清单.xlsx", self.act("export")["encoded"])
        serialized = json.dumps(data, ensure_ascii=False)
        for label in ["验收轮次", "逐项覆盖", "校验金额", "全项目逐项实测"]:
            self.assertIn(label, serialized)
        for private in (
            "本地私有日终",
            "项目私有备注",
            runner["id"],
            self.other,
            self.project,
            trial["results"][0]["digest"],
        ):
            self.assertNotIn(private, serialized)

    def test_scope_and_attestation_reject_unknown_stale_or_foreign_results(self):
        self.run_check()
        self.offer()
        item = self.options()[0]
        self.assertIn("早于本轮", "".join(item["blocks"]))
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.submit(self.form(item))
        with self.assertRaisesRegex(ValueError, "先登记"):
            self.options(project=self.other)
        self.act("signal", **self.ref, project=self.other)
        self.run_check()
        trial = self.form()
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.submit(trial, project=self.other)
        for patch_data in [
            dict(results=[]),
            dict(environment="内部其他"),
            dict(build="3.0"),
            dict(verified=1),
            dict(results=[dict(state="未执行")] * 2),
            dict(results=[trial["results"][0] | dict(digest="changed")] * 2),
        ]:
            with self.subTest(data=patch_data), self.assertRaises(ValueError):
                self.submit(trial | patch_data)
        with self.assertRaises(ValueError):
            self.submit()
        with self.assertRaisesRegex(ValueError, "逐项"):
            self.submit(trial, state="未通过")
        self.assertEqual(self.row()["feedbackVersion"], 0)
        self.submit(trial)
        self.assertEqual(self.row()["passed"], 1)

    def test_negative_verdict_is_possible_before_artifacts_and_next_cycle_is_empty(self):
        self.offer()
        trial = dict(
            build="3.1",
            environment="用户验收",
            verified=True,
            results=[dict(state="未通过"), dict(state="未执行")],
        )
        self.submit(trial, state="未通过")
        stats = self.row()["round"]
        self.assertEqual(
            (stats["failed"], stats["criteria"][0]["failed"], stats["criteria"][1]["untested"]), (1, 1, 1)
        )
        with self.assertRaisesRegex(ValueError, "回访通过"):
            self.accept()
        self.advance(self.key, 4, "研发中")
        self.advance(self.key, 5, "待验收", release="3.2", policy="proof", criteria=["新增核对"])
        row = self.row()
        self.assertEqual((row["failed"], row["feedbackVersion"], row["round"]["pending"]), (0, 0, 1))
        self.assertEqual(row["comments"][0]["trial"]["build"], "3.1")

    def test_replacement_invalidates_before_approval_reraises_worklist_and_requires_new_response(self):
        self.offer()
        run = self.run_check()
        self.submit(self.form())

        def inbox():
            return worklist.handle(self.service, dict(project=self.project, op="inbox"))

        self.assertNotIn(self.key, str(inbox()))
        self.run_check(run["id"])
        row = self.row()
        self.assertEqual((row["response"], row["round"]["stale"], row["passed"]), ("待重验", 1, 0))
        self.assertIn("成果待重验", str(inbox()))
        with self.assertRaisesRegex(ValueError, "失效"):
            self.accept()
        self.submit(self.form(), v=1)
        self.accept()

    def test_changed_private_proof_is_rehashed_without_disclosure_to_product_owner(self):
        self.offer()
        run = self.run_check()
        trial = self.form()
        path = self.service.root / self.project / "quality" / (run["id"] + ".sqlite3")
        pristine = path.read_bytes()
        path.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "材料校验"):
            self.submit(trial)
        self.assertFalse(self.row()["comments"])
        path.write_bytes(pristine)
        self.submit(trial)
        path.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "证据失效") as err:
            self.accept()
        self.assertNotIn(self.project, str(err.exception))
        self.assertEqual(self.row()["status"], "待验收")

    def test_reject_unscreened_or_invalid_checklist(self):
        for patch_data in [
            dict(policy="hack"),
            dict(criteria=[]),
            dict(criteria=["相同", "相同"]),
            dict(criteria=["虚拟示例甲组"]),
            dict(criteria=[""]),
            dict(criteria=list("abcdefghijklmn")),
            dict(policy="all"),
        ]:
            with self.subTest(data=patch_data), self.assertRaises(ValueError):
                self.offer(**patch_data)
        self.offer()

    def test_synthetic_and_failed_results_are_visible_but_never_count(self):
        self.offer()
        demo = self.call("demo", stage=3)
        self.start(demo["preview"]["source"], demo["plan"])
        self.run_check(amt="非法")
        options = self.options()
        self.assertEqual(len(options), 2)
        self.assertTrue(any("演练数据" in str(x["blocks"]) for x in options))
        for entry in options:
            self.assertTrue(entry["blocks"])
            with self.assertRaisesRegex(ValueError, "本项目"):
                self.submit(self.form(entry))
        self.assertEqual(self.row()["round"]["pending"], 1)

    def test_legacy_round_without_policy_remains_usable(self):
        self.offer(policy="any", criteria=[])
        with self.service.db() as db:
            db.execute("DELETE FROM product_rounds WHERE item=?", (self.key,))
        self.submit()
        self.advance(self.key, 4, "已验收")
        self.assertEqual(self.row()["status"], "已验收")
