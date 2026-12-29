"""Project document compilation, audience boundaries, selective re-use, approval and sealed archives."""

from __future__ import annotations

import base64
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from . import (
    dossier_sources,
    dossiers,
    folio_plan as plan,
    folio_word,
    team,
    test_dossiers,
    test_extracts,
    test_ledgers,
    test_meetings,
    test_rulebooks,
    test_releases,
)


def books(*keys, share=False, style="blue"):
    cfg = plan.new()
    cfg.update(
        style=style,
        publisher="团队内部编制",
        alias="某机构",
        volumes=[
            dict(
                code=k,
                title="专用 " + plan.SPECS[k][1],
                share=share,
                note="私人说明 <测试> & 审阅\n涉及 {{成果数量}} 份。",
                outward="截至 {{编制日期}} 共有 {{未结数量}} 项待办。",
            )
            for k in keys
        ],
    )
    return cfg


def text(data):
    parts = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for key in z.namelist():
            if key.endswith((".xml", ".rels")):
                parts.extend(ET.fromstring(z.read(key)).itertext())
    return "".join(parts)


class Bundle(unittest.TestCase):
    fixture = test_dossiers.DossierTest.fixture
    setUp = test_dossiers.DossierTest.setUp
    op = test_dossiers.DossierTest.op
    submit = test_dossiers.DossierTest.submit
    form = test_dossiers.DossierTest.form
    signed = test_dossiers.DossierTest.signed
    ticket = test_dossiers.DossierTest.ticket
    ref = test_dossiers.DossierTest.ref
    packet = test_dossiers.DossierTest.packet

    def test_client_is_separate_with_review_and_redaction(self):
        run = self.q.start("id,amt\nPRIV01,101\nTRIAL05,102\n")
        self.ticket("中")
        cfg = books("summary", "issue", "test", share=True)
        cfg["volumes"][1]["share"] = False
        b = self.form(folio=cfg, note="内部只读演练")
        draft = self.op("prepare", **b)
        self.assertEqual(draft["errors"], [])
        self.assertEqual(len(draft["public"]["documents"]), 2)
        self.assertEqual(len(draft["info"]["folio"]["internal"]), 3)
        d = self.op("draftZip", self.owner, **b, token=draft["token"])
        with d.stream as f, zipfile.ZipFile(f) as z:
            self.assertEqual(len(z.namelist()), 5)
            for path in z.namelist():
                self.assertIn("待审草稿", text(z.read(path)))
        key = self.signed(**b)
        client = self.packet(key)
        internal = self.packet(key, "internal")
        self.assertEqual(json.loads(client["manifest.json"])["volumes"], ["summary", "test"])
        self.assertEqual(len(client), 5)
        self.assertEqual(len([x for x in internal if x.startswith("交付文档/")]), 3)
        public = json.dumps(draft["public"], ensure_ascii=False) + "".join(
            text(v) for k, v in client.items() if k.endswith((".xlsx", ".docx"))
        )
        for value in [
            "PRIV01",
            run["id"],
            "不公开产品缺陷",
            "内部编号",
            "私人说明",
            "专用",
            "内部编制",
            "内部只读演练",
            "产品组",
            "签名乙方",
            "待审草稿",
        ]:
            self.assertNotIn(value, public)
        self.assertIn("共有 1 项待办", public)
        self.assertIn("某机构", public)
        self.assertIn("私人说明 <测试> & 审阅", text(internal["交付文档/07_遗留问题与处置计划.docx"]))
        self.assertIn("不公开产品缺陷", text(internal["交付文档/07_遗留问题与处置计划.docx"]))
        self.assertNotIn("PRIV01", text(internal["交付文档/05_报送数据测试与回归报告.docx"]))
        self.assertEqual(
            client["交付文档/05_报送数据测试与回归报告.docx"],
            self.packet(key)["交付文档/05_报送数据测试与回归报告.docx"],
        )

    def test_client_folio_omits_drill_release_chapter(self):
        self.q.start("id,amt\nK1,111")
        with self.s.db() as db:
            db.execute(
                """INSERT INTO tasks(id,project,kind,title,status,created,prompt,payload,result)
                   VALUES('drill-folio',?,'deploy','offline','done',1,'','{}','{}')""",
                (self.p,),
            )
            db.execute(
                """INSERT INTO release_jobs(id,project,mode,target,version,action,created,updated,actor,
                   requester,state,summary,plan) VALUES('drill-folio',?,'drill','offline','1.0.0','发布',1,1,'陈明','','drilled','','{}')""",
                (self.p,),
            )
        items = self.op("index")["items"]
        drill = next(i for i in items if i.get("drill"))
        formal = [i["key"] for i in items if i["kind"] == "test"]
        cfg = books("summary", "test", share=True)
        plan = self.op(
            "prepare",
            self.owner,
            **self.form(selected=formal + [drill["key"]], folio=cfg, note="演练记录不进入客户交付"),
        )
        self.assertEqual(plan["errors"], [])
        self.assertEqual(
            [v["code"] for v in plan["info"]["folio"]["client"]],
            ["summary", "test"],
        )
        self.assertEqual(
            [v["code"] for v in plan["info"]["folio"]["internal"]],
            ["summary", "test"],
        )
        public = json.dumps(plan["public"], ensure_ascii=False)
        self.assertNotIn("offline", public)
        self.assertNotIn("演练", public)
        kept = self.op(
            "prepare",
            **self.form(
                scope="internal",
                selected=formal + [drill["key"]],
                folio=books("summary", "test", "release"),
                note="内部保留演练记录",
            ),
        )
        self.assertIn("release", [v["code"] for v in kept["info"]["folio"]["internal"]])
        with self.assertRaisesRegex(ValueError, "缺少"):
            self.op(
                "prepare",
                self.owner,
                **self.form(
                    selected=formal + [drill["key"]],
                    folio=books("summary", "test", "release", share=True),
                    note="演练记录不进入客户交付",
                ),
            )

    def test_client_projection_cannot_be_supplied_by_caller_or_reused_after_changes(self):
        self.q.start("id,amt\nK1,111")
        cfg = books("test", share=True)
        cfg["client"] = [{"note": "禁止越界"}]
        b = self.form(folio=cfg)
        before = self.op("prepare", **b)
        self.assertNotIn("禁止越界", str(before))
        cfg["volumes"][0]["outward"] = "更正后说明"
        self.assertNotEqual(before["public"]["ref"], self.op("prepare", **b)["public"]["ref"])
        for op in ("draftZip", "submit"):
            with self.assertRaisesRegex(ValueError, "预检"):
                self.op(op, self.owner, **b, token=before["token"])
        with self.assertRaisesRegex(ValueError, "不生成客户"):
            self.op("prepare", **(b | dict(scope="internal")))
        for v in ["甲方实施组", "18888889932", "password=123", "{{金额明细}}", "\x01"]:
            cfg["volumes"][0]["outward"] = v
            with self.assertRaises(ValueError):
                self.op("prepare", **b)
        with self.assertRaisesRegex(ValueError, "缺少"):
            self.op("prepare", **(b | dict(folio=books("release"))))

    def test_formal_archive_obsoleted_when_retested(self):
        run = self.q.start("id,amt\nK1,0.1\n")
        params = self.form(folio=books("test", share=True))
        key = self.signed(**params)
        self.q.start("id,amt\nK1,0.11\n", parent=run["id"])
        with self.assertRaisesRegex(ValueError, "变化|更新"):
            self.op("client", self.reviewer, **self.ref(key))
        d = self.op("prepare", **params)
        section = next(
            s for s in d["info"]["folio"]["internal"][0]["sections"] if s["heading"] == "同系列轮次对照"
        )
        self.assertIn("第 1 轮", section["rows"][0][2])
        self.assertIn("第 2 轮", section["rows"][0][3])

    def test_private_versioned_draft_belongs_to_own_member(self):
        self.q.start("id,amt\nK1,1.00")
        form = self.form(folio=books("summary", "test", share=True))
        a = self.op("saveDraft", self.owner, **form, expected=0)
        self.assertEqual(a, self.op("draft", self.owner))
        self.assertEqual(a["version"], 1)
        self.assertFalse(a["form"]["folio"]["volumes"][0]["share"])
        self.assertIsNone(self.op("draft", self.reviewer)["form"])
        self.assertNotIn("publicConfirmed", a["form"])
        with self.assertRaisesRegex(ValueError, "新版本"):
            self.op("saveDraft", self.owner, **form, expected=0)
        b = self.op("saveDraft", self.owner, **form, expected=1)
        self.assertEqual(b["version"], 2)
        for op in ("draft", "volumeRead", "saveDraft", "draftZip", "volumeExcel", "volumePlan"):
            with self.assertRaises(team.Denied):
                self.op(op, self.reader, **form)

    def test_ai_picks_only_an_existing_document_with_no_names(self):
        self.q.start("id,amt\nK1,1")
        self.ticket()
        selected = self.form()["selected"]
        with patch("server.local_model._generate", return_value={"priority": "遗留问题与处置计划"}) as model:
            r = self.op("volumePlan", self.owner, selected=selected, model=True)
            self.assertEqual(r["priority"], "issue")
            self.assertNotIn("不公开产品缺陷", str(model.call_args))
            self.assertNotIn(selected[0], str(model.call_args))
        with patch("server.local_model._generate", return_value={"priority": "缺少的文档"}):
            self.assertIn(
                "按现有依据", self.op("volumePlan", self.owner, selected=selected, model=True)["mode"]
            )

    def test_xlsx_preserves_text_but_never_prechecks_customer(self):
        cfg = books(*plan.SPECS, share=True, style="ink")
        with self.op("volumeExcel", self.owner, folio=cfg).stream as stream:
            encoded = base64.b64encode(stream.read()).decode()
        req = self.op("volumeRead", self.owner, filename="编排.xlsx", data=encoded)
        self.assertEqual(req["reset"], len(plan.SPECS))
        for v in cfg["volumes"]:
            v["share"] = False
        self.assertEqual(req["profile"], cfg)
        stale = deepcopy(cfg)
        stale["volumes"][0]["note"] = "{{不支持}}"
        with self.assertRaises(ValueError):
            self.op("volumeExcel", self.owner, folio=stale)
        with self.assertRaises(ValueError):
            self.op("volumeRead", self.owner, filename="编排.xlsm", data=encoded)

    def result(self, c, *codes):
        service = getattr(c, "s", None) or c.service
        p = getattr(c, "p", None) or c.project
        with service.db() as db:
            keys = list(dossier_sources.inventory(db, p))
        params = dict(
            project=p,
            selected=keys,
            actor="审核",
            title="阶段移交",
            scope="internal",
            stage="专项交接",
            note="资料均由验证团队复核",
            folio=books(*codes),
            op="prepare",
        )
        data = dossiers.handle(service, params)
        return {
            doc["code"]: text(folio_word.render(doc, data["token"]))
            for doc in data["info"]["folio"]["internal"]
        }

    def test_interview_and_mapping_print_disagreement_without_raw_paragraphs(self):
        c = self.fixture(test_meetings.Meeting)
        c.op("submit", **c.approve(c.analyze()))
        v = self.result(c, "business")["business"]
        self.assertIn("待追问", v)
        self.assertIn("PRIN_FEN", v)
        self.assertIn("映射范围", v)

    def test_supplemental_and_delta_exclude_raw_values(self):
        c = self.fixture(test_ledgers.Ledger)
        c.send(c.work())
        c.approve(c.post(c.basic()))
        docs = self.result(c, "remedy", "test")
        self.assertIn("退出安排", docs["remedy"])
        self.assertIn("验证路径", docs["remedy"])
        self.assertNotIn("9007199254740993", str(docs))
        self.assertIn("同系列轮次对照", docs["test"])

    def test_rulebook_sections_include_manual_items(self):
        c = self.fixture(test_rulebooks.Workflow)
        c.op("submit", **c.confirmed(c.base()))
        doc = self.result(c, "quality")["quality"]
        self.assertIn("条款核验", doc)
        self.assertIn("人工核验", doc)
        self.assertIn("48 个用例", doc)

    def test_all_checked_rules_need_current_matching_edition(self):
        c = self.fixture(test_rulebooks.Workflow)
        spec = c.base()
        row = c.op("submit", **c.confirmed(spec))
        self.assertIn("缺少版本配对依据", self.result(c, "quality")["quality"])
        ref = c.pin(row)
        cfg = dict(source=c.exercise(), plan=c.op("use", book=ref)["plan"], book=ref, confirmed=True)
        run = c.finish(c.call("submit", digest=c.call("check", **cfg)["digest"], **cfg)["id"])
        self.assertEqual(run["state"], "ready")
        matched = self.result(c, "quality")["quality"]
        self.assertIn("1 版有同一版本的执行结果", matched)
        self.assertIn("2 项人工核验", matched)
        self.assertIn("规则执行明细", matched)
        c.op("submit", **c.confirmed(spec | dict(revision=1)))
        later = self.result(c, "quality")["quality"]
        self.assertIn("缺少版本配对依据", later)
        self.assertNotIn("规则执行明细", later)

    def test_extraction_and_release(self):
        c = self.fixture(test_extracts.ExtractTests)
        c.start(**c.prepare())
        self.assertIn("同系列轮次对照", self.result(c, "extract")["extract"])
        target = self.fixture(test_releases.ReleaseManager)
        target.plan(member="a")
        doc = self.result(target, "release")["release"]
        self.assertIn("发布记录", doc)
        self.assertNotIn("invalid", doc)
        self.assertNotIn(str(target.root), doc)
