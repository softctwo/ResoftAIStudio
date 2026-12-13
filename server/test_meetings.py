"""From realistic synthetic conversations to immutable Mapping versions."""

import io
import tempfile
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
import zipfile

from . import (
    access,
    etl_design,
    interviews,
    mapping_excel,
    meeting_notes,
    meetings,
    meta_lineage,
    team,
    workbench,
)
from . import test_interviews as helper, test_extracts
from .test_interviews import encoded
from .test_customer import NEW

FOLLOW = "业务确认结论：线下调整额取自 ODS_LOAN.MANUAL_AMT，原样报送，经批准补录后入库。"


class Meeting(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = workbench.Workbench(tmp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("访谈合成")["id"]
        self.q = self.s.new_project("项目乙")["id"]
        self.eng = team.Principal("x", "实施甲", False, {self.p: "engineer"})
        self.reviewer = team.Principal("y", "复核乙", False, {self.p: "reviewer"})
        self.input = self.op("sample")

    def op(self, op, member=None, **opts):
        body = dict(project=self.p, actor="实施", op=op) | opts
        access.guard(self.s, member, "/api/meetings", body)
        return meetings.handle(self.s, body, member)

    def analyze(self):
        packet = self.op("analyze", input=self.input)
        a = packet["analysis"]
        p = packet["plan"]
        for d in p["picks"]:
            if d["action"] != "待追问":
                d.update(note="据原表及取数规范核对", ack=True)
        return dict(
            series=packet["series"],
            stamp=a["stamp"],
            plan=p,
            input=a["source"],
            revision=0,
            note="已核对业务口径",
        )

    def approve(self, d):
        preview = self.op("preview", **d)
        return d | dict(proof=preview["proof"], confirmed=True, acceptImpact=True)

    def complete(self):
        self.input["text"] += "\n" + FOLLOW
        d = self.analyze()
        d["plan"]["picks"][-1].update(
            action="采用", refs=[13], rule="直取", field="MANUAL_AMT", ack=True, note="专项补录经复核后入库"
        )
        return d

    def test_empty_project_followup_resolves_only_one_question_and_no_implicit_edit(self):
        self.assertEqual(self.op("index")["scenes"], [])
        d = self.analyze()
        self.assertTrue(all(d["plan"]["topics"].values()))
        a = self.op("analyze", input=d["input"])["analysis"]
        self.assertIn("人工补录", a["fields"][-1]["suggestion"]["flags"])
        self.assertEqual(
            [v["rule"] for v in d["plan"]["picks"]], ["直取", "去空格", "分转元", "转大写", "当期日期", ""]
        )
        pending = self.op("preview", **d)
        self.assertEqual(pending["summary"]["pending"], 1)
        self.assertFalse(pending["info"]["ready"])
        self.assertEqual(pending["sql"], "")
        self.assertEqual(self.op("index")["version"], 0)
        current = self.op("submit", **self.approve(d))
        self.assertEqual(current["version"], 1)
        with self.s.db() as db:
            _, raw = meta_lineage.load(db, self.p)
            questions = raw["sheets"][6]["rows"]
            self.assertEqual(questions[-1][5], "待确认")
            self.assertEqual(len(questions), 2)
            self.assertIn("P7", raw["sheets"][3]["rows"][1][12])
            design = etl_design.Workbook(raw, 1, "2026-01-31")
            self.assertFalse(design.scene(a["scene"]).info["ready"])
        self.input.update(version=1, scene=a["scene"])
        del self.input["table"]
        updated = self.complete() | dict(series=current["series"], revision=1)
        self.assertEqual([r["action"] for r in updated["plan"]["picks"]][:5], ["保留原值"] * 5)
        p = self.op("preview", **updated)
        self.assertTrue(p["summary"]["ready"])
        self.assertIn("MANUAL_AMT", p["sql"])
        revised = self.op("submit", **self.approve(updated))
        self.assertEqual(revised["version"], 2)
        self.assertEqual(self.op("index")["total"], 1)
        self.assertEqual(self.op("index")["pending"], 0)
        history = interviews.handle(self.s, dict(project=self.p, op="change", id=revised["id"]))
        self.assertEqual(history["meeting"], revised["id"])
        self.assertEqual(history["from"], 1)
        with self.s.db() as db:
            _, raw = meta_lineage.load(db, self.p)
            self.assertEqual(raw["sheets"][6]["rows"][-1][5], "已确认")
            self.assertEqual(meta_lineage.load(db, self.p, 1)[1]["sheets"][6]["rows"][-1][5], "待确认")
            self.assertTrue(etl_design.Workbook(raw, 2, "2026-01-31").scene(a["scene"]).info["ready"])

    def test_actual_etl_after_interview_retains_leading_zeroes_and_month_end(self):
        submitted = self.op("submit", **self.approve(self.complete()))
        trial = test_extracts.ExtractTests()
        trial.s, trial.p = self.s, self.p
        source = trial.upload(
            "NOTE_NO,BRANCH_ID,PRIN_FEN,CURRENCY,LEDGER_DAY,BUSINESS_TYPE,MANUAL_AMT\n"
            "00001,  009 ,123,cny,2026-11-30,SELF,1.30\n"
            "00002,006,500,usd,2026-11-30,AGENT,1.00\n"
            "00003,004,705,usd,2026-11-29,SELF,1.00\n"
            "00004, 008 ,9007199254740993,eur,2026-11-30,SELF,-3.20"
        )
        config = trial.prepare(source, version=submitted["version"], scene=submitted["scene"])
        config["bindings"][0]["key"] = "ods_loan"
        run = trial.start(**config)
        self.assertEqual(run["summary"]["excluded"], 2)
        rows = trial.op("records", id=run["id"])["items"]
        self.assertEqual(
            [i["values"] for i in rows],
            [
                ["00001", "009", "1.23", "CNY", "2026-11-30", "1.30"],
                ["00004", "008", "90071992547409.93", "EUR", "2026-11-30", "-3.20"],
            ],
        )

    def test_team_latest_only_review_and_immutable_snapshot(self):
        d = self.analyze()
        draft = self.op("draft", self.eng, **d)
        self.assertEqual(draft["actor"], self.eng.name)
        with self.assertRaisesRegex(ValueError, "另存新版"):
            self.op("draft", self.eng, **d)
        d.update(revision=draft["revision"])
        asked = self.op("submit", self.eng, **self.approve(d))
        self.assertEqual(asked["state"], "待复核")
        self.assertEqual(self.op("index")["version"], 0)
        sign = dict(
            id=asked["id"],
            series=asked["series"],
            revision=asked["revision"],
            confirmed=True,
            digest=asked["digest"],
            note="独立复核通过",
            acceptImpact=True,
        )
        with self.assertRaises(team.Denied):
            self.op("sign", team.Principal("x", "改名", True, {}), **sign)
        with self.assertRaises(team.Denied):
            self.op("withdraw", self.reviewer, **sign)
        with self.assertRaisesRegex(ValueError, "核实当前"):
            self.op("sign", self.reviewer, **(sign | dict(digest="forged")))
        self.assertEqual(self.op("list", self.reviewer)["reviews"], 1)
        result = self.op("sign", self.reviewer, **sign, plan={"picks": []}, input={})
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["pending"], 1)
        with self.assertRaisesRegex(ValueError, "另存新版"):
            self.op("sign", self.reviewer, **sign)
        detail = self.op("detail", id=result["id"])
        self.assertEqual([v["state"] for v in detail["history"]], ["已入版", "待复核", "草稿"])
        with self.assertRaises(ValueError):
            self.op("detail", id=result["id"], project=self.q)
        with self.assertRaises(team.Denied):
            self.op("detail", self.eng, id=result["id"], project=self.q)

    def test_stale_during_team_review_can_return_withdraw_and_refresh(self):
        d = self.analyze()
        sent = self.op("submit", self.eng, **self.approve(d))

        def form(row):
            return {k: row[k] for k in ("series", "revision", "id", "digest")} | dict(
                confirmed=True, acceptImpact=True, note="变更后重核"
            )

        back = self.op("withdraw", self.eng, **form(sent))
        self.assertEqual(back["state"], "已撤回")
        sent = self.op("submit", self.eng, **self.approve(d | dict(revision=2)))
        alt = self.analyze()
        self.op("submit", **self.approve(alt))
        with self.assertRaisesRegex(ValueError, "工作簿"):
            self.op("sign", self.reviewer, **form(sent))
        self.assertEqual(self.op("return", self.reviewer, **form(sent))["state"], "已退回")

    def test_cannot_dismiss_dispute_with_checkbox_or_irrelevant_quote(self):
        d = self.analyze()
        pick = d["plan"]["picks"][-1]
        pick.update(action="采用", field="MANUAL_AMT", rule="直取", ack=True, note="已确认")
        for refs in ([12], [1], [7, 12]):
            with self.subTest(refs=refs), self.assertRaisesRegex(ValueError, "追加并引用"):
                pick.update(refs=refs)
                self.op("preview", **d)
        d = self.complete()
        d["plan"]["picks"][-1]["field"] = "PRIN_FEN"
        with self.assertRaisesRegex(ValueError, "追加并引用"):
            self.op("preview", **d)
        self.input["text"] += "\n手工调整：线下调整额尚未确认。"
        with self.assertRaisesRegex(ValueError, "追加并引用"):
            d = self.analyze()
            d["plan"]["picks"][-1].update(
                action="采用", field="MANUAL_AMT", rule="直取", ack=True, note="已确认"
            )
            self.op("preview", **d)

    def test_cannot_substitute_field_or_change_rule_behind_a_clear_quote(self):
        for edit in [dict(field="CURRENCY"), dict(rule="转大写")]:
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "追加并引用"):
                d = self.analyze()
                d["plan"]["picks"][0].update(edit)
                self.op("preview", **d)
        self.input["text"] = self.input["text"].replace("机构号取自 BRANCH_ID，去掉首尾空格。", "")
        d = self.analyze()
        d["plan"]["picks"][1].update(ack=True, action="采用", refs=[7], rule="直取", field="BRANCH_ID")
        with self.assertRaisesRegex(ValueError, "涉及该目标"):
            self.op("preview", **d)

    def test_scope_closure_does_not_allow_unchecked_overrides(self):
        for value, expected in [
            (dict(ack=False), "逐项确认"),
            (dict(refs=[]), "关联访谈"),
            (dict(refs=[2]), "涉及该目标"),
            (dict(refs=[False]), "段号"),
            (dict(note=""), "依据"),
            (dict(field="NONSENSE"), "来源字段"),
            (dict(rule="置空", field=""), "必填"),
        ]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, expected):
                d = self.analyze()
                d["plan"]["picks"][0].update(value)
                self.op("preview", **d)
        d = self.analyze()
        d["plan"]["topics"]["grain"] = ""
        with self.assertRaisesRegex(ValueError, "记录粒度"):
            self.op("preview", **d)
        d = self.analyze()
        d["plan"]["predicate"] = "UNKNOWN_ID = 'A'"
        with self.assertRaisesRegex(ValueError, "未登记"):
            self.op("preview", **d)
        d = self.analyze()
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op("submit", **d)
        approved = self.approve(d)
        with self.assertRaisesRegex(ValueError, "影响"):
            self.op("submit", **(approved | dict(acceptImpact=False)))
        approved["plan"]["picks"][0]["note"] = "意见变动"
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op("submit", **approved)
        self.assertEqual(self.op("index")["items"], [])

    def test_dictionary_impact_rejects_stale_review(self):
        asset = helper.InterviewTest.asset(self)
        self.assertEqual(self.op("tables", asset=asset, q="ledger")["total"], 1)
        self.input["source"] = dict(asset=asset, table="T_LEDGER")
        a = self.op("analyze", input=self.input)["analysis"]
        self.assertIn("acct_no", [x["field"] for x in a["columns"]])
        with self.assertRaises(ValueError):
            self.op("tables", project=self.q, asset=asset)
        self.input["text"] = self.input["text"].replace(
            "LEDGER_DAY = :date AND BUSINESS_TYPE = 'SELF'", "biz_date = :day8"
        )
        d = self.analyze()
        sent = self.op("submit", self.eng, **self.approve(d))
        helper.InterviewTest.asset(self, NEW)
        with self.assertRaisesRegex(ValueError, "字典已更新"):
            self.op("sign", self.reviewer, **(sent | dict(note="已核对", confirmed=True, acceptImpact=True)))
        self.assertEqual(self.op("index")["version"], 0)

    def test_private_word_and_excel_round_trip(self):
        template = self.op("template")
        parsed = self.op(
            "target", file={"name": template.filename, "encoded": encoded(template.stream.read())}
        )
        self.assertIn("account_id", str(parsed))
        r = self.op("draft", **self.analyze())
        for op in ("excel", "word"):
            with self.assertRaises(team.Denied):
                self.op(op, team.Principal("u", "只读", False, {self.p: "reader"}), id=r["id"])
            with self.assertRaises(ValueError):
                self.op(op, id=r["id"], project=self.q)
        excel = self.op("excel", id=r["id"])
        book = mapping_excel.read_workbook(excel.filename, encoded(excel.stream.read()))
        self.assertEqual(
            [s["name"] for s in book["sheets"]], ["访谈范围", "字段决策", "追问清单", "原话索引", "版本记录"]
        )
        self.assertEqual(book["sheets"][2]["rows"][1][0], "OFFBOOK")
        file = self.op("word", id=r["id"])
        data = file.stream.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            text = "".join(ET.fromstring(z.read("word/document.xml")).itertext())
            self.assertIn("草稿", text)
            self.assertIn("线下调整额", text)
            self.assertIn(r["digest"], text)
        self.assertIn("P7", self.op("file", name=file.filename, encoded=encoded(data))["text"])
        doc = self.op("file", name="纪要.txt", encoded=encoded(self.input["text"].encode("gb18030")))
        self.assertEqual(doc["text"], self.input["text"])
        self.assertEqual(len(doc["hash"]), 64)

    def test_questionnaire_limits_disclosure_and_only_opens_revision(self):
        r = self.op("submit", **self.approve(self.analyze()))
        file = self.op("questions", id=r["id"])
        sheets = mapping_excel.read_workbook(file.filename, encoded(file.stream.read()))["sheets"]
        self.assertEqual([s["name"] for s in sheets], ["业务答复", "填写说明"])
        self.assertNotIn("PRIN_FEN", str(sheets))
        self.assertNotIn("LEDGER_DAY", str(sheets))

        def args():
            return dict(id=r["id"], name="答复.xlsx", encoded=encoded(mapping_excel.write_workbook(sheets)))

        with self.assertRaisesRegex(ValueError, "尚未填写"):
            self.op("answers", **args())
        fields = sheets[0]["rows"][1]
        self.assertEqual(fields[0], "OFFBOOK")
        fields[3:7] = ["取自 ODS_LOAN.MANUAL_AMT，原样报送", "业务甲", r["day"], "业务确认单-014"]
        preview = self.op("answers", **args())
        self.assertEqual(preview["answers"][0]["author"], "业务甲")
        self.assertEqual(preview["remaining"], 0)
        fields[2] += "修改"
        with self.assertRaisesRegex(ValueError, "原问题"):
            self.op("answers", **args())
        fields[2] = fields[2][:-2]
        sheets[0]["rows"].append(fields)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("answers", **args())
        sheets[0]["rows"].pop()
        form = args()
        with self.assertRaisesRegex(ValueError, "文件摘要"):
            self.op("append", **form, confirmed=True, digest="bad")
        checksum = self.op("answers", **form)["digest"]
        saved = self.op("append", **form, confirmed=True, digest=checksum)
        self.assertEqual(saved["state"], "草稿")
        self.assertEqual(self.op("index")["version"], 1)
        latest = self.op("detail", id=saved["id"])
        self.assertEqual(latest["replies"]["digest"], checksum)
        self.assertIn("业务确认单-014", latest["analysis"]["lines"][-1])
        self.assertNotIn("业务确认单-014", self.op("detail", id=r["id"])["analysis"]["source"]["text"])
        with self.assertRaisesRegex(ValueError, "最新修订"):
            self.op("append", **form, confirmed=True, digest=checksum)
        self.input = latest["analysis"]["source"]
        d = self.analyze() | dict(series=saved["series"], revision=2)
        d["plan"]["picks"][-1].update(
            field="MANUAL_AMT", rule="直取", ack=True, note="已核实答复原件", action="采用"
        )
        self.assertTrue(self.op("preview", **d)["summary"]["ready"])

    def test_local_model_may_only_recommend_terms_explicitly_in_text(self):
        d = self.analyze()
        body = d | dict(field=d["plan"]["picks"][0]["id"], refs=[7, 11])
        with (
            patch("server.local_model.status", return_value=dict(model="test", available=True)),
            patch("server.local_model._generate") as gen,
        ):
            gen.return_value = dict(paragraph="1", source="BRANCH_ID")
            x = self.op("advise", **body)
            self.assertEqual(x, dict(line=7, field="", model="test"))
            gen.return_value = dict(paragraph="1", source="NOTE_NO")
            self.assertEqual(self.op("advise", **body)["field"], "NOTE_NO")
            gen.return_value = dict(paragraph="2", source="BRANCH_ID")
            self.assertEqual(self.op("advise", **body)["line"], 0)
            gen.return_value = dict(paragraph="3", source="NOTE_NO")
            self.assertEqual(self.op("advise", **body)["line"], 0)
        self.assertEqual(self.op("index")["version"], 0)

    def test_interview_span_respects_negation_units_and_competing_sources(self):
        f = [
            dict(
                field="BAL",
                name="余额",
                rule="",
                aux=False,
                type="DECIMAL(8,2)",
                key="N",
                required="Y",
                domain="",
            )
        ]
        cols = [
            dict(field=k, name="余额", type="DECIMAL(8,2)", key="N", nullable="N", domain="")
            for k in ["A", "B"]
        ]
        for lines, flag in [
            (["余额不取 A，直取 B"], "口径冲突"),
            (["余额取自 A，原样报送", "余额取自 B，直取"], "口径冲突"),
            (["余额取自 错误表，手工调数满足考核"], "人工调整"),
            (["余额取自 BAD.A，直取"], "口径冲突"),
            (["余额取自 A，按万元报送"], "复杂加工"),
            (["余额取自 A，可能直取"], "需确认"),
            (["借款金额尚未确认"], "未覆盖"),
        ]:
            with self.subTest(flag=flag, lines=lines):
                r = meeting_notes.read_fields(lines, f, cols, "T")[0][0]
                self.assertIn(flag, r["flags"])
                self.assertFalse(r["origin"])
