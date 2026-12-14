"""Cross-project recipes carry source contracts but no confidential labels or approval decisions."""

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from . import (
    blend_lab as lab,
    mapping_store,
    test_prior as old,
    test_agent_blend as flow,
    test_mapping_agent as data,
)

TAGS = dict(product="FACILITY", edition="LAB-1", topic="LOAN")
VENDORS = ["FACILITY", "PARTY", "LENDING", "MICRO", "ONLINE"]
LOCAL = ["应报范围", "客户档案", "信贷前台", "小微借据", "网贷借据"]


def register(s, project, local=True, alter=None):
    ids = []
    for i, name in enumerate(LOCAL if local else [s[1] for s in lab.loan.SOURCE]):
        rows = lab.dictionary(i)
        if alter:
            alter(i, rows)
        ids.append(data.enroll(SimpleNamespace(s=s, p=project), name, rows))
    return ids


def extra(ids):
    return [dict(asset=k, product=VENDORS[i], edition="LAB-1") for i, k in enumerate(ids) if i]


def source(p, version, ids):
    return dict(
        project=p,
        version=version,
        target="C01",
        scene="P1",
        asset=ids[0],
        reference="仅来源可见的合成验收单 QA-538",
        day="2026-11-26",
        sha=old.SHA,
        actor="经办岗",
        note="仅来源可见的内部授权范围",
        accepted=True,
        authorized=True,
        **TAGS,
        systems=extra(ids),
    )


class Accepted(TestCase):
    call = old.Precedents.call

    def setUp(self):
        t = flow.Blend()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.scalars()
        t.joint()
        t.adopt(t.preview()["token"])
        self.s, self.p, self.q = t.s, t.p, t.q
        a = {r["system"]: r["id"] for r in t.d["pins"]["assets"]}
        self.src = source(self.p, 3, [a[r[1]] for r in lab.loan.SOURCE])
        mapping_store.save(self.s, self.q, lab.interface(), 0, "本项目独立的目标接口")
        self.ids = register(self.s, self.q)

    def search(self):
        args = dict(project=self.q, actor="业务分析", target="C01", version=1)
        scan = self.call("agentScan", args)
        main = next(c for c in scan["candidates"] if c["asset"] == self.ids[0])
        return args | dict(
            table=main["table"],
            source=main["id"],
            sources=[main["id"]],
            asset=main["asset"],
            token=scan["token"],
            kind="assembly-v1",
            systems=extra(self.ids),
            **TAGS,
        )

    def release(self, src=None):
        s = src or self.src
        pre = self.call("priorPreview", s)
        item = self.call("priorSubmit", s, token=pre["token"])
        request = dict(id=item["id"], state=item["state"], token=pre["token"])
        self.call("priorDecide", s, **request, actor="独立复核岗", decision="已发布")
        return request | dict(state="已发布")

    def draft(self, args, recipe, idx=0, **kw):
        return self.call(
            "agentDraft",
            args,
            priors=[{**recipe, "selected": recipe["recipes"][idx]["id"], "confirmed": True, **kw}],
        )

    def test_local_only_and_revocation(self):
        args = self.search()
        self.assertEqual(self.call("priorMatch", args)["matched"], 0)
        item = self.release()
        result = self.call("priorMatch", args)
        self.assertEqual(result["matched"], 8, result["skipped"])
        self.assertEqual(result["conflicts"], 0)
        self.assertEqual(len(result["recipes"]), 1)
        d = self.draft(args, result)
        branch = d["branches"][0]
        self.assertEqual(branch["stats"], {"组合参考": 2, "验收参考": 6})
        self.assertEqual(d["review"]["accepted"], 0)
        view = branch["prior"]["recipe"]
        self.assertEqual([x["system"] for x in view["lanes"] if x["role"] == "主表"], [LOCAL[0]])
        self.assertEqual(len(view["fields"]), 2)
        self.assertEqual(len(view["fields"][0]["picks"]), 3)
        self.assertEqual(view["duplicates"], "全局唯一")
        visible = json.dumps([d, result], ensure_ascii=False)
        for forbidden in (
            item["id"],
            item["token"],
            self.src["reference"],
            self.src["note"],
            self.src["sha"],
            "张专家",
            "借据口径确认会",
            self.p,
            self.src["asset"],
            "统一授信",
            "小微贷系统",
        ):
            self.assertNotIn(forbidden, visible)
        self.call("priorStop", **item)
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.draft(args, result)
        self.assertTrue(self.call("agentDetail", args, id=d["id"])["withdrawn"])

    # The accepted reference describes one whole scene and cannot be split or silently extended.
    def test_reject_partial_contract_or_implicit_composition(self):
        with self.assertRaisesRegex(ValueError, "全部取数系统"):
            self.call("priorPreview", systems=self.src["systems"][:-1])
        with self.assertRaisesRegex(ValueError, "同一系统"):
            self.call("priorPreview", systems=[self.src["systems"][0]] * 2)
        with self.assertRaisesRegex(ValueError, "本项目没有"):
            self.call("priorPreview", systems=extra(self.ids))
        with self.assertRaisesRegex(ValueError, "主表字典"):
            self.call("priorPreview", asset=self.src["systems"][0]["asset"], systems=[])
        self.release()
        args = self.search()
        self.assertEqual(self.call("priorMatch", args, kind="", systems=[])["matched"], 0)
        result = self.call("priorMatch", args, systems=args["systems"][:-1])
        self.assertEqual(result["skipped"], {"product": 1})
        self.assertEqual(result["matched"], 0)
        wrong = deepcopy(args)
        wrong["systems"][-1]["edition"] = "LAB-2"
        self.assertEqual(self.call("priorMatch", wrong)["skipped"], {"edition": 1})
        prior = self.call("priorMatch", args)
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.draft(args, prior, selected="替换取法")
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.draft(args, prior, systems=wrong["systems"])
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.draft(args, prior, confirmed=False)

    def test_changed_unit_and_grain_and_fresh_extra_channel(self):
        self.release()
        old = self.search()
        hit = self.call("priorMatch", old)
        rows = lab.dictionary(4)
        rows[-1][3] = "含息贷款本金（万元）"

        def replace(new):
            self.ids[4] = data.enroll(SimpleNamespace(s=self.s, p=self.q), LOCAL[4], new)
            return self.call("priorMatch", self.search())

        drift = replace(rows)
        self.assertFalse(drift["matched"])
        self.assertEqual(drift["skipped"], {"definition": 1})
        with self.assertRaisesRegex(ValueError, "变更"):
            self.draft(old, hit)
        rows = lab.dictionary(4)
        rows[1][5] = "Y"
        drift = replace(rows)
        self.assertEqual(drift["matched"], 0)
        self.assertEqual(drift["skipped"], {"grain": 1})
        replace(lab.dictionary(4))
        data.enroll(SimpleNamespace(s=self.s, p=self.q), "客户渠道四", lab.dictionary(4))
        args = self.search()
        ready = self.call("priorMatch", args)
        self.assertEqual(ready["matched"], 8)
        self.assertEqual([len(t["pending"]) for t in ready["recipes"][0]["fields"]], [1, 1])
        args["systems"].append(
            dict(
                asset=next(
                    a["id"] for a in self.call("agentScan", args)["assets"] if a["system"] == "客户渠道四"
                ),
                product="ONLINE",
                edition="LAB-1",
            )
        )
        self.assertEqual(self.call("priorMatch", args)["skipped"], {"ambiguous": 1})

    def test_divergence_distinct_projects_and_donor_order(self):
        self.release()
        alt = self.s.new_project("额外合成项目")["id"]
        original = mapping_store.load(self.s, self.p)["book"]
        tables = {s["name"]: s["rows"] for s in original["sheets"]}
        for term in tables["字段组成"][1:]:
            if term[1] == "F07" and term[2] == "D01":
                term[5] = "减"
        mapping_store.save(self.s, alt, original, 0, "另一取法")
        self.release(source(alt, 1, register(self.s, alt, False)))
        args = self.search()
        result = self.call("priorMatch", args)
        self.assertEqual((result["disputed"], result["conflicts"]), (["F07"], 1))
        self.assertEqual([v["count"] for v in result["recipes"]], [1, 1])
        with self.assertRaisesRegex(ValueError, "不同的已验收取法"):
            self.draft(args, result)
        first = self.draft(args, result, compared=True)
        other = self.draft(args, result, 1, compared=True)
        self.assertNotEqual(first["digest"], other["digest"])
        self.assertEqual(first["branches"][0]["stats"]["验收分歧"], 1)

    def test_no_literals_and_only_protected_tokens(self):
        self.release()
        with self.s.db() as db:
            pub = json.loads(
                db.execute("SELECT payload FROM mapping_precedents WHERE project=?", (self.p,)).fetchone()[0]
            )["public"]
            encoded = json.dumps(pub, ensure_ascii=False)
            for text in (
                "LOAN",
                "principal",
                "小微",
                "客户",
                "贷",
                "0001",
                "report_day",
                "全行借据",
                "主体",
                "P1",
                "D01",
                "F08",
            ):
                self.assertNotIn(text, encoded)
        revised = mapping_store.load(self.s, self.p)["book"]
        table = next(v for v in revised["sheets"] if v["name"] == "取数场景")
        table["rows"][1][3] = "report_day = :date AND org_id = '001'"
        mapping_store.save(self.s, self.p, revised, 3, "有本地范围")
        with self.assertRaisesRegex(ValueError, "含固定值"):
            self.call("priorPreview", version=4)

    def test_reconciled_choices_and_signed_receipt(self):
        from zipfile import ZipFile
        from . import prior_recipes, etl_design

        self.release()
        args = self.search()
        result = self.call("priorMatch", args)
        d = self.draft(args, result)
        b = d["branches"][0]
        scope_args = dict(
            id=d["id"],
            digest=d["digest"],
            expert="独立业务岗",
            evidence="本地复核单 L11",
            note="按时点核对三路借据",
            scene=b["id"],
        )
        rev = 0

        def sign(name, **kw):
            nonlocal rev
            a = self.call("agentReview", args, decision=name, revision=rev, **scope_args, **kw)
            rev = a["revision"]
            return a

        sign("纳入", where=b["blend"]["where"])
        for r in b["rows"][:6]:
            sign("采纳", field=r["id"], option=r["options"][0]["id"])
        plan = flow.assemble(b)
        state = sign("组合采纳", assembly=plan)
        scope = state["scopes"][b["id"]]
        same = prior_recipes.reconcile(b, scope)
        self.assertEqual((same["matched"], same["changed"]), (8, 0), same)
        x = deepcopy(scope)
        x["where"] = "report_day = :date AND org_id = '008'"
        self.assertEqual(prior_recipes.reconcile(b, x)["changed"], 8)
        next(iter(plan["fields"]["F07"]["picks"].values()))["direction"] = "减"
        plan["replace"] = True
        sign("组合采纳", assembly=plan)
        with ZipFile(self.call("agentSheet", args, id=d["id"], digest=d["digest"]).stream) as z:
            self.assertIn("验收组合参考", z.read("xl/workbook.xml").decode())
            self.assertIn(
                "加减方向", b"".join(z.read(n) for n in z.namelist() if n.endswith(".xml")).decode()
            )
        pre = self.call("agentPreview", args, **scope_args, revision=rev, slot="P1")
        receipt = pre["scenes"][0]["reference"]
        self.assertEqual((receipt["matched"], receipt["changed"]), (7, 1))
        self.assertEqual(next(v for v in receipt["fields"] if v["field"] == "F07")["changes"], ["加减方向"])
        self.call(
            "agentApply",
            args,
            **scope_args,
            revision=rev,
            slot="P1",
            confirm=True,
            token=pre["token"],
            reason="确认本地变更",
        )
        generated = mapping_store.load(self.s, self.q)["book"]
        v = etl_design.Workbook(generated, 2, lab.loan.DAY)
        self.assertTrue(v.scene("P1").info["ready"])
        self.assertIn("本地调整", next(col for _, col in v.links["P1"] if col[1] == "F07")[12])

    # Restore a legitimate accounting alias from a verified contract only.
    def test_restore_opaque_aggregate_only_on_exact_accepted_definition(self):
        original = mapping_store.load(self.s, self.p)["book"]
        rows = lab.dictionary(4)
        new = "A803"
        label = "账项803（万元）"
        old_name = rows[-1][1]
        rows[-1][1] = new
        rows[-1][3] = label
        sheets = {v["name"]: v["rows"] for v in original["sheets"]}
        for v in sheets["源字段目录"][1:]:
            if v[2] == old_name:
                v[2:4] = [new, label]
        for v in sheets["字段组成"][1:]:
            if v[3] == old_name:
                v[3] = new
        mapping_store.save(self.s, self.p, original, 3, "旧系统科目映射")
        version = data.enroll(SimpleNamespace(s=self.s, p=self.p), lab.loan.SOURCE[4][1], rows)
        self.src["systems"][-1]["asset"] = version
        self.src["version"] = 4
        self.ids[4] = data.enroll(SimpleNamespace(s=self.s, p=self.q), LOCAL[4], rows)
        args = self.search()
        before = self.call("agentDraft", args)["branches"][0]
        self.assertEqual(before["rows"][6]["blend"], 2)
        self.release()
        found = self.call("priorMatch", args)
        self.assertEqual(found["matched"], 8, found["skipped"])
        after = self.draft(args, found)["branches"][0]
        self.assertEqual(after["rows"][6]["blend"], 3)
        self.assertEqual(after["rows"][6]["options"][0]["column"]["field"], "A803")
        self.assertIn("验收定义", after["rows"][6]["options"][0]["why"])
        self.assertFalse(after["rows"][6]["proposed"])
        self.assertEqual(
            len([v for v in after["prior"]["recipe"]["fields"][0]["picks"].values() if v["restored"]]), 1
        )

    # Opaque upstream codes can remove both the subject hit and the helper topology.
    def test_three_opaque_amounts_without_a_count_column(self):
        original = mapping_store.load(self.s, self.p)["book"]
        target = lab.interface()
        self.q = self.s.new_project("合成内部科目")["id"]
        for book in (original, target):
            for s in book["sheets"]:
                if s["name"] in ("目标字段", "字段映射", "字段组成"):
                    s["rows"] = [r for r in s["rows"] if r[1] != "F08"]
        tables = {s["name"]: s["rows"] for s in original["sheets"]}
        keys = []
        for i, (_, sys, *_) in enumerate(lab.loan.SOURCE):
            rows = lab.dictionary(i)
            if i >= 2:
                c = rows[-1]
                previous = c[1]
                c[1] = "K80" + str(i)
                c[3] = c[3].replace("未偿本金", "账项 " + str(i))
                for r in tables["源字段目录"][1:]:
                    if r[2] == previous:
                        r[2:4] = [c[1], c[3]]
                for r in tables["字段组成"][1:]:
                    if r[3] == previous:
                        r[3] = c[1]
                self.src["systems"][i - 1]["asset"] = data.enroll(
                    SimpleNamespace(s=self.s, p=self.p), sys, rows
                )
            keys.append(data.enroll(SimpleNamespace(s=self.s, p=self.q), LOCAL[i], rows))
        self.ids = keys
        mapping_store.save(self.s, self.p, original, 3, "定义一致的科目")
        self.src["version"] = 4
        mapping_store.save(self.s, self.q, target, 0, "无笔数")
        args = self.search()
        before = self.call("agentDraft", args)["branches"][0]
        self.assertIsNone(before["blend"])
        self.assertEqual(before["rows"][6]["total"], 0)
        self.release()
        found = self.call("priorMatch", args)
        self.assertEqual(found["matched"], 7, found["skipped"])
        after = self.draft(args, found)["branches"][0]
        self.assertEqual(after["rows"][6]["blend"], 3)
        self.assertEqual(
            {r["column"]["field"] for r in after["rows"][6]["options"]}, {"K802", "K803", "K804"}
        )
        self.assertEqual(after["blend"]["topics"][0]["unit"], "元")
        self.assertEqual(len(after["blend"]["topics"][0]["routes"]), 3)
        self.assertEqual(after["rows"][6]["proposed"], "")
        self.assertIsNone(self.call("agentDraft", args)["branches"][0]["blend"])

    def test_lab_evidence_reserved_for_practice(self):
        from . import prior_lab
        from hashlib import sha256

        sha = sha256(prior_lab.RECORD.encode("utf-8-sig")).hexdigest()
        with self.assertRaisesRegex(ValueError, "DEMO.LOAN"):
            self.call("priorPreview", sha=sha)
        self.assertTrue(self.call("priorPreview", sha=sha, topic="DEMO.LOAN")["details"]["practice"])
