"""Regression tests for risk triage over a frozen, synthetic Mapping proposal."""

import base64
from copy import deepcopy
from unittest import TestCase

from . import agent_followup, agent_fields, agent_priority, agent_scoring, mapping_excel, mapping_store
from . import test_mapping_agent as loan


def column(field, name):
    return dict(id=field, field=field, name=name)


def pick(system="核心", table="CLIENT", field="id"):
    ref = [system, table, field]
    return dict(refs=[ref], kind="直取", value="", why="相近", risks=[], candidates=[ref])


class Priority(TestCase):
    def setUp(self):
        self.cols = {("核心", "CLIENT", "id"): dict(label="客户信息", name="客户编号")}
        self.t = dict(
            table="RPT",
            label="客户信息",
            fields=[column("id", "客户编号"), column("b", "负责人客户编号"), column("c", "关联方客户编号")],
        )
        self.b = dict(main=["核心", "CLIENT"], side=[], rows={f["id"]: pick() for f in self.t["fields"]})

    def checks(self):
        return agent_priority.priority(self.t, self.b, self.cols)

    def test_context_once_ignores_order_and_never_alters_ranks(self):
        before = deepcopy(self.b)
        snapshot = self.checks()
        self.assertEqual(set(snapshot), {"b", "c"})
        self.assertEqual(self.b, before)
        self.t["fields"].reverse()
        self.b["rows"] = dict(reversed(list(self.b["rows"].items())))
        self.assertEqual(self.checks(), snapshot)
        agent_priority.annotate(self.t, self.b, self.cols)
        for k in ("b", "c"):
            self.assertIn("客户编号", agent_priority.questions(self.b["rows"][k]))
            self.assertEqual(self.b["rows"][k].pop("checks"), snapshot[k])
        self.assertEqual(self.b, before)

    def test_multiple_identical_labels_do_not_choose_a_winner(self):
        self.t["fields"][1]["name"] = "客户编号"
        self.assertEqual(set(self.checks()), {"id", "b", "c"})
        self.t["fields"][2]["name"] = "客户编号"
        self.assertEqual(self.checks(), {})
        for col in self.t["fields"]:
            col["name"] = ""
        self.assertEqual(len(self.checks()), 3)

    def test_do_not_count_cross_system_or_secondary_candidates(self):
        self.b["rows"]["b"] = pick("其他")
        self.cols["其他", "CLIENT", "id"] = dict(label="客户信息", name="客户编号")
        self.b["rows"]["c"]["refs"] = []
        self.assertFalse(self.checks())
        self.b["rows"]["b"]["refs"] = [["其他", "CLIENT", "id"], ["核心", "CLIENT", "id"]]
        self.assertFalse(self.checks())

    def test_collision_and_cadence_can_overlap_without_double_counting(self):
        self.t.update(table="rpt.[Client]", label="每日客户")
        self.cols["核心", "CLIENT", "id"]["label"] = "月度客户"
        agent_priority.annotate(self.t, self.b, self.cols)
        self.assertEqual(
            [q["tag"] for q in self.b["rows"]["b"]["checks"]], ["源目标同名", "时间粒度", "一列多用"]
        )
        refs = {f: dict(pick(), status="明确", sourceNote="", present=True) for f in ("id", "b", "c")}
        refs["b"]["refs"] = [["核心", "CLIENT", "leader"]]
        g = dict(index=1, rows=refs)
        a = dict(groups=[g], fields=refs)
        b = dict(branches=[self.b, deepcopy(self.b)])
        counts, _ = agent_scoring.evaluate(a, b)
        self.assertEqual(
            (
                counts["priority_total"],
                counts["priority_paired"],
                counts["priority_answered"],
                counts["priority_wrong"],
            ),
            (6, 3, 3, 1),
        )
        self.assertEqual((counts["direct_hit"], counts["wrong"], counts["extra_fields"]), (2, 1, 3))

    def test_period_needs_more_than_two_suffixes_and_only_affects_primary_table(self):
        self.assertEqual(agent_priority.frequency("m", "半年报"), ("", False))
        self.assertEqual(agent_priority.frequency("A", "半年度存量"), ("半年", True))
        self.assertEqual(agent_priority.frequency("A_D", "日度与月度"), ("", False))
        self.b["rows"] = {"id": pick(table="C_M")}
        self.b["main"] = ["核心", "C_M"]
        self.cols["核心", "C_M", "id"] = dict(label="客户", name="客户编号")
        self.t["table"] = "P_D"
        self.assertFalse(self.checks())
        self.t["label"] = "每日客户"
        self.assertIn("后缀", self.checks()["id"][0]["ask"])
        self.b["main"] = ["核心", "OTHER"]
        self.assertFalse(self.checks())

    def test_handoff_clears_only_priority_rows_even_for_exact_source_and_rule(self):
        agent_priority.annotate(self.t, self.b, self.cols)
        option = dict(id="ref", system="核心", table="CLIENT", column=dict(field="id"), rule="直取")
        target = dict(
            rows=[
                dict(id=f, status=agent_fields.SIMPLE, proposed="ref", options=[option], ask="请核实。")
                for f in self.b["rows"]
            ]
        )
        agent_followup.attach(target, [(1, self.b)])
        self.assertEqual([r["proposed"] for r in target["rows"]], ["ref", "", ""])
        self.assertEqual(target["stats"], {agent_fields.SIMPLE: 1, agent_fields.CHECK: 2})
        self.assertIn("一列多用", target["rows"][1]["ask"])
        self.assertTrue(target["rows"][1]["ask"].endswith("请核实。"))


class Project(TestCase):
    setUp = loan.Agent.setUp
    call = loan.Agent.call
    save = loan.Agent.save

    def test_live_issues_precede_comparison_and_keep_saved_version_intact(self):
        book = loan.interface()
        fields = book["sheets"][1]["rows"]
        links = book["sheets"][3]["rows"]
        for i, name in enumerate(["担保人客户编号", "共同借款人客户编号"], 10):
            fields.append(["T1", "F" + str(i), "client_" + str(i), name, "VARCHAR(32)", "N", "N", "", ""])
            links.append(["P1", "F" + str(i), "", "", "", "置空"])
        self.save(book, 2)
        self.params["version"] = 3
        before = mapping_store.load(self.s, self.p)
        token = self.call("agentScan")["blindToken"]
        doc = self.call("agentBlind", token=token)
        self.assertNotIn("置空", str(doc))
        for branch in doc["branches"]:
            self.assertEqual({k for k, p in branch["rows"].items() if p.get("checks")}, {"F10", "F11"})
        ask = dict(token=token, stamp=doc["stamp"])
        for compare in (False, True):
            result = self.call("agentBlindFile", **ask, compare=compare)
            with result.stream as stream:
                sheets = mapping_excel.read_workbook("test.xlsx", base64.b64encode(stream.read()).decode())[
                    "sheets"
                ]
            rows = next(s["rows"] for s in sheets if s["name"] == "优先复核")
            self.assertEqual(len(rows), 7)
            self.assertNotIn("置空", str(rows))
            self.assertIn("一列多用", str(rows))
        checked = self.call("agentBlindCheck", **ask)["stats"]
        self.assertEqual(
            (checked["priority_total"], checked["priority_answered"], checked["priority_wrong"]), (6, 2, 2)
        )
        self.assertEqual(mapping_store.load(self.s, self.p), before)
