"""A successful ETL correction can still leave a one-yuan error in the historical filing."""

from __future__ import annotations
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import batches, compose_trial_lab as lab, extracts, materials, team, test_trial_response
from .test_job_wait import await_job


class Retest(TestCase):
    def setUp(self):
        self.c = c = test_trial_response.Responses()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.s, self.p, self.op = c.t.s, c.t.p, c.op
        self.maker, self.reviewer = c.maker, c.reviewer
        self.original = c.t.b

    def apply(self, route="更正基准复测"):
        c = self.c
        row = c.accept(route=route)
        self.identity = ref = c.identity(row)
        plan = self.op("trialPatch", c.engineer, **ref)
        self.edition = self.op(
            "trialApply", c.engineer, **ref, reason="按业务正式答复改版", confirmed=True, token=plan["token"]
        )
        self.run = await_job(
            lambda: extracts.handle(self.s, dict(project=self.p, op="detail", id=self.edition["run"])),
            timeout=getattr(self, "timeout", None),
        )
        self.assertEqual(self.run["state"], "ready", self.run["step"])
        return ref | dict(phase="original")

    def corrected(self, data=None):
        self.right = self.c.t.upload(lab.report(True) if data is None else data, "新的归档材料.csv")
        return self.identity | dict(
            phase="correction",
            right=dict(id=self.right["id"], sha=self.right["sha"]),
            authorization="更正回执之一",
        )

    def plan(self, args):
        return self.op("trialRetestPlan", self.maker, **args)

    def detail(self):
        return self.op("detail", self.reviewer, id=self.identity["id"])

    def launch(self, args):
        plan = self.plan(args)
        receipt = self.op(
            "trialRetest", self.maker, **args, confirmed=True, reason="核实新旧历史口径", token=plan["token"]
        )
        batch = await_job(
            lambda: batches.detail(self.s, self.p, receipt["batch"]), timeout=getattr(self, "timeout", None)
        )
        self.assertEqual(batch["state"], "ready", batch["step"])
        return batch

    def verify(self, batch):
        return self.op(
            "verify",
            self.reviewer,
            **self.identity,
            note="已核对各来源、独立复算和历史更正",
            receipt="更正回执之一",
            retest=batch["id"],
            sha=batch["sha"],
            confirmed=True,
        )

    def test_split_two_causes_and_verify_actual_retests(self):
        first = self.apply()
        with self.assertRaisesRegex(ValueError, "先对原基准"):
            self.plan(self.corrected())
        locked = self.launch(first)
        self.assertEqual(locked["diff"], 1)
        self.assertEqual(locked["family"], self.original["family"])
        self.assertEqual(locked["config"]["right"], self.original["config"]["right"])
        self.assertEqual(locked["config"]["left"]["id"], self.run["output"]["id"])
        self.assertEqual(self.detail()["later"]["counts"], {"未再检出": 1, "仍有异常": 1})
        right = self.corrected()
        plan = self.plan(right)
        self.assertEqual(plan["rows"], 4)
        self.assertEqual(plan["impact"]["unchanged"], 3)
        self.assertEqual(plan["impact"]["adjustments"][0]["before"], "1704.61")
        self.assertEqual(plan["impact"]["adjustments"][0]["after"], "1705.61")
        fixed = self.launch(right)
        self.assertNotEqual(fixed["family"], locked["family"])
        self.assertEqual(fixed["diff"], 0)
        self.assertTrue(any(v["label"] == "差异调查" for v in fixed["checks"]))
        detail = self.detail()
        self.assertEqual(detail["record"]["state"], "待验证")
        self.assertEqual([v["phase"] for v in detail["trialRetests"]], ["original", "correction"])
        self.assertEqual([v["id"] for v in detail["corrections"]], [fixed["id"]])
        self.assertEqual(self.verify(fixed)["state"], "已验证")
        now = self.detail()
        self.assertEqual(len(now["retestTrail"]), 2)
        self.assertEqual(now["verification"]["later"]["counts"], {"未再检出": 2})
        self.assertFalse(
            any(v["label"] == "差异调查" for v in batches.detail(self.s, self.p, fixed["id"])["checks"])
        )
        self.assertEqual(batches.detail(self.s, self.p, self.original["id"])["diff"], 2)
        from zipfile import ZipFile

        for op in ("word", "excel"):
            with self.op(op, None, id=self.identity["id"]).stream as stream, ZipFile(stream) as archive:
                self.assertIsNone(archive.testzip())
                body = b"".join(archive.read(f) for f in archive.namelist() if f.endswith(".xml")).decode()
                for text in [
                    locked["id"],
                    fixed["id"],
                    fixed["sha"],
                    "更正回执之一",
                    "1704.61",
                    "1705.61",
                    "更正业务",
                ]:
                    self.assertIn(text, body)
        with self.assertRaises(ValueError):
            self.plan(first)

    # Only an approved and complete historical comparison can close a transferred investigation.
    def test_independent_scope_and_rollback(self):
        self.launch(self.apply())
        raw = lab.report(True).splitlines()

        def file(*parts):
            return b"\n".join(parts) + b"\n"

        for data, reason in [
            (lab.report(), "独立历史"),
            (lab.evidence(), "独立历史"),
            (lab.inputs()[1], "独立历史"),
            (file(*raw[:-1]), "遗漏"),
            (file(*raw, raw[2]), "重复"),
            (file(raw[0], raw[1].replace(b'"001"', b'"007"'), *raw[2:]), "新增"),
            (file(*raw).replace(b"60.15", b"60.16"), "范围外"),
            (file(*raw).replace(b"1877.00", b"1876.99"), "偏离独立"),
            (file(*raw).replace(b"principal", b"payable"), "表头"),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.plan(self.corrected(data))
        other = self.corrected(file(raw[0], *reversed(raw[1:])))
        plan = self.plan(other)
        self.assertEqual(plan["impact"]["adjustments"][0]["line"], 4)
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.plan(other | dict(right=other["right"] | dict(sha="a" * 64)))
        with self.assertRaisesRegex(ValueError, "授权"):
            self.plan(other | dict(authorization=""))
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.op(
                "trialRetest",
                self.maker,
                **(other | dict(authorization="换成另一份批准凭证")),
                confirmed=True,
                reason="核实",
                token=plan["token"],
            )
        self.assertEqual(len(self.detail()["trialRetests"]), 1)
        self.assertEqual(self.verify(self.launch(other))["state"], "已验证")

    def test_unrelated_batch_cannot_close_even_with_matching_results(self):
        self.launch(self.apply())
        corrected = self.launch(self.corrected())
        copy = self.c.t.start(deepcopy(corrected["config"]))
        with self.assertRaisesRegex(ValueError, "不得替换"):
            self.verify(copy)
        self.assertEqual(self.verify(corrected)["state"], "已验证")

    def test_never_substitute_changed_bytes_or_rewrite_history(self):
        first = self.apply("同批复测")
        with self.assertRaisesRegex(ValueError, "不能更换"):
            self.plan(self.corrected())
        with self.assertRaisesRegex(ValueError, "不能修改"):
            self.plan(first | dict(right=self.run["output"]))
        with self.assertRaises(team.Denied):
            self.op("trialRetestPlan", team.Principal("v", "查阅者", False, {self.p: "reader"}), **first)
        path = materials.verify(self.s, self.p, self.run["output"])
        before = path.read_bytes()
        path.write_bytes(before.replace(b"1877", b"1999"))
        with self.assertRaises(ValueError):
            self.plan(first)
        path.write_bytes(before)
        done = self.launch(first)
        self.assertEqual(done["diff"], 1)
        with self.assertRaisesRegex(ValueError, "未覆盖"):
            self.verify(done)

    def test_grouped_rollback_and_duplicate_requests(self):
        from concurrent.futures import ThreadPoolExecutor

        first = self.apply()
        params = first | dict(confirmed=True, token=self.plan(first)["token"], reason="原备案全量复测")
        write = batches.log

        def broken(*args, **kwargs):
            if args[3] == "补访转版复测":
                raise ValueError("模拟留痕写入失败")
            return write(*args, **kwargs)

        with patch.object(batches, "log", broken), self.assertRaisesRegex(ValueError, "模拟留痕"):
            self.op("trialRetest", self.maker, **params)
        self.assertIsNone(self.detail()["later"])
        self.assertEqual(self.detail()["trialRetests"], [])

        def submit(_):
            try:
                return self.op("trialRetest", self.maker, **params)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as threads:
            result = list(filter(None, threads.map(submit, range(2))))
        self.assertEqual(len(result), 1)
        await_job(lambda: batches.detail(self.s, self.p, result[0]["batch"]))
        self.assertEqual(len(self.detail()["trialRetests"]), 1)
        with self.s.db() as db:
            db.execute("UPDATE trial_retests SET stamp='drift'")
        with self.assertRaisesRegex(ValueError, "回执"):
            self.detail()

    def test_verify_original_stage_with_first_issue_only(self):
        from . import test_compose_trial

        # Build this independent workbook in a fresh project to retain optimistic revision checks.
        replacement = test_compose_trial.Trial()
        replacement.setUp()
        self.addCleanup(replacement.doCleanups)
        own = replacement.scope
        replacement.scope = lambda run: own(
            run,
            rows=[v for v in replacement.items(run, view="results", filter="diff") if v["key"][1] == "0001"],
        )
        replacement.data()
        self.c.t = replacement
        self.c.maker = self.maker = replacement.maker
        self.c.op = self.op = replacement.op
        self.s, self.p = replacement.s, replacement.p
        self.c.reviewer = self.reviewer = team.Principal("r", "复核乙", False, {self.p: "reviewer"})
        self.c.engineer = team.Principal("e", "实施丙", False, {self.p: "engineer"})
        locked = self.launch(self.apply("同批复测"))
        self.assertEqual(locked["diff"], 1)
        self.assertEqual(self.verify(locked)["state"], "已验证")
        self.assertTrue(self.detail()["verification"]["later"]["clear"])

    # A failed dispatch is visible, releases the series and invalidates an earlier confirmation.
    def test_failed_worker_allows_controlled_retry(self):
        first = self.apply()
        request = first | dict(token=self.plan(first)["token"], reason="按原基准复测", confirmed=True)
        with (
            patch.object(self.s.workers, "submit", side_effect=RuntimeError("shutdown")),
            self.assertRaisesRegex(ValueError, "复测队列"),
        ):
            self.op("trialRetest", self.maker, **request)
        self.assertEqual(self.detail()["trialRetests"][0]["state"], "failed")
        with self.assertRaisesRegex(ValueError, "请重新预检"):
            self.op("trialRetest", self.maker, **request)
        self.launch(first)
        self.assertEqual([r["state"] for r in self.detail()["trialRetests"]], ["failed", "ready"])
        self.assertEqual(self.verify(self.launch(self.corrected()))["state"], "已验证")

    def test_finalization_rechecks_first_history_result_even_when_correction_passes(self):
        first = self.launch(self.apply())
        fixed = self.launch(self.corrected())
        self.assertTrue(self.detail()["trialCorrection"]["clear"])
        file = batches.result(self.s, self.p, first["id"])
        raw = file.read_bytes()
        file.write_bytes(raw + b"test")
        with self.assertRaises(ValueError):
            self.verify(fixed)
        file.write_bytes(raw)
        self.assertEqual(self.verify(fixed)["state"], "已验证")
