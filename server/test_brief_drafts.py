"""Multi-outline preflight, wrong-row checks and atomic interview drafts."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import brief_drafts, briefings, mapping_store, team
from . import test_brief_dispatch as dispatch, test_briefings as kit, test_brief_carry as carry


class Handoff(TestCase):
    setUp = kit.Kit.setUp
    op = kit.Kit.op
    build = kit.Kit.build
    note = kit.Kit.note
    workbook = kit.Kit.workbook
    merge = kit.Kit.merge
    check = kit.Kit.check

    def plan(self, **kw):
        return self.op("briefDraftPlan", self.eng, demo=True, **kw)

    def args(self, p, **kw):
        return (
            dict(
                demo=True,
                confirmed=True,
                token=p["token"],
                note="核实会中答复和后续补证",
                ids=[r["id"] for r in p["items"]],
                acceptOpen=True,
            )
            | kw
        )

    def test_same_reply_copied_to_identifiers_and_amount_only_amount_has_compatible_units(self):
        b = self.build()
        x = self.workbook(b)
        for k in ["Q007", "Q008", "Q009"]:
            kit.fill(x, k, kit.reply("取自 ODS_LOAN.PRIN_FEN，按分转元"))
        kit.fill(x, "Q010", kit.reply("未核版本的币种不能采信", status="需补证"))
        b = self.merge(b, x)
        v = self.plan()
        self.assertEqual(v["items"][0]["counts"]["misplaced"], 2)
        args = self.args(v)
        detail = self.op("briefDraftRows", self.eng, id=b["record"]["id"], **args)
        self.assertEqual([r["state"] for r in detail["rows"][:3]], ["待追问", "待追问", "候选待核"])
        self.assertEqual([r["line"] for r in detail["rows"][:4]], [2, 4, 6, 0])
        self.assertNotIn("未核版本的币种", str(detail))
        self.assertIn("BALANCE", detail["rows"][1]["note"])
        self.assertEqual(detail["rows"][2]["column"], "PRIN_FEN")
        self.assertEqual(detail["rows"][2]["rule"], "分转元")
        self.assertEqual(detail["counts"]["grounded"], 1)
        self.assertEqual(detail["counts"]["pending"], 9)
        with self.op("briefDraftSheet", self.eng, **args).stream as f:
            sheets = dispatch.opened(f.read())
        self.assertEqual([s["name"] for s in sheets], ["使用说明", "场次清单", "逐题答复", "字段取数核实"])
        self.assertEqual(len(sheets[2]["rows"]), 13)
        self.assertNotIn("未核版本的币种", str(sheets))
        self.assertIn("取自 ODS_LOAN.PRIN_FEN", str(sheets))
        self.assertEqual(sheets[3]["rows"][2][8], "核实")
        self.assertEqual(self.op("list")["total"], 0)
        r = self.op("briefDraftSave", self.eng, **args)
        out = self.op("detail", self.eng, id=r["items"][0]["id"])
        self.assertEqual(out["brief"]["batch"], r["batch"])
        self.assertTrue(all(not f["ack"] for f in out["plan"]["picks"]))
        self.assertNotIn("未核版本的币种", str(out["analysis"]))
        self.assertEqual(out["record"]["state"], "草稿")
        self.assertFalse(self.plan()["items"])
        self.assertIsNone(mapping_store.load(self.s, self.p)["book"])

    def test_swapped_sources_dictionary_disagreement_and_valid_shared_usage(self):
        data = self.input | dict(
            text="机构号取自 ODS_LOAN.NOTE_NO，原样报送。\n借据编号取自 BRANCH_ID，直取。"
        )
        v = self.op("analyze", self.eng, input=data)
        self.assertTrue(all("错位" in p["note"] for p in v["plan"]["picks"][:2]))
        scope = dict(input=data, stamp=v["analysis"]["stamp"], series=v["series"], revision=0, plan=v["plan"])
        detail = self.op("fieldReview", self.eng, **scope)
        fields = detail["entries"]
        self.assertEqual(sum("答复错位" in f["topics"] for f in fields), 2)
        # Different target labels and repeated source column alone do not prove displacement.
        changed = deepcopy(data)
        changed["table"]["fields"][1][1] = "原业务唯一标识"
        changed["text"] = "借据编号取自 NOTE_NO，直取。\n原业务唯一标识取自 NOTE_NO，直取。"
        ok = self.op("analyze", self.eng, input=changed)
        self.assertFalse(any("错位" in p["note"] for p in ok["plan"]["picks"]))

    def test_only_full_outline_selectable_without_deferred_ack_and_other_evidence_separate(self):
        b = self.build()
        x = self.workbook(b)
        for row in x[1]["rows"][1:]:
            kit.fill(x, row[0], kit.reply("已核实，参照现场讨论记录分项整理"))
        full = self.merge(b, x)
        x = self.build(self.input | dict(title="演练旧原话"))
        x = self.note(x, "Q001", kit.reply(), confirmed=True)
        self.build()
        v = self.plan()
        self.assertEqual(v["total"], 2)
        self.assertEqual(v["scope"]["1"]["empty"], 1)
        self.assertEqual(self.plan(mode="full")["total"], 1)
        self.assertEqual(self.plan(mode="open")["items"][0]["id"], x["record"]["id"])
        self.assertTrue(self.plan(q="旧原话")["items"][0]["counts"]["other"])
        self.assertEqual(self.op("briefDraftPlan", self.eng)["items"], [])
        with self.assertRaisesRegex(ValueError, "另行确认"):
            self.op("briefDraftSave", self.eng, **self.args(v, acceptOpen=False))
        saved = self.op(
            "briefDraftSave", self.eng, **self.args(v, acceptOpen=False, ids=[full["record"]["id"]])
        )
        self.assertEqual(len(saved["items"]), 1)
        self.assertEqual(saved["items"][0]["pending"], 0)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("briefDraftSave", self.eng, **self.args(v))
        self.assertEqual(self.plan()["total"], 1)

    def test_atomic_write_stale_and_roles(self):
        b = self.note(self.build(), "Q001", kit.reply(), confirmed=True)
        self.note(self.build(), "Q002", kit.reply("只纳入在账业务"), confirmed=True)
        v = self.plan()
        args = self.args(v)
        for bad in [
            dict(ids=[]),
            dict(ids=["?"]),
            dict(ids=[b["record"]["id"]] * 2),
            dict(token=""),
            dict(project=self.q),
            dict(confirmed=False),
            dict(note=""),
            dict(offset=1),
        ]:
            with self.assertRaises((ValueError, team.Denied)):
                self.op("briefDraftSave", self.eng, **(args | bad))
        guest = team.Principal("other", "只读", False, {self.p: "viewer"})
        for op in ("briefDraftPlan", "briefDraftSave", "briefDraftSheet"):
            with self.assertRaises(team.Denied):
                self.op(op, guest, **args)
        original = briefings.save

        def fail(*a, **kw):
            if a[6]["id"] == args["ids"][1]:
                raise ValueError("模拟最后一场入库失败")
            return original(*a, **kw)

        with patch.object(briefings, "save", side_effect=fail), self.assertRaisesRegex(ValueError, "最后"):
            self.op("briefDraftSave", self.eng, **args)
        self.assertEqual(self.op("list")["total"], 0)
        self.assertEqual(self.plan(), v)
        self.note(b, "Q002", kit.reply("只纳入已签收的业务"), confirmed=True)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("briefDraftSave", self.eng, **args)
        with patch.object(brief_drafts, "PAGE", 1):
            self.assertEqual(len(self.plan()["items"]), 1)
            self.assertNotEqual(self.plan()["items"][0]["id"], self.plan(offset=1)["items"][0]["id"])


class SurveyDraft(TestCase):
    def test_same_as_single_packet_no_cross_scene_borrowing_or_workbook_edits(self):
        t = carry.Carry()
        t.setUp()
        self.addCleanup(t.doCleanups)
        issue = t.issue(t.batch())
        form = dispatch.opened(t.export(issue))
        for i in (1, 2):
            dispatch.fill(form, f"S00{i}-Q008", kit.reply(f"按本场的第{i}套业务口径独立核实"))
        files = [kit.file(form)]
        t.accept(files, t.check(files))
        p = t.op("briefDraftPlan", t.eng)
        self.assertEqual(len(p["items"]), 2)
        ids = []
        for v in p["items"]:
            self.assertFalse(v["hold"])
            self.assertEqual(v["source"], "")
            self.assertEqual(v["counts"]["pending"], v["total"] - 1)
            ident = dict(id=v["id"], digest=v["digest"])
            direct = t.op("briefPreview", t.eng, **ident)
            self.assertEqual(direct["token"], v["stamp"])
            ids.append(v["id"])
        args = dict(confirmed=True, note="转会中核定", acceptOpen=True, token=p["token"], ids=ids)
        saved = t.op("briefDraftSave", t.eng, **args)
        self.assertEqual(len(saved["items"]), 2)
        self.assertNotEqual(*[r["id"] for r in saved["items"]])
        lines = []
        for item in saved["items"]:
            data = t.op("detail", t.eng, id=item["id"])
            self.assertEqual(data["brief"]["id"], item["origin"])
            self.assertEqual(data["record"]["revision"], 1)
            self.assertEqual(data["record"]["actor"], t.eng.name)
            lines.append(data["analysis"]["lines"][-1])
        self.assertNotEqual(*lines)
        self.assertEqual(mapping_store.load(t.s, t.p)["book"], t.raw)
        self.assertEqual(t.op("briefDraftPlan", t.eng)["total"], 0)
