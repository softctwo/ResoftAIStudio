"""Revision-safe continuation of genuine saved interview choices."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from . import (
    etl_design,
    meeting_bridge,
    meetings,
    mapping_store,
    team,
    test_meetings as mt,
    test_brief_examples as ex,
    test_meeting_trials as trials,
    test_briefings as kit,
)


def extra():
    raw = ex.fixture()
    raw["sheets"][6]["rows"] = raw["sheets"][6]["rows"][:1]
    return raw


class Bridge(TestCase):
    setUp = mt.Meeting.setUp
    op = mt.Meeting.op
    complete = mt.Meeting.complete
    approve = mt.Meeting.approve
    analyze = mt.Meeting.analyze
    inspect = trials.Verification.inspect
    run_case = trials.Verification.run_case
    build = kit.Kit.build
    note = kit.Kit.note

    def plan(self, base=0, **kw):
        return self.op("bridgePlan", self.eng, version=base, demo=True, **kw)

    def args(self, p, **kw):
        return (
            dict(
                token=p["token"],
                version=p["before"],
                demo=p["demo"],
                q=p["q"],
                offset=p["offset"],
                confirmed=True,
                ids=[r["id"] for r in p["items"] if not r["hold"]],
                note="核对两版字段及来源",
            )
            | kw
        )

    def test_new_table_moved_rows_and_keep_only_exact_checked_fields_with_explicit_ack(self):
        d = self.complete()
        d["plan"]["picks"][1]["ack"] = False
        first = self.op("draft", self.eng, **d)
        self.assertFalse(self.op("bridgeIndex", self.eng)["groups"])
        raw = extra()
        mapping_store.save(self.s, self.p, raw, 0, "新增自营和代理场景")
        self.assertEqual(self.op("bridgeIndex", self.eng)["groups"][0]["total"], 1)
        p = self.plan()
        row = p["items"][0]
        self.assertEqual((row["copied"], row["shifts"]), (5, 6))
        args = self.args(p, retain=True)
        with self.assertRaisesRegex(ValueError, "另行"):
            self.op("bridgeSave", self.eng, **args)
        saved = self.op("bridgeSave", self.eng, **args, acceptChecked=True)
        new = self.op("detail", self.eng, id=saved["items"][0]["row"]["id"])
        self.assertEqual(new["record"]["series"], first["series"])
        self.assertEqual(new["record"]["base"], 1)
        self.assertEqual(new["record"]["state"], "草稿")
        self.assertEqual(new["plan"], d["plan"])
        self.assertEqual(new["bridge"]["kept"], 5)
        self.assertEqual(new["latestBridge"]["actor"], self.eng.name)
        self.assertEqual(
            new["analysis"]["stamp"], self.op("analyze", input=new["analysis"]["source"])["analysis"]["stamp"]
        )
        self.assertNotEqual(d["stamp"], new["analysis"]["stamp"])
        self.assertEqual(self.op("detail", id=first["id"])["plan"], d["plan"])
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], raw)
        self.assertFalse(self.plan()["items"])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("bridgeSave", self.eng, **args, acceptChecked=True)
        for kind in ["word", "excel"]:
            with self.op(kind, self.eng, id=new["record"]["id"]).stream as f, ZipFile(f) as z:
                txt = z.read("word/document.xml" if kind == "word" else "xl/worksheets/sheet1.xml").decode()
                self.assertIn("沿用 5 个", txt)
                self.assertIn(row["scope"], txt)

    def test_changed_scene_is_held_single_unchanged_scene_retains_original_brief(self):
        raw = extra()
        mapping_store.save(self.s, self.p, raw, 0, "首次")
        source = {}
        for scene in ["S4", "S5"]:
            b = self.build(self.input | dict(scene=scene, version=1, title="合成练习 · " + scene, text=""))
            x = self.note(b, "Q001", kit.reply(), confirmed=True)
            p = self.op("briefPreview", self.eng, **kit.identity(x))
            saved = self.op("briefLaunch", self.eng, **kit.identity(x), token=p["token"], confirmed=True)
            source[saved["record"]["meeting"]] = x["record"]["id"]
        for s in raw["sheets"][2]["rows"]:
            if s[0] == "S5":
                s[2] += " · 统计范围调整"
        mapping_store.save(self.s, self.p, raw, 1, "只修改 S5 范围")
        p = self.plan(1)
        self.assertEqual(len(p["items"]), 2)
        held = next(v for v in p["items"] if v["hold"])
        self.assertIn("场景", held["hold"])
        self.assertIn("S5", held["title"])
        with self.assertRaisesRegex(ValueError, "本页"):
            self.op("bridgeSave", self.eng, **self.args(p, ids=list(source)))
        result = self.op("bridgeSave", self.eng, **self.args(p))
        self.assertEqual(len(result["items"]), 1)
        r = result["items"][0]["row"]
        self.assertIn("S4", r["title"])
        d = self.op("detail", self.eng, id=r["id"])
        self.assertEqual(d["sourceBrief"]["id"], source[d["bridge"]["fromId"]])
        self.assertEqual(self.plan(1)["total"], 1)
        self.assertTrue(all(not p["ack"] for p in d["plan"]["picks"]))

    def test_customer_dictionary_change_is_not_hidden_by_unrelated_commit(self):
        a = mt.helper.InterviewTest.asset(self)
        self.input["source"] = dict(asset=a, table="T_LEDGER")
        draft = self.op("draft", self.eng, **self.analyze())
        mapping_store.save(self.s, self.p, extra(), 0, "其他接口")
        before = self.plan()
        self.assertFalse(before["items"][0]["hold"])
        mt.helper.InterviewTest.asset(self, mt.NEW)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("bridgeSave", self.eng, **self.args(before))
        self.assertIn("字典", self.plan()["items"][0]["hold"])
        self.assertEqual(self.op("detail", id=draft["id"])["record"]["base"], 0)

    def test_project_team_stale_and_all_or_nothing(self):
        d = self.complete()
        self.op("draft", self.eng, **d)
        self.op("draft", self.eng, **self.analyze())
        mapping_store.save(self.s, self.p, extra(), 0, "其他接口")
        p = self.plan()
        args = self.args(p)
        self.assertEqual(len(args["ids"]), 2)
        different = team.Principal("z", "其他实施", False, {self.p: "engineer"})
        self.assertFalse(self.op("bridgeIndex", different)["groups"])
        with self.assertRaises(ValueError):
            self.op("bridgeSave", different, **args)
        with self.assertRaises(team.Denied):
            self.op("bridgeSave", self.eng, **(args | dict(project=self.q)))
        for bad in [
            dict(ids=[]),
            dict(ids=args["ids"] * 2),
            dict(offset=3),
            dict(demo=False),
            dict(note=""),
            dict(token="?"),
            dict(confirmed=False),
        ]:
            with self.assertRaises(ValueError):
                self.op("bridgeSave", self.eng, **(args | bad))
        real = meetings.save

        def fail(*a, **kw):
            if a[3] == p["items"][1]["series"]:
                raise ValueError("模拟最后一份失败")
            return real(*a, **kw)

        with patch.object(meetings, "save", side_effect=fail), self.assertRaisesRegex(ValueError, "最后一份"):
            self.op("bridgeSave", self.eng, **args)
        self.assertEqual(p, self.plan())
        with patch.object(meeting_bridge, "PAGE", 1):
            self.assertNotEqual(self.plan()["items"][0]["id"], self.plan(offset=1)["items"][0]["id"])
        mapping_store.save(self.s, self.p, extra(), 1, "工作簿第三人更新")
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("bridgeSave", self.eng, **args)

    def test_passing_trial_is_not_reused_on_a_new_version(self):
        d = self.complete()
        sample = self.run_case(d)
        self.assertEqual(sample["header"]["state"], "通过")
        raw = extra()
        mapping_store.save(self.s, self.p, raw, 0, "新增其他场景")
        p = self.plan()
        self.assertEqual(p["items"][0]["trial"], sample["header"]["id"])
        saved = self.op("bridgeSave", self.eng, **self.args(p, retain=True, acceptChecked=True))
        r = saved["items"][0]["row"]
        v = self.op("detail", self.eng, id=r["id"])
        self.assertFalse(v["trial"]["current"])
        current = dict(
            revision=r["revision"],
            series=r["series"],
            stamp=v["analysis"]["stamp"],
            plan=v["plan"],
            input=v["analysis"]["source"],
            note="确认独立核实后的新版本",
        )
        check = self.op("preview", self.eng, **current)
        self.assertFalse(check["trial"]["current"])
        with self.assertRaisesRegex(ValueError, "重新验算"):
            self.op("submit", self.eng, **self.approve(current))
        self.assertEqual(mapping_store.load(self.s, self.p)["book"], raw)

    # Two engineers prepare independent products against an initially blank workbook.
    def test_separate_approved_product_retained_when_second_product_retested_and_signed(self):
        other = deepcopy(self.input)
        other["table"].update(table="RPT_SECOND", label="第二类贷款明细")
        other["source"]["table"] = "ODS_OTHER"
        other["title"] = "第二产品 · 合成练习"
        other["text"] = other["text"].replace("ODS_LOAN", "ODS_OTHER")
        b = self.complete()
        prior = self.run_case(b)
        self.input = other
        with patch.object(mt, "FOLLOW", mt.FOLLOW.replace("ODS_LOAN", "ODS_OTHER")):
            a = self.complete()
        colleague = team.Principal("u", "另一名实施", False, {self.p: "engineer"})

        def sign(user, d):
            submitted = self.op("submit", user, **self.approve(d))
            return self.op(
                "sign",
                self.reviewer,
                **(submitted | dict(note="按各产品业务确认单复核", acceptImpact=True, confirmed=True)),
            )

        self.assertEqual(sign(colleague, a)["version"], 1)
        p = self.plan()
        self.assertEqual(len(p["items"]), 1)
        self.assertFalse(p["items"][0]["hold"])
        s = self.op("bridgeSave", self.eng, **self.args(p, retain=True, acceptChecked=True))
        r = s["items"][0]["row"]
        d = self.op("detail", self.eng, id=r["id"])
        x = dict(
            series=r["series"],
            revision=r["revision"],
            input=d["analysis"]["source"],
            stamp=d["analysis"]["stamp"],
            plan=d["plan"],
            note="已另行核对本场业务结论",
        )
        new = self.run_case(x)
        self.assertEqual(new["header"]["state"], "通过")
        self.assertNotEqual(new["header"]["id"], prior["header"]["id"])
        self.assertEqual(sign(self.eng, x)["version"], 2)
        result = etl_design.Workbook(mapping_store.load(self.s, self.p)["book"], 2, "2026-11-30")
        self.assertEqual([v[1] for v in result.tables.values()], ["RPT_SECOND", "RPT_LOAN_TRACE"])
        self.assertEqual(len(result.scenes), 2)
        self.assertTrue(all(result.scene(k).info["ready"] for k in result.scenes))
