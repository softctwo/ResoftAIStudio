"""Bulk interview return tests using real XLSX documents and project-bound records."""

from unittest import TestCase
from unittest.mock import patch
import base64
from . import (
    brief_returns as returns,
    briefings,
    team,
    test_briefings as helper,
    test_brief_alignment as align,
    mapping_store,
)

reply = helper.reply


class Return(TestCase):
    setUp = helper.Kit.setUp
    op = helper.Kit.op
    build = helper.Kit.build
    note = helper.Kit.note
    workbook = helper.Kit.workbook

    def filled(self, x, rows, role="全部岗位"):
        sheets = self.workbook(x, role)
        for key, r in rows.items():
            helper.fill(sheets, key, r)
        return helper.file(sheets)

    def check(self, files):
        return self.op("briefReceive", self.eng, files=files)

    def accept(self, files, review, selection=None, **kw):
        selected = (
            selection
            if selection is not None
            else [dict(id=x["id"]) for x in review["items"] if x["status"] == "新增"]
        )
        body = dict(files=files, token=review["token"], selection=selected, confirmed=True) | kw
        return self.op("briefAdopt", self.eng, **body)

    def two(self):
        first = self.build()
        second = self.build(self.input | dict(title="不同的分行场景", text=""))
        files = [
            self.filled(first, {"Q001": reply()}),
            self.filled(second, {"Q001": reply("机构与合约号唯一")}),
        ]
        return first, second, files

    def test_two_sheets_same_question_number_distinct_records_and_tamper_evident_receipt(self):
        a, b, files = self.two()
        files.append(files[0] | dict(name="另存一份.xlsx"))
        preview = self.check(files)
        self.assertEqual(preview["stats"]["copies"], 1)
        self.assertEqual((preview["stats"]["fresh"], preview["stats"]["conflicts"]), (2, 0))
        self.assertNotEqual(preview["items"][0]["slot"], preview["items"][1]["slot"])
        self.assertEqual(self.op("briefReceipts")["items"], [])
        saved = self.accept(files, preview)
        record = saved["record"]
        self.assertEqual((record["records"], record["applied"], record["actor"]), (2, 2, self.eng.name))
        self.assertEqual(self.op("briefReceipt", self.reviewer, id=record["id"]), saved)
        self.assertNotIn("另存一份", str(saved))
        self.assertNotIn(reply()["answer"], str(saved))
        self.assertNotIn("encoded", str(saved))
        for item in saved["detail"]["applied"]:
            v = self.op("briefDetail", id=item["id"])
            self.assertEqual(v["record"]["revision"], 2)
            self.assertEqual(v["packet"]["change"]["receipt"], record["id"])
            self.assertEqual(v["packet"]["change"]["sources"][0]["refs"][0]["line"], 2)
            should = reply()["answer"] if item["brief"] == a["record"]["brief"] else "机构与合约号唯一"
            self.assertEqual(v["packet"]["answers"]["Q001"]["answer"], should)
        self.assertEqual(self.op("briefReceipts")["items"], [record])
        self.assertEqual(self.check(files)["stats"]["same"], 2)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, preview)
        with self.s.db() as db:
            db.execute("UPDATE brief_receipts SET actor='改写' WHERE id=?", (record["id"],))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("briefReceipt", id=record["id"])

    def test_contradictory_replies_remain_exclusive_and_same_claim_keeps_both_sources(self):
        a = self.build()
        value = reply()
        y = reply("人工按月合并，业务依据待补", status="需补证", author="张乙", basis="确认单-B")
        files = [
            self.filled(a, {"Q001": value, "Q002": reply("仅自营贷款")}),
            self.filled(a, {"Q001": value}, "业务负责人"),
            self.filled(a, {"Q001": y}),
        ]
        view = self.check(files)
        s = view["stats"]
        self.assertEqual(
            (s["conflicts"], s["merged"], s["replies"], s["questions"], s["fresh"]), (1, 1, 4, 2, 1)
        )
        rows = [r for r in view["items"] if r["key"] == "Q001"]
        self.assertEqual(len(rows[0]["sources"]), 2)
        self.assertEqual([r["status"] for r in rows], ["多方冲突"] * 2)
        picks = [dict(id=r["id"], reason="复核说明 01") for r in rows]
        with self.assertRaisesRegex(ValueError, "最多采纳"):
            self.accept(files, view, picks)
        with self.assertRaisesRegex(ValueError, "依据"):
            self.accept(files, view, [dict(id=rows[0]["id"])])
        item = self.accept(files, view, [picks[1]])
        self.assertEqual(item["record"]["applied"], 1)
        self.assertEqual(item["detail"]["resolved"], 0)
        self.assertNotIn("每个报告日", str(item))
        self.assertIn("复核说明 01", str(item))
        updated = self.op("briefDetail", id=item["detail"]["applied"][0]["id"])
        self.assertEqual(list(updated["packet"]["answers"]), ["Q001"])
        self.assertEqual(updated["record"]["resolved"], 0)
        with self.assertRaisesRegex(ValueError, "已答复"):
            self.op("briefPreview", **helper.identity(updated))
        again = self.check(files)
        self.assertEqual(again["stats"]["same"], 1)
        self.assertEqual(again["stats"]["fresh"], 1)
        self.assertEqual(again["stats"]["conflicts"], 1)

    def test_new_revision_after_offline_export_requires_explicit_correction_and_no_stale_preview(self):
        x = self.build()
        files = [self.filled(x, {"Q001": reply("按合同号唯一")})]
        before = self.check(files)
        updated = self.note(x, "Q001", reply())
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, before)
        after = self.check(files)
        (row,) = after["items"]
        self.assertEqual(row["status"], "与存档不同")
        self.assertEqual((after["files"][0]["base"], after["files"][0]["revision"]), (1, 2))
        with self.assertRaisesRegex(ValueError, "依据"):
            self.accept(files, after, [dict(id=row["id"], reason="核实")])
        result = self.accept(files, after, [dict(id=row["id"], reason="会签凭证 03")])
        self.assertEqual(result["record"]["changes"], 1)
        (item,) = result["detail"]["applied"]
        self.assertEqual((item["prior"], item["revision"]), (updated["record"]["id"], 3))
        same = self.check(files)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.accept(files, same, [dict(id=same["items"][0]["id"])])

    def test_isolate_bad_files_with_positive_opt_in_and_frozen_boundaries(self):
        a, b, files = self.two()
        sheet = self.workbook(a)
        sheet[1]["rows"][1][3] = "修改了访谈问题"
        files.append(helper.file(sheet))
        files.append(dict(name="other.xlsx", encoded=base64.b64encode(b"bad input").decode()))
        files.append(self.filled(a, {"Q001": reply(day="2099-01-01")}))
        before = self.check(files)
        self.assertEqual((before["stats"]["failed"], before["stats"]["valid"]), (3, 2))
        with self.assertRaisesRegex(ValueError, "跳过"):
            self.accept(files, before)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files[:2], before, skipErrors=True)
        result = self.accept(files, before, skipErrors=True)
        self.assertEqual(result["record"]["failed"], 3)
        self.assertEqual((result["record"]["applied"], result["record"]["records"]), (2, 2))

    def test_permissions_cross_project_revocation_and_invalidated_dictionary(self):
        a, b, files = self.two()
        with self.assertRaises(team.Denied):
            self.op("briefReceive", team.Principal("z", "丙", False, {self.p: "reader"}), files=files)
        with self.assertRaises(team.Denied):
            self.op("briefAdopt", self.eng, files=files, project=self.q)
        wrong = self.op("briefReceive", project=self.q, files=files)
        self.assertEqual(wrong["stats"]["failed"], 2)
        self.assertNotIn("不同的分行场景", str(wrong))
        self.assertNotIn(reply()["answer"], str(wrong))
        view = self.check(files)
        mapping_store.save(self.s, self.p, align.fixture(), 0, "同时保存新的项目工作簿")
        self.assertEqual(self.check(files)["stats"]["failed"], 2)
        with self.assertRaisesRegex(ValueError, "先核对版本"):
            self.op("briefCheck", self.eng, **helper.identity(a), file=files[0])
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, view)
        self.assertFalse(self.op("briefReceipts")["items"])

    def test_answer_ledger_and_all_updated_briefs_rollback_on_failure(self):
        a, b, files = self.two()
        view = self.check(files)
        real = briefings.save

        def reject(*args):
            if args[4]["source"]["title"] == a["record"]["title"]:
                raise ValueError("写入失败")
            return real(*args)

        with (
            patch.object(briefings, "save", side_effect=reject),
            self.assertRaisesRegex(ValueError, "写入失败"),
        ):
            self.accept(files, view)
        self.assertFalse(self.op("briefReceipts")["items"])
        self.assertEqual([r["revision"] for r in self.op("briefList")["items"]], [1, 1])
        self.assertEqual(self.check(files), view)

    def test_reject_outside_selection_limits_and_reorder(self):
        a, b, files = self.two()
        for invalid in ([], {}, [None], files * 31):
            with self.assertRaises(ValueError):
                self.check(invalid)
        with patch.object(returns, "MAX_ROWS", 1), self.assertRaisesRegex(ValueError, "分批核对"):
            self.check(files)
        preview = self.check(files)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files[::-1], preview)
        key = preview["items"][0]["id"]
        for selection in ([], [dict(id="unknown")], [None], [dict(id=key)] * 2):
            with self.assertRaises(ValueError):
                self.accept(files, preview, selection)
        with self.assertRaisesRegex(ValueError, "确认"):
            self.accept(files, preview, confirmed=False)

    def test_older_questionnaire_stopped_after_interview_launch(self):
        a, b, files = self.two()
        before = self.check(files)
        latest = self.note(a, "Q001", reply())
        plan = self.op("briefPreview", self.eng, **helper.identity(latest))
        self.op("briefLaunch", self.eng, **helper.identity(latest), token=plan["token"], confirmed=True)
        after = self.check(files)
        self.assertEqual(after["stats"]["valid"], 1)
        self.assertIn("已转入", after["files"][0]["error"])
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, before)

    # Test the weekly projection on both a demonstration and project packet.
    def test_project_rollup_counts_only_the_real_part_of_mixed_batch_on_recording_day(self):
        from copy import deepcopy
        from . import progress_report, brief_progress
        import datetime as dt
        from .report import CST

        demo = self.build()
        x = deepcopy(self.input) | dict(title="确认现场口径", text="")
        x["table"]["table"] = "BANK_DEPT"
        project = self.build(x)
        project = self.note(project, "Q001", reply())
        files = [
            self.filled(demo, {"Q001": reply()}),
            self.filled(
                project, {"Q001": reply("分支机构各自唯一"), "Q002": reply("境外贷款待核", status="需补证")}
            ),
        ]
        preview = self.check(files)
        chosen = [dict(id=r["id"], reason="分行回单-078") for r in preview["items"]]
        record = self.accept(files, preview, chosen)["record"]
        self.assertEqual(record["applied"], 3)
        events = progress_report.events(self.s, self.p)
        date = dt.datetime.fromtimestamp(record["created"], CST).date()
        for end, active in [(date - dt.timedelta(days=1), False), (date, True)]:
            blocks = []
            stats = {}
            brief_progress.append_receipts(events["interviewReturns"], end, end, blocks, stats)
            self.assertEqual("interviewReturns" in stats, active)
            if active:
                self.assertEqual(
                    stats["interviewReturns"], dict(batches=1, revisions=1, answered=1, need=1, corrections=1)
                )
                self.assertNotIn("分行回单", str(blocks))
                self.assertNotIn("分支机构", str(blocks))
                self.assertNotIn("BANK_DEPT", str(blocks))
        self.assertFalse(progress_report.events(self.s, self.q)["interviewReturns"])
