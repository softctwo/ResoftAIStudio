"""Live meeting to approved mapping and actual data, exception and isolation tests."""

from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from . import meta_lineage, team, test_extracts, test_meetings

RAW = [
    "访谈人：借据编号怎么取？",
    "业务：取 ODS_LOAN.NOTE_NO，原样报送。",
    "问题 2：机构号取自哪列？",
    "答复 2：BRANCH_ID，直取。",
    "问：本金余额按什么口径取数？",
    "数据组：取 PRIN_FEN，按分转元。",
    "问：币种怎么填？ 答：CURRENCY，转为大写。",
    "问：数据日期填什么？",
    "答：使用报告日。",
    "问：线下调整额怎么取？",
    "答：手工台账记录，尚未入库。",
    "业务最终确认：机构号取自 ODS_LOAN.BRANCH_ID，去掉首尾空格。",
]


class Dialogue(TestCase):
    op = test_meetings.Meeting.op
    analyze = test_meetings.Meeting.analyze
    approve = test_meetings.Meeting.approve

    def setUp(self):
        test_meetings.Meeting.setUp(self)
        self.input["text"] = "\n".join(self.input["text"].splitlines()[:6] + RAW)

    def test_pair_scope_and_replay(self):
        d = self.analyze()
        info = self.op("fieldReview", **d)
        self.assertEqual((info["pairs"], info["answered"]), (6, 6))
        self.assertEqual(info["groups"], {"已核实": 4, "补访有答": 1, "待追问": 1})
        picks = d["plan"]["picks"]
        self.assertEqual(picks[0]["refs"], [7, 8])
        for index, refs in ((0, [7]), (0, [8]), (4, [14]), (2, [11])):
            with self.subTest(i=index, refs=refs):
                invalid = deepcopy(d)
                invalid["plan"]["picks"][index]["refs"] = refs
                with self.assertRaisesRegex(ValueError, "问题和答复"):
                    self.op("preview", **invalid)
        updated = info["entries"][1]["proposal"]
        self.assertEqual((updated["field"], updated["rule"], updated["refs"]), ("BRANCH_ID", "去空格", [18]))
        self.assertFalse(updated["ack"])
        self.assertIsNone(info["entries"][-1]["proposal"])
        self.assertEqual(info["entries"][-1]["role"], "业务经办")
        picks[1].update(updated)
        picks[-1].update(note=info["entries"][-1]["question"])
        with self.assertRaisesRegex(ValueError, "依据"):
            self.op("preview", **d)
        picks[1].update(note="更正说明编号 1，已核实", ack=True)
        saved = self.op("draft", **d)
        reopened = self.op("detail", id=saved["id"])
        self.assertEqual(reopened["plan"], d["plan"])
        self.assertIn("避免重复", reopened["plan"]["picks"][-1]["note"])
        self.assertFalse(self.op("preview", **(d | dict(revision=saved["revision"])))["summary"]["ready"])
        self.input["text"] += "\n" + test_meetings.FOLLOW
        d = self.analyze()
        d["plan"]["picks"][1].update(picks[1])
        d["plan"]["picks"][-1].update(
            action="采用", field="MANUAL_AMT", rule="直取", refs=[19], ack=True, note="核实台账已补录"
        )
        sent = self.op("submit", self.eng, **self.approve(d))
        ready = self.op(
            "sign", self.reviewer, **(sent | dict(note="核实原话和字段", confirmed=True, acceptImpact=True))
        )
        with self.s.db() as db:
            version, raw = meta_lineage.load(db, self.p)
            self.assertEqual(version, 1)
            values = raw["sheets"][3]["rows"]
            row = next(r for r in values if len(r) > 5 and r[4] == "NOTE_NO")
            self.assertIn("P7", row[12])
            self.assertIn("P8", row[12])
        t = test_extracts.ExtractTests()
        t.s, t.p = self.s, self.p
        doc = t.upload(
            "NOTE_NO,BRANCH_ID,PRIN_FEN,CURRENCY,LEDGER_DAY,BUSINESS_TYPE,MANUAL_AMT\n"
            "0009, 007 ,-1,cny,2026-11-30,SELF,0.00\n0011, 001 ,101,usd,2026-11-30,SELF,-0.03\n"
            "0012, 001 ,109,usd,2026-11-29,SELF,-0.03"
        )
        cfg = t.prepare(doc, version=version, scene=ready["scene"])
        cfg["bindings"][0]["key"] = "ods_loan"
        run = t.start(**cfg)
        out = t.op("records", id=run["id"])["items"]
        self.assertEqual(
            [r["values"] for r in out],
            [
                ["0009", "007", "-0.01", "CNY", "2026-11-30", "0.00"],
                ["0011", "001", "1.01", "USD", "2026-11-30", "-0.03"],
            ],
        )

    def test_risk_advice_is_sanitized_and_no_updates(self):
        d = self.analyze()
        items = self.op("fieldReview", **d)["entries"]
        ids = [items[-1]["id"]]
        with (
            patch("server.local_model.status", return_value=dict(available=True, model="local")),
            patch("server.local_model._generate", return_value={"F1": "人工补录"}) as m,
        ):
            advice = self.op("fieldAdvice", fields=ids, **d)
            self.assertEqual(advice["picks"][ids[0]]["topic"], "人工补录")
            data = json.dumps(m.call_args.args, ensure_ascii=False)
            for v in ("MANUAL_AMT", "ODS_LOAN", ids[0], "台账记录", "贷款余额", "007"):
                self.assertNotIn(v, data)
            m.return_value = {"F1": "自动批准"}
            self.assertEqual(self.op("fieldAdvice", fields=ids, **d)["picks"], {})
        self.assertEqual(self.op("index")["version"], 0)
        with self.assertRaises(ValueError):
            self.op("fieldAdvice", fields=ids * 11, **d)
        with self.assertRaises(team.Denied):
            self.op("fieldReview", team.Principal("g", "只读", False, {self.p: "reader"}), **d)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("fieldReview", **(d | dict(stamp="edited")))

    def test_changed_notes_late_conflicts_and_approval_sensitive(self):
        d = self.analyze()
        d["plan"]["picks"][1]["note"] = "已追问不得覆盖"
        self.assertIsNone(self.op("fieldReview", **d)["entries"][1]["proposal"])
        self.input["text"] += "\n机构号还可能调整，待确认。\n" + test_meetings.FOLLOW
        r = self.op("fieldReview", **self.analyze())
        self.assertIsNone(r["entries"][1]["proposal"])
        self.assertIsNone(r["entries"][-1]["proposal"])

    def test_multiple_rounds_dont_pair_across_topics_or_merge_duplicate_targets(self):
        self.input["table"]["fields"][0][1] = "机构号"
        for text, count in [
            ("问：机构号从哪里取？\n答：BRANCH_ID，直取。", 0),
            ("问：机构号 ORG_NO 从哪里取？\n答：BRANCH_ID，直取。", 1),
            ("问：ORG_NO 来自哪个字段？\n答：CCY 取自 CURRENCY，直取。", 0),
            ("Q5：ORG_NO 的来源？\nA6：BRANCH_ID，原样。", 0),
        ]:
            with self.subTest(text=text):
                self.input["text"] = text
                d = self.analyze()
                self.assertEqual(self.op("fieldReview", **d)["pairs"], count)
                if count:
                    self.assertEqual(d["plan"]["picks"][1]["field"], "BRANCH_ID")

    def test_no_loss_of_uncertain_label_or_partial_source(self):
        for text in (
            "尚未确认：机构号取 BRANCH_ID，原样报送。",
            "作废：机构号取自 BRANCH_ID，直取。",
            "问：机构号取值依据？\n答：BRANCH_ID + 非标准码，直取。",
            "问：机构号怎么填？\n答：BRANCH_ID，使用报告日。",
        ):
            with self.subTest(text=text):
                self.input["text"] = text
                self.assertEqual(self.analyze()["plan"]["picks"][1]["action"], "待追问")

    def test_zero_division_suffix_alternatives_no_supported_conversion(self):
        for expression in (
            "除以100.5",
            "除以 1000",
            "÷100％",
            "/100e2",
            "/100^2",
            "除以100后乘以2",
            "除以100，分支机构除外",
        ):
            with self.subTest(expression=expression):
                self.input["text"] = "本金余额取自 PRIN_FEN，" + expression
                self.assertEqual(self.analyze()["plan"]["picks"][2]["action"], "待追问")

    def test_single_statement_binds_literal_source_and_cannot_mix_two_answers(self):
        self.input["text"] = "\n".join(
            self.input["text"].splitlines()[:6]
            + ["业务确认：币种取自 CURRENCY，转大写；业务确认：币种取自 BRANCH_ID，直取。"]
        )
        d = self.analyze()
        d["plan"]["picks"][3].update(action="采用", field="CURRENCY", rule="转大写", note="有误导", ack=True)
        with self.assertRaisesRegex(ValueError, "分歧"):
            self.op("preview", **d)
        self.assertIsNone(self.op("fieldReview", **d)["entries"][3]["proposal"])
