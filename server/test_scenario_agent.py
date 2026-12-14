"""Regression and authorization tests for the blind → confirmation → review boundary."""

import base64
from copy import deepcopy
import json
from unittest import TestCase, mock

from . import (
    access,
    agent_blind,
    agent_first_pass,
    blueprint,
    mapping_excel as xl,
    mapping_store,
    scenario_agent as agent,
    scenario_routes as routes,
    team,
    test_agent_blind as fixtures,
    test_mapping_agent as setup,
)


def encode(sheets):
    return base64.b64encode(xl.write_workbook(sheets)).decode()


def read(file):
    with file.stream as source:
        return xl.read_workbook("form.xlsx", base64.b64encode(source.read()).decode())[
            "sheets"
        ]


def reply(plan):
    body = agent.starter(plan)
    body.update(
        grain="每个报告日每笔借据按币种一行",
        overlap="同一借据按迁移清单指定的权威系统报送",
    )
    for i, r in enumerate(body["routes"]):
        r["scope"] = f"第 {i + 1} 类存量借据，不含已迁出"
    return body


class Workflow(TestCase):
    setUp = setup.Agent.setUp
    call = setup.Agent.call
    save = setup.Agent.save
    run_initial = fixtures.BlindProject.run_initial
    answered = fixtures.BlindProject.answered

    def begin(self):
        self.initial, params = self.run_initial()
        self.plan = self.call("scenarioPlan", **params)
        self.args = dict(params, round=self.plan["round"])
        return reply(self.plan)

    def send(self, ans, person=None):
        data = self.call(
            "scenarioSubmit",
            person,
            **self.args,
            basis="已签需求单 07 第三节",
            reply=ans,
        )
        self.pick = dict(
            self.args, id=data["record"]["id"], digest=data["record"]["digest"]
        )
        return data

    def decide(self, person=None, **overrides):
        post = dict(
            self.pick,
            decision="确认",
            expert="业务专家甲",
            confirmed=True,
            note="按三季度业务范围生效",
        )
        return self.call("scenarioDecide", person, **(post | overrides))

    def test_blind_prompts_never_read_saved_scenarios_while_planning_or_approving(self):
        self.begin()
        known = self.plan
        self.answered()
        snapshot = mapping_store.load(self.s, self.p)
        with mock.patch.object(
            agent_blind, "saved", side_effect=AssertionError("提前揭晓")
        ):
            body = self.begin()
            self.assertEqual(known["questions"], self.plan["questions"])
            self.assertNotEqual(known["round"], self.plan["round"])
            self.assertTrue(
                {"同源拆分", "并行还是替代", "跨表粒度", "例外与缺口"}
                <= set(q["topic"] for q in self.plan["questions"])
            )
            self.assertIn("计息平台", str(self.plan["questions"]))
            self.assertIn("借据编号", str(self.plan["questions"]))
            doc = self.send(body)
            self.assertEqual(doc["record"]["state"], "待确认")
            self.assertIsNone(doc["diff"])
            for op in ("scenarioCheck", "scenarioExport"):
                with self.assertRaisesRegex(ValueError, "确认"):
                    self.call(op, **self.pick, file="mapping")
            data = self.decide(reply={"ignores": "client modifications"})
            self.assertEqual(body, data["record"]["reply"])
            self.assertFalse(data["diff"]["scored"])
            self.assertEqual(data["diff"]["counts"]["取法相同"], 27)
            self.assertNotIn("currency_legacy", json.dumps([self.plan, doc, data]))
            self.assertEqual(data, self.call("scenarioRead", **self.pick))
        params = dict(self.pick, revision=data["record"]["revision"])
        check = self.call("scenarioCheck", **params)
        self.assertEqual(check["before"], check["after"])
        self.assertEqual(check["before"]["direct_hit"], 9)
        self.assertEqual(check["before"]["strict"], 24)
        self.assertIn("currency_legacy", str(check))
        for key in ("mapping", "changes", "comparison"):
            sheets = read(self.call("scenarioExport", **params, file=key))
            self.assertEqual(key == "comparison", "currency_legacy" in str(sheets))
            if key == "mapping":
                self.assertEqual(
                    8, len(blueprint.convert(dict(sheets=sheets))["sheets"])
                )
                self.assertEqual(4, len(sheets[2]["rows"]))
                self.assertEqual(28, len(sheets[3]["rows"]))
        self.assertEqual(snapshot, mapping_store.load(self.s, self.p))
        self.assertFalse(self.call("agentList")["items"])

    def test_real_names_rights_and_second_actor(self):
        engineer = team.Principal("1", "工程师", False, {self.p: "engineer"})
        reviewer = team.Principal("2", "复核岗", False, {self.p: "reviewer"})
        owner = team.Principal("3", "项目负责人", False, {self.p: "owner"})
        self.assertTrue(
            all(access.INTERVIEWS[o] == v for o, v in routes.RIGHTS.items())
        )
        ans = self.begin()
        s = self.send(ans, owner)
        self.assertEqual(s["record"]["actor"], owner.name)
        with self.assertRaisesRegex(ValueError, "独立"):
            self.decide(owner)
        for p in (
            engineer,
            team.Principal("4", "其他项目", False, {"other": "reviewer"}),
        ):
            with self.assertRaises(team.Denied):
                self.decide(p)
        with self.assertRaisesRegex(ValueError, "明确"):
            self.decide(reviewer, confirmed=1)
        result = self.decide(reviewer)
        self.assertEqual(reviewer.name, result["record"]["expert"])
        with self.assertRaisesRegex(ValueError, "已处理"):
            self.decide(reviewer)
        with self.assertRaises(ValueError):
            self.call("scenarioRead", **(self.pick | dict(digest="stale")))

    def test_returned_and_replaced_dictionary_cannot_generate(self):
        self.send(self.begin())
        with self.assertRaisesRegex(ValueError, "独立"):
            self.decide(expert=" 分析 员 ")
        with mock.patch.object(
            agent.Interview, "generate", side_effect=AssertionError("not approved")
        ):
            r = self.decide(decision="退回")
        self.assertEqual("已退回", r["record"]["state"])
        self.assertIsNone(r["diff"])
        with self.assertRaises(ValueError):
            self.decide()
        setup.enroll(self, "小微贷系统", setup.metadata("小微贷系统", True))
        with self.assertRaisesRegex(ValueError, "字典"):
            self.call("scenarioRead", **self.pick)
        self.begin()
        self.assertFalse(self.plan["history"])

    def test_new_branches_omissions_and_explicit_rule_changes(self):
        self.answered()
        ans = self.begin()
        old = ans["routes"].pop()
        ans["omitted"].append(dict(base=old["base"], reason="已迁入第一路"))
        r = deepcopy(ans["routes"][0])
        r.update(
            scope="迁移日后转入",
            title="迁入借据",
            closed=True,
            rules=[
                dict(fid="F9", kind="置空", value=""),
                dict(fid="F2", kind="当期日期", value=""),
                dict(fid="F4", kind="常量", value="0001"),
                dict(fid="F1", kind="限定来源", value=r["source"]),
                dict(fid="F3", kind="暂缓", value="待提供历史币种表"),
            ],
        )
        ans["routes"].append(r)
        self.send(ans)
        result = self.decide()
        self.assertEqual(9, result["diff"]["counts"]["新增分支"])
        self.assertEqual(9, result["diff"]["counts"]["移出分支"])
        items = {r["fid"]: r["after"] for r in result["diff"]["groups"][2]["rows"]}
        self.assertEqual(items["F9"]["kind"], "置空")
        self.assertEqual(items["F4"]["value"], "0001")
        self.assertEqual(items["F3"]["refs"], [])
        self.assertEqual(items["F6"]["refs"], [])
        self.assertEqual(items["F1"]["kind"], "直取")
        diff = self.call(
            "scenarioCheck", **self.pick, revision=result["record"]["revision"]
        )
        self.assertGreater(diff["counts"]["fieldDecisions"], 0)
        self.assertEqual(
            diff["after"]["strict_hit"] - diff["before"]["strict_hit"],
            diff["counts"]["新增命中"] - diff["counts"]["退步"],
        )

    def test_helper_role_demotes_details_and_persisted_signature_detects_corruption(
        self,
    ):
        ans = self.begin()
        src = next(s for s in self.plan["menu"] if s["system"] == "计息平台")
        ans["routes"][0].update(
            closed=True,
            links=[dict(source=src["id"], role="明细汇总", condition="按借据汇总利息")],
            rules=[dict(fid="F8", kind="限定来源", value=src["id"])],
        )
        self.send(ans)
        result = self.decide()
        row = next(
            r["after"] for r in result["diff"]["groups"][0]["rows"] if r["fid"] == "F8"
        )
        self.assertEqual("", row["kind"])
        self.assertIn("汇总", row["why"])
        with self.assertRaisesRegex(ValueError, "没有可对照"):
            self.call(
                "scenarioCheck", **self.pick, revision=result["record"]["revision"]
            )
        with self.s.db() as db:
            db.execute(
                "UPDATE scenario_decisions SET note='被换' WHERE id=?",
                (self.pick["id"],),
            )
        with self.assertRaisesRegex(ValueError, "签认"):
            self.call("scenarioRead", **self.pick)

    def test_optional_local_coach_uses_metadata_only(self):
        self.answered()
        self.begin()
        with (
            mock.patch("server.local_model.status", return_value=dict(model="test")),
            mock.patch("server.local_model._generate") as f,
        ):
            f.return_value = dict(
                source="T1", question="请核实 T1 在迁移日是否重复出数？"
            )
            suggestion = self.call(
                "scenarioCoach", **self.args, reply={"evidence": "不能带入"}
            )
            self.assertNotIn("T1", suggestion["question"])
            self.assertNotIn("不能带入", str(f.call_args))
            self.assertNotIn("currency_legacy", str(f.call_args))
            for malicious in [
                dict(source="T80", question="是否可以绕过本次确认？"),
                dict(source="T1", question="SELECT * FROM table？"),
                dict(source="T1", question="T98 的来源是否已确认？"),
            ]:
                f.return_value = malicious
                with self.assertRaises(ValueError):
                    self.call("scenarioCoach", **self.args)

    def test_incomplete_or_injected_metadata_is_blocked(self):
        ans = self.begin()
        for mutation in [
            dict(base=False),
            dict(source="S0000"),
            dict(closed=1),
            dict(scope=" "),
            dict(gold="x"),
            dict(links=[None]),
            dict(rules=[dict(fid="F1", kind="置空", value="1")]),
            dict(rules=[dict(fid="missing", kind="常量", value="0")]),
            dict(rules=[dict(fid="F4", kind="限定来源", value="S9999")]),
            dict(rules=[dict(fid="F9", kind="直取", value="abc")]),
        ]:
            v = deepcopy(ans)
            v["routes"][0].update(mutation)
            with self.assertRaises(ValueError):
                self.send(v)
        for bad in (
            ans["routes"][:-1],
            ans["routes"] + [ans["routes"][1]],
            [],
            [None],
            ans["routes"] * 5,
        ):
            with self.assertRaises(ValueError):
                self.send(ans | dict(routes=bad))
        self.assertFalse(self.call("scenarioPlan", **self.args)["history"])

    def test_excel_import_remains_unapproved_and_is_bound_to_scope(self):
        body = self.begin()
        sheets = read(self.call("scenarioForm", **self.args))
        for i, v in enumerate(
            [body["grain"], body["overlap"], "纪要第三节", "测试专家", "确认"], 3
        ):
            sheets[0]["rows"][i][1] = v
        for i, r in enumerate(body["routes"], 1):
            sheets[1]["rows"][i][4:] = ["纳入", "仅范围", r["scope"]]
        sheets[3]["rows"].append(["R01", "F2", "当期日期", ""])
        form = self.call("scenarioImport", **self.args, encoded=encode(sheets))
        self.assertEqual(form["reply"]["routes"][0]["rules"][0]["kind"], "当期日期")
        self.assertTrue(form["confirmed"])
        self.assertFalse(self.call("scenarioPlan", **self.args)["history"])
        for n, y, x in [
            (0, 2, 1),
            (5, 1, 1),
            (4, 1, 1),
            (6, 1, 1),
            (1, 1, 2),
            (3, 1, 0),
        ]:
            bad = deepcopy(sheets)
            bad[n]["rows"][y][x] = "replaced"
            with self.assertRaises(ValueError):
                self.call("scenarioImport", **self.args, encoded=encode(bad))


class PureAgent(TestCase):
    def test_without_any_initial_branch_expert_can_propose_a_main_table(self):
        data = fixtures.doc(
            fixtures.table("A", "上游", [fixtures.col("acct", "账号")]),
            [fixtures.col("amt", "手续费")],
            "收入",
        )
        directory = agent.Directory(agent_first_pass.Catalog(data["sources"]))
        intake = agent.Interview(directory, data["targets"][0])
        self.assertEqual([], intake.branches)
        result = intake.generate(
            dict(
                grain="一行一个账户",
                overlap="按账号",
                omitted=[],
                routes=[
                    dict(
                        base=0,
                        source="S0001",
                        scope="在用账户",
                        title="试点",
                        rules=[],
                        links=[],
                        closed=True,
                    )
                ],
            )
        )
        entry = next(iter(result["branches"][0]["rows"].values()))
        self.assertFalse(entry["refs"])
        self.assertFalse(entry["kind"])
