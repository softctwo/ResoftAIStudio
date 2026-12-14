"""Sample disambiguation uses exact target keys. A prior filing can corroborate only its own consistency."""

import io
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from zipfile import ZipFile
from . import materials, mapping_store, probe_lab as lab, probe_compute, team
from . import test_agent_review as base, test_mapping_agent


class Probe(unittest.TestCase):
    call, save, start, edit, preview, adopt = (
        base.Review.call,
        base.Review.save,
        base.Review.start,
        base.Review.edit,
        base.Review.preview,
        base.Review.adopt,
    )

    def setUp(self):
        test_mapping_agent.Agent.setUp(self)
        self.start(True)
        self.branch = {b["main"]["system"]: b["id"] for b in self.d["branches"]}
        self.pins = dict(id=self.d["id"], digest=self.d["digest"])
        self.web = self.branch["网贷系统"]

    def accept(self, where="as_of = :date"):
        for scene in self.branch.values():
            self.edit("纳入", scene=scene, where=where, allRows=not where)

    def upload(self, raw, name):
        doc = materials.store(self.s, self.p, name + ".csv", len(raw), io.BytesIO(raw))
        return {k: doc[k] for k in ("id", "sha")}

    def request(self, content=None):
        inputs = lab.files(content)
        bindings = {self.branch[x]: self.upload(v, x) for x, v in zip(lab.SYSTEMS, inputs[:3], strict=True)}
        return self.pins | dict(
            confirmed=True,
            day=lab.DAY,
            role="独立凭据",
            basis="授权仅核对本金",
            bindings=bindings,
            field="F7",
            revision=self.k["revision"],
            baseline=self.upload(inputs[-1], "业务凭据"),
        )

    def perform(self, args):
        return self.call("agentProbe", **args)

    def test_distinguish_useful_rows_without_sample_values_or_decisions(self):
        self.accept()
        params = self.request()
        result = self.perform(params)
        e = result["evidence"]
        self.assertEqual(result["id"], self.perform(params)["id"])
        self.assertTrue(e["covered"])
        self.assertEqual(e["baseline"]["comparable"], 8)
        online = next(v for v in e["branches"] if v["scene"] == self.web)
        self.assertEqual(online["status"], "有区分证据")
        cols = {
            c["column"]: c
            for b in result["plan"]["branches"]
            if b["scene"] == self.web
            for c in b["candidates"]
        }
        self.assertEqual(online["contrast"], cols["unpaid_fen"]["option"])
        self.assertEqual(sorted(c["different"] for c in online["columns"]), [0, 2])
        self.assertNotIn("203.05", str(result))
        self.assertNotIn("0006", str(e["baseline"]))
        self.assertTrue(result["demo"])
        self.assertEqual(result, self.call("agentProbeRead", **self.pins, probe=result["id"]))
        self.assertEqual(len(self.call("agentProbePlan", **self.pins)["history"]), 1)
        self.assertEqual(self.call("agentDetail", **self.pins)["review"]["revision"], 3)
        with self.call("agentProbeFile", **self.pins, probe=result["id"]).stream as raw, ZipFile(raw) as z:
            text = b"".join(z.read(n) for n in z.namelist() if n.endswith("xml")).decode()
            self.assertIn("unpaid_fen", text)
            self.assertIn("本列相符", text)
            self.assertNotIn("203.05", text)
            self.assertIsNone(z.testzip())
        self.assertEqual(len(mapping_store.load(self.s, self.p)["versions"]), 2)

    def test_cross_system_collision_excludes_both_and_retains_orphan(self):
        params = self.request()
        params["bindings"][self.web] = self.upload(lab.overlap(), "重号")
        e = self.perform(params)["evidence"]
        self.assertEqual(e["totals"]["crossKeys"], 1)
        self.assertEqual(e["baseline"]["orphan"], 1)
        self.assertEqual(e["baseline"]["paired"], 6)
        self.assertEqual(sum(v["cross"] for v in e["branches"]), 2)
        self.assertFalse(any(v["contrast"] for v in e["branches"]))

    def test_no_auto_choice_for_equal_samples_history_bad_currency_or_blank(self):
        self.accept()
        raw = lab.rows()
        for r in raw[2]:
            r[4] = r[3]
        e = self.perform(self.request(raw))["evidence"]
        self.assertIn("样本无法区分", str(e))
        e = self.perform(self.request() | dict(role="历史报送"))["evidence"]
        self.assertTrue(all(v["status"] == "仅复现历史" for v in e["branches"]))
        raw = lab.rows()
        raw[1][0][2] = "USD"
        raw[2][1][-1] = ""
        raw[2][2][-1] = "1.01"
        raw[0].append(["0002", "2026-10-31", "CNY", "9"])
        raw[3][0][-1] = "零"
        e = self.perform(self.request(raw))["evidence"]
        self.assertEqual(e["baseline"]["orphan"], 1)
        self.assertEqual(e["baseline"]["invalidBaseline"], 1)
        self.assertEqual(sum(b["filtered"] for b in e["branches"]), 1)
        self.assertEqual(sum(c["invalid"] for b in e["branches"] for c in b["columns"]), 2)
        self.assertFalse(any(v["contrast"] for v in e["branches"]))

    def test_repeats_selected_or_missing_dimensions_and_date(self):
        v = lab.rows()
        v[0].append(v[0][0])
        v[1][0][0] = ""
        v[-1][3][1] = "2026-10-31"
        v[-1].append(v[-1][0])
        e = self.perform(self.request(v))["evidence"]
        self.assertEqual(e["totals"]["repeatKeys"], 1)
        self.assertEqual(e["totals"]["repeatBaseline"], 1)
        self.assertEqual(sum(b["invalid"] for b in e["branches"]), 1)
        self.assertEqual(e["baseline"]["invalid"], 1)
        self.assertEqual(e["baseline"]["comparable"], 6)
        self.assertEqual(sum(b["paired"] for b in e["branches"]), 6)

    def test_evidence_withdrawal_permissions_and_concurrent_scan(self):
        params = self.request()
        with self.assertRaises(team.Denied):
            self.call("agentProbe", team.Principal("r", "只读", False, {self.p: "viewer"}), **params)
        for patching in [
            dict(confirmed=False),
            dict(field="F1"),
            dict(revision=True),
            dict(bindings={}),
            dict(role="凭感觉"),
            dict(baseline=params["bindings"][self.web]),
            dict(project=self.q),
        ]:
            with self.subTest(keys=list(patching)), self.assertRaises(ValueError):
                self.perform(params | patching)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(self.perform, [params, params])
        self.assertEqual(first["id"], second["id"])
        self.assertIn("范围待核", str(first["evidence"]))
        self.assertFalse(list((self.s.root / self.p).glob(".sample-*")))
        with self.assertRaises(ValueError):
            materials.drop(self.s, self.p, params["baseline"]["id"])

    # Evidence can inform an expert, but is never itself an adoption.
    def test_projected_snapshot_can_be_cited_and_is_checked_again_on_adoption(self):
        self.accept()
        args = self.request()
        result = self.perform(args)
        quote = dict(id=result["id"], digest=result["digest"])
        online = next(x for x in result["evidence"]["branches"] if x["scene"] == self.web)
        option = online["contrast"]
        with self.assertRaisesRegex(ValueError, "核样"):
            self.edit("采纳", scene=self.web, option=option, field="F7", probe=quote | dict(digest="x"))
        for b in self.d["branches"]:
            for r in b["rows"]:
                if r["id"] in ("F8", "F9"):
                    continue
                params = dict(scene=b["id"], option=r["options"][0]["id"], field=r["id"])
                if b["id"] == self.web and r["id"] == "F7":
                    params.update(option=option, probe=quote)
                self.edit("采纳", **params)
            self.edit("剩余补访", scene=b["id"], fields=["F8", "F9"])
        stored = self.call("agentDetail", **self.pins)
        decision = stored["review"]["scopes"][self.web]["fields"]["F7"]
        self.assertIn(result["id"][:12], decision["evidence"])
        self.assertEqual(decision["option"], option)
        plan = self.preview()
        with self.s.db() as db:
            path = materials.verify(self.s, self.p, materials.get(db, self.p, args["baseline"]["id"]))
        raw = path.read_bytes()
        path.write_bytes(raw + b"x")
        with self.assertRaises(ValueError):
            self.adopt(plan["token"])
        path.write_bytes(raw)
        self.assertEqual(self.adopt(plan["token"])["version"], 3)
        self.assertIn(result["id"][:12], str(mapping_store.load(self.s, self.p)["book"]))

    def test_changed_filter_one_branch_and_concurrent_revision(self):
        self.accept()
        params = self.request()
        result = self.perform(params)
        self.edit("纳入", scene=self.web, where="as_of=:date AND ccy='CNY'")
        self.assertFalse(self.call("agentProbeRead", **self.pins, probe=result["id"])["current"])
        with self.assertRaisesRegex(ValueError, "评审记录"):
            self.perform(params)
        raw = probe_compute.scan

        def conflict(*args):
            v = raw(*args)
            self.edit("纳入", scene=self.web, allRows=True)
            return v

        with patch.object(probe_compute, "scan", conflict), self.assertRaisesRegex(ValueError, "评审记录"):
            self.perform(self.request())
        self.assertEqual(len(self.call("agentProbePlan", **self.pins)["history"]), 1)

    def test_single_branch_cents_equal_blanks_not_proof_and_sql_filter(self):
        self.accept("as_of=:date AND ccy IN ('CNY','USD') AND loan_no IS NOT NULL")
        for sid in list(self.branch.values())[:2]:
            self.edit("排除", scene=sid)
        data = lab.rows()
        data[3] = data[3][-3:]
        data[2][1][-1] = " "
        data[2][2][-1] = ""
        args = self.request(data)
        args["bindings"] = {self.web: args["bindings"][self.web]}
        e = self.perform(args)["evidence"]
        self.assertEqual(e["branches"][0]["status"], "缺有效反例")
        self.assertEqual(e["branches"][0]["comparable"], 3)
        self.assertEqual(e["branches"][0]["contrast"], "")
        self.assertEqual(probe_compute.convert("20240229", "日期转换"), "2024-02-29")
        self.assertIsNone(probe_compute.convert("20260229", "日期转换"))
        self.assertEqual(probe_compute.convert("-000007", "分转元"), "-0.07")
        self.assertIsNone(probe_compute.convert("1.001", "分转元"))

    def test_model_can_only_order_fixed_questions_and_sees_no_business_values(self):
        from . import local_model

        v = self.request()
        v["bindings"][self.web] = self.upload(lab.overlap(), "交叉")
        result = self.perform(v)
        args = self.pins | dict(probe=result["id"], model=True)
        with patch.object(local_model, "_generate", return_value={"focus": "覆盖差异"}) as model:
            r = self.call("agentProbeModel", **args)
        self.assertEqual(r["mode"], "本机模型排序")
        self.assertEqual(r["items"][0]["topic"], "覆盖差异")
        self.assertTrue(all(type(x) is int for x in model.call_args.args[1].values()))
        for word in ("203.05", "unpaid_fen", self.web, "贷款本金", "授权仅核对本金"):
            self.assertNotIn(word, str(model.call_args))
        with patch.object(local_model, "_generate", return_value={"focus": "直接修改并入版"}):
            r = self.call("agentProbeModel", **args)
        self.assertNotIn("修改", str(r))
        self.assertIn("规则排序", r["mode"])

    def test_empty_branch_or_failed_import_never_commits_a_proof(self):
        v = self.request()
        with patch.object(probe_compute, "MAX_PER", 2), self.assertRaisesRegex(ValueError, "核样上限"):
            self.perform(v)
        with self.assertRaisesRegex(ValueError, "缺少列"):
            self.perform(v | dict(baseline=self.upload(b"a,b,c\n1,2,3", "other")))
        with self.s.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM proposal_probes").fetchone()[0], 0)
        self.assertFalse(list((self.s.root / self.p).glob(".sample-*")))

    # Where several plausible fields exist the reviewer needs actual counterexamples, not synthetic ones.
    def test_balance_the_three_counters_even_with_duplicates_and_missing_values(self):
        self.accept()
        data = lab.rows()
        data[2][1][-2] = ""
        data[2][2][-1] = ""
        data[0].append(data[0][0][:3] + ["not-an-amount"])
        e = self.perform(self.request(data))["evidence"]
        for part in e["branches"]:
            for c in part["columns"]:
                self.assertEqual(sum(c[k] for k in ("equal", "different", "invalid")), part["comparable"])
        self.assertFalse(any(v["contrast"] for v in e["branches"]))
        self.assertEqual(next(x["status"] for x in e["branches"] if x["scene"] == self.web), "金额待核")

    def test_one_pending_scope_prevents_positive_evidence_label_in_other_branches(self):
        self.edit("纳入", scene=self.web, allRows=True)
        e = self.perform(self.request())["evidence"]
        self.assertEqual({b["status"] for b in e["branches"]}, {"范围待核"})
        self.assertFalse(any(b["contrast"] for b in e["branches"]))

    def test_non_key_currency_and_unmapped_explicit_dimensions_are_not_ignored(self):
        plan = dict(day="", currency="")
        constraints = probe_compute.extra_dimensions(
            ["ID", "REPORT_DATE", "other", "CCY"], plan, dict(day=lab.DAY, currency="CNY")
        )
        self.assertEqual([x[0] for x in constraints], [1, 3])
        self.assertNotIn("USD", constraints[1][1])
        self.assertNotIn("2026-10-30", constraints[0][1])
        a, b = probe_compute.stats(None), probe_compute.stats(None)
        self.assertFalse(probe_compute.compare(a, ("s", 0, 2, "USD", "[]"), ("s", -1, 4, "CNY", "[]"), b))
        self.assertEqual(a["invalid"], 1)
        self.assertEqual(b["comparable"], 0)

    def test_xlsx_second_sheet_reordered_fields_and_multirow_header_keep_coordinates(self):
        from .meeting_export import sheet
        from .mapping_excel import write_workbook

        self.accept()
        args = self.request()
        data = lab.rows()[3]
        tabs = [
            sheet("概要", ["说明", "版本"], [["合成核样", "1"]], [20, 20]),
            sheet(
                "金额",
                ["日期说明", "合成快照", "保留", "保留列"],
                [["AS_OF", "principal", "CCY", "loan_no"], *[[a[1], a[3], a[2], a[0]] for a in data]],
                [16, 18, 12, 14],
            ),
        ]
        raw = write_workbook(tabs)
        doc = materials.store(self.s, self.p, "合成明细.xlsx", len(raw), io.BytesIO(raw))
        args["baseline"] = dict(id=doc["id"], sha=doc["sha"], header=2, sheet="金额")
        e = self.perform(args)["evidence"]
        self.assertTrue(e["covered"])
        part = next(x for x in e["branches"] if x["scene"] == self.web)
        self.assertEqual(next(k["baseline"] for c in part["columns"] for k in c["against"].values()), 10)
        args["baseline"].update(sheet="概要")
        with self.assertRaises(ValueError):
            self.perform(args)
