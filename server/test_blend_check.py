"""Pre-approval assembly checks against independent, signed per-system controls."""

from __future__ import annotations

from io import BytesIO
from unittest import TestCase

from . import test_agent_blend as base, blend_check_lab as lab, materials


class Check(TestCase):
    call, save, start, edit, preview, adopt, scalars, joint = (
        base.Blend.call,
        base.Blend.save,
        base.Blend.start,
        base.Blend.edit,
        base.Blend.preview,
        base.Blend.adopt,
        base.Blend.scalars,
        base.Blend.joint,
    )

    def setUp(self):
        base.Blend.setUp(self)
        self.scalars()
        self.params_check = self.k | dict(assembly=self.plan, day=lab.source.DAY)
        self.layout = self.call("agentBlendCheckPlan", **self.params_check)

    def put(self, data, name):
        d = materials.store(self.s, self.p, name + ".csv", len(data), BytesIO(data))
        return dict(id=d["id"], sha=d["sha"])

    def params_for(self, case=0):
        snapshots = {r[1]: v for r, v in zip(lab.source.SOURCE, lab.source.inputs(), strict=True)}
        sources = {v["alias"]: self.put(snapshots[v["system"]], v["system"]) for v in self.layout["sources"]}
        return self.params_check | dict(
            token=self.layout["token"],
            confirmed=True,
            role="独立凭据",
            full=case != 2,
            bindings=sources,
            basis="分户凭据核实记录 11 月",
            baseline=self.put(lab.files()[case], "凭据"),
        )

    def probe(self, case=0, **kw):
        return self.call("agentBlendCheck", **(self.params_for(case) | kw))

    def test_independent_controls(self):
        v = self.probe()
        self.assertTrue(v["result"]["citable"], v["result"])
        self.assertEqual(v["result"]["paired"], 4)
        self.assertTrue(v["current"])
        self.assertTrue(v["demo"])
        self.assertEqual(self.probe()["id"], v["id"])
        state = self.joint(assemblyCheck=dict(id=v["id"], digest=v["digest"]))
        self.assertTrue(state["ready"])
        self.assertIn("组合核验", str(state["scopes"]))
        self.assertEqual(self.adopt(self.preview()["token"])["version"], 3)

    def test_offset(self):
        v = self.probe(1)
        e = v["result"]
        self.assertEqual(e["state"], "分路抵消")
        self.assertEqual(e["paired"], 4)
        self.assertEqual(e["different"], 0)
        self.assertEqual(e["partErrors"], 2)
        self.assertEqual(e["offset"], 1)
        self.assertFalse(e["citable"])
        with self.assertRaisesRegex(ValueError, "独立核验"):
            self.joint(assemblyCheck=dict(id=v["id"], digest=v["digest"]))

    # Each negative case is retained as a finding but cannot become a verified citation.
    def test_totals_history_and_contradictory_evidence(self):
        for case, role, status in [
            (0, "历史报送", "仅复现历史"),
            (2, "独立凭据", "仅合计相符"),
            (3, "独立凭据", "凭据覆盖待核"),
        ]:
            v = self.probe(case, role=role)
            e = v["result"]
            self.assertEqual(e["state"], status)
            self.assertEqual(e["paired"], 3 if case == 3 else 4)
            self.assertFalse(e["citable"])
            if case == 3:
                self.assertIn("分路之和与凭据总额不符", e["examples"])
            with self.assertRaises(ValueError):
                self.joint(assemblyCheck=dict(id=v["id"], digest=v["digest"]))

    def test_duplicate_control_cannot_hide_invalid_and_orphan_keys(self):
        rows = lab.rows()
        rows.append([*rows[-1][:4], "错误值", *rows[-1][5:]])
        rows[0][1] = "003"
        d = self.put(lab.source.csv_bytes([lab.HEAD, *rows]), "错键")
        e = self.probe(baseline=d)["result"]
        self.assertEqual(
            [e[k] for k in ("paired", "duplicate", "onlyMain", "onlyControl", "invalid")], [2, 1, 1, 1, 1]
        )
        self.assertFalse(e["citable"])

    def test_no_match_is_not_evidence_of_scale_or_direction(self):
        v = self.params_for()
        v["bindings"]["D01"] = self.put(
            lab.source.csv_bytes([lab.source.COLUMNS[3], lab.source.samples()[3][-1]]), "仅上月"
        )
        rows = lab.rows()
        rows[-1][4:7] = ["743.03", "4", "0"]
        rows[-1][9] = "0"
        v["baseline"] = self.put(lab.source.csv_bytes([lab.HEAD, *rows]), "零路小微")
        r = self.call("agentBlendCheck", **v)["result"]
        self.assertEqual(r["state"], "缺少非零贡献")
        self.assertFalse(r["citable"])
        self.assertEqual(r["paired"], 4)
        self.assertTrue(any(not p["observed"] for m in r["metrics"] for p in m["parts"]))

    def test_one_source_has_mirrored_transactions_no_amount_comparison(self):
        v = self.params_for()
        v["bindings"]["D03"] = self.put(lab.source.conflicting(), "跨源重号")
        r = self.call("agentBlendCheck", **v)["result"]
        self.assertEqual(r["state"], "来源或加工异常")
        self.assertEqual([x["origin"] for x in r["problems"]], ["D02", "D03"])
        self.assertEqual(r["controls"], 0)
        self.assertFalse(r["citable"])
        self.assertEqual(r["metrics"], [])
        self.assertNotIn("K01", str(r))

    def test_signed_and_missing_preferences_are_not_interchangeable(self):
        from copy import deepcopy

        v = self.probe()
        citation = dict(id=v["id"], digest=v["digest"])
        for tweak in ("direction", "missing", "extra", "duplicates"):
            alt = deepcopy(self.plan)
            k = next(s["id"] for s in self.blend["lanes"] if s["alias"] == "D01")
            if tweak == "direction":
                alt["fields"]["F07"]["picks"][k]["direction"] = "减"
            elif tweak == "duplicates":
                alt["duplicates"] = "独立编号"
            else:
                alt["lanes"][k][tweak] = "拒绝" if tweak == "missing" else "登记"
            with self.subTest(tweak=tweak), self.assertRaisesRegex(ValueError, "核验"):
                self.joint(alt, assemblyCheck=citation)
        with self.assertRaisesRegex(ValueError, "核验"):
            self.joint(assemblyCheck=citation | dict(digest="x"))
        with self.assertRaisesRegex(ValueError, "组合评审"):
            self.edit("补访", field="F07", assemblyCheck=citation)

    def test_evidence_file_roles_history_and_interrupted_scan(self):
        from . import team, blend_check_compute
        from unittest.mock import patch
        from zipfile import ZipFile

        engineer = team.Principal("e", "实施岗", False, {self.p: "engineer"})
        expert = team.Principal("r", "复核岗", False, {self.p: "reviewer"})
        reader = team.Principal("v", "查阅", False, {self.p: "reader"})
        params = self.params_for()
        for actor in (expert, reader):
            with self.assertRaises(team.Denied):
                self.call("agentBlendCheck", actor, **params)
        v = self.call("agentBlendCheck", engineer, **params)
        cite = dict(id=v["id"], digest=v["digest"])
        self.assertEqual(v["actor"], "实施岗")
        self.assertEqual(v, self.call("agentBlendCheckRead", expert, **self.k, check=v["id"]))
        with self.assertRaises(team.Denied):
            self.call("agentBlendCheckFile", reader, **self.k, check=v["id"])
        for op in ("agentBlendCheckFile", "agentBlendCheckForm"):
            with self.call(op, engineer, **params, check=v["id"]).stream as stream, ZipFile(stream) as z:
                words = "".join(z.read(n).decode() for n in z.namelist())
                self.assertIsNone(z.testzip())
                self.assertNotIn("1258.97", words)
                if op.endswith("Form"):
                    self.assertIn("principal__D02", words)
                    self.assertIn('style="4"', z.read("xl/worksheets/sheet1.xml").decode())
                else:
                    self.assertIn("合计与分路相符", words)
        with self.assertRaises(team.Denied):
            self.edit("组合采纳", engineer, assembly=self.plan, assemblyCheck=cite)
        original = blend_check_compute.run

        def shift(*args):
            data = original(*args)
            self.edit("纳入", where=self.blend["where"], reset=True)
            return data

        with patch.object(blend_check_compute, "run", shift), self.assertRaisesRegex(ValueError, "评审意见"):
            self.call("agentBlendCheck", engineer, **params)
        self.assertEqual(len(self.call("agentBlendCheckList", expert, **self.k)["items"]), 1)
        self.assertFalse(self.call("agentBlendCheckRead", expert, **self.k, check=v["id"])["current"])

    def test_frozen_sources_checked_again_at_acceptance_and_promotion(self):
        import hashlib
        from . import team

        expert = team.Principal("r", "复核岗", False, {self.p: "reviewer"})
        v = self.probe()
        cite = dict(id=v["id"], digest=v["digest"])
        with self.s.db() as db:
            ident = v["config"]["baseline"]["id"]
            path = materials.verify(self.s, self.p, materials.get(db, self.p, ident))
        with self.assertRaises(ValueError):
            materials.drop(self.s, self.p, ident)
        raw = path.read_bytes()
        path.write_bytes(raw[:-2] + b"00")
        self.assertNotEqual(hashlib.sha256(raw).hexdigest(), hashlib.sha256(path.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            self.joint(assemblyCheck=cite)
        path.write_bytes(raw)
        self.edit("组合采纳", expert, assembly=self.plan, assemblyCheck=cite)
        plan = self.preview()
        path.write_bytes(raw + b"x")
        with self.assertRaises(ValueError):
            self.adopt(plan["token"])
        path.write_bytes(raw)
        self.adopt(plan["token"])
        self.assertFalse(self.call("agentBlendCheckRead", **self.k, check=v["id"])["current"])

    def test_no_forged_parameters_or_cross_scope_results(self):
        import concurrent.futures

        params = self.params_for()
        for changes in [
            dict(confirmed=False),
            dict(basis=""),
            dict(full="true"),
            dict(token="bad"),
            dict(bindings={}),
            dict(revision=True),
            dict(scene="x"),
            dict(role="本轮输出"),
            dict(project=self.q),
            dict(baseline=params["bindings"]["D01"]),
            dict(full=False),
        ]:
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError):
                self.call("agentBlendCheck", **(params | changes))
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: self.call("agentBlendCheck", **params), range(2))
        self.assertEqual(a["id"], b["id"])
        self.assertFalse(list((self.s.root / self.p).glob(".assembly-check-*")))
        with self.s.db() as db:
            db.execute("UPDATE assembly_checks SET digest='x'")
        with self.assertRaisesRegex(ValueError, "损坏"):
            self.call("agentBlendCheckRead", **self.k, check=a["id"])

    # No dynamic system/field names, IDs, line locations, monetary values or actor names enter the prompt.
    def test_prioritization_uses_fixed_topics_and_non_sensitive_counts(self):
        from . import local_model
        from unittest.mock import patch

        v = self.probe(1)
        args = self.k | dict(check=v["id"], model=True)
        with patch.object(local_model, "_generate", return_value=dict(focus="分路抵消")) as callback:
            advice = self.call("agentBlendCheckAsk", **args)
        self.assertEqual(advice["mode"], "本机模型排序")
        self.assertEqual(advice["items"][0]["topic"], "分路抵消")
        self.assertTrue(all(type(q) is int for q in callback.call_args.args[1].values()))
        for word in (
            v["id"],
            "主表第 2 行",
            "网贷系统",
            "1258.97",
            "2002.00",
            "principal",
            "分户凭据核实记录",
        ):
            self.assertNotIn(word, str(callback.call_args))
        with patch.object(local_model, "_generate", return_value=dict(focus="采纳当前选择")):
            advice = self.call("agentBlendCheckAsk", **args)
            self.assertIn("规则排序", advice["mode"])
            self.assertNotIn("采纳当前选择", str(advice))

    def test_partial_scope_uses_signed_keys_and_missing_attributes_are_excluded(self):
        self.edit("纳入", where=self.blend["where"], reset=True)
        with self.assertRaisesRegex(ValueError, "先逐项核定"):
            self.call("agentBlendCheckPlan", **self.k, assembly=self.plan, day=lab.source.DAY)
        for r in self.rows[:4]:
            self.edit("采纳", field=r["id"], option=r["proposed"])
        for s in self.blend["lanes"]:
            if s["role"] == "属性":
                self.plan["lanes"].pop(s["id"])
        self.params_check = self.k | dict(assembly=self.plan, day=lab.source.DAY)
        self.layout = self.call("agentBlendCheckPlan", **self.params_check)
        self.assertEqual(self.layout["pending"], 2)
        v = self.probe()
        self.assertTrue(v["result"]["citable"])
        self.assertEqual(len(v["plan"]["sources"]), 4)
        self.assertTrue("credit_class" not in v["plan"]["included"])
        self.assertTrue("segment" not in v["plan"]["included"])


class ModuleLoad(TestCase):
    def test_mapping_and_interview_entry_points_in_clean_processes(self):
        import subprocess
        import sys
        from pathlib import Path

        for first in ("blend_check_plan", "agent_blend_check", "interviews"):
            with self.subTest(entry=first):
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        f"from server import {first}, interviews, mapping_agent; "
                        "assert 'assembly_checks' in interviews.SCHEMA and 'agentBlendCheck' in mapping_agent.OPS",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    check=True,
                    timeout=30,
                )
