"""Blind initial mapping, using synthetic sources and temporary project roots only."""

import base64
import copy
import json
from unittest import TestCase, mock

from . import (
    access,
    agent_blind,
    agent_fields,
    agent_followup,
    agent_first_pass as first,
    agent_peer,
    agent_reference as ref,
    agent_scoring as score,
    mapping_store,
    mapping_excel,
    test_mapping_agent as loan,
)


class BlindProject(TestCase):
    setUp = loan.Agent.setUp
    call = loan.Agent.call
    save = loan.Agent.save

    def run_initial(self):
        token = self.call("agentScan")["blindToken"]
        draft = self.call("agentBlind", token=token)
        return draft, dict(token=token, stamp=draft["stamp"])

    def answered(self):
        book = loan.interface()
        scenarios = book["sheets"][2]["rows"]
        links = book["sheets"][3]["rows"]
        scenarios[1:] = []
        links[1:] = []
        for i, system in enumerate(("小微贷系统", "信贷系统", "网贷系统"), 1):
            sid = "R" + str(i)
            scenarios.append([sid, "T1", "务必隐藏的原场景" + str(i), "不可见的范围", "隐去"])
            links.append([sid, "F1", system, "LOAN", "loan_no", "直取"])
            links.append([sid, "F2", "", "", "", "批次日期"])
            links.append([sid, "F3", system, "LOAN", "currency_legacy", "直取"])
            links.append([sid, "F4", "", "", "", "常量", "不可见的机构码"])
            links.append([sid, "F5", system, "LOAN", "client_id", "直取"])
            links.append([sid, "F6", "客户主数据", "CUST", "kind_code", "直取"])
            links.append([sid, "F7", system, "LOAN", loan.metadata(system)[-1][1], "分转元"])
            links.append([sid, "F8", "计息平台", "FLOW", "interest", "按规则汇总"])
            links.append([sid, "F9", "", "", "", "留空"])
        self.save(book, 2)
        self.params["version"] = 3
        return book

    def test_known_grains_and_units_are_kept_separate(self):
        draft, _ = self.run_initial()
        self.assertEqual(3, len(draft["branches"]))
        self.assertEqual(3, len(draft["recommended"]))
        for b in draft["branches"]:
            r = b["rows"]
            self.assertEqual(r["F1"]["pick"]["ref"][:2], b["main"])
            self.assertEqual(r["F6"]["pick"]["ref"], ["客户主数据", "CUST", "kind_code"])
            self.assertEqual(r["F7"]["kind"], "分转元")
            self.assertEqual(r["F8"]["kind"], "")
            self.assertIn("明细粒度", " ".join(r["F8"]["risks"]))
            self.assertIsNone(r["F9"]["pick"])
            self.assertNotIn("置空", r["F9"]["kind"])

    def test_blind_projection_has_no_scene_counts_prior_rules_or_analyst_hints(self):
        first_draft, _ = self.run_initial()
        self.answered()
        self.params["purpose"] = "不可见的机构码"
        before = mapping_store.load(self.s, self.p)
        with mock.patch.object(agent_blind, "saved", side_effect=AssertionError("read before reveal")):
            draft, params = self.run_initial()
        self.assertNotIn("不可见", json.dumps(draft, ensure_ascii=False))
        self.assertNotIn("currency_legacy", json.dumps(draft, ensure_ascii=False))
        self.assertEqual(first_draft["branches"], draft["branches"])
        self.assertEqual(draft["target"], first_draft["target"])
        self.assertNotEqual(first_draft["stamp"], draft["stamp"])
        other = self.call(
            "agentBlind", **params, purpose="强制打开原表", priors=[{"rule": "置空"}], sources=["R1"]
        )
        self.assertEqual(other, draft)
        self.assertEqual(before, mapping_store.load(self.s, self.p))
        self.assertEqual([], self.call("agentList")["items"])

    def test_comparison_and_workbook_only_after_hash(self):
        self.answered()
        _, params = self.run_initial()
        before = mapping_store.load(self.s, self.p)
        compare = self.call("agentBlindCheck", **params)
        self.assertEqual(compare["stats"]["strict"], 24)
        self.assertEqual(compare["stats"]["direct"], 12)
        self.assertEqual(compare["stats"]["direct_hit"], 9)
        self.assertEqual(compare["stats"]["matched"], 3)
        self.assertEqual(compare["groups"][0]["branch"], 2)
        self.assertEqual(compare["groups"][0]["rows"][2]["error"], "字典缺来源")
        for reveal, count in [(False, 2), (True, 4)]:
            f = self.call("agentBlindFile", **params, compare=reveal)
            with f.stream as stream:
                raw = mapping_excel.read_workbook("test.xlsx", base64.b64encode(stream.read()).decode())
            self.assertEqual(len(raw["sheets"]), count)
            self.assertEqual(len(raw["sheets"][-1]["rows"]), 28)
            self.assertEqual(reveal, "不可见的机构码" in str(raw))
            self.assertEqual(reveal, "currency_legacy" in str(raw))
        self.assertEqual(before, mapping_store.load(self.s, self.p))
        self.assertEqual([], self.call("agentList")["items"])

    def test_formal_handoff_only_uses_recomputed_hints(self):
        initial, params = self.run_initial()
        before = mapping_store.load(self.s, self.p)
        args = dict(sources=[t["id"] for t in initial["recommended"]], token=self.call("agentScan")["token"])
        regular = self.call("agentDraft", **args)
        marked = self.call("agentDraft", **args, metadataStamp=params["stamp"], hypotheses=["NO_CLIENT_HINT"])
        self.assertEqual(marked["metadataStamp"], params["stamp"])
        self.assertNotIn("NO_CLIENT_HINT", str(marked))
        self.assertNotIn("hypotheses", str(regular))
        for b, v in zip(regular["branches"], marked["branches"], strict=True):
            self.assertEqual([r["options"] for r in b["rows"]], [r["options"] for r in v["rows"]])
            self.assertTrue(any("hypotheses" in r for r in v["rows"]))
            for row in v["rows"]:
                if "hypotheses" in row:
                    self.assertIn("请核实元数据线索", row["ask"])
                    self.assertTrue(row["ask"].endswith(row["originalAsk"]))
        self.assertEqual(before, mapping_store.load(self.s, self.p))

    def test_formal_handoff_requires_the_same_prediction(self):
        z, _ = self.run_initial()
        with self.assertRaises(ValueError):
            self.call(
                "agentDraft",
                token=self.call("agentScan")["token"],
                metadataStamp="edited",
                sources=[t["id"] for t in z["recommended"]],
            )

    def test_missing_answers_and_version_drift(self):
        _, params = self.run_initial()
        with self.assertRaisesRegex(ValueError, "没有答案"):
            self.call("agentBlindCheck", **params)
        for op in ("agentBlindCheck", "agentBlindPeer", "agentBlindFile"):
            with self.assertRaisesRegex(ValueError, "预测依据"):
                self.call(op, **(params | dict(stamp="changed")))
        with self.assertRaisesRegex(ValueError, "发生变化"):
            self.call("agentBlind", token="wrong")
        loan.enroll(self, "小微贷系统", loan.metadata("小微贷系统", True))
        with self.assertRaisesRegex(ValueError, "发生变化"):
            self.call("agentBlindFile", **params)
        self.answered()
        with self.assertRaisesRegex(ValueError, "换版"):
            self.call("agentBlindCheck", version=2, **params)

    def test_permissions_and_isolation(self):
        draft, params = self.run_initial()
        self.assertEqual(access.INTERVIEWS["agentBlindFile"][0], "internal")
        for k in ("agentBlind", "agentBlindCheck", "agentBlindPeer"):
            self.assertEqual(access.INTERVIEWS[k][0], "analysis")
        with self.assertRaises(ValueError):
            self.call("agentBlind", project=self.q, **params)
        self.assertEqual(draft["version"], 2)
        with mock.patch.object(agent_blind, "MAX_FIELDS", 1), self.assertRaisesRegex(ValueError, "10 万"):
            self.call("agentBlind", **params)

    def test_peer_only_sees_anonymous_metadata_and_only_returns_legal_ids(self):
        self.answered()
        draft, params = self.run_initial()

        def local(prompt, payload, schema, limit):
            text = json.dumps(payload, ensure_ascii=False)
            for secret in (
                "不可见",
                "务必隐藏",
                "currency_legacy",
                "小微贷系统",
                "网贷系统",
                "信贷系统",
                "target",
                "priors",
                "选中",
                "过滤条件",
            ):
                self.assertNotIn(secret, text)
            self.assertEqual(list(schema), ["F1"])
            return {"F1": "X"}

        with (
            mock.patch("server.local_model._generate", side_effect=local),
            mock.patch("server.local_model.status", return_value={"model": "synthetic"}),
        ):
            result = self.call("agentBlindPeer", branch=1, fields=["F2"], **params)
            self.assertEqual(result["rows"]["F2"]["kind"], "")
            self.assertEqual(self.run_initial()[0], draft)
        with mock.patch("server.local_model._generate", return_value={"F1": "OUTSIDE"}):
            with self.assertRaisesRegex(ValueError, "候选编号"):
                self.call("agentBlindPeer", branch=2, fields=["F1"], **params)
        for i, ids in [
            (0, ["F1"]),
            (True, ["F1"]),
            (1, ["bad"]),
            (2, ["F1", "F1"]),
            (2, []),
            (1, ["F" + str(i) for i in range(1, 9)]),
        ]:
            with self.assertRaises(ValueError):
                self.call("agentBlindPeer", branch=i, fields=ids, **params)


def result(source, field="balance", kind="直取", value=""):
    refs = [[source, "T_AB", field]] if source else []
    return dict(refs=refs, candidates=refs, kind=kind, value=value)


def label(system, field="balance"):
    return ref.answer(["S", "F", system, "t_ab", field, "直取"], 4)


def reference(groups):
    return dict(
        fields=dict.fromkeys(groups[0]), groups=[dict(index=i, rows=g) for i, g in enumerate(groups, 1)]
    )


def branch(source, rows, side=None):
    return dict(main=[source, "T_AB"], side=side or [], rows=rows)


class WholeGroupTest(TestCase):
    def test_missing_scenes_are_explained_after_reveal(self):
        a = reference(
            [
                {"x": v}
                for v in [
                    label("S1"),
                    label("S1"),
                    label("S1", "balance_alt"),
                    label("S2"),
                    ref.answer(["", "", "sys", "A", "A.balance", "直取"], 1),
                    ref.answer(["", "", "-", "-", "-", "-"], 1),
                    ref.answer(["", "", "", "", "", ""], 1),
                ]
            ]
        )
        draft = {"branches": [branch("S1", {"x": result("S1")})]}
        _, rows = score.evaluate(a, draft)
        gaps = agent_followup.coverage(a, rows)
        self.assertEqual(
            [v["kind"] for v in gaps.values()],
            [
                "主表在原来源中",
                "同源分场景",
                "部分来源共用",
                "缺少独立分支",
                "缺少表名或别名定义",
                "仅有占位",
                "无可对照答案",
            ],
        )

    def test_hints_do_not_select_incompatible_or_multi_branch_rules(self):
        option = dict(system="S1", table="T_AB", column=dict(field="balance"), rule="直取", id="pick")
        for n, system, kind, compatible in [
            (1, "S1", "直取", True),
            (1, "S1", "分转元", False),
            (1, "S2", "直取", False),
            (2, "S1", "直取", False),
        ]:
            row = dict(
                id="x",
                status=agent_fields.SIMPLE,
                proposed="pick",
                options=[copy.deepcopy(option)],
                ask="核实",
            )
            b = dict(rows=[row], risks=[])
            r = dict(result(system, kind=kind), why="同名", risks=[])
            agent_followup.attach(b, [(i + 1, branch("S1", {"x": r})) for i in range(n)])
            self.assertEqual(row["options"], [option])
            self.assertEqual(row["status"], agent_fields.SIMPLE if compatible else agent_fields.CHECK)
            self.assertEqual(row["proposed"], "pick" if compatible else "")
            self.assertEqual(len(row["hypotheses"]), n)
            self.assertEqual(b["stats"], {row["status"]: 1})

    def test_same_fields_crossed_cannot_choose_per_field(self):
        a = reference([{"x": label("S1"), "y": label("S1")}, {"x": label("S2"), "y": label("S2")}])
        b = dict(
            branches=[
                branch("s2", {"x": result("S2"), "y": result("S1")}),
                branch("S1", {"x": result("s1"), "y": result("s2")}),
            ]
        )
        c, z = score.evaluate(a, b)
        self.assertEqual([r["branch"] for r in z], [2, 2, 1, 1])
        self.assertEqual((c["direct_hit"], c["direct"]), (2, 4))
        self.assertEqual((c["matched"], c["dominant"]), (2, 2))
        self.assertEqual(c["strict_hit"], 2)
        # The unordered complete set is a separate diagnostic and cannot
        # replace the primary per-scenario metric.
        self.assertEqual(c["whole_hit"], 2)
        b["branches"].pop()
        c, z = score.evaluate(a, b)
        self.assertEqual((c["direct_hit"], c["direct"], c["missing"], c["whole_hit"]), (1, 4, 1, 0))
        self.assertEqual([r["branch"] for r in z], [0, 0, 1, 1])

    def test_single_must_take_first_even_if_second_is_correct(self):
        a = reference([{"x": label("s1")}])
        b = dict(branches=[branch("s2", {"x": result("s2")}), branch("s1", {"x": result("s1")})])
        s, rows = score.evaluate(a, b)
        self.assertEqual(
            (s["strict_hit"], s["extra_fields"], s["precision_den"], s["whole_hit"]), (0, 1, 2, 0)
        )
        self.assertEqual(rows[0]["branch"], 1)
        b["branches"].reverse()
        s, _ = score.evaluate(a, b)
        self.assertEqual((s["strict_hit"], s["penalty_den"], s["whole_hit"]), (1, 2, 0))

    def test_secondary_table_breaks_main_tie_without_oracle_field_matching(self):
        a = reference([{"x": label("m"), "y": label("a")}, {"x": label("m"), "y": label("b")}])
        b = [branch("m", {}, ["b", "T_AB"]), branch("m", {}, ["a", "T_AB"])]
        self.assertEqual(score.align(a["groups"], b), [1, 0])
        self.assertEqual(score.align(a["groups"], []), [None, None])
        self.assertEqual(score.align(a["groups"], [branch("a", {})]), [0, None])
        with self.assertRaises(ValueError):
            score.align(a["groups"], [branch("a", {})] * 13)

    def test_constants_blanks_and_transform_are_not_source_hits(self):
        a = reference(
            [
                {
                    "a": ref.answer(["", "", "", "", "", "常量", "A"], 1),
                    "b": ref.answer(["", "", "", "", "", "置空"], 2),
                    "c": ref.answer([], 3),
                    "d": ref.answer(["", "", "s", "t_ab", "z", "余额相加"], 4),
                    "e": ref.answer(["", "", "s", "t_ab", "z", "分转元"], 5),
                }
            ]
        )
        b = {
            "branches": [
                branch(
                    "s",
                    dict(
                        a=result("", kind="常量", value="B"),
                        b=result("", kind=""),
                        c=result("", kind="置空"),
                        d=result("s", "z"),
                        e=result("s", "z"),
                    ),
                )
            ]
        }
        c, rows = score.evaluate(a, b)
        self.assertEqual((c["rows"], c["present"], c["strict"], c["strict_hit"]), (5, 4, 3, 0))
        self.assertEqual((c["ref_source"], c["src_hit"], c["computed_hit"]), (2, 2, 1))
        self.assertEqual(c["direct"], 0)
        self.assertEqual(rows[-1]["error"], "加工规则不符")
        b["branches"][0]["rows"]["a"]["value"] = "A"
        b["branches"][0]["rows"]["b"]["kind"] = "置空"
        c, _ = score.evaluate(a, b)
        self.assertEqual(c["strict_hit"], 2)

    def test_missing_fields_and_top_three_never_boost_exact_hits(self):
        a = reference([{"x": label("SYS")}])
        with self.assertRaisesRegex(ValueError, "字段 ID"):
            score.evaluate(a, dict(branches=[branch("SYS", {})]))
        p = result("SYS", "bad")
        p["candidates"].append(["SYS", "T_AB", "BALANCE"])
        s, rows = score.evaluate(a, dict(branches=[branch("SYS", {"x": p})]))
        self.assertEqual((s["direct_top3"], s["direct_hit"], s["strict_hit"]), (1, 0, 0))
        self.assertEqual(rows[0]["error"], "前3含正确来源")
        empty, _ = score.evaluate(a, dict(branches=[]), available=set())
        self.assertEqual((empty["strict"], empty["strict_hit"], empty["direct_available"]), (1, 0, 0))

    def test_alias_disambiguation_and_exclusions(self):
        def parse(table, col, rule="直取"):
            return ref.answer(["S1", "F1", "source", table, col, rule], 1)

        self.assertEqual(parse("ODS.acc AS c", "c.AMT")["refs"], [("source", "ods.acc", "amt")])
        self.assertEqual(parse("ACC A, FLOW B", "B.АМТ")["status"], "列名不明确")
        self.assertEqual(parse("ACC A, FLOW B", "B.AMT")["refs"], [("source", "flow", "amt")])
        self.assertEqual(parse("ACC A, FLOW B", "AMT")["status"], "多表别名未唯一解析")
        self.assertEqual(parse("A", "A.AMT")["status"], "仅见短别名")
        self.assertEqual(parse("ACC", "OTHER.AMT")["status"], "表列限定冲突")
        self.assertTrue(parse("ACC", "A.AMT")["implicitAlias"])
        self.assertEqual(parse("ACC", "AMT", "")["status"], "缺少加工逻辑")
        self.assertEqual(parse("ACC", "AMT", "IF(A='Y',1,0)")["status"], "复杂加工")
        self.assertEqual(ref.literal("默认值为‘01’"), "01")
        self.assertEqual(ref.literal("空时默认值为‘01’"), "")

    def test_alias_specific_diagnostic_and_all_ref_groups(self):
        a = reference([{"x": ref.answer(["", "", "sys", "t_ab", "a.balance", "直取"], 1)}])
        p = {"branches": [branch("SYS", {"x": result("SYS")})]}
        s, _ = score.evaluate(a, p)
        self.assertEqual((s["direct_hit"], s["explicit"], s["strict_alias_free"]), (1, 0, 0))
        one = copy.deepcopy(a)
        one["groups"].append(copy.deepcopy(one["groups"][0]))
        s, _ = score.evaluate(one, p)
        self.assertEqual((s["strict_hit"], s["strict"], s["missing"], s["whole_hit"]), (1, 2, 1, 0))


def col(field, name="", typ="", key=""):
    return dict(field=field, name=name, type=typ, key=key, domain="", required="")


def table(t, label, columns, system="S"):
    return [dict(c, table=t, label=label, system=system) for c in columns]


def doc(sources, fields, name="交易余额"):
    return dict(
        sources=sources,
        targets=[
            dict(
                id="D",
                table="R_TARGET",
                label=name,
                fields=[dict(f, id="i" + str(i)) for i, f in enumerate(fields)],
            )
        ],
    )


class MetadataSearch(TestCase):
    def test_directional_qualifiers_block_same_physical_name(self):
        target = col("amt", "本月借方发生额")
        for other in ("本月贷方发生额", "本月借方余额"):
            score_, _ = first.affinity(first.Term.of(target), first.Term.of(col("amt", other)))
            self.assertEqual(score_, 0)
        self.assertEqual(
            first.affinity(
                first.Term.of(col("amount", "贷款本金")), first.Term.of(col("other", "贷款本金币种"))
            )[0],
            0,
        )

    def test_large_ties_cannot_elect_a_table_by_its_sort_position(self):
        common = [col("col_" + str(c), "辅助字段" + str(c)) for c in range(40)]
        unique = col("loan_no", "借据编号")
        src = [r for i in range(120) for r in table("A" + str(i), "其他", common)]
        src.extend(table("Z_LOAN", "借据信息表", [unique] + common))
        d = doc(src, [unique] + common, "借据信息表")
        for limit in (1500, 100):
            with mock.patch.object(first, "MAX_POOL", limit):
                z = first.predict(d)["D"]
                self.assertEqual(z["truncated"], 40)
                self.assertEqual([b["main"] for b in z["branches"]], [["S", "Z_LOAN"]])
                rows = z["branches"][0]["rows"]
                for i, c in enumerate([unique] + common):
                    self.assertEqual(rows["i" + str(i)]["refs"], [["S", "Z_LOAN", c["field"]]])

    def test_identical_schemas_do_not_override_a_named_business_scope(self):
        columns = [col("loan_no", "借据编号", key="Y"), col("amt", "金额"), col("borrower", "借款人")]
        source = []
        titles = ["公司贷款", "对公贷款", "个人贷款", "助学贷款", "流动资金贷款"]
        for i, title in enumerate(titles):
            source.extend(table("LOAN", title + "借据表", columns, str(i)))

        def selected(goal):
            return {b["main"][0] for b in first.predict(doc(source, columns, goal))["D"]["branches"]}

        self.assertEqual({"0", "1"}, selected("公司贷款"))
        self.assertEqual({"2"}, selected("个人贷款明细"))
        self.assertEqual({"3"}, selected("助学贷款"))
        self.assertEqual(set("01234"), selected("贷款余额"))

    def test_ledger_and_accounts_identify_distinct_grains_not_extra_filters(self):
        account = col("account_no", "内部分户账账号")
        subject = col("subject_no", "科目号")
        ccy = col("ccy", "币种")
        amounts = [col("debit_balance", "借方余额"), col("credit_balance", "贷方余额")]
        sources = table(
            "ACCOUNT",
            "账务余额",
            [col("acct_no", "账户号"), col("amount", "账户余额"), ccy, subject, col("open_acct_date")],
            "账务",
        )
        sources += table("LEDGER", "总账", [*amounts, ccy, subject, col("dept", "机构编号")], "核算")
        sources += table("AUDIT", "内部分户账户日志", [account, col("op_type", "操作类型")], "审计")
        target = [account, subject, ccy, *amounts, col("open_date", "开户日期")]
        p = first.predict(doc(sources, target, "内部分户账"))["D"]["branches"]
        self.assertEqual([b["main"][1] for b in p], ["ACCOUNT", "LEDGER"])
        self.assertEqual(p[0]["rows"]["i5"]["refs"][0][-1], "open_acct_date")
        for i in ["i3", "i4"]:
            self.assertFalse(p[0]["rows"][i]["refs"])
            self.assertIn("方向", p[0]["rows"][i]["why"])
        self.assertFalse(p[1]["rows"]["i0"]["refs"])
        self.assertIn("粒度", p[1]["rows"]["i0"]["why"])
        # Only one currency balance, or two possible ledgers, cannot trigger the heuristic.
        for src, goal in [
            (sources, target[:4]),
            (
                sources + table("OTHER", "备查", [*amounts, ccy, subject, col("dept", "机构编号")], "记账"),
                target,
            ),
        ]:
            analysis = first.Analysis(first.Catalog(src), doc(src, goal)["targets"][0])
            self.assertEqual([], first.ledger_variants(analysis))

    def test_cross_system_identical_tables_do_not_imply_scope(self):
        cols = [col("loan_no", "借据编号", key="Y"), col("amount", "金额"), col("ccy", "币种")]
        same = [r for system in ("网贷系统", "信贷系统") for r in table("LOAN", "贷款借据", cols, system)]
        for src in (same, same[::-1]):
            a = first.predict(doc(src, cols, "贷款借据"))["D"]
            self.assertEqual(len(a["branches"]), 2)
            for b in a["branches"]:
                self.assertIn("同构来源涉及 2", b["scope"])
                self.assertTrue(all(r["ambiguous"] for r in b["rows"].values()))
            b = first.predict(doc(src, cols, "网贷借据余额"))["D"]["branches"]
            self.assertEqual([v["main"] for v in b], [["网贷系统", "LOAN"]])
            self.assertNotIn("scope", b[0])
            self.assertIn("目标标明", b[0]["reason"])
            self.assertFalse(any(r.get("ambiguous") for r in b[0]["rows"].values()))
            # Mentions of both systems, or a negative condition, are not decisive.
            for code in ("信贷及网贷余额", "非信贷业务", "除网贷以外贷款"):
                b = first.predict(doc(src, cols, code))["D"]["branches"]
                self.assertTrue(all(v.get("scope") for v in b))
                self.assertEqual(len(b), 2)
        altered = copy.deepcopy(same)
        altered[-1]["key"] = "Y"
        self.assertFalse(first.Catalog(altered).twins)

    def test_substrings_in_codes_do_not_resolve_identical_definitions(self):
        cols = [col("amt", "余额"), col("ccy", "币种")]
        same = [r for system in ("CBS", "GLS") for r in table("BASE", "账务", cols, system)]
        view = doc(same, cols, "账务")
        view["targets"][0]["table"] = "R_GLSS"
        self.assertEqual(len(first.predict(view)["D"]["branches"]), 2)
        view["targets"][0]["table"] = "R_GLS_01"
        self.assertEqual(first.predict(view)["D"]["branches"][0]["main"][0], "GLS")

    def test_tied_sources_have_no_prechecked_formal_choice(self):
        option = dict(id="same", system="A", table="T_AB", column=dict(field="balance"), rule="直取")
        row = dict(id="x", proposed="same", options=[option], status=agent_fields.SIMPLE, ask="常规问题")
        nohint = dict(row, id="y")
        prediction = branch(
            "A",
            {"x": dict(result("A"), risks=["同构"], why="同名", ambiguous=True), "y": result("", kind="")},
        )
        prediction["scope"] = "同构待核。"
        b = dict(rows=[row, nohint], risks=[])
        agent_followup.attach(b, [(1, prediction)])
        self.assertTrue(row["hypotheses"][0]["ambiguous"])
        self.assertIn("同构待核", row["ask"])
        for r in b["rows"]:
            self.assertEqual(r["status"], agent_fields.CHECK)
            self.assertEqual(r["proposed"], "")

    def test_frequency_scopes_and_archive_are_separated(self):
        base = [col("debit", "借方发生额"), col("credit", "贷方发生额")]
        sources = table("core_day", "日频数据", [col("item", "科目号"), *base])
        sources += table("core_month", "月频数据", base)
        sources += table("amt_history", "历史交易余额", base)
        goals = [col("item", "科目号"), col("cd", "当天贷方发生额"), col("mc", "本月贷方发生额")]
        draft = first.predict(doc(sources, goals))["D"]
        self.assertEqual(len(draft["branches"]), 1)
        rows = draft["branches"][0]["rows"]
        self.assertEqual(rows["i1"]["refs"][0][1:], ["core_day", "credit"])
        self.assertEqual(rows["i2"]["refs"][0][1:], ["core_month", "credit"])
        self.assertNotIn("amt_history", json.dumps(draft))

    def test_same_master_can_lead_to_multiple_details(self):
        anchor = [
            col("no", "合同编号"),
            col("status", "合同状态"),
            col("a", "阶段合同"),
            col("b", "循环合同"),
        ]
        details = [col("value", "累计提款金额")]
        sources = (
            table("contract", "合同信息表", anchor)
            + table("contract_a", "合同阶段合同表", details)
            + table("contract_b", "合同循环合同表", details)
        )
        targets = [*anchor[:2], col("total", "提款金额")]
        d = doc(sources, targets, "合同明细要素")
        r = first.predict(d)["D"]["branches"]
        self.assertEqual([b["side"][1] for b in r], ["contract_a", "contract_b"])
        self.assertEqual([b["rows"]["i2"]["refs"][0][1] for b in r], ["contract_a", "contract_b"])

    def test_gloss_only_when_missing_and_type_checks(self):
        a = col("X", "客户编号")
        b = col("cust_id")
        r = first.predict(doc(table("customer", "客户表", [b]), [a], "客户表"))["D"]
        row = r["branches"][0]["rows"]["i0"]
        self.assertEqual(row["refs"], [["S", "customer", "cust_id"]])
        self.assertIn("缩写", row["why"])
        self.assertIn("类型待确认", row["risks"])
        self.assertFalse(first.Term.of(col("cust_id", "部门编码")).inferred)
        d = doc(
            table("loan", "借据", [col("r", "到期日期", "VARCHAR(8)")]),
            [col("r", "到期日期", "DATE")],
            "借据",
        )
        self.assertEqual(first.predict(d)["D"]["branches"][0]["rows"]["i0"]["kind"], "日期转换")

    def test_weak_coverage_never_infers_blank_or_hardcoded_default(self):
        d = doc(
            table("customer", "客户", [col("key", "客户编号")]),
            [col("ex", "补报原因"), col("report_date", "数据日期")],
            "客户",
        )
        r = first.predict(d)["D"]["branches"][0]["rows"]
        self.assertEqual((r["i0"]["refs"], r["i0"]["kind"], r["i0"]["value"]), ([], "", ""))
        self.assertEqual(r["i1"]["kind"], "当期日期")
        d["sources"] = []
        self.assertEqual(first.predict(d)["D"]["branches"], [])

    def test_order_independence_and_duplicate_ref_rejection(self):
        goals = [col("loan_no", "借据编号", "TEXT", "Y"), col("bal", "贷款余额"), col("status", "业务状态")]
        sources = table("credit", "信贷表", goals, "A") + table("loan", "贷款表", goals, "B")
        data = doc(sources, goals, "贷款余额表")
        base = first.predict(data)
        data["sources"].reverse()
        data["targets"][0]["fields"].reverse()
        self.assertEqual(base, first.predict(data))
        with self.assertRaisesRegex(ValueError, "唯一定位"):
            first.Catalog(sources + sources)

    def test_peer_menu_does_not_echo_scores_or_stored_text(self):
        goals = [col("report_date", "数据日期"), col("account", "账号"), col("amt", "借方余额")]
        d = doc(table("credit", "信贷表", goals), goals)
        x = first.Analysis(first.Catalog(d["sources"]), d["targets"][0])
        plan = x.plans()[0]
        data, schema, _ = agent_peer.packet(x, plan, ["i0", "i1", "i2"], set())
        self.assertIn("D", schema["F1"]["enum"])
        self.assertNotIn("D", schema["F2"]["enum"])
        self.assertNotIn("score", str(data))
        q = agent_peer.review(x, plan, ["i1"], set(), lambda *a: {"F1": "A"})
        self.assertEqual(q["i1"]["refs"], [["S", "credit", "account"]])
