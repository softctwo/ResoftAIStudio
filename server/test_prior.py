"""Two or more isolated synthetic treasuries. Names and rules are not a vendor specification."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import TestCase
from . import blueprint, interviews, mapping_store, team, test_interviews, test_mapping_agent

SHA = hashlib.sha256(b"synthetic acceptance").hexdigest()
TAGS = dict(product="COMSTAR", edition="LAB-1", topic="BOND")


def dictionary():
    return [
        ["POSITION", "r_key", "VARCHAR(24)", "外部标识", "N", "Y", "银行间持仓"],
        ["POSITION", "book_a", "VARCHAR(30)", "持仓分组", "N", "N", "银行间持仓"],
        ["POSITION", "book_b", "VARCHAR(30)", "初始分组", "N", "N", "银行间持仓"],
        ["POSITION", "as_of", "DATE", "报告日期", "N", "Y", "银行间持仓"],
        ["POSITION", "amount_fen", "INTEGER", "入账金额（分）", "N", "N", "银行间持仓"],
    ]


def book(system="", choice="book_a"):
    d = blueprint.empty()
    d["目标表目录"].append(["T", "RPT_BOND", "债券持仓", "资金", ""])
    d["取数场景"].append(["B", "T", "债券现券", "as_of = :date" if system else "", ""])
    for i, (field, label, dtype, col) in enumerate(
        (
            ("trade_no", "交易编号", "VARCHAR(24)", "r_key"),
            ("portfolio", "组合名称", "VARCHAR(30)", choice),
            ("as_of", "报告日期", "DATE", "as_of"),
            ("cost", "持仓成本（元）", "NUMBER(20,2)", "amount_fen"),
        ),
        1,
    ):
        fid = "A" + str(i)
        d["目标字段"].append(["T", fid, field, label, dtype, "Y" if i in (1, 3) else "N", "Y", "", "现券"])
        v = ["B", fid]
        if system:
            v.extend([system, "POSITION", col, "分转元" if i == 4 else "直取"])
        d["字段映射"].append(v)
    if system:
        for t, col, dtype, name, null, _, label in dictionary():
            d["源字段目录"].append([system, t, col, name, dtype, label, "", "", null])
    return dict(name="资金合成接口.xlsx", sheets=blueprint.sheets(d))


class EntryPoints(TestCase):
    def test_standalone_scope_and_review_tools(self):
        # The in-process suite imports workbench first and can hide circular imports.
        for module in ("scope_plan", "prior_contract", "mapping_agent"):
            with self.subTest(module=module):
                subprocess.run(
                    [sys.executable, "-c", f"import server.{module}"],
                    cwd=Path(__file__).resolve().parents[1],
                    check=True,
                    timeout=30,
                )


class Precedents(TestCase):
    save = test_interviews.InterviewTest.save

    def setUp(self):
        test_interviews.InterviewTest.setUp(self)
        self.src = self.setup_source(self.p, base=1)
        self.to = "资金前台"
        mapping_store.save(self.s, self.q, book(), 0, "接收项目")
        self.newdict()
        self.maker = team.Principal("m", "经办人员", False, {self.p: "engineer"})
        self.review = team.Principal("r", "复核人员", False, {self.p: "reviewer"})

    def newdict(self, fn=None):
        rows = dictionary()
        if fn:
            fn(rows)
        test_mapping_agent.enroll(SimpleNamespace(s=self.s, p=self.q), self.to, rows)

    def setup_source(self, project, choice="book_a", base=0):
        system = "仅来源可见"
        mapping_store.save(self.s, project, book(system, choice), base, "归档历史工作簿")
        asset = test_mapping_agent.enroll(SimpleNamespace(s=self.s, p=project), system, dictionary())
        return dict(
            project=project,
            version=base + 1,
            target="T",
            asset=asset,
            scene="B",
            reference="内部档案号 AA-001",
            day="2020-12-01",
            sha=SHA,
            actor="经办",
            note="内部授权编号 P3",
            accepted=True,
            authorized=True,
            **TAGS,
        )

    def call(self, op, params=None, person=None, **kw):
        return interviews.handle(self.s, (params or self.src) | dict(op=op) | kw, person)

    def submit(self, src=None, person=None):
        p = self.call("priorPreview", src, person)
        self.assertEqual(len(p["details"]["fields"]), 4)
        r = self.call("priorSubmit", src, person, token=p["token"])
        return dict(id=r["id"], state=r["state"], token=p["token"])

    def release(self, src=None):
        receipt = self.submit(src)
        self.call("priorDecide", src, **receipt, decision="已发布", actor="复核独立签字人")
        return receipt | dict(state="已发布")

    def scan(self, version=1):
        params = dict(project=self.q, version=version, target="T", actor="接收人")
        scan = self.call("agentScan", params)
        main = scan["candidates"][0]
        return params | dict(
            source=main["id"],
            token=scan["token"],
            table=main["table"],
            asset=main["asset"],
            sources=[main["id"]],
            **TAGS,
        )

    def test_two_projects_mismatch_and_restore_missing_candidates(self):
        args = self.scan()
        empty = self.call("agentDraft", args)
        self.assertFalse(empty["branches"][0]["rows"][1]["options"])
        item = self.release()
        matched = self.call("priorMatch", args, product="comstar")
        self.assertEqual(matched["matched"], 4)
        self.assertEqual(matched["matches"][1]["options"], [dict(source="book_a", rule="直取", count=1)])
        with self.assertRaisesRegex(ValueError, "确认"):
            self.call("agentDraft", args, priors=[matched])
        draft = self.call("agentDraft", args, priors=[matched | dict(confirmed=True)])
        self.assertNotEqual(draft["id"], empty["id"])
        b = draft["branches"][0]
        self.assertEqual(b["stats"]["验收参考"], 4)
        self.assertEqual(b["rows"][1]["options"][0]["column"]["field"], "book_a")
        self.assertEqual(b["rows"][-1]["options"][0]["rule"], "分转元")
        results = json.dumps([matched, draft], ensure_ascii=False)
        for key in [
            self.p,
            self.src["asset"],
            self.src["reference"],
            self.src["note"],
            SHA,
            "仅来源可见",
            "经办",
            "复核独立签字人",
        ]:
            self.assertNotIn(key, results)
        self.assertEqual(self.call("priorMatch", args, topic="FUND")["matched"], 0)
        self.assertEqual(self.call("priorMatch", args, edition="LAB-2")["skipped"], dict(edition=1))
        self.assertEqual(self.call("priorMatch", args, product="DIFF")["matched"], 0)
        self.call("priorStop", **item)
        view = self.call("agentDetail", args, id=draft["id"])
        self.assertTrue(view["withdrawn"])
        self.assertFalse(view["current"])
        self.assertEqual(self.call("priorMatch", args)["matched"], 0)
        with self.assertRaisesRegex(ValueError, "重新匹配"):
            self.call("agentDraft", args, priors=[matched | dict(confirmed=True)])
        with self.assertRaisesRegex(ValueError, "重新分析"):
            self.call("agentReview", args, id=draft["id"], digest=draft["digest"], revision=0)

    def test_history_disagrees_not_a_vote(self):
        self.release()
        self.release(self.setup_source(self.s.new_project("第三方")["id"], "book_b"))
        self.release(self.setup_source(self.s.new_project("第四方")["id"]))
        args = self.scan()
        hit = self.call("priorMatch", args)
        self.assertEqual(hit["conflicts"], 1)
        draft = self.call("agentDraft", args, priors=[hit | dict(confirmed=True)])
        b = draft["branches"][0]
        row = b["rows"][1]
        self.assertEqual(row["status"], "验收分歧")
        self.assertEqual([v["support"] for v in row["options"]], [2, 1])
        self.assertFalse(row["proposed"])

    def test_definition_and_grain_changes_are_not_reused(self):
        self.release()
        self.newdict(lambda rows: rows[1].__setitem__(2, "VARCHAR(12)"))
        r = self.call("priorMatch", self.scan())
        self.assertEqual((r["matched"], r["skipped"]), (3, dict(definition=1)))
        self.newdict(lambda rows: rows[2].__setitem__(5, "Y"))
        r = self.call("priorMatch", self.scan())
        self.assertEqual((r["matched"], r["skipped"]), (0, dict(shape=1)))
        self.newdict()
        v = book()
        v["sheets"][1]["rows"][4][3] = "持仓成本（万元）"
        mapping_store.save(self.s, self.q, v, 1, "更换单位")
        self.assertEqual(self.call("priorMatch", self.scan(2))["matched"], 3)

    def test_gate_two_person_snapshot_and_permissions(self):
        with self.assertRaises(team.Denied):
            self.call("priorIndex", person=team.Principal("g", "访客", False, {self.p: "reader"}))
        with self.assertRaisesRegex(ValueError, "脱敏"):
            self.call("priorPreview", edition="110000000000")
        with self.assertRaisesRegex(ValueError, "预览"):
            self.call("priorSubmit", token="made up")
        item = self.submit(person=self.maker)
        with self.assertRaisesRegex(ValueError, "已有参考"):
            self.submit()
        self.assertFalse(self.call("priorMatch", self.scan())["matched"])
        with self.assertRaises(team.Denied):
            self.call("priorDecide", person=self.maker, **item, decision="已发布")
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.call(
                "priorDecide",
                person=team.Principal("m", "经办人员", False, {self.p: "owner"}),
                **item,
                decision="已发布",
            )
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.call("priorDecide", person=self.review, **item, decision="已发布", sha="7" * 64)
        self.call("priorDecide", person=self.review, **item, decision="已发布")
        with self.assertRaisesRegex(ValueError, "状态"):
            self.call("priorDecide", person=self.review, **item, decision="已退回")
        self.assertEqual(len(self.call("priorView", **item)["events"]), 2)
        self.call("priorStop", person=self.review, **(item | dict(state="已发布")))
        self.assertEqual(len(self.call("priorView", **item)["events"]), 3)
        self.assertEqual(self.call("priorIndex", self.scan())["items"], [])
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.call("priorView", self.scan(), **item)

    def test_missing_evidence_or_wrong_origin(self):
        for kw in [
            dict(asset=self.scan()["asset"]),
            dict(sha=""),
            dict(day="2999-10-01"),
            dict(record="absent"),
            dict(version=1),
            dict(reference=""),
            dict(scene="b"),
            dict(target="B"),
        ]:
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.call("priorPreview", **kw)
        item = self.submit()
        self.call("priorDecide", **item, actor="复核", decision="已退回")
        self.assertFalse(self.call("priorMatch", self.scan())["matched"])

    # Exercise the actual intake, extraction, quality test and delivery register without fake receipts.
    def test_revoke_acceptance_revokes_derived_history(self):
        import time
        from . import test_dossiers, test_extracts, test_requirements, test_quality, test_batches

        q = test_quality.Quality()
        q.service, q.project = self.s, self.p
        q.start("id,amt\n101,8.76\n")
        batch = test_batches.BatchTests()
        batch.s, batch.p = self.s, self.p
        batch.confirm(batch.start(batch.config("101,8.76", "101,8.760")))
        app = test_extracts.ExtractTests()
        app.s, app.p = self.s, self.p
        original = app.upload("r_key,as_of,book_a,amount_fen\n101,2026-11-30,AC,876\n")
        req = dict(version=2, scene="B")
        app.start(
            **req,
            metaTag=app.op("review", **req)["metaTag"],
            digest=app.op("review", **req)["digest"],
            bindings=[dict(key="position", source=dict(id=original["id"]))],
        )
        self.s.submit(
            dict(project=self.p, jobs=[dict(kind="policy", payload=dict(document="第一条 表头说明。"))]),
            seed_time=int(time.time()),
        )
        policy = test_requirements.RegisterTests()
        policy.s, policy.project = self.s, self.p
        asset = policy.op("index")["items"][0]["id"]
        for row in policy.op("matrix", asset=asset)["items"]:
            old = policy.op("detail", id=row["id"])
            data = old["details"] | dict(
                owner="业务岗", due="2026-12-30", category="不适用", conclusion="表头无需单独执行"
            )
            ready = policy.direct(old, "submit", details=data)
            policy.direct(ready, "review", actor="负责人", note="确认为表头")
        packet = test_dossiers.DossierTest()
        packet.s, packet.p, packet.owner, packet.reviewer = (
            self.s,
            self.p,
            team.Principal("a", "甲", False, {self.p: "owner"}),
            self.review,
        )
        key = packet.signed(stage="项目验收", note="试点验收测试")
        with self.assertRaisesRegex(ValueError, "签收"):
            self.call("priorPreview", record=key)
        packet.op("client", self.review, **packet.ref(key)).stream.close()
        packet.op(
            "receipt",
            self.review,
            **packet.ref(key),
            decision="已签收",
            unit="资金部",
            received=interviews._today(),
            note="按清单范围签收",
            reference="已签收001",
        )
        with self.assertRaisesRegex(ValueError, "已登记"):
            self.call("priorPreview", reference="已签收001")
        record = self.release(self.src | dict(record=key))
        args = self.scan()
        hit = self.call("priorMatch", args)
        self.assertEqual(hit["matched"], 4)
        draft = self.call("agentDraft", args, priors=[hit | dict(confirmed=True)])
        packet.op("revoke", self.review, **packet.ref(key), comment="验收范围更正")
        self.assertEqual(self.call("priorMatch", args)["matched"], 0)
        self.assertEqual(self.call("priorView", **record)["state"], "已停用")
        self.assertTrue(self.call("agentDetail", args, id=draft["id"])["withdrawn"])
