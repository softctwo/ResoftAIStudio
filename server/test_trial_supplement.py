"""Add only proven discriminators. No answers and no erasure of the original signatures or sample rows."""

from __future__ import annotations

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from . import test_trial_probe as original, test_trial_seed as seed, test_meeting_trials as trials
from . import trial_sheet as form, trial_supplement as supplement, trial_probe, team


class Supplement(TestCase):
    setUp = original.Probe.setUp
    op = original.Probe.op
    analyze = original.Probe.analyze
    approve = original.Probe.approve
    ready = original.Probe.ready
    inspect = original.Probe.inspect
    run_case = original.Probe.run_case
    run_probe = original.Probe.run_probe

    def check(self, d, c, target=""):
        r = self.run_probe(d, c, target=target)
        numbers = [v["number"] for v in r["items"] if v["state"] == trial_probe.GAP]
        args = d | dict(trialId=c["header"]["id"], target=target, probeToken=r["token"], numbers=numbers)
        plan = self.op("trialSupplement", self.eng, **args)
        return args, plan

    def download(self, args, plan):
        with self.op("trialSupplementFile", self.eng, **args, token=plan["token"]).stream as f:
            return f.read()

    def test_unmodified_cases_two_new_inputs_and_independent_confirmation(self):
        d = self.ready()
        c = self.run_case(d)
        args, s = self.check(d, c)
        self.assertEqual([v["id"] for v in s["rows"]], ["A07", "A08"])
        self.assertEqual([v["kind"] for v in s["rows"]], ["字段取值", "记录处置"])
        self.assertEqual(s["skipped"], [])
        self.assertEqual(s["free"], 12)
        for v in s["rows"]:
            self.assertNotIn("expect", v)
            self.assertNotIn("values", v)
            self.assertNotIn("row", v["sections"][0])
        raw = self.download(args, s)
        self.assertEqual(self.op("list")["total"], 1)
        self.assertEqual(c, self.op("trialDetail", self.eng, trialId=args["trialId"]))
        book = trials.read(raw)
        self.assertFalse(any(row[1] for row in book[0]["rows"][2:4]))
        self.assertTrue(all(not any(row[10:]) for row in book[-1]["rows"][2:]))
        self.assertTrue(all(not row[1] and not any(row[4:]) for row in book[1]["rows"][7:9]))
        with self.assertRaisesRegex(ValueError, "预期确认人"):
            self.inspect(d, **trials.upload(raw))
        reply = trials.upload(seed.business_return(raw))
        preflight = self.inspect(d, **reply)
        self.assertEqual(preflight["comparison"]["preserved"], 6)
        new = self.run_case(d, **reply)
        self.assertEqual(new["header"]["state"], "通过")
        self.assertFalse(new["comparison"]["same"])
        self.assertNotIn("fixed", new["comparison"])
        self.assertEqual(new["comparison"]["added"], ["A07", "A08"])
        self.assertEqual(new["data"]["cases"][:6], c["data"]["cases"])
        self.assertEqual(new["data"]["inputs"][0][:6], c["data"]["inputs"][0])
        self.assertEqual(new["data"]["inputs"][1:], c["data"]["inputs"][1:])
        self.assertEqual(new["result"]["items"][:6], c["result"]["items"])
        with self.op("trialReport", self.eng, trialId=new["header"]["id"]).stream as f:
            self.assertIn("保留 6 笔", str(trials.read(f.read())[0]))
        new_result = self.run_probe(d, new)
        self.assertEqual(new_result["counts"], dict(hit=14, gap=0, block=1))
        self.assertFalse(list(self.s.root.glob(".trial-*")))

    def test_isolated_lookup_does_not_invalidate_previous_additions(self):
        d = self.ready()
        plain = self.inspect(d)
        for row in plain["data"]["inputs"][1]:
            row["values"][0] = row["values"][0].strip()
        first = self.run_case(d, **trials.encode(plain))
        args, s = self.check(d, first)
        self.assertEqual(len(s["rows"]), 3)
        a, b = s["rows"][1]["sections"]
        self.assertEqual((a["id"], b["id"], b["basedOn"]), ("A08", "B03", "B02"))
        self.assertEqual(b["changes"][0]["after"], " A ")
        raw = self.download(args, s)
        updated = seed.business_return(raw)
        answer = self.run_case(d, **trials.upload(updated))
        self.assertEqual(answer["comparison"]["lookups"], ["关联输入1 · B03"])
        self.assertEqual(answer["comparison"]["preserved"], 6)
        self.assertEqual(answer["result"]["items"][:6], first["result"]["items"])
        self.assertEqual(answer["data"]["inputs"][1][:2], first["data"]["inputs"][1])
        again = self.run_probe(d, answer)
        self.assertEqual(again["counts"], dict(hit=14, gap=0, block=1))
        self.assertEqual(again["items"][10]["ids"], ["A08"])
        self.assertEqual(again["items"][4]["ids"], ["A07"])

    def test_changed_old_cell_changes_the_comparison(self):
        d = self.ready()
        c = self.run_case(d)
        args, s = self.check(d, c)
        verified = seed.business_return(self.download(args, s))
        before = self.inspect(d, **trials.upload(verified))
        for idx, path in ((0, "inputs"), (1, "inputs"), (0, "cases")):
            changed = deepcopy(before)
            if path == "inputs":
                changed["data"]["inputs"][idx][0]["values"][2] = "567"
            else:
                changed["data"]["cases"][0]["values"][2] = "5"
            result = self.inspect(d, **trials.encode(changed))
            self.assertNotIn("preserved", result["comparison"])
            self.assertFalse(result["comparison"]["same"])

    def test_target_scope_only_and_stale_export_are_checked(self):
        d = self.ready()
        c = self.run_case(d)
        args, s = self.check(d, c, "BALANCE")
        self.assertEqual([p["subject"] for p in s["rows"]], ["BALANCE"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.download(args, dict(token="x"))
        for change in [
            dict(numbers=[1]),
            dict(numbers=[0]),
            dict(numbers=[2, 2]),
            dict(numbers=[]),
            dict(numbers=["2"]),
            dict(numbers=[True]),
            dict(numbers=list(range(7))),
            dict(target=""),
            dict(probeToken="changed"),
        ]:
            with self.subTest(change), self.assertRaises(ValueError):
                self.op("trialSupplement", self.eng, **(args | change))
        for op in trial_probe.SUPPLEMENT:
            with self.assertRaises(team.Denied):
                self.op(op, team.Principal("guest", "访客", False, {self.p: "viewer"}), **args)
        self.run_case(d)
        with self.assertRaisesRegex(ValueError, "新版"):
            self.download(args, s)

    def test_fail_closed_on_full_book_or_unusable_population(self):
        d = self.ready()
        base = self.inspect(d)
        for i in range(7, 21):
            key = f"A{i:02d}"
            c = deepcopy(base["data"]["cases"][0])
            source = deepcopy(base["data"]["inputs"][0][0])
            c["id"] = source["id"] = key
            c["values"][0] = source["values"][0] = f"00{i:02d}"
            base["data"]["cases"].append(c)
            base["data"]["inputs"][0].append(source)
        c = self.run_case(d, **trials.encode(base))
        args, s = self.check(d, c)
        self.assertFalse(s["rows"])
        self.assertEqual(s["free"], 0)
        self.assertIn("已满", s["skipped"][0]["reason"])
        with self.assertRaisesRegex(ValueError, "没有可追加"):
            self.download(args, s)
        prior = self.run_case(d)
        with patch.object(supplement, "observed", return_value={}):
            args, s = self.check(d, prior)
            self.assertFalse(s["rows"])
            self.assertEqual(len(s["skipped"]), 2)

    def test_triggers_missing_scope_counterexample_without_guessing_answers(self):
        d = self.ready()
        prior = self.inspect(d)
        for key in ("cases", "inputs"):
            values = prior["data"][key] if key == "cases" else prior["data"][key][0]
            values.pop(3)
        c = self.run_case(d, **trials.encode(prior))
        args, s = self.check(d, c)
        first = s["rows"][0]
        self.assertEqual((first["id"], first["subject"]), ("A04", "BUSINESS_TYPE"))
        raw = self.download(args, s)
        book = trials.read(raw)
        self.assertEqual(book[1]["name"], form.CASE)
        self.assertFalse(book[1]["rows"][4][1])
        packet = self.run_case(d, **trials.upload(seed.business_return(raw)))
        self.assertEqual(packet["comparison"]["preserved"], 5)
        self.assertEqual(packet["header"]["state"], "通过")
        self.assertEqual(self.run_probe(d, packet)["items"][1]["ids"], ["A04"])
