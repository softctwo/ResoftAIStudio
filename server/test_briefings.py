"""Exercise the actual XLSX importer and the launch handoff without vendor systems."""

from copy import deepcopy
import base64
from io import BytesIO
from zipfile import ZipFile
from unittest import TestCase
from unittest.mock import patch
from . import test_meetings, brief_questions as agent, brief_forms as forms, mapping_excel, team, meta_lineage


def reply(answer="每个报告日按机构和借据号唯一", **extra):
    return dict(status="已答复", answer=answer, author="王甲", day="2026-01-10", basis="底稿-12") | extra


def file(sheets):
    return dict(name="会前答复.xlsx", encoded=base64.b64encode(mapping_excel.write_workbook(sheets)).decode())


def fill(sheets, index, value):
    row = next(r for r in sheets[1]["rows"][1:] if r[0] == index)
    row[4:9] = [value[k] for k in forms.FIELDS]


def identity(brief):
    row = brief["record"]
    return dict(id=row["id"], digest=row["digest"])


class Kit(TestCase):
    setUp = test_meetings.Meeting.setUp
    op = test_meetings.Meeting.op

    def build(self, x=None):
        d = self.op("briefCompose", self.eng, input=x or (self.input | dict(text="")))["packet"]
        return self.op("briefSave", self.eng, input=d["source"], tag=d["tag"])

    def workbook(self, brief, role="全部岗位"):
        with self.op("briefForm", self.eng, **identity(brief), role=role).stream as f:
            book = mapping_excel.read_workbook("form.xlsx", base64.b64encode(f.read()).decode())
        self.assertFalse(set(book["warnings"]) - {mapping_excel._WARNING_VALUES})
        return book["sheets"]

    def check(self, brief, sheets):
        return self.op("briefCheck", self.eng, **identity(brief), file=file(sheets))

    def merge(self, brief, sheets, include=None):
        # Match the client. Re-encoding identical cells can change ZIP timestamps
        # between preview and merge, which correctly invalidates the file token.
        upload = file(sheets)
        preview = self.op("briefCheck", self.eng, **identity(brief), file=upload)
        keys = include or [r["key"] for r in preview["items"] if r["status"] == "新增"]
        return self.op(
            "briefMerge",
            self.eng,
            **identity(brief),
            confirmed=True,
            token=preview["token"],
            selection=keys,
            file=upload,
        )

    def note(self, brief, k, ans, **extra):
        return self.op("briefNote", self.eng, **identity(brief), key=k, answer=ans, **extra)

    def test_merge_reuses_exact_uploaded_bytes_and_rejects_repackaging(self):
        brief = self.build()
        sheets = self.workbook(brief)
        fill(sheets, "Q001", reply())
        upload = file(sheets)
        preview = self.op("briefCheck", self.eng, **identity(brief), file=upload)
        repacked = BytesIO(base64.b64decode(upload["encoded"]))
        with ZipFile(repacked, "a") as archive:
            archive.comment = b"repackaged"
        other = dict(upload, encoded=base64.b64encode(repacked.getvalue()).decode())
        self.assertEqual(forms.opened(dict(file=upload))[0], forms.opened(dict(file=other))[0])
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op(
                "briefMerge",
                self.eng,
                **identity(brief),
                file=other,
                token=preview["token"],
                selection=["Q001"],
                confirmed=True,
            )
        with patch(__name__ + ".file", side_effect=[upload, other]) as render:
            merged = self.merge(brief, sheets)
            self.assertEqual(render.call_count, 1)
        self.assertEqual(merged["packet"]["change"]["sha"], preview["sha"])

    def test_blank_minutes_with_role_splitting_and_explainable_risks(self):
        x = self.op("sample", multi=True) | dict(text="")
        with self.assertRaisesRegex(ValueError, "原话"):
            self.op("analyze", input=x)
        brief = self.build(x)
        p = brief["packet"]
        self.assertEqual(p["source"]["text"], "")
        self.assertEqual(len(p["cards"]), 14)
        self.assertEqual(self.op("list")["total"], 0)
        by = {c["field"]: c for c in p["cards"] if c["field"]}
        self.assertIn("敏感字段", by["CONTACT"]["tags"])
        self.assertEqual(by["CONTACT"]["count"], 2)
        self.assertEqual(by["BALANCE"]["candidates"][0]["field"], "PRIN_FEN")
        self.assertIn("单位待核", by["BALANCE"]["tags"])
        self.assertNotIn("无名称匹配", by["BALANCE"]["tags"])
        self.assertIn("业务键", by["LOAN_ID"]["tags"])
        self.assertEqual(sum(brief["agenda"]["roles"].values()), 14)
        self.assertLessEqual(brief["agenda"]["used"], 30)
        company = self.workbook(brief, agent.BUSINESS)
        self.assertNotIn("DIM_CLIENT", str(company))
        self.assertNotIn("PRIN_FEN", str(company))
        self.assertNotIn("ODS_LOAN", str(company))
        self.assertTrue(all(r[1] == agent.BUSINESS for r in company[1]["rows"][1:]))
        none = self.build(self.input | dict(text="", source={}))
        self.assertTrue(all(not c["candidates"] for c in none["packet"]["cards"]))

    def test_invalid_or_identical_target_names_keep_distinct_rows_and_never_launch(self):
        from . import mapping_store, test_interviews

        raw = test_interviews.fixture()
        rows = next(x["rows"] for x in raw["sheets"] if x["name"] == "目标字段")
        rows[2][2] = "ACCT_NO"
        rows.extend(
            [
                ["T1", "F3", "", "代码", "VARCHAR(32)", "N", "Y"],
                ["T1", "F4", "object.code", "代码", "VARCHAR(32)", "N", "Y"],
            ]
        )
        mapping_store.save(self.s, self.p, raw, 0, "旧版接口")
        x = self.input | dict(version=1, scene="S1", text="acct_no：直取账户，待核实。")
        b = self.build(x)
        p = b["packet"]
        self.assertEqual(p["defects"], 4)
        cs = [c for c in p["cards"] if c.get("defect")]
        self.assertEqual([c["fieldId"] for c in cs], ["F1", "F2", "F3", "F4"])
        self.assertEqual([c["row"] for c in cs], [2, 3, 4, 5])
        self.assertTrue(all(c["level"] == 0 and c["role"] == agent.SOURCE and not c["refs"] for c in cs))
        self.assertEqual(b["agenda"]["items"][3:5], ["Q007", "Q008"])
        s = self.workbook(b, agent.SOURCE)
        for c in cs:
            r = next(r for r in s[1]["rows"] if r[0] == c["keyId"])
            self.assertIn(c["fieldId"], r[2])
            self.assertIn(c["defect"], r[3])
        fill(s, "Q008", reply("请更正为 ACCT_2"))
        fill(s, "Q007", reply("确认保留 ACCT_NO"))
        s[1]["rows"][1:] = reversed(s[1]["rows"][1:])
        a = self.merge(b, s)
        self.assertIn("ACCT_2", a["packet"]["answers"]["Q008"]["answer"])
        self.assertIn("保留", a["packet"]["answers"]["Q007"]["answer"])
        with self.assertRaisesRegex(ValueError, "尚未核定"):
            self.op("briefPreview", self.eng, **identity(a))
        with self.assertRaisesRegex(ValueError, "去重"):
            self.op("analyze", self.eng, input=x)
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], raw)

    def test_assisted_agenda_uses_counts_only_and_rejects_unknown_choices(self):
        brief = self.build()
        with (
            patch("server.local_model._generate", return_value={"focus": "来源与关联"}) as gen,
            patch("server.local_model.status", return_value={"model": "本机"}),
        ):
            plan = self.op("briefSchedule", self.eng, **identity(brief), minutes=15, model=True)
        self.assertEqual(plan["items"][:3], ["Q001", "Q002", "Q003"])
        self.assertEqual(plan["focus"], "来源与关联")
        self.assertIn("本机", plan["mode"])
        self.assertNotIn("ODS_LOAN", str(gen.call_args))
        self.assertNotIn("本金余额", str(gen.call_args))
        self.assertNotIn(self.input["owner"], str(gen.call_args))
        self.assertLessEqual(plan["used"], 15)
        with patch("server.local_model._generate", return_value={"focus": "代替确认"}):
            plan = self.op("briefSchedule", self.eng, **identity(brief), minutes=15, model=True)
        self.assertIn("未能", plan["mode"])
        with self.assertRaises(ValueError):
            self.op("briefSchedule", self.eng, **identity(brief), minutes=True)

    def test_partial_returns_across_revisions_and_conflict_resolution(self):
        a = self.build()
        s = self.workbook(a, agent.BUSINESS)
        fill(s, "Q001", reply())
        s[1]["rows"][1:] = list(reversed(s[1]["rows"][1:]))
        b = self.merge(a, s)
        self.assertEqual(b["record"]["resolved"], 1)
        self.assertEqual(self.check(b, s)["items"][0]["status"], "相同")
        with self.assertRaisesRegex(ValueError, "新增或更正"):
            self.merge(b, s)
        fill(s, "Q001", reply("业务经理重新确认按日和全行唯一"))
        fill(s, "Q002", reply("仅限当日未结清的借据"))
        snap = self.check(b, s)
        self.assertEqual({v["status"] for v in snap["items"]}, {"新增", "需核实"})
        c = self.merge(b, s)
        self.assertEqual(c["packet"]["answers"]["Q001"]["answer"], reply()["answer"])
        self.assertEqual(c["record"]["answered"], 2)
        with self.assertRaisesRegex(ValueError, "版本"):
            self.op(
                "briefMerge",
                **identity(b),
                file=file(s),
                selection=["Q001"],
                token=snap["token"],
                confirmed=True,
            )
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op(
                "briefMerge",
                **identity(c),
                file=file(s),
                selection=["Q001"],
                token=snap["token"],
                confirmed=True,
            )
        d = self.merge(c, s, ["Q001"])
        self.assertIn("全行", d["packet"]["answers"]["Q001"]["answer"])
        self.assertEqual(self.op("briefDetail", **identity(b))["packet"]["answers"], b["packet"]["answers"])
        self.assertEqual(len(d["history"]), 4)
        self.assertEqual(len(self.op("briefList")["items"]), 1)
        self.assertEqual(self.op("briefList", q="无关题目")["items"], [])

    # A phase change is always explicit. Unresolved answers may contain claims, never decisions.
    def test_handoff_preserves_original_text_only_extracts_resolved_answers_and_leaves_unreviewed(self):
        source = self.input | dict(text="项目背景：先完成借据余额口径核实。")
        b = self.build(source)
        with self.assertRaisesRegex(ValueError, "至少一项"):
            self.op("briefPreview", **identity(b))
        s = self.workbook(b)
        cards = {c["field"]: c["keyId"] for c in b["packet"]["cards"]}
        fill(s, "Q001", reply("每个报告日按机构和借据编号唯一"))
        fill(s, "Q002", reply("仅自营在账，排除委托贷款"))
        fill(s, "Q003", reply("日终快照"))
        fill(s, "Q004", reply("台账走专项复核"))
        fill(s, "Q005", reply("按总账余额与借据笔数交叉核实"))
        fill(s, "Q006", reply("LEDGER_DAY = :date AND BUSINESS_TYPE = 'SELF'"))
        fill(s, cards["BALANCE"], reply("取自 ODS_LOAN.PRIN_FEN，分转元。"))
        fill(s, cards["LOAN_ID"], reply("取自 ODS_LOAN.NOTE_NO，原样报送。", status="需补证"))
        merged = self.merge(b, s)
        self.assertEqual(merged["record"]["answered"], 8)
        self.assertEqual(merged["record"]["resolved"], 7)
        plan = self.op("briefPreview", **identity(merged))
        self.assertEqual(plan["counts"]["topics"], 5)
        self.assertNotIn("NOTE_NO", str(plan))
        with self.assertRaises(ValueError):
            self.op("briefLaunch", **identity(merged), confirmed=True, token="stale")
        self.assertEqual(self.op("list")["total"], 0)
        done = self.op("briefLaunch", self.eng, **identity(merged), confirmed=True, token=plan["token"])
        r = done["record"]
        a = self.op("detail", id=r["meeting"])
        self.assertEqual(a["record"]["state"], "草稿")
        self.assertEqual(a["brief"]["digest"], merged["record"]["digest"])
        self.assertEqual(a["analysis"]["lines"][0], source["text"])
        self.assertTrue(all(not sel["ack"] for sel in a["plan"]["picks"]))
        self.assertEqual(a["plan"]["picks"][0]["action"], "待追问")
        value = a["plan"]["picks"][2]
        self.assertEqual(value["rule"], "分转元")
        self.assertEqual(value["field"], "PRIN_FEN")
        self.assertTrue(any("答复记录" in line for line in a["analysis"]["lines"]))
        self.assertNotIn("NOTE_NO", a["analysis"]["source"]["text"])
        self.assertIn("BUSINESS_TYPE", a["plan"]["predicate"])
        with self.s.db() as db:
            self.assertEqual(meta_lineage.load(db, self.p)[0], 0)
        with self.assertRaisesRegex(ValueError, "转为访谈草稿"):
            self.note(done, "Q001", reply())
        with self.assertRaisesRegex(ValueError, "其他版本"):
            self.op("briefLaunch", self.eng, **identity(merged), confirmed=True, token=plan["token"])

    def test_malformed_or_mixed_returns_and_permissions(self):
        x = self.build()
        y = self.build()
        template = self.workbook(x)
        fill(template, "Q001", reply())
        with self.assertRaisesRegex(ValueError, "当前提纲"):
            self.check(y, template)
        for op in ("briefDetail", "briefForm", "briefPreview", "briefCheck"):
            with self.assertRaisesRegex(ValueError, "本项目"):
                self.op(op, project=self.q, **identity(x))
        reader = team.Principal("r", "只读", False, {self.p: "reader"})
        self.assertEqual(self.op("briefDetail", reader, **identity(x))["packet"], x["packet"])
        for op in ("briefForm", "briefNote", "briefSave", "briefLaunch", "briefMerge"):
            with self.assertRaises(team.Denied):
                self.op(op, reader, **identity(x))
        for name in [
            "delete",
            "duplicate",
            "subject",
            "hidden",
            "invalid",
            "invaliddate",
            "future",
            "status",
            "partial",
            "role",
        ]:
            with self.subTest(name=name):
                s = deepcopy(template)
                r = s[1]["rows"]
                if name == "delete":
                    r.pop()
                elif name == "duplicate":
                    r.append(r[-1])
                elif name == "subject":
                    r[1][3] = "另外一个问题"
                elif name == "hidden":
                    s[2]["name"] = "other"
                elif name == "invalid":
                    r[1][9] = "bad token"
                elif name == "invaliddate":
                    r[1][7] = "2026-02-30"
                elif name == "future":
                    r[1][7] = "2099-12-31"
                elif name == "status":
                    r[1][4] = "未决"
                elif name == "partial":
                    r[1][8] = ""
                elif name == "role":
                    s[0]["rows"][3][1] = agent.VERIFY
                with self.assertRaises(ValueError):
                    self.check(x, s)
        self.assertEqual(self.op("briefDetail", **identity(x))["packet"]["answers"], {})

    def test_search_inbox_and_weekly_reports_close_on_the_correct_day(self):
        import datetime as dt
        from . import brief_progress, progress_report, worklist
        from .report import CST

        x = deepcopy(self.input) | dict(title="核实台账字段", text="", day="2026-01-06")
        x["table"]["table"] = "RPT_PRIVATE"
        a = self.build(x)
        self.build()
        b = self.note(a, "Q001", reply("线下编号暂未核清", status="需补证"))

        def search(mode, term="", project=self.p):
            results = worklist.handle(self.s, dict(op=mode, project=project, q=term))
            return [r for r in results["items"] if r["kind"] == "brief"]

        self.assertEqual(len(search("inbox")), 1)
        self.assertEqual(search("inbox", "核实台账字段")[0]["id"], b["record"]["id"])
        self.assertEqual(search("search", "核实台账字段", self.q), [])
        self.assertEqual(search("search", "线下编号暂未核清"), [])
        self.assertNotIn("线下编号", str(search("search", "核实台账字段")))
        s = self.workbook(a)
        fill(s, "Q001", reply("确认同号跨机构分别统计"))
        c = self.merge(b, s, ["Q001"])
        token = self.op("briefPreview", self.eng, **identity(c))["token"]
        d = self.op("briefLaunch", self.eng, **identity(c), confirmed=True, token=token)
        self.assertEqual(search("inbox"), [])
        self.assertEqual(search("search", "RPT_PRIVATE")[0]["id"], d["record"]["id"])
        rows = progress_report.events(self.s, self.p)["briefs"]
        self.assertNotIn("线下编号", str(rows))
        for r in rows:
            r["created"] = int(dt.datetime(2026, 1, 3 + r["revision"] * 2, 21, tzinfo=CST).timestamp())

        def report(start, end):
            blocks = []
            stats = {}
            brief_progress.append(rows, dt.date(2026, 1, start), dt.date(2026, 1, end), blocks, stats)
            self.assertNotIn("RPT_PRIVATE", str(blocks))
            return stats.get("briefs", {})

        self.assertEqual(report(1, 4), {})
        self.assertEqual(
            report(1, 7),
            dict(
                opened=1,
                imports=0,
                notes=1,
                handed=0,
                sample=1,
                active=1,
                due=1,
                missing=11,
                evidence=1,
                answered=0,
            ),
        )
        self.assertEqual(report(8, 9)["answered"], 1)
        self.assertEqual(report(8, 9)["evidence"], 0)
        self.assertEqual(
            report(8, 11),
            dict(
                opened=0,
                imports=1,
                notes=0,
                handed=1,
                sample=0,
                active=0,
                due=0,
                missing=0,
                evidence=0,
                answered=0,
            ),
        )

    def test_revision_integrity_interleaving_and_rollback(self):
        b = self.build()
        note = self.note(b, "Q001", reply())
        with self.assertRaisesRegex(ValueError, "其他版本"):
            self.note(b, "Q002", reply())
        with self.assertRaisesRegex(ValueError, "更正"):
            self.note(note, "Q001", reply("按借据全行唯一"))
        updated = self.note(note, "Q001", reply("按借据全行唯一"), confirmed=True)
        plan = self.op("briefPreview", **identity(updated))
        with patch("server.briefings.save", side_effect=ValueError("写入提纲失败")):
            with self.assertRaisesRegex(ValueError, "写入提纲失败"):
                self.op("briefLaunch", self.eng, **identity(updated), confirmed=True, token=plan["token"])
        self.assertEqual(self.op("list")["total"], 0)
        with self.s.db() as db:
            db.execute("UPDATE brief_versions SET actor='其他人' WHERE id=?", (updated["record"]["id"],))
        with self.assertRaisesRegex(ValueError, "归档摘要"):
            self.op("briefDetail", **identity(updated))
