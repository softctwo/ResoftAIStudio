"""Complete the project-local business interview and require an independent decision before transfer."""

from __future__ import annotations

import base64
from copy import deepcopy
import unittest

from . import mapping_excel as xlsx, test_compose_trial, team

ANSWERS = [
    "月末客户已发放未清偿本金，不含利息",
    "原列含部分应计利息，空值须查源",
    "按账载本金折元计算，已核对计量单位",
    "约定日终正常借据，核销数据按另册核对",
    "已核对首笔本金及次笔未变动反例，修订后应逐笔复测",
    "采用候选",
]


def fill(sheets, choice=None):
    for row, answer in zip(sheets[1]["rows"][1:], ANSWERS, strict=True):
        row[2:5] = [answer, "凭据 A-" + str(row[0]), "信贷负责人"]
    if choice:
        sheets[1]["rows"][-1][2] = choice
    return sheets


class Responses(unittest.TestCase):
    def setUp(self):
        self.t = test_compose_trial.Trial()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.t.data()
        self.op = self.t.op
        self.maker = self.t.maker
        self.reviewer = team.Principal("r", "复核乙", False, {self.t.p: "reviewer"})
        self.engineer = team.Principal("e", "实施丙", False, {self.t.p: "engineer"})

    def bundle(self, short=True, **kwargs):
        trial = self.t.attach(**kwargs)
        arg = self.t.form | dict(form=trial["form"])
        self.arg = arg
        self.trial = trial["trialTrace"]
        f = self.op("trialQuestions" if short else "trialReviewSheet", self.maker, **arg)
        with f.stream as d:
            return xlsx.read_workbook("答复.xlsx", base64.b64encode(d.read()).decode())["sheets"]

    def preview(self, tabs):
        material = self.t.upload(xlsx.write_workbook(tabs), "业务答复.xlsx")
        self.doc = material
        return self.op("trialIntake", self.maker, **self.arg, material=material)

    def returned(self, short=True, choice=None, **kw):
        p = self.preview(fill(self.bundle(short, **kw), choice))
        self.args = self.arg | dict(form=p["form"])
        return p

    def test_minimal_questionnaire_and_project_sheets(self):
        short = self.bundle()
        self.assertEqual(len(short), 2)
        for private in ("K01", "1881.55", "1877", "消除偏离", self.t.p, self.t.action["basis"]):
            self.assertNotIn(private, str(short))
        p = self.preview(fill(short))
        self.assertEqual(p["replyTrace"]["decision"], "采用候选")
        self.assertFalse(p["replyTrace"]["blockers"])
        self.assertEqual(p["replyTrace"]["sha"], self.doc["sha"])
        self.assertIn("人工调整", str(p["missing"]))
        t = self.bundle(False)
        self.assertIn("K01", str(t))
        full = self.preview(fill(t))
        self.assertEqual(full["replyTrace"]["answers"], p["replyTrace"]["answers"])
        self.assertNotEqual(full["replyTrace"]["sha"], p["replyTrace"]["sha"])

    def test_transplanted_workbook_locked_scope_bad_decision_and_empty_answer(self):
        tabs = fill(self.bundle(False))
        for i, row, col, value in [
            (0, 1, 1, "新说明"),
            (1, 1, 1, "替换问题"),
            (1, 5, 5, "伪造核实标识"),
            (1, 1, 4, " "),
            (1, 1, 2, "=1+2"),
            (1, 6, 2, "变更方向"),
            (2, 1, 6, "99"),
            (5, 1, 6, "1"),
        ]:
            other = deepcopy(tabs)
            other[i]["rows"][row][col] = value
            with self.subTest(i=i, row=row, col=col), self.assertRaises(ValueError):
                self.preview(other)
        self.bundle(candidate="allocated_fen")
        with self.assertRaisesRegex(ValueError, "核实标识"):
            self.preview(tabs)

    def test_retain_original_split_and_hypotheses_with_counterexamples(self):
        for answer in ["仍待核实", "分场景处理", "保留原列"]:
            p = self.returned(choice=answer)
            self.assertIn(answer, str(p["replyTrace"]["blockers"]))
        p = self.returned(candidate="allocated_fen")
        self.assertIn("抵消", str(p["replyTrace"]["blockers"]))
        self.assertIn("选外", str(p["replyTrace"]["blockers"]))
        p = self.returned(candidate="principal_fen", choice="变更方向")
        self.assertIn("新的偏离", str(p["replyTrace"]["blockers"]))

    def test_reply_evidence_requires_special_review_and_can_be_unlinked(self):
        sheets = fill(self.bundle())
        sheets[1]["rows"][1][2] = "未经审批的调整待核实"
        p = self.preview(sheets)
        self.assertTrue(p["high"])
        self.assertIn("专项核查", str(p["missing"]))
        req = self.arg | dict(form=p["form"], confirmed=True)
        with self.assertRaisesRegex(ValueError, "先解除补访"):
            self.op("sourceDetach", self.maker, **req)
        new = self.op("trialRemoveReply", self.maker, **req)
        self.assertNotIn("replyTrace", new)
        self.assertNotIn("trialReply", new["form"])
        self.assertEqual(self.trial, new["trialTrace"])

    # Transfer is separate from review and requires the approved revision again.
    @staticmethod
    def identity(row):
        return dict(id=row["id"], version=row["current"], digest=row["digest"])

    def send(self, route="同批复测"):
        f = deepcopy(self.args["form"])
        f.update(
            route=route,
            causes=["系统加工逻辑", "人工调整"] + (["历史报送差错"] if route == "更正基准复测" else []),
            risk="审批可核对",
            adjustment="报送岗月末调前记录和审批单",
            approval="调账凭据一",
            finding="核实账载本金，复核例外和原始报送",
        )
        f["references"].extend(dict(kind=k, reference=k + "依据") for k in ("审批凭证", "历史报送"))
        args = self.arg | dict(form=f)
        p = self.op("preview", self.maker, **args)
        self.assertFalse(p["missing"], p["missing"])
        return self.op("submit", self.maker, **args, confirmed=True, proof=p["digest"])

    def accept(self, allow=True, route="同批复测", **kw):
        self.returned(**kw)
        row = self.send(route)
        return self.op(
            "approve",
            self.reviewer,
            **self.identity(row),
            note="核实三路口径并批准复测",
            confirmed=True,
            allowTrial=allow,
            changeReceipt="改版审批单-26",
        )

    def test_new_edition_enqueues_bound_snapshots_without_touching_batch(self):
        from . import mapping_store, extracts, test_job_wait, materials

        old = mapping_store.load(self.t.s, self.t.p)
        row = self.accept()
        before = mapping_store.load(self.t.s, self.t.p)
        self.assertEqual(old, before)
        ref = self.identity(row)
        plan = self.op("trialPatch", self.engineer, **ref)
        self.assertEqual(plan["version"], 3)
        self.assertFalse(plan["merge"])
        self.assertEqual(plan["change"]["after"], "posted_fen")
        params = ref | dict(confirmed=True, reason="按核实单复测", token=plan["token"])
        with self.assertRaises(team.Denied):
            self.op("trialApply", self.maker, **params)
        applied = self.op("trialApply", self.engineer, **params)
        detail = test_job_wait.await_job(
            lambda: extracts.handle(self.t.s, dict(op="detail", project=self.t.p, id=applied["run"]))
        )
        self.assertEqual(detail["state"], "ready", detail)
        self.assertEqual(detail["version"], 3)
        value = materials.verify(self.t.s, self.t.p, detail["output"]).read_text(encoding="utf-8-sig")
        self.assertIn("1877.00", value)
        current = mapping_store.load(self.t.s, self.t.p)
        self.assertEqual(len(current["versions"]), 3)
        sheets = before["book"]["sheets"]
        changes = [
            (s["name"], n, j)
            for s, t in zip(sheets, current["book"]["sheets"], strict=True)
            for n, (a, b) in enumerate(zip(s["rows"], t["rows"], strict=True), 1)
            for j, (x, y) in enumerate(zip(a, b, strict=True), 1)
            if x != y
        ]
        self.assertEqual(changes, [("字段组成", 2, 4), ("字段组成", 2, 9)])
        stored = self.op("detail", self.reviewer, id=row["id"])
        self.assertEqual(stored["record"]["state"], "待验证")
        self.assertIsNone(stored["later"])
        self.assertEqual(stored["trialEdition"]["run"], detail["id"])
        self.assertEqual(stored["trialEdition"]["reviewer"], self.reviewer.name)
        self.assertEqual(stored["trialEdition"]["actor"], self.engineer.name)
        import zipfile

        for kind in ("excel", "word"):
            f = self.op(kind, self.reviewer, id=row["id"])
            with f.stream as data, zipfile.ZipFile(data) as z:
                self.assertIsNone(z.testzip())
                text = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))
                for v in [self.doc["sha"], "信贷负责人", "改版审批单-26", applied["run"], "补访转版"]:
                    self.assertIn(v, text)
                self.assertNotIn("K01", text)
        with self.assertRaises(ValueError):
            self.op("trialApply", self.engineer, **params)
        self.assertEqual(len(mapping_store.load(self.t.s, self.t.p)["versions"]), 3)

    # A receipt is not permission to turn observations into an adopted version.
    def test_cannot_approve_own_change_or_publish_an_unaccepted_candidate(self):
        self.returned(candidate="allocated_fen")
        row = self.send()
        options = self.identity(row) | dict(
            note="审批校验", allowTrial=True, changeReceipt="协议 R1", confirmed=True
        )
        same = team.Principal(self.maker.id, "别名", False, {self.t.p: "owner"})
        with self.assertRaises(team.Denied):
            self.op("approve", same, **options)
        with self.assertRaisesRegex(ValueError, "反例"):
            self.op("approve", self.reviewer, **options)
        done = self.op("approve", self.reviewer, **(options | dict(allowTrial=False)))
        with self.assertRaisesRegex(ValueError, "单独确认"):
            self.op("trialPatch", self.engineer, **self.identity(done))

    def test_mapping_change_conflicts_and_reuses_unrelated_edits(self):
        from . import mapping_store

        ref = self.identity(self.accept())
        old = self.op("trialPatch", self.engineer, **ref)
        raw = mapping_store.load(self.t.s, self.t.p)["book"]
        s = next(p for p in raw["sheets"] if p["name"] == "填写说明")
        s["rows"].append(["其他组说明", "保留在新版"])
        mapping_store.save(self.t.s, self.t.p, raw, 2, "只更新说明")
        more = self.op("trialPatch", self.engineer, **ref)
        self.assertEqual(more["base"], 3)
        self.assertNotEqual(more["token"], old["token"])
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op(
                "trialApply", self.engineer, **ref, token=old["token"], confirmed=True, reason="过期不允许"
            )
        next(v for v in raw["sheets"][4]["rows"] if v[2] == "posted_fen")[3] = "某行自定义新口径"
        mapping_store.save(self.t.s, self.t.p, raw, 3, "有变化的来源字典")
        with self.assertRaisesRegex(ValueError, "来源字典"):
            self.op("trialPatch", self.engineer, **ref)

    def test_original_response_tamper_then_restore_and_rollback_failed_enqueue(self):
        from unittest.mock import patch
        from . import mapping_store, materials, extracts

        ref = self.identity(self.accept())
        plan = self.op("trialPatch", self.engineer, **ref)
        payload = ref | dict(confirmed=True, token=plan["token"], reason="执行复测")
        loc = materials.verify(self.t.s, self.t.p, self.doc)
        data = loc.read_bytes()
        loc.write_bytes(data[:-2] + b"xx")
        try:
            with self.assertRaisesRegex(ValueError, "校验值"):
                self.op("trialApply", self.engineer, **payload)
        finally:
            loc.write_bytes(data)
        with patch.object(extracts, "enqueue", side_effect=ValueError("队列测试")):
            with self.assertRaisesRegex(ValueError, "队列测试"):
                self.op("trialApply", self.engineer, **payload)
        self.assertEqual(len(mapping_store.load(self.t.s, self.t.p)["versions"]), 2)
        self.assertIsNone(self.op("detail", id=ref["id"])["trialEdition"])

    def test_unrelated_project_and_history_cannot_supply_approval(self):
        from . import materials

        tabs = fill(self.bundle())
        other = self.t.s.new_project("另一个银行项目")["id"]
        foreign = self.t.upload(xlsx.write_workbook(tabs), "答复.xlsx", project=other)
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.op("trialIntake", self.maker, **self.arg, material=foreign)
        doc = materials.verify(self.t.s, other, foreign)
        self.assertTrue(doc.is_file())
        self.returned()
        r = self.send()
        with self.assertRaisesRegex(ValueError, "改版核准"):
            self.op(
                "approve", self.reviewer, **self.identity(r), note="确认", allowTrial=True, confirmed=True
            )
        row = self.op(
            "approve",
            self.reviewer,
            **self.identity(r),
            note="核查调查",
            allowTrial=True,
            confirmed=True,
            changeReceipt="证据 T13",
        )
        with self.assertRaisesRegex(ValueError, "调查版本已更新"):
            self.op("trialPatch", self.engineer, **self.identity(r))
        d = self.op("detail", self.engineer, id=row["id"], revision=r["current"])
        self.assertNotIn("trialApproval", d)
        self.assertIsNone(d["trialEdition"])

    # A one-column hypothesis on a merged loan output must preserve the sibling branch.
    def approved_loan(self):
        from . import test_source_trial

        t = test_source_trial.Loan()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.t = t
        self.op = t.op
        self.maker = t.maker
        self.reviewer = team.Principal("r", "复核乙", False, {t.p: "reviewer"})
        self.engineer = team.Principal("e", "实施丙", False, {t.p: "engineer"})
        original = t.scope
        t.scope = lambda run: original(run, rows=t.items(run, view="results", filter="diff")[:2])
        _, args = t.trial()
        saved = self.op(
            "sourceAttach", self.maker, result=self.op("sourceTrial", self.maker, **args)["stamp"], **args
        )
        self.arg = {k: args[k] for k in ("run", "view", "keys", "stamp")} | dict(form=saved["form"])
        item = self.op("trialReviewSheet", self.maker, **self.arg)
        with item.stream as d:
            sheets = xlsx.read_workbook("内部.xlsx", base64.b64encode(d.read()).decode())["sheets"]
        self.assertEqual(len(sheets), 4)
        p = self.preview(fill(sheets))
        self.assertFalse(p["replyTrace"]["blockers"])
        self.args = self.arg | dict(form=p["form"])
        item = self.send()
        done = self.op(
            "approve",
            self.reviewer,
            **self.identity(item),
            note="确认金额列",
            allowTrial=True,
            confirmed=True,
            changeReceipt="补充复核凭据",
        )
        return self.identity(done)

    def test_single_table_project_on_one_branch_only(self):
        from . import mapping_store, test_job_wait, extracts

        ref = self.approved_loan()
        t = self.t
        plan = self.op("trialPatch", self.engineer, **ref)
        self.assertTrue(plan["merge"])
        before = mapping_store.load(t.s, t.p)["book"]
        receipt = self.op(
            "trialApply", self.engineer, **ref, confirmed=True, reason="仅代理分路", token=plan["token"]
        )
        detail = test_job_wait.await_job(
            lambda: extracts.handle(t.s, dict(op="detail", project=t.p, id=receipt["run"]))
        )
        self.assertEqual(detail["state"], "ready", detail)
        self.assertEqual(detail["rows"], 6)
        latest = mapping_store.load(t.s, t.p)["book"]
        rows = before["sheets"][3]["rows"]
        for i, r in enumerate(rows):
            if i + 1 == plan["change"]["line"]:
                self.assertEqual(r[0], "LOAN_B")
                self.assertEqual(latest["sheets"][3]["rows"][i][4], "principal_fen")
            else:
                self.assertEqual(r, latest["sheets"][3]["rows"][i])

        # A single promoted branch may never substitute for the original complete merged output.
        self.assertEqual(len(receipt["runs"]), 2)
        group = dict(id=receipt["group"], keys=receipt["runs"])
        current = t.g.plan(group)
        self.assertNotEqual(group["id"], t.group["id"])
        params = ref | dict(phase="original")
        with self.assertRaisesRegex(ValueError, "全部分支"):
            self.op("trialRetestPlan", self.maker, **params)
        rebuilt = t.g.publish(t.g.run_check(current))
        self.assertEqual(rebuilt["summary"]["rows"], 12)
        trial = self.op("trialRetestPlan", self.maker, **params)
        self.assertEqual(trial["branchCount"], 2)
        self.assertEqual(trial["left"]["id"], rebuilt["output"]["id"])
        self.assertNotEqual(trial["left"]["id"], detail["output"]["id"])
        self.assertEqual(trial["rows"], 12)
        from . import materials

        # Check continued integrity of the unchanged sibling, independently of the merged file.
        other = next(k for k in group["keys"] if k != receipt["run"])
        sibling = t.g.done(other)
        loc = materials.verify(t.s, t.p, sibling["output"])
        raw = loc.read_bytes()
        try:
            loc.write_bytes(raw + b"x")
            with self.assertRaises(ValueError):
                self.op("trialRetestPlan", self.maker, **params)
        finally:
            loc.write_bytes(raw)

        checked = self.op(
            "trialRetest",
            self.maker,
            **params,
            reason="整组贷款未改取数分支也需复测",
            confirmed=True,
            token=trial["token"],
        )
        from . import batches

        batch = test_job_wait.await_job(lambda: batches.detail(t.s, t.p, checked["batch"]))
        self.assertEqual(batch["state"], "ready", batch["step"])
        self.assertEqual(batch["docs"]["left"]["id"], rebuilt["output"]["id"])
        self.assertEqual(batch["family"], t.run1["family"])

    # Two implementation windows may act on the same independently approved snapshot.
    def test_concurrent_apply_creates_one_job_and_one_immutable_version(self):
        from concurrent.futures import ThreadPoolExecutor
        from . import mapping_store, test_job_wait, extracts, delta_scan

        row = self.accept()
        ref = self.identity(row)
        plan = self.op("trialPatch", self.engineer, **ref)
        delta_scan._recent.pop(self.t.s, None)

        def apply(i):
            try:
                r = self.op(
                    "trialApply",
                    self.engineer,
                    **ref,
                    token=plan["token"],
                    confirmed=True,
                    reason=f"并发联调 {i}",
                )
                return r["run"]
            except ValueError as e:
                self.assertRegex(str(e), "已经转版|当前工作簿")
                return ""

        with ThreadPoolExecutor(2) as jobs:
            created = list(filter(bool, jobs.map(apply, range(2))))
        self.assertEqual(len(created), 1)
        outcome = test_job_wait.await_job(
            lambda: extracts.handle(self.t.s, dict(op="detail", project=self.t.p, id=created[0]))
        )
        self.assertEqual(outcome["state"], "ready")
        self.assertEqual(len(mapping_store.load(self.t.s, self.t.p)["versions"]), 3)
        with self.t.s.db() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM trial_adoptions WHERE report=?", (row["id"],)).fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM material_uses WHERE material=? AND role='取数补访答复'",
                    (self.doc["id"],),
                ).fetchone()[0],
                1,
            )
