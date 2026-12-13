"""Counterexample testing should improve the business examples without promoting a Mapping revision."""

from __future__ import annotations

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import (
    team,
    trial_compute,
    trial_probe,
    trial_sheet,
    trial_variants,
    etl_runtime,
    test_meeting_links as multi,
    test_meeting_trials as trials,
)


def supplemented(packet):
    """Independently hand-calculated examples, one unmatched client and one missing balance."""
    proposal = deepcopy(packet)
    rows = proposal["data"]
    rows["inputs"][0].extend(
        [
            dict(id="A07", values=["0007", "01", "-1", "cny", None, "9999", "2026-11-30", "SELF"]),
            dict(id="A08", values=["0008", "01", None, "cny", "0003", "0002", "2026-11-30", "SELF"]),
        ]
    )
    rows["cases"].extend(
        [
            dict(
                id="A07",
                expect="纳入",
                focus="关联",
                field="",
                reason="",
                note="同机构不同客户，不应取得 A01 的行业或电话",
                values=["0007", "01", "-0.01", "CNY", "2026-11-30", None, None],
            ),
            dict(
                id="A08",
                expect="拦截",
                focus="空值",
                field="BALANCE",
                reason="必填字段为空",
                note="空本金金额无权视作零",
            ),
        ]
    )
    return proposal


class Probe(TestCase):
    setUp = multi.MultiMeeting.setUp
    op = multi.MultiMeeting.op
    analyze = multi.MultiMeeting.analyze
    approve = multi.MultiMeeting.approve
    ready = multi.MultiMeeting.ready
    inspect = trials.Verification.inspect
    run_case = trials.Verification.run_case

    def run_probe(self, d, packet, **opt):
        return self.op("trialProbe", self.eng, **d, trialId=packet["header"]["id"], **opt)

    def test_detect_independently_and_prove_no_impact_on_draft(self):
        d = self.ready()
        c = self.run_case(d)
        before = self.op("preview", self.eng, **d)
        value = self.run_probe(d, c)
        self.assertEqual(value["counts"], dict(hit=12, block=1, gap=2))
        items = value["items"]
        self.assertEqual(items[0]["ids"], ["A05"])
        self.assertEqual(items[1]["ids"], ["A04"])
        self.assertIn("关联键重复", items[3]["reason"])
        self.assertFalse(items[3]["ids"])
        self.assertEqual(items[4]["state"], trial_probe.GAP)
        cents = items[7]
        self.assertEqual(cents["refs"], [10])
        self.assertEqual(cents["ids"], ["A01", "A03"])
        self.assertEqual(cents["evidence"][0]["position"], "E5")
        self.assertIn("90071992547409.93", cents["evidence"][0]["expected"])
        self.assertEqual(self.run_probe(d, c), value)
        self.assertEqual(before, self.op("preview", self.eng, **d))
        self.assertEqual(self.op("list")["total"], 1)
        self.assertEqual(c, self.op("trialDetail", self.eng, trialId=c["header"]["id"]))
        self.assertFalse(list(self.s.root.glob(".trial-*")))

    def test_confirmed_supplement_correctly_detects_only_the_new_cases(self):
        d = self.ready()
        first = self.run_case(d)
        sample = supplemented(first)
        actual = self.run_case(d, **trials.encode(sample))
        self.assertEqual(actual["header"]["state"], "通过")
        second = self.run_probe(d, actual)
        self.assertEqual(second["counts"], dict(hit=14, gap=0, block=1))
        self.assertEqual(second["items"][4]["ids"], ["A07"])
        self.assertEqual(second["items"][4]["evidence"][0]["position"], "K8")
        self.assertEqual(second["items"][13]["ids"], ["A08"])
        self.assertEqual(second["items"][13]["evidence"][0]["problem"], "应拦截，实为纳入")
        self.assertFalse(actual["comparison"]["same"])
        with self.assertRaisesRegex(ValueError, "最近一轮"):
            self.run_probe(d, first)

    def test_filtered_report_does_not_accept_client_evidence(self):
        d = self.ready()
        c = self.run_case(d)
        h = c["header"]
        idx = self.run_probe(d, c, target="CONTACT", items=[dict(state="伪造结论")])
        self.assertEqual(idx["counts"], dict(hit=2, gap=0, block=0))
        args = d | dict(trialId=h["id"], target="CONTACT", token=idx["token"])
        with self.op("trialProbeFile", self.eng, **args).stream as stream:
            report = trials.read(stream.read())
        self.assertEqual([s["name"] for s in report], ["复核说明", "补测清单", "检出证据", "原话索引"])
        self.assertIn(h["digest"], str(report[0]))
        self.assertEqual(len(report[1]["rows"]), 3)
        self.assertNotIn("伪造结论", str(report))
        self.assertIn("不用备用字段", str(report))
        self.assertIn("P14", str(report[-1]))
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.op("trialProbeFile", self.eng, **(args | dict(target="BALANCE")))
        for arg in [dict(target="ABCD"), dict(target={}), dict(page=True), dict(page=2), dict(page=0)]:
            with self.subTest(arg), self.assertRaises(ValueError):
                self.run_probe(d, c, **arg)
        visitor = team.Principal("guest", "访客", False, {self.p: "viewer"})
        for op in trial_probe.OPS:
            with self.assertRaises(team.Denied):
                self.op(op, visitor, **args)

    def test_stale_changed_baseline_failed_and_corrupt_round(self):
        d = self.ready()
        data = self.inspect(d)
        data["data"]["cases"][0]["values"][2] = "-5"
        bad = self.run_case(d, **trials.encode(data))
        with self.assertRaisesRegex(ValueError, "先处理"):
            self.run_probe(d, bad)
        good = self.run_case(d)
        with patch.object(trial_compute, "evaluate", return_value=bad["result"]):
            with self.assertRaisesRegex(ValueError, "无法按原输入复现"):
                self.run_probe(d, good)
        changed = deepcopy(d)
        changed["plan"]["predicate"] = "LEDGER_DAY = :date"
        with self.assertRaisesRegex(ValueError, "重新验算"):
            self.run_probe(changed, good)
        with self.s.db() as db:
            db.execute("UPDATE meeting_trials SET digest=? WHERE id=?", ("x", good["header"]["id"]))
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.run_probe(d, good)

    def test_literal_and_is_never_split_and_only_one_change_is_applied(self):
        d = self.ready()
        with patch.object(trial_sheet, "schema", wraps=trial_sheet.schema) as spy:
            self.op("trialTemplate", self.eng, **d)
        _, _, analysis, design = spy.call_args.args
        source = design.sources[0]["table"]
        day = "2026-11-30"
        raw = "BUSINESS_TYPE IN ('FOO AND BAR', 'O''CLOCK') AND LEDGER_DAY=:date"
        design.info["filter"] = raw
        design.where = etl_runtime.predicate(raw, source, day)[0]
        variants = list(trial_variants.population(design, day, analysis))
        self.assertEqual(len(variants), 2)
        self.assertEqual(variants[0].apply(design).where, "s.\"LEDGER_DAY\" = '2026-11-30'")
        self.assertIn("'FOO AND BAR', 'O''CLOCK'", variants[1].apply(design).where)
        mutations = trial_variants.relations(design, {})
        self.assertEqual(len(list(mutations)), 3)
        self.assertIn("org,client_no", design.plan.joins["dim_client"])
        field = design.plan.fields[3]
        field.op = "DICT"
        field.codes = {"A": "01", "B": "02"}
        field.constant = "99"
        impact = self.op("preview", self.eng, **d)
        changes = [p for p in trial_variants.field_changes(design, impact, day) if p.target == "CCY"]
        altered = [p.apply(design).plan.fields[3] for p in changes]
        self.assertEqual([f.codes["A"] for f in altered], ["02", "01", "01"])
        self.assertEqual([f.constant for f in altered], ["99", None, "99"])
        self.assertTrue(field.required)
        self.assertEqual(field.codes["A"], "01")
