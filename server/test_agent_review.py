"""Expert handoff from a saved proposal to an immutable IT-Mapping version."""

import base64
from unittest import TestCase
from unittest.mock import patch
from . import test_mapping_agent as setup
from . import agent_review, etl_design, mapping_store, mapping_excel, team


class Review(TestCase):
    call = setup.Agent.call
    save = setup.Agent.save

    def setUp(self):
        setup.Agent.setUp(self)
        self.start()

    def start(self, all_systems=False, person=None):
        scan = self.call("agentScan")
        d = self.call(
            "agentDraft",
            person,
            token=scan["token"],
            sources=scan["choices"] if all_systems else scan["choices"][:1],
        )
        self.d = d
        self.b = d["branches"][0]
        self.k = dict(
            id=d["id"],
            digest=d["digest"],
            expert="张专家",
            revision=d["review"]["revision"],
            scene=self.b["id"],
            evidence="借据口径确认会 第 2 页",
            note="按报告日、借据和币种确认出数范围",
        )

    def edit(self, decision, person=None, **kw):
        r = self.call("agentReview", person, **(self.k | dict(decision=decision) | kw))
        self.k["revision"] = r["revision"]
        return r

    def preview(self, **kw):
        return self.call("agentPreview", **(self.k | dict(slot="P1") | kw))

    def adopt(self, token, **kw):
        return self.call(
            "agentApply",
            **(self.k | dict(token=token, reason="专家核实借据场景", slot="P1", confirm=True) | kw),
        )

    def fill(self, b=None):
        b = b or self.b
        self.edit("纳入", scene=b["id"], where="as_of = :date")
        for r in b["rows"]:
            if r["id"] in ("F8", "F9"):
                continue
            self.edit("采纳", field=r["id"], option=r["options"][0]["id"], scene=b["id"])
        ids = [v["id"] for v in b["rows"] if v["id"] in ("F8", "F9")]
        if ids:
            return self.edit("剩余补访", scene=b["id"], fields=ids)

    def test_append_only_three_systems_on_new_version_and_block_missing(self):
        self.start(True)
        old = mapping_store.load(self.s, self.p)["book"]
        for b in self.d["branches"]:
            self.fill(b)
        pre = self.preview()
        self.assertEqual((pre["accepted"], pre["follow"], pre["preserved"]), (21, 6, 0))
        with self.assertRaisesRegex(ValueError, "预览"):
            self.adopt(pre["token"], slot="")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.adopt(pre["token"], confirm=False)
        saved = self.adopt(pre["token"])
        self.assertEqual(saved["version"], 3)
        self.assertEqual(mapping_store.load(self.s, self.p, 2)["book"], old)
        view = etl_design.Workbook(mapping_store.load(self.s, self.p)["book"], 3, "2026-11-30")
        self.assertEqual((len(view.scenes), len(view.interview_blocks)), (3, 6))
        self.assertTrue(all(not view.scene(k).info["ready"] for k in view.scenes))
        for k in view.scenes:
            self.assertEqual(view.links[k][0][1][10:12], ["client_id,org_code", "id,org"])
            self.assertEqual(view.links[k][6][1][5], "分转元")
            self.assertEqual(view.links[k][7][1][2:6], [""] * 4)
        with self.assertRaisesRegex(ValueError, "只"):
            self.adopt(pre["token"])
        self.assertEqual(self.call("agentDetail", **self.k)["review"]["phase"], "已转 V3")

    def test_no_unchecked_bulk_confirmation_or_wrong_field(self):
        with self.assertRaisesRegex(ValueError, "边界"):
            self.edit("采纳", field="F1", option="x")
        for wh in ("", "as_of = :date; select 1", "wrong_column = 'yy'"):
            with self.assertRaises(ValueError):
                self.edit("纳入", where=wh)
        self.edit("纳入", allRows=True)
        for fid, opt in [("F1", "x"), ("F8", self.b["rows"][7]["options"][0]["id"])]:
            with self.assertRaises(ValueError):
                self.edit("采纳", field=fid, option=opt)
        with self.assertRaisesRegex(ValueError, "范围"):
            self.edit("批量直取", fields=["F1", "F4", "F5"])
        state = self.edit("批量直取", fields=["F4", "F5"])
        self.assertEqual((state["unread"], state["accepted"]), (7, 2))
        with self.assertRaisesRegex(ValueError, "重置"):
            self.edit("纳入", allRows=True)
        state = self.edit("纳入", where="as_of = :date", reset=True)
        self.assertEqual((state["unread"], state["accepted"]), (9, 0))
        self.assertEqual(len(self.call("agentHistory", **self.k)["events"]), 3)
        with self.assertRaisesRegex(ValueError, "新"):
            self.edit("退回", field="F1", revision=1)

    def test_identity_evidence_and_stale_dictionary(self):
        for kw in (dict(expert="分析 员"), dict(evidence=""), dict(note=" ")):
            with self.assertRaises(ValueError):
                self.edit("纳入", allRows=True, **kw)
        engineer = team.Principal("A", "开发", False, {self.p: "engineer"})
        owner = team.Principal("A", "新名字", False, {self.p: "owner"})
        reviewer = team.Principal("B", "审核", False, {self.p: "reviewer"})
        self.start(True, engineer)
        with self.assertRaises(team.Denied):
            self.edit("排除", engineer)
        with self.assertRaisesRegex(ValueError, "独立"):
            self.edit("排除", owner)
        self.edit("排除", reviewer, expert="伪造")
        self.assertEqual(self.call("agentHistory", **self.k)["events"][0]["actor"], "审核")
        with self.assertRaises(team.Denied):
            self.call("agentApply", reviewer, **self.k)
        rows = setup.metadata("计息平台")
        rows[-1][3] = "口径调整"
        setup.enroll(self, "计息平台", rows)
        with self.assertRaisesRegex(ValueError, "换版"):
            self.edit("排除", reviewer)

    def test_workbook_roundtrip_and_atomic_rollback(self):
        self.fill()
        x = self.call("agentSheet", **self.k)
        with x.stream as s:
            receipt = mapping_excel.read_workbook("excel.xlsx", base64.b64encode(s.read()).decode())
        r = next(t for t in receipt["sheets"] if t["name"] == "专家逐项评审")
        self.assertEqual(r["rows"][1][7:12], ["采纳", "1", self.k["note"], "张专家", self.k["evidence"]])
        self.assertEqual(r["rows"][-1][7], "补访")
        plan = self.preview()
        with (
            patch.object(agent_review.spec, "dump", side_effect=ValueError("失败")),
            self.assertRaises(ValueError),
        ):
            self.adopt(plan["token"])
        self.assertEqual(len(mapping_store.load(self.s, self.p)["versions"]), 2)

    def test_all_reviewed_becomes_ready_with_two_column_join(self):
        raw = setup.interface()
        for t in [1, 3]:
            raw["sheets"][t]["rows"] = raw["sheets"][t]["rows"][:8]
        self.save(raw, 2)
        self.params["version"] = 3
        self.start()
        self.fill()
        plan = self.preview()
        self.assertTrue(plan["scenes"][0]["ready"])
        self.adopt(plan["token"])
        v = (
            etl_design.Workbook(mapping_store.load(self.s, self.p)["book"], 4, "2026-11-30")
            .scene("P1")
            .require()
        )
        self.assertEqual(len(v.sources), 2)
        self.assertIn("as_of", v.sql)
        self.assertIn("org_code", v.sql)

    def test_refuse_to_overwrite_and_exclude_branch(self):
        raw = setup.interface()
        raw["sheets"][3]["rows"][1] += ["原系统", "原表", "原列"]
        self.save(raw, 2)
        self.params["version"] = 3
        self.start(True)
        self.fill()
        for b in self.d["branches"][1:]:
            self.edit("排除", scene=b["id"])
        with self.assertRaisesRegex(ValueError, "覆盖"):
            self.preview()
        self.assertEqual(self.preview(slot="")["preserved"], 1)
