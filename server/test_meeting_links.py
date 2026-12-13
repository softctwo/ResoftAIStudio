"""Multi-source interviews must have real columns and a reviewed cross-table contract."""

import io
import unittest
import zipfile
from copy import deepcopy
from xml.etree import ElementTree as ET

from . import mapping_excel, meta_lineage, test_extracts, test_meetings
from . import test_interviews as helper
from .test_interviews import encoded
from .test_customer import NEW


class MultiMeeting(unittest.TestCase):
    op = test_meetings.Meeting.op
    analyze = test_meetings.Meeting.analyze
    approve = test_meetings.Meeting.approve

    def setUp(self):
        test_meetings.Meeting.setUp(self)
        self.input = self.op("sample", multi=True)

    def ready(self):
        d = self.analyze()
        for e in d["plan"]["joins"]:
            e["ack"] = True
        return d

    def test_multi_source_contract_to_real_replay(self):
        draft = self.ready()
        preview = self.op("preview", **draft)
        self.assertEqual((preview["summary"]["ready"], preview["summary"]["newSources"]), (True, 12))
        self.assertIn('COALESCE(s."TEL", j1."TEL")', preview["sql"])
        self.assertIn('s."branch_id" = j1."org" AND s."cust_id" = j1."client_no"', preview["sql"])
        saved = self.op("submit", self.eng, **self.approve(draft))
        self.assertEqual(saved["state"], "待复核")
        signed = self.op(
            "sign",
            self.reviewer,
            **(saved | dict(note="核实原话、唯一性和数据时点", confirmed=True, acceptImpact=True)),
        )
        with self.s.db() as db:
            version, raw = meta_lineage.load(db, self.p)
            self.assertEqual(version, 1)
            row = next(r for r in raw["sheets"][3]["rows"] if len(r) > 5 and r[5] == "优先级")
            self.assertEqual(row[8:12], ["DIM_CLIENT", "TEL", "BRANCH_ID,CUST_ID", "ORG,CLIENT_NO"])
            self.assertIn("关联依据 P7", row[12])
            systems = {r[0] for r in raw["sheets"][4]["rows"][1:]}
            self.assertEqual(systems, {"示例客户系统", "示例信贷系统"})
        example = test_extracts.ExtractTests()
        example.s, example.p = self.s, self.p
        base = example.upload(
            "NOTE_NO,BRANCH_ID,PRIN_FEN,CURRENCY,TEL,CUST_ID,LEDGER_DAY,BUSINESS_TYPE\n01,01,100,cny,00,200,2026-11-30,SELF\n01,02,123,cny,,200,2026-11-30,SELF\n03,03,456,usd,,200,2026-11-30,SELF\n04,03,123,usd,,100,2026-11-30,AGENT"
        )
        dim = example.upload("CLIENT_NO,ORG,SECTOR,TEL\n200,02, B ,002\n200,01, A ,001\n200,1,W,003")
        cfg = example.prepare(base, version=version, scene=signed["scene"])
        cfg["bindings"] = [
            dict(key=t, source=dict(id=v["id"])) for t, v in [("ods_loan", base), ("dim_client", dim)]
        ]
        job = example.start(**cfg)
        self.assertEqual(job["summary"]["sources"][1]["noMatch"], 1)
        self.assertEqual(job["summary"]["substitutions"][0]["empty"], 1)
        self.assertEqual(job["summary"]["excluded"], 1)
        rows = example.op("records", id=job["id"])["items"]
        self.assertEqual([x["values"][-2:] for x in rows], [["A", "00"], ["B", "002"], ["", ""]])
        book = self.op("excel", id=signed["id"])
        data = mapping_excel.read_workbook(book.filename, encoded(book.stream.read()))["sheets"]
        self.assertIn("多源关联", [d["name"] for d in data])
        self.assertIn("主值为空时取 DIM_CLIENT.TEL", str(data))
        self.assertNotIn("ODS_LOAN.DIM_CLIENT", str(data))
        doc = self.op("word", id=signed["id"])
        with zipfile.ZipFile(io.BytesIO(doc.stream.read())) as files:
            text = "".join(ET.fromstring(files.read("word/document.xml")).itertext())
            self.assertIn("关联表按组合键唯一", text)
            self.assertIn("DIM_CLIENT.SECTOR", text)

    def test_separate_ack_required_and_no_override(self):
        with self.assertRaisesRegex(ValueError, "确认关联键"):
            self.op("preview", **self.analyze())
        draft = self.ready()
        for patch in [
            dict(backup="DIM_CLIENT.SECTOR"),
            dict(field="ODS_LOAN.CUST_ID"),
            dict(rule="直取", backup=""),
        ]:
            changed = deepcopy(draft)
            changed["plan"]["picks"][-1].update(patch)
            with self.assertRaisesRegex(ValueError, "原话|分歧"):
                self.op("preview", **changed)
        bad = deepcopy(draft)
        bad["input"]["related"][0]["columns"][0][2] = "VARCHAR(10)"
        with self.assertRaisesRegex(ValueError, "变化|重新"):
            self.op("preview", **bad)

    def test_incomplete_or_competing_joins_are_never_assumed(self):
        original = self.input["text"]
        for old, new in [
            ("业务确认：以", "是否以"),
            ("左关联", "内关联"),
            ("按组合键唯一", "不唯一"),
            ("未命中保留主表", "未命中丢弃"),
            ("DIM_CLIENT.ORG", "DIM_CLIENT.NOT_FOUND"),
            ("DIM_CLIENT.ORG", "DIM_CLIENT.CLIENT_NO"),
            ("，ODS_LOAN.CUST_ID", " 或 ODS_LOAN.CUST_ID"),
            ("左关联", "多对多左关联"),
            ("左关联", "待核实左关联"),
            ("DIM_CLIENT.ORG", "DIM_CLIENT.ORG AND flag = 1"),
        ]:
            self.input["text"] = original.replace(old, new)
            with self.subTest(value=new), self.assertRaisesRegex(ValueError, "DIM_CLIENT"):
                self.op("preview", **self.ready())
        line = original.splitlines()[6]
        self.input["text"] = original + "\n" + line.replace("BRANCH_ID", "CURRENCY")
        with self.assertRaisesRegex(ValueError, "最终确认"):
            self.op("preview", **self.ready())
        self.input["text"] += "\n" + line.replace("业务确认", "最终确认")
        self.assertTrue(self.op("preview", **self.ready())["summary"]["ready"])

    def test_no_join_evidence_can_publish_a_blocked_followup_only(self):
        self.input["text"] = "\n".join(t for t in self.input["text"].splitlines() if "左关联" not in t)
        d = self.analyze()
        with self.assertRaisesRegex(ValueError, "关联原话"):
            self.op("preview", **d)
        for r in d["plan"]["picks"][-2:]:
            r.update(action="待追问", note="请确认机构号、客户号及关联粒度")
        draft = self.approve(d)
        result = self.op("submit", **draft)
        self.assertEqual(result["pending"], 2)

    def test_ambiguous_bare_field_and_out_of_project_dictionary(self):
        self.input["text"] = self.input["text"].replace(
            "优先取 ODS_LOAN.TEL，为空时取 DIM_CLIENT.TEL", "取自 TEL，直取"
        )
        self.assertEqual(self.analyze()["plan"]["picks"][-1]["action"], "待追问")
        self.input["related"].append(self.input["source"])
        with self.assertRaisesRegex(ValueError, "同一表名"):
            self.analyze()
        self.input["related"] = [dict(asset=helper.InterviewTest.asset(self), table="T_LEDGER")]
        with self.assertRaises(ValueError):
            self.op("analyze", project=self.q, input=self.input)
        d = self.analyze()
        for item in d["plan"]["picks"][-2:]:
            item.update(action="待追问", note="等待核对")
        sent = self.op("submit", self.eng, **self.approve(d))
        helper.InterviewTest.asset(self, NEW)
        with self.assertRaisesRegex(ValueError, "字典已更新"):
            self.op("sign", self.reviewer, **(sent | dict(note="核对", confirmed=True, acceptImpact=True)))

    def test_second_dimension_and_key_registration_without_projection(self):
        self.input["related"].append(
            dict(
                asset="",
                table="DIM_CCY",
                system="字典",
                columns=[
                    ["CUR_CODE", "币种代码", "VARCHAR(3)", "N", "Y"],
                    ["CUR_NAME", "币种名称", "VARCHAR(20)", "N", "N"],
                ],
            )
        )
        self.input["table"]["fields"].append(["CCY_NAME", "币种中文名称", "VARCHAR(20)", "N", "N"])
        self.input["text"] += (
            "\n业务确认：左关联 DIM_CCY，ODS_LOAN.CURRENCY = DIM_CCY.CUR_CODE，关联表按键唯一，未命中保留主表。\n业务确认：币种中文名称取自 DIM_CCY.CUR_NAME，直取。"
        )
        d = self.ready()
        v = self.op("preview", **d)
        self.assertEqual(v["sql"].count("LEFT JOIN"), 2)
        self.assertEqual(v["summary"]["newSources"], 14)
        self.assertEqual(len(v["joins"]), 2)

    def test_defaults_require_business_evidence_and_exact_value(self):
        self.input["text"] = self.input["text"].replace(
            "币种取自 ODS_LOAN.CURRENCY，转大写。",
            "业务确认：币种取自 ODS_LOAN.CURRENCY，转大写，默认值为 CNY。",
        )
        d = self.ready()
        self.assertEqual(d["plan"]["picks"][3]["value"], "CNY")
        d["plan"]["picks"][3]["value"] = ""
        with self.assertRaisesRegex(ValueError, "分歧"):
            self.op("preview", **d)
        d["plan"]["picks"][3]["value"] = "CN"
        with self.assertRaisesRegex(ValueError, "默认值"):
            self.op("preview", **d)
        d["plan"]["picks"][3]["value"] = "CNY"
        self.assertIn("IS NULL THEN 'CNY'", self.op("preview", **d)["sql"])
