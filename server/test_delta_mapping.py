"""Cross-check scoped Mapping pins against real synthetic interview and workbook revisions."""

from copy import deepcopy
import unittest
from zipfile import ZipFile
from . import mapping_store, meta_lineage, team
from . import test_batches, test_meetings as meetings, test_deltas as delta, test_interviews as responses


class Lineage(unittest.TestCase):
    setUp = delta.Workflow.setUp
    op = delta.Workflow.op
    scope = delta.Workflow.scope
    work = delta.Workflow.work
    send = delta.Workflow.send
    sign = delta.Workflow.sign
    req = delta.Workflow.req
    start = delta.Workflow.start
    config = delta.Workflow.config
    call = delta.Workflow.call
    source = delta.Workflow.source
    upload = delta.Workflow.upload
    done = delta.Workflow.done
    items = delta.Workflow.items
    confirm = delta.Workflow.confirm

    def meeting(self, project=None, completion=True):
        m = meetings.Meeting()
        m.s, m.p = self.s, project or self.p
        m.input = m.op("sample")
        form = m.complete() if completion else m.analyze()
        return m.op("submit", **m.approve(form))

    def setup(self, field="BALANCE"):
        cfg = self.config(
            "01,3,b",
            "01,4,a",
            "LOAN_ID," + field + ",ORG_NO",
            keys=[test_batches.pair("LOAN_ID")],
            value=test_batches.pair(field),
            fields=[test_batches.pair("ORG_NO")],
        )
        return self.work(self.scope(self.start(cfg)))

    def plan(self, body, version=1):
        menu = self.op("mapIndex", **body, version=version)
        return dict(
            version=version,
            scene=menu["scene"],
            links=[dict(topic="金额1", target=menu["fit"]["金额1"]["target"])],
        )

    def attach(self, b, cfg):
        data = self.op("mapCheck", **b, config=cfg)
        result = self.op(
            "mapApply",
            **b,
            config=cfg,
            token=data["token"],
            basis="生产作业单 T-12 与接口版本说明",
            confirmed=True,
        )
        b["form"] = result["form"]
        self.assertEqual(result["mapTrace"]["stamp"], data["stamp"])
        return result

    def alter(self, op="rule"):
        with self.s.db() as db:
            v, raw = meta_lineage.load(db, self.p)
        rows = raw["sheets"][3]["rows"]
        if op == "rule":
            rows[3][5] = "直取"
        elif op == "memo":
            rows[3][12] = "修改备注"
            rows[3], rows[2] = rows[2], rows[3]
        elif op in ("codes", "replace"):
            rows[3][7] = "MAP01"
            raw["sheets"][5]["rows"][1:] = [["MAP01", "SRC-A", "001" if op == "codes" else "002", "状态"]]
        elif op == "duplicate":
            rows.append(rows[3][:])
        elif op == "double":
            raw["sheets"][2]["rows"].append(["S2", raw["sheets"][2]["rows"][1][1], "并行取数", ""])
            rows.extend([["S2", *r[1:]] for r in rows[1:]])
        elif op == "scope":
            raw["sheets"][2]["rows"][1][3] = ""
        mapping_store.save(self.s, self.p, raw, v, "核查变更")

    def test_pin_quote_and_reopen_after_mapping_change(self):
        self.meeting()
        b = self.setup()
        cfg = self.plan(b)
        result = self.attach(b, cfg)
        data = result["mapTrace"]
        self.assertEqual((data["matched"], data["changed"]), (1, 0))
        row = data["items"][0]
        self.assertEqual(row["mapping"]["source"], "ODS_LOAN.PRIN_FEN")
        self.assertEqual(row["decision"]["quotes"][0]["index"], 9)
        self.assertIn("分转元", row["decision"]["quotes"][0]["text"])
        self.assertEqual(data["meeting"]["owner"], "业务甲")
        saved = self.send(b, self.maker)
        self.alter()
        self.assertEqual(self.op("preview", **b)["digest"], result["digest"])
        approved = self.sign("approve", saved, self.reviewer)
        self.assertEqual(self.op("detail", id=approved["id"])["proof"]["mapTrace"], data)
        new = self.op("detail", id=approved["id"])["liveMapping"]
        self.assertEqual((new["against"], new["version"]), (1, 2))
        self.assertEqual(new["fields"][0]["column"], "BALANCE")
        self.assertIn("直取", new["fields"][0]["current"])
        excel = self.op("excel", id=approved["id"])
        with ZipFile(excel.stream) as z:
            self.assertIn("取数反查", z.read("xl/workbook.xml").decode())
        word = self.op("word", id=approved["id"])
        with ZipFile(word.stream) as z:
            self.assertIn("ODS_LOAN.PRIN_FEN", z.read("word/document.xml").decode())

    def test_later_change_affects_only_covered_definition(self):
        self.meeting()
        b = self.setup()
        cfg = self.plan(b)
        self.alter("memo")
        data = self.op("mapCheck", **b, config=cfg)
        self.assertFalse(data["changed"])
        self.alter()
        self.assertFalse(self.op("mapCheck", **b, config=cfg)["changed"])
        self.alter("scope")
        older = self.op("mapCheck", **b, config=cfg)
        self.assertEqual(older["changed"], 1)
        self.assertIn("过滤条件", older["items"][0]["differences"])
        self.assertEqual(older["matched"], 1)
        later = self.op("mapCheck", **b, config=cfg | dict(version=4))
        self.assertEqual(later["matched"], 0)
        self.assertIn("过滤条件", later["items"][0]["decision"]["differences"])

    def test_replacing_one_code_even_when_total_and_id_are_unchanged(self):
        self.meeting()
        self.alter("codes")
        b = self.setup()
        plan = self.plan(b, 2)
        self.alter("replace")
        view = self.op("mapCheck", **b, config=plan)
        self.assertEqual(view["items"][0]["differences"], ["代码转换"])
        self.assertEqual(view["items"][0]["changed"][0], dict(field="码值1 · SRC-A", old="001", new="002"))

    def test_unconfirmed_version_change_and_tampering(self):
        self.meeting()
        b = self.setup()
        cfg = self.plan(b)
        data = self.op("mapCheck", **b, config=cfg)
        self.alter()
        with self.assertRaisesRegex(ValueError, "重新查看"):
            self.op("mapApply", **b, config=cfg, token=data["token"], basis="原始凭据与版本", confirmed=True)
        result = self.attach(b, cfg)
        item = result["mapTrace"]["items"][0]
        self.assertEqual(item["differences"], ["加工规则"])
        self.assertEqual(item["changed"], [dict(field="rule", old="分转元", new="直取")])
        altered = deepcopy(b)
        altered["form"]["mappingRef"]["basis"] = "改成另一份审批件"
        with self.assertRaisesRegex(ValueError, "请重新反查"):
            self.op("preview", **altered)
        draft = self.op("mapDetach", **altered, confirmed=True)
        self.assertNotIn("mapTrace", draft)

    def test_scope_permission_and_ambiguity(self):
        self.meeting(self.q)
        b = self.setup()
        self.assertFalse(self.op("mapIndex", **b)["versions"])
        with self.assertRaises(team.Denied):
            self.op("mapIndex", self.guest, **b)
        self.meeting()
        cfg = self.plan(b)
        self.alter("double")
        multi = self.op("mapIndex", **b)
        self.assertEqual(multi["fit"]["金额1"]["scenes"], 2)
        self.alter("duplicate")
        for key, ctx in [
            ("version", False),
            ("version", 3),
            ("scene", "other"),
            ("links", cfg["links"] * 2),
            ("links", [dict(topic="金额1", target="forged")]),
        ]:
            with self.assertRaises(ValueError):
                self.op("mapCheck", **b, config=cfg | {key: ctx})

    def test_pending_is_never_confirmation_or_actual_program_proof(self):
        self.meeting(completion=False)
        b = self.setup("OFFBOOK")
        b["form"]["references"] = []
        result = self.attach(b, self.plan(b))
        data = result["mapTrace"]
        self.assertFalse(data["ready"])
        self.assertFalse(data["matched"])
        self.assertTrue(data["items"][0]["pending"])
        self.assertIn("请补充依据 · 加工依据", result["missing"])

    # The original questionnaire can be sorted before returning, so trace by the business identifier.
    def test_excel_scoped_return_and_reordered_row(self):
        i = responses.InterviewTest()
        i.p, i.s = self.p, self.s
        i.save(responses.fixture(), 0)
        i.args = dict(version=1, scenes=["S1"], title="信贷明细", owner="信贷组", due="2026-12-30")
        sheet = i.form()
        responses.assign(sheet, 1, 1, 目标表="R_LOAN")
        responses.assign(
            sheet,
            4,
            1,
            源系统="核心",
            源表="T_LEDGER",
            源字段="acct_no",
            源类型="VARCHAR(60)",
            加工逻辑="直取",
        )
        responses.assign(
            sheet,
            4,
            2,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        sheet[4]["rows"][1:] = reversed(sheet[4]["rows"][1:])
        reply = i.op("apply", **i.verify(i.answer()))
        b = self.setup("balance_fen")
        data = self.attach(b, self.plan(b, 2))["mapTrace"]
        self.assertFalse(data["meeting"])
        row = data["items"][0]
        self.assertFalse(row["decision"])
        self.assertEqual(row["reply"]["id"], reply["id"])
        self.assertIn(dict(name="源字段", new="balance_fen"), row["reply"]["changed"])
        self.assertFalse(data["matched"])

    # Model ordering receives aggregated evidence dimensions, never quote contents or project values.
    def test_priority_uses_counts_and_cites_same_verified_definition_locally(self):
        from unittest.mock import patch

        self.meeting()
        b = self.setup()
        self.attach(b, self.plan(b))
        row = self.sign("approve", self.send(b))
        good = test_batches.BatchTests.again(self, dict(id=b["run"]), "01,4,a", "LOAN_ID,BALANCE,ORG_NO")
        self.sign("verify", row, retest=good["id"], sha=good["sha"])
        nxt = self.setup()
        self.attach(nxt, self.plan(nxt))
        self.alter()
        chosen = self.plan(nxt, 2)
        prior = self.op("advise", **nxt)["prior"]
        self.assertEqual((len(prior), prior[0]["definitions"], prior[0]["commonFields"]), (1, 1, 1))
        proof = self.attach(nxt, chosen)
        with (
            patch("server.local_model._generate", return_value=dict(first="系统加工逻辑")) as model,
            patch("server.local_model.status", return_value=dict(model="受限排序")),
        ):
            advice = self.op("advise", **nxt, model=True)
        self.assertEqual(advice["prior"][0]["changed"], 1)
        model.assert_called_once()
        self.assertEqual(model.call_args.args[1]["映射核对"]["与访谈一致"], 0)
        self.assertNotIn(proof["mapTrace"]["basis"], str(model.call_args))
        for k in ["PRIN_FEN", "BALANCE", "ODS_LOAN", "ORG_NO", "本金余额", "T-12"]:
            self.assertNotIn(k, str(model.call_args))

    # Directly projected and fallback sources can be supplied by different vendors.
    def test_parent_and_related_business_definitions_are_pinned_separately(self):
        from . import test_meeting_links, delta_mapping

        m = test_meeting_links.MultiMeeting()
        m.s, m.p = self.s, self.p
        m.input = m.op("sample", multi=True)
        h = m.op("submit", **m.approve(m.ready()))
        with self.s.db() as db:
            v, raw = meta_lineage.load(db, self.p)
        original = delta_mapping.etl_design.Workbook(raw, v, "2026-11-30")
        key = next(
            fid
            for fid, (_, f) in original.fields[original.scenes[h["scene"]][1][1]].items()
            if f[2] == "CONTACT"
        )
        definition, first = delta_mapping.definition(original, h["scene"], key)
        self.assertEqual(definition["relatedSystem"], "示例客户系统")
        src = next(r for r in raw["sheets"][4]["rows"] if r[1:3] == ["DIM_CLIENT", "ORG"])
        src[3] = "变更机构号定义"
        latest = delta_mapping.etl_design.Workbook(raw, v + 1, "2026-11-30")
        newer = delta_mapping.definition(latest, h["scene"], key)
        self.assertEqual(delta_mapping.compare(first, newer), ["源字段定义"])
