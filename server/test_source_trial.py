"""A real two-branch loan group, historical reconciliation, independent answers and draft field trial."""

import base64
from copy import deepcopy
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from . import materials, mapping_excel, source_trial_run, source_trial

from . import (
    test_extract_merge as merge,
    test_delta_bundle as bundle,
    test_batches as batch,
    mapping_store,
    test_extracts,
    team,
)


class Loan(TestCase):
    def setUp(self):
        batch.BatchTests.setUp(self)
        mapping_store.save(self.s, self.p, test_extracts.example(), 0, "访谈首版")
        self.maker = team.Principal("m", "核实甲", False, {self.p: "tester"})
        self.g = merge.Merges()
        self.g.s = self.s
        self.g.p = self.p

    call = bundle.Bundle.call
    op = bundle.Bundle.op
    work = bundle.Bundle.work
    scope = bundle.Bundle.scope
    upload = bundle.Bundle.upload
    source = bundle.Bundle.source
    start = bundle.Bundle.start
    config = bundle.Bundle.config
    items = bundle.Bundle.items
    done = bundle.Bundle.done
    setup = bundle.Bundle.setup
    preview = bundle.Bundle.preview
    apply = bundle.Bundle.apply

    def loan(self, edits=None):
        self.files = self.g.demo()
        if edits:
            raw = materials.verify(self.s, self.p, self.files[3]).read_text(encoding="utf-8-sig")
            for a, b in edits.items():
                self.assertIn(a, raw)
                raw = raw.replace(a, b)
            data = raw.encode()
            self.files[3] = materials.store(self.s, self.p, "演练总账.csv", len(data), BytesIO(data))
        demos = materials._example_digests() | {self.files[3]["sha"]}
        with patch.object(materials, "_example_digests", return_value=demos):
            self.group = self.g.submit_lab(self.files[3])
        self.result = self.g.publish(self.g.run_check(self.g.plan(self.group)))
        pair = batch.pair
        self.run1 = self.start(
            dict(
                name="代理与自营两类贷款",
                date="2026-11-30",
                mode="detail",
                scheme="历史报送",
                units=pair("元"),
                keys=[pair("account_id"), pair("as_of")],
                groups=[pair(k) for k in ("org_code", "item_code", "currency")],
                value=pair("balance"),
                left=dict(id=self.result["output"]["id"]),
                right=dict(id=self.files[4]["id"]),
            )
        )
        work = self.setup(self.scope(self.run1))
        params = dict(
            config=dict(
                source=dict(id=self.files[5]["id"]),
                keys=["account_id", "as_of"],
                day="as_of",
                currency="currency",
                fixed="CNY",
                reportDay="2026-11-30",
                basis="贷款底数及调整依据",
            ),
            amounts={
                role: dict(amount=col, unit="元")
                for role, col in [
                    ("base", "base_yuan"),
                    ("ledger", "ledger_yuan"),
                    ("before", "before_adjustment_yuan"),
                ]
            },
        )
        work["form"] = self.apply(work, params, self.preview(work, params))["form"]
        return work

    # Draft-only trials
    def trial(self, b=None):
        b = b or self.loan()
        p = self.op("sourceChoices", self.maker, **b)
        g = p["groups"][0]
        return p, dict(
            **b,
            token=p["token"],
            confirmed=True,
            selected=g["id"],
            candidate="principal_fen",
            basis="核实代理贷款是否含息",
        )

    def test_single_recompiled_field_no_write_and_project_sheet(self):
        p, v = self.trial()
        self.assertEqual(p["skipped"], {"本次缺失、重复或金额不可比": 1})
        self.assertEqual([(x["scene"], x["eligible"]) for x in p["groups"]], [("LOAN_B", 2), ("LOAN_A", 1)])
        old = mapping_store.load(self.s, self.p)
        with patch.object(source_trial_run, "execute", wraps=source_trial_run.execute) as run:
            x = self.op("sourceTrial", self.maker, **v)
            d = self.op("sourceSheet", self.maker, result=x["stamp"], **v)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(mapping_store.load(self.s, self.p), old)
        self.assertEqual(x["statuses"], {"消除偏离": 1, "保持相符": 1})
        self.assertEqual(x["counts"]["outside"], 4)
        self.assertEqual(x["counts"]["outsideChanged"], 0)
        self.assertEqual(x["rows"][0]["movement"], "-125")
        self.assertEqual(x["rows"][0]["trial"], "8001.36")
        self.assertEqual(x["rows"][0]["raw"], "800136")
        with d.stream as f:
            book = mapping_excel.read_workbook("试算.xlsx", base64.b64encode(f.read()).decode())
        self.assertEqual(len(book["sheets"]), 4)
        self.assertEqual(book["sheets"][2]["rows"][1][5:9], ["800136", "8126.36", "8001.36", "-125"])
        self.assertNotIn("000007 / ", str(book))
        self.assertIn(x["stamp"], str(book))
        self.assertFalse(list((self.s.root / self.p / "extracts").glob(".trial-*")))

    def test_sibling_remains_untouched_and_cannot_claim_improvement(self):
        p, v = self.trial()
        x = self.op("sourceTrial", self.maker, **(v | dict(selected=p["groups"][1]["id"])))
        self.assertEqual(x["counts"]["changed"], 0)
        self.assertEqual(x["counts"]["held"], 1)
        self.assertIn("暂无", x["advice"])

    def test_new_mismatch_and_unverified_impact(self):
        _, v = self.trial(self.loan({",B,700119": ",B,700120", ",B,1000170": ",B,1000179"}))
        x = self.op("sourceTrial", self.maker, **v)
        self.assertEqual(x["counts"]["outsideChanged"], 1)
        self.assertEqual(x["counts"]["changed"], 3)
        self.assertEqual(x["counts"]["regressed"], 1)
        self.assertIn("新增偏离", x["advice"])
        self.assertEqual(x["rows"][1]["movement"], "0.09")

    def test_rejects_missing_physical_field_or_bad_candidate_amount(self):
        for bad, reason in [({"principal_fen": "paid_fen"}, "缺少列"), ({",B,700119": ",B,invalid"}, "拦截")]:
            with self.subTest(reason=reason):
                t = Loan()
                t.setUp()
                self.addCleanup(t.doCleanups)
                _, v = t.trial(t.loan(bad))
                with self.assertRaisesRegex(ValueError, reason):
                    t.op("sourceTrial", t.maker, **v)
                self.assertFalse(list((t.s.root / t.p / "extracts").glob(".trial-*")))

    def test_candidate_guard_and_permission(self):
        p, v = self.trial()
        for extra in [
            dict(token="bad"),
            dict(confirmed=1),
            dict(basis="无"),
            dict(selected="OTHER"),
            dict(candidate="balance_fen"),
            dict(candidate="acct_no"),
            dict(candidate="A+1"),
        ]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.op("sourceTrial", self.maker, **(v | extra))
        with self.assertRaises(team.Denied):
            self.op("sourceChoices", team.Principal("r", "查看", False, {self.p: "viewer"}), **v)
        x = self.op("sourceTrial", self.maker, **v)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("sourceSheet", self.maker, result=x["stamp"], **(v | dict(basis="其他访谈依据")))
        self.assertEqual(len(p["groups"][0]["candidates"]), 1)

    def test_manual_values_and_copy_of_input_cannot_establish_independence(self):
        b = self.loan()
        no = deepcopy(b)
        del no["form"]["lookups"]["base"]
        p, v = self.trial(no)
        self.assertFalse(any(g["eligible"] for g in p["groups"]))
        with self.assertRaisesRegex(ValueError, "复算底稿"):
            self.op("sourceTrial", self.maker, **v)
        raw = materials.verify(self.s, self.p, self.files[3]).read_bytes()
        alias = materials.store(self.s, self.p, "另存为独立复算.csv", len(raw), BytesIO(raw))
        import json

        proof = {
            "math": {
                "items": [
                    dict(ref="r", expected="5", comparable=True, base="5", scope="", ledger="", receipt="")
                ]
            },
            "matches": [dict(config=dict(kind="base"), rows=[dict(ref="r")], sha=alias["sha"])],
        }
        child = dict(config=json.dumps(dict(bindings=[self.files[3]])))
        self.assertIn("原件相同", source_trial.corroborate(proof, [child])["r"]["reason"])

    def test_detects_tamper_even_after_cached_trial(self):
        _, v = self.trial()
        r = self.op("sourceTrial", self.maker, **v)
        path = materials.verify(self.s, self.p, self.files[3])
        path.write_bytes(path.read_bytes().replace(b"800136", b"800137"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.op("sourceSheet", self.maker, result=r["stamp"], **v)
