"""Guard an independent hand-written business answer against answers from the draft under test."""

from copy import deepcopy
from decimal import Decimal
import unittest
from unittest.mock import patch

from . import test_meeting_trials as old, test_meeting_links, trial_sheet, mapping_excel, trial_compute, team

DAY = "2026-11-30"


def business_return(raw):
    """Fictional loan owner. This fixture follows the interview, independent of SQL and the generator."""
    sheets = old.read(raw)
    rows = {s["name"]: s["rows"] for s in sheets}
    meta = rows[trial_sheet.CONTROL]
    day = meta[1][1]
    meta[2][1] = "合成案例业务方"
    meta[3][1] = "按原始合同手算，口径以原纪要第 4、7、10、14 段为准"

    def at(tab, j):
        return {r[0]: (None if r[j] == trial_sheet.NULL else r[j]) for r in rows[tab][2:] if j < len(r)}

    secondary = {}
    for j in range(4, 24):
        r = at("关联输入1", j)
        if r.get("ORG"):
            secondary[r["ORG"], r["CLIENT_NO"]] = r
    for i, case in enumerate(rows[trial_sheet.CASE][1:]):
        if len(case) < 4 or not case[3] or case[1]:
            continue
        j = i + 4
        a = at(trial_sheet.MAIN, j)
        if a["LEDGER_DAY"] != day or a["BUSINESS_TYPE"] != "SELF":
            case[1] = "排除"
        elif a["PRIN_FEN"] is None or a["CURRENCY"] is None:
            case.extend([""] * (6 - len(case)))
            case[1], case[4], case[5] = "拦截", "BALANCE" if a["PRIN_FEN"] is None else "CCY", "必填字段为空"
        else:
            case[1] = "纳入"
            child = secondary.get((a["BRANCH_ID"], a["CUST_ID"]), {})
            answer = dict(
                LOAN_ID=a["NOTE_NO"],
                ORG_NO=a["BRANCH_ID"],
                BALANCE=str(Decimal(a["PRIN_FEN"]) / 100),
                CCY=a["CURRENCY"].upper(),
                AS_OF=day,
                INDUSTRY=(child.get("SECTOR") or "").strip() or None,
                CONTACT=a["TEL"] or child.get("TEL"),
            )
            for r in rows[trial_sheet.EXPECTED][2:]:
                r.extend([""] * (j + 1 - len(r)))
                r[j] = trial_sheet.NULL if answer[r[0]] is None else answer[r[0]]
    return mapping_excel.write_workbook(sheets)


class Seed(unittest.TestCase):
    setUp = test_meeting_links.MultiMeeting.setUp
    op = test_meeting_links.MultiMeeting.op
    analyze = test_meeting_links.MultiMeeting.analyze
    approve = test_meeting_links.MultiMeeting.approve
    ready = test_meeting_links.MultiMeeting.ready
    inspect = old.Verification.inspect
    run_case = old.Verification.run_case

    def seed(self, d, **changes):
        return self.op("trialSeed", self.eng, **d, **(dict(day=DAY, limit=20) | changes))

    def file(self, d, r):
        result = self.op("trialSeedFile", self.eng, **d, **r["options"], token=r["token"])
        with result.stream as s:
            return s.read()

    def test_business_return_authors_expectations_and_runtime_checks_results(self):
        d = self.ready()
        with patch(
            "server.trial_compute.execute", side_effect=AssertionError("cannot copy projected targets")
        ):
            r = self.seed(d)
            raw = self.file(d, r)
        sheets = old.read(raw)
        self.assertFalse(any(item[1] for item in sheets[0]["rows"][2:4]))
        self.assertFalse(any(len(row) > 1 and row[1] for row in sheets[1]["rows"][1:]))
        self.assertFalse(any(any(row[4:]) for row in sheets[-1]["rows"][2:]))
        self.assertEqual(self.op("list")["total"], 0)
        self.assertEqual(r["amount"], 176)
        self.assertIn("9007199254740993", str(r["inputs"]))
        self.assertTrue(any(p["refs"] == [7, 14] and "主值" in p["title"] for p in r["rows"]))
        with self.assertRaisesRegex(ValueError, "预期确认人"):
            self.inspect(d, **old.upload(raw))
        returned = business_return(raw)
        packet = self.run_case(d, **old.upload(returned))
        self.assertEqual(packet["header"]["state"], "通过")
        stats = packet["header"]["stats"]
        self.assertEqual((stats["total"], stats["excluded"], stats["rejected"]), (15, 2, 2))
        missing = next(i for i, x in enumerate(r["rows"]) if x["links"] == [""])
        self.assertEqual(packet["result"]["items"][missing]["values"][-1], None)
        self.assertTrue(packet["header"]["demo"])

    def test_derived_boundary_example_catches_scope_leak(self):
        d = self.ready()
        d["plan"]["predicate"] = "LEDGER_DAY = :date AND BUSINESS_TYPE IN ('SELF','AGENT')"
        r = self.seed(d, limit=8)
        self.assertEqual(r["rows"][1]["refs"], [4])
        self.assertIn("AGENT", r["inputs"][0][1]["values"])
        packet = self.run_case(d, **old.upload(business_return(self.file(d, r))))
        self.assertEqual(packet["header"]["state"], "未通过")
        self.assertEqual(packet["result"]["items"][1]["issue"], "应排除，实为纳入")

    def test_mapping_swapped_join_must_be_observable(self):
        d = self.ready()
        with patch("server.trial_sheet.schema", wraps=trial_sheet.schema) as spy:
            r = self.seed(d)
        design = spy.call_args.args[-1]
        other = deepcopy(design)
        other.plan.joins["dim_client"] = ("branch_id,cust_id", "client_no,org")
        before = trial_compute.execute(self.s.root, design, r)[0]
        bad = trial_compute.execute(self.s.root, other, r)[0]
        self.assertEqual(sum(before[i]["values"] != bad[i]["values"] for i in before), 11)
        c = next(i for i, p in enumerate(r["rows"], 1) if "部分键相同" in p["title"])
        self.assertEqual(r["inputs"][0][c - 1]["values"][5], r["inputs"][0][0]["values"][5])
        self.assertNotEqual(before[c]["joins"], before[1]["joins"])

    def test_extra_codes_invalid_dates_and_null_default_remain_inputs_only(self):
        from .trial_seed_data import Inputs

        d = self.ready()
        with patch("server.trial_sheet.schema", wraps=trial_sheet.schema) as spy:
            result = self.seed(d, target="LOAN_ID", limit=3)
        self.assertTrue(any("重点字段尚未" in msg for msg in result["warnings"]))
        design = spy.call_args.args[-1]
        schema = trial_sheet.schema(*spy.call_args.args)
        kit = Inputs(design, schema, DAY)
        ccy = design.plan.fields[3]
        ccy.op = "DICT"
        ccy.codes = {"A": "001", "B": "002", "?": "003"}
        probes = [p for p in kit.field_probes(ccy) if p.focus == "码值"]
        self.assertEqual(len(probes), 2)
        self.assertNotEqual(probes[0].value, kit.value(probes[0].at, 1))
        self.assertIn(probes[0].value, ccy.codes)
        self.assertNotIn(probes[1].value, ccy.codes)
        area = design.plan.fields[5]
        area.op = "DATE8"
        self.assertEqual([p.value for p in kit.field_probes(area)][:2], ["20240229", "20250229"])
        area.op = "COPY"
        area.constant = "NONE"
        probe = next(kit.field_probes(area))
        self.assertIn("默认值", probe.title)
        self.assertIsNone(probe.value)

    def test_export_protects_day_plan_and_user_access(self):
        d = self.ready()
        r = self.seed(d, target="CONTACT", limit=4)
        self.assertEqual(len(r["rows"]), 4)
        self.assertEqual(r["rows"][2]["field"], "CONTACT")
        changed = r["options"] | dict(day="2026-12-31")
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.op("trialSeedFile", self.eng, **d, **changed, token=r["token"])
        with self.assertRaises(team.Denied):
            self.op(
                "trialSeedFile",
                team.Principal("guest", "只读成员", False, {self.p: "viewer"}),
                **d,
                **r["options"],
                token=r["token"],
            )
        for bad in [
            dict(day="2026-11-31"),
            dict(limit=21),
            dict(limit=True),
            dict(first="编造结论"),
            dict(target="NONE"),
        ]:
            with self.subTest(opt=bad), self.assertRaises(ValueError):
                self.seed(d, **bad)
        self.assertEqual(self.op("list")["total"], 0)

    def test_model_only_selects_a_priority_from_aggregate_counts(self):
        from . import local_model

        d = self.ready()
        with (
            patch.object(local_model, "_generate", return_value=dict(first="关联")) as spy,
            patch.object(local_model, "status", return_value=dict(model="本地")),
        ):
            r = self.seed(d, model=True)
        self.assertEqual(r["options"]["first"], "关联")
        for word in ("BRANCH_ID", "自营贷款", "DIM_CLIENT", "AGENT", DAY, self.p, "贷款"):
            self.assertNotIn(word, str(spy.call_args))
        self.assertEqual(self.seed(d, first="关联")["token"], r["token"])
        with patch.object(local_model, "_generate", return_value=dict(first="任意取数")):
            self.assertIn("未给出", self.seed(d, model=True)["mode"])
