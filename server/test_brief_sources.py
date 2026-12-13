"""Answer-backed source choices and exact dictionary snapshots for unbound outlines."""

import io
from unittest import TestCase
from zipfile import ZipFile

from . import customer, mapping_store, materials, brief_sources, test_brief_drafts as drafts
from . import test_brief_dispatch as dispatch, test_briefings as kit
from .test_customer import BIND

META = """table,field,type,name,nullable,pk
ODS_LOAN,NOTE_NO,VARCHAR(24),借据编号,N,Y
ODS_LOAN,PRIN_FEN,NUMBER(15),本金余额,N,N
ODS_LOAN,CURRENCY,CHAR(3),币种,N,N
ODS_OTHER,PRIN_FEN,NUMBER(18),另一来源余额,Y,N
DW.SNAPSHOT,PRIN_FEN,NUMBER(15),本金余额,N,N
"""


class Sources(TestCase):
    setUp = drafts.Handoff.setUp
    op = drafts.Handoff.op
    build = drafts.Handoff.build
    note = drafts.Handoff.note
    workbook = drafts.Handoff.workbook
    merge = drafts.Handoff.merge
    check = drafts.Handoff.check
    plan = drafts.Handoff.plan
    args = drafts.Handoff.args

    def asset(self, system="信贷", data=META, project=None):
        raw = data.encode()
        project = project or self.p
        material = materials.store(self.s, project, "系统.csv", len(raw), io.BytesIO(raw))
        opts = dict(
            project=project,
            system=system,
            source=dict(id=material["id"]),
            columns=BIND,
            actor="数据组",
            confirmed=True,
            acceptRemoved=True,
        )
        r = customer.handle(self.s, opts | dict(op="preview"))
        return customer.handle(self.s, opts | dict(op="save", token=r["token"], parent=r["parent"]))["id"]

    def answers(
        self, answer="取自 ODS_LOAN.PRIN_FEN，分转元。", rows=None, title="合成练习 · 答复反查", source=None
    ):
        b = self.build(self.input | dict(source=source or {}, text="", title=title))
        x = self.workbook(b)
        for key, value in (rows or {"Q009": answer}).items():
            kit.fill(x, key, kit.reply(value) if isinstance(value, str) else value)
        return self.merge(b, x)["record"]["id"]

    def choose(self, n=0):
        r = self.plan()["items"][n]
        return {r["id"]: r["lookup"]["options"][0]["token"]}

    def test_save_and_export_after_independent_binding_no_implicit_source_or_checks(self):
        self.asset(project=self.q)
        i = self.answers(
            rows={
                "Q007": "取自 ODS_LOAN.NOTE_NO，直取。",
                "Q009": "取自 ODS_LOAN.PRIN_FEN，分转元。",
                "Q010": kit.reply("需补证 ODS_OTHER.PRIN_FEN", status="需补证"),
            }
        )
        old = self.plan()["items"][0]
        self.assertIn("尚无", old["lookup"]["notice"])
        self.assertFalse(old["source"])
        asset = self.asset()
        r = self.plan()["items"][0]
        self.assertFalse(r["source"])
        self.assertEqual(r["lookup"]["total"], 2)
        self.assertEqual(len(r["lookup"]["options"]), 1)
        a = r["lookup"]["options"][0]
        self.assertEqual(a["asset"], asset)
        self.assertTrue(a["single"], a)
        selections = {i: a["token"]}
        v = self.plan(bindings=selections)
        item = v["items"][0]
        self.assertEqual(
            (item["source"], item["counts"]["grounded"], item["lookup"]["before"]["grounded"]),
            ("ODS_LOAN", 2, 0),
        )
        args = self.args(v, bindings=selections)
        evidence = self.op("briefDraftRows", self.eng, id=i, **args)
        self.assertEqual([e["line"] for e in evidence["evidence"]], [2, 3])
        self.assertEqual(evidence["rows"][2]["rule"], "分转元")
        self.assertEqual(evidence["rows"][2]["before"], "待追问")
        self.assertNotIn("ODS_OTHER", str(evidence))
        with self.op("briefDraftSheet", self.eng, **args).stream as f:
            sheets = dispatch.opened(f.read())
        self.assertEqual(sheets[-1]["name"], "答复对源")
        self.assertEqual(sheets[-1]["rows"][-1][-1], a["digest"])
        self.assertIn("拟用主表", str(sheets[-1]))
        self.assertNotIn("ODS_OTHER", str(sheets))
        self.assertEqual(self.op("list")["total"], 0)
        with self.assertRaisesRegex(ValueError, "另行确认"):
            self.op("briefDraftSave", self.eng, **args)
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.op("briefDraftSave", self.eng, **(args | dict(bindings={}, acceptSources=True)))
        result = self.op("briefDraftSave", self.eng, **args, acceptSources=True)
        doc = result["items"][0]["id"]
        record = self.op("detail", self.eng, id=doc)
        self.assertEqual(record["analysis"]["origin"]["id"], asset)
        self.assertEqual(record["sourceBrief"]["binding"]["digest"], a["digest"])
        self.assertEqual(record["sourceBrief"]["binding"]["after"], 2)
        self.assertFalse(any(x["ack"] for x in record["plan"]["picks"]))
        self.assertFalse(mapping_store.load(self.s, self.p)["book"])
        with self.op("word", self.eng, id=doc).stream as raw, ZipFile(raw) as z:
            body = z.read("word/document.xml").decode()
            self.assertIn("起草时对源", body)
            self.assertIn(a["digest"], body)

    def test_different_systems_multiple_tables_and_schema_require_human_choice(self):
        self.asset()
        self.asset("总账", data=META.split("ODS_OTHER")[0])
        self.answers(
            rows={
                "Q007": "取自 ODS_LOAN.NOTE_NO，直取。",
                "Q008": "取自 OLD.MISSING，直取。",
                "Q009": "来源 [dw] . [snapshot] . [prin_fen]，按分转元。",
                "Q010": "例如 ODS_OTHER.PRIN_FEN，直取。",
            }
        )
        r = self.plan()["items"][0]
        info = r["lookup"]
        self.assertEqual((info["total"], info["missed"], info["ambiguous"], info["guarded"]), (4, 1, 1, 1))
        self.assertEqual(len(info["options"]), 4)
        self.assertFalse(any(x["single"] for x in info["options"]))
        table = next(x for x in info["options"] if x["table"] == "DW.SNAPSHOT")
        choices = {r["id"]: table["token"]}
        p = self.plan(bindings=choices)
        details = self.op("briefDraftRows", self.eng, id=r["id"], **self.args(p, bindings=choices))
        self.assertEqual(details["rows"][2]["column"], "PRIN_FEN")
        self.assertEqual(details["rows"][2]["state"], "候选待核")
        for idx in (0, 1, 3):
            self.assertEqual(details["rows"][idx]["state"], "待追问")
        self.assertEqual(len(details["evidence"]), 5)

    def test_stale_untrusted_duplicate_and_removed_addresses(self):
        self.asset()
        i = self.answers()
        choices = self.choose()
        p = self.plan(bindings=choices)
        args = self.args(p, bindings=choices, acceptSources=True)
        for injected in [[], {i: 1}, {i: "?"}, {i: "f" * 64}, {"other": choices[i]}]:
            with self.assertRaises(ValueError):
                self.plan(bindings=injected)
        self.asset("另一个系统")
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.op("briefDraftSave", self.eng, **args)
        self.assertEqual(self.op("list")["total"], 0)
        for system in ["另一个系统", "信贷"]:
            self.asset(system, data=META.replace("ODS_LOAN,PRIN_FEN", "ODS_LOAN,NEW_FEN"))
        v = self.plan()["items"][0]["lookup"]
        self.assertEqual(v["missed"], 1)
        self.assertFalse(v["options"])

    def test_only_answered_physical_addresses_and_frozen_source_protected(self):
        self.asset()
        self.answers(
            rows={
                "Q001": "ODS_LOAN.NOTE_NO 随借据逐笔采集",
                "Q009": "余额取自 PRIN_FEN，分转元",
                "Q010": kit.reply("来自 ODS_LOAN.CURRENCY，直取", status="需补证"),
            }
        )
        self.assertEqual(self.plan()["items"][0]["lookup"]["total"], 0)
        self.answers(source=self.input["source"])
        first = self.plan()["items"][0]
        self.assertNotIn("lookup", first)
        with self.assertRaisesRegex(ValueError, "不可通过整理覆盖"):
            self.plan(bindings={first["id"]: "0" * 64})

    def test_no_field_should_be_accepted_from_a_retired_example_or_a_different_qualified_table(self):
        for txt in [
            "取自 ODS_OTHER . PRIN_FEN，分转元",
            "取自 [ODS_OTHER] . [PRIN_FEN]，分转元",
            "已停用 ODS_LOAN.PRIN_FEN，分转元",
            "取自 ODS_LOAN.PRIN_FEN，分转元，仅供参考",
            "例如取自 ODS_LOAN.PRIN_FEN，分转元",
            "本金余额从 ODS_LOAN.PRIN_FEN，分转元，共有两种口径",
        ]:
            res = self.op("analyze", self.eng, input=self.input | dict(text="BALANCE：" + txt))
            self.assertEqual(res["plan"]["picks"][2]["action"], "待追问", txt)

    def test_same_named_field_is_not_the_same_source_as_current_mapping(self):
        from . import meetings

        a = self.op("analyze", self.eng, input=self.input)["analysis"]
        t = a["fields"][2]
        t["prior"][:5] = [a["origin"]["system"], "ODS_LOAN", "PRIN_FEN", "分转元", ""]
        self.assertEqual(meetings.opening(a)["picks"][2]["action"], "保留原值")
        for name, table in [("另一个系统", "ODS_LOAN"), (a["origin"]["system"], "ODS_OTHER")]:
            t["prior"][:2] = [name, table]
            pick = meetings.opening(a)["picks"][2]
            self.assertEqual(pick["action"], "待追问")
            self.assertIn("核实来源变更", pick["note"])

    def test_address_limit_never_proposes_a_partial_table(self):
        self.asset()
        self.answers(
            rows={"Q007": "取自 ODS_LOAN.NOTE_NO，直取。", "Q009": "取自 ODS_LOAN.PRIN_FEN，分转元。"}
        )
        from unittest.mock import patch

        with patch.object(brief_sources, "MAX_FACTS", 1):
            info = self.plan()["items"][0]["lookup"]
            self.assertFalse(info["options"])
            self.assertIn("过多", info["notice"])
