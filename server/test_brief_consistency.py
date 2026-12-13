"""No answer, prior or default copied between scenes. Re-open each latest revision by id."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from . import brief_consistency as check, mapping_store, team, test_brief_survey as survey


class Replies(TestCase):
    op = survey.Survey.op
    start = survey.Survey.start
    prepare = survey.Survey.prepare

    def setUp(self):
        survey.Survey.setUp(self)
        self.start()
        self.packets = self.op("briefPlanSave", self.eng, **self.prepare())["items"]

    def reply(self, i, text, status="已答复", key="Q008"):
        old = self.packets[i]
        ans = dict(status=status, answer=text, author="业务甲", day="2026-01-22", basis=f"内部凭证-{i}")
        self.packets[i] = self.op(
            "briefNote", self.eng, id=old["id"], digest=old["digest"], answer=ans, key=key, confirmed=True
        )["record"]
        return self.packets[i]

    def inspect(self, model=False):
        view = self.op("briefReplyBoard", self.eng, model=model)
        focus = next(t for t in view["topics"] if t["name"] == "本金余额（元）")
        ref = dict(stamp=view["stamp"], token=view["token"], topic=focus["id"])
        return view, focus, ref

    def test_different_source_scale_can_be_correct_trace_each_statement_without_inferred_error(self):
        a = self.reply(0, "取 ODS_LOAN.AMT，按分转元。")
        b = self.reply(1, "取 ODS_AGENT.AMT，直取。")
        view, t, ref = self.inspect()
        self.assertEqual(
            view["stats"], dict(fields=12, topics=6, replies=2, resolved=2, entries=12, shared=4)
        )
        self.assertEqual(t["flags"], [check.MIXED])
        self.assertNotIn("ODS_", str(view))
        self.assertNotIn("内部凭证", str(view))
        result = self.op("briefReplyRows", self.eng, **ref)
        rows = result["entries"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["packet"]["id"] for r in rows], [a["id"], b["id"]])
        self.assertEqual([r["action"] for r in rows], ["分转元", "直取"])
        self.assertTrue(all(r["action"] == r["rule"] for r in rows))
        self.assertEqual([r["answer"]["basis"] for r in rows], ["内部凭证-0", "内部凭证-1"])
        self.assertEqual([r["scene"] for r in rows], ["S1", "S2"])
        self.assertEqual([r["fieldId"] for r in rows], ["F2", "F2"])
        self.assertNotIn("不公开兜底值", str(rows))
        self.assertTrue(rows[1]["defaulted"])
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], self.raw)

    def test_reused_answer_with_different_config_and_new_reply_invalidates_old_export(self):
        self.reply(0, "按贷款余额原样报送。")
        self.reply(1, "按贷款余额原样报送。")
        _, t, ref = self.inspect()
        self.assertEqual(set(t["flags"]), {check.CLONE, check.DRIFT})
        self.reply(0, "取自 OTHER.TOTAL，按分转元。")
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefReplyRows", self.eng, **ref)
        with self.assertRaisesRegex(ValueError, "重新盘点"):
            self.op("briefReplySheet", self.eng, **ref, topics=[t["id"]])
        _, now, current = self.inspect()
        self.assertEqual(set(now["flags"]), {check.SOURCE, check.MIXED})
        item = self.op("briefReplyRows", self.eng, **current)["entries"][0]
        self.assertEqual(item["packet"]["revision"], 3)
        self.assertEqual(item["mentions"], ["OTHER.TOTAL"])
        self.assertNotIn("原样报送", str(item))

    def test_adjustment_ledger_unconfirmed_negation_and_multiple_predicates_are_not_positive_evidence(self):
        self.reply(0, "线下手工台账。是否人工调表后直取，有待确认。", "需补证")
        self.reply(1, "不是直接取值，分转元还未确认。")
        _, topic, ref = self.inspect()
        self.assertEqual(topic["actions"], [])
        self.assertEqual((topic["resolved"], topic["replies"]), (1, 2))
        self.assertEqual(set(topic["flags"]), {check.NEED, check.MANUAL, check.LEDGER, check.UNCLEAR})
        self.assertIn("是否人工", str(self.op("briefReplyRows", self.eng, **ref)))
        for note in [
            "直取或分转元",
            "不采用直取",
            "取 ODS_LOAN.AMT 直取，例外待核",
            "分转元？",
            "不按分转元",
            "直接取值，仅限一种状态",
        ]:
            op, _, _ = check.interpret(
                dict(source=["", "", ""], rule="直取"), dict(answer=note, resolved=True)
            )
            self.assertFalse(op, note)

    def test_independent_topics_and_packets_are_never_silently_chosen(self):
        self.reply(0, "按分转元。")
        row = self.packets[0]
        source = self.op("briefDetail", self.eng, id=row["id"])["packet"]["source"]
        tag = self.op("briefCompose", self.eng, input=source)["packet"]["tag"]
        another = self.op("briefSave", self.eng, input=source, tag=tag)["record"]
        self.packets.append(another)
        _, t, ref = self.inspect()
        self.assertIn(check.PARALLEL, t["flags"])
        self.assertEqual((t["entries"], t["replies"], t["resolved"]), (3, 1, 0))
        self.reply(2, "直取。")
        _, t, ref = self.inspect()
        self.assertIn(check.MIXED, t["flags"])
        self.assertEqual(t["resolved"], 1)
        rows = self.op("briefReplyRows", self.eng, **ref)["entries"]
        self.assertEqual(len({r["packet"]["brief"] for r in rows}), 3)
        self.assertIsNone(rows[2]["answer"])
        with patch.object(check, "PAGE", 1):
            for i, row in enumerate(rows):
                self.assertEqual(self.op("briefReplyRows", self.eng, **ref, offset=i)["entries"], [row])

    def test_old_workbook_field_reuse_excludes_answers(self):
        self.reply(0, "旧版独有的来源说明，直取。")
        changed = deepcopy(self.raw)
        sheets = {x["name"]: x["rows"] for x in changed["sheets"]}
        sheets["目标字段"][2][2] = "BANK_BAL"
        mapping_store.save(self.s, self.p, changed, 1, "字段重新核名")
        view, t, ref = self.inspect()
        self.assertEqual(view["stats"]["replies"], 0)
        self.assertEqual(t["flags"], [check.STALE])
        result = self.op("briefReplyRows", self.eng, **ref)
        self.assertNotIn("旧版独有", str(result))
        self.assertTrue(all(not r.get("key") and not r.get("answer") for r in result["entries"]))

    def test_internal_only_export_identity_tokens_and_scope(self):
        self.reply(0, "=1+1 仅作凭证，按分转元。")
        view, t, ref = self.inspect()
        for op in ("briefReplyBoard", "briefReplyRows", "briefReplySheet"):
            with self.assertRaises(team.Denied):
                self.op(op, self.reader, **ref)
            with self.assertRaises(team.Denied):
                self.op(op, self.eng, project=self.q, **ref)
        with self.assertRaises(team.Denied):
            self.op(
                "briefReplySheet",
                team.Principal("t", "产品", False, {self.p: "product"}),
                **ref,
                topics=[t["id"]],
            )
        with self.assertRaises(ValueError):
            self.op("briefReplyRows", self.eng, **(ref | dict(token="bad")))
        for bad in [True, -1, 2, "1"]:
            with self.assertRaises(ValueError):
                self.op("briefReplyRows", self.eng, **ref, offset=bad)
        for bad in [[], [t["id"], t["id"]], ["fake"], [{}]]:
            with self.assertRaises(ValueError):
                self.op("briefReplySheet", self.eng, **ref, topics=bad)
        with patch.object(check, "MAX_EXPORTED", 1), self.assertRaisesRegex(ValueError, "分批"):
            self.op("briefReplySheet", self.eng, **ref, topics=[t["id"]])
        with self.op("briefReplySheet", self.eng, **ref, topics=[t["id"]]).stream as f, ZipFile(f) as archive:
            data = archive.read("xl/worksheets/sheet3.xml").decode()
            self.assertIn("=1+1", data)
            self.assertNotIn("<f>", data)
            self.assertNotIn("不公开兜底值", data)
            self.assertNotIn("S3", data)
            self.assertEqual(data.count("<row "), 3)
            self.assertIn(view["token"], archive.read("xl/worksheets/sheet1.xml").decode())

    def test_model_can_only_choose_a_known_category_and_cannot_receive_project_text(self):
        self.reply(0, "敏感测试原文。按分转元。")
        self.reply(1, "由人工调整后再报送。")
        with patch.object(check.local_model, "_generate", return_value={"focus": check.EMPTY}) as model:
            view, _, _ = self.inspect(True)
            self.assertEqual(view["lead"]["flag"], check.EMPTY)
            for value in ("敏感测试原文", "ODS_", "内部凭证", "业务甲", "本金余额", "贷款业务", "余额（元）"):
                self.assertNotIn(value, str(model.call_args))
        with patch.object(check.local_model, "_generate", return_value={"focus": "错误"}):
            view, _, _ = self.inspect(True)
            self.assertEqual(view["lead"]["flag"], check.MANUAL)
