"""合成勾稽包导入、分包与执行。不使用客户材料或未核实的监管条文。"""

from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from .test_job_wait import await_job
from . import access, cross, cross_pack, cross_plan, materials, workbench


def wide_plan(count):
    sources, metrics, rules = [], [], []
    for i in range(1, count + 1):
        sid = f"T{i:02d}"
        sources.append(
            dict(id=sid, name=f"示例表 {i:02d}", theme="宽表", date="报告日", org="机构", currency="币种")
        )
        metrics.append(
            dict(id=f"M{i:02d}", name=f"余额{i:02d}", source=sid, op="单值", field="余额", unit="元", where="", values="")
        )
    for i in range(1, count):
        rules.append(
            dict(
                id=f"X{i:02d}",
                message=f"示例表 {i:02d} 与下一张一致",
                left=f"M{i:02d}",
                operator="=",
                right=f"M{i+1:02d}",
                tolerance="0",
                level="阻断",
                ref=f"示例约定 X{i:02d}",
            )
        )
    return dict(
        name="示例宽表",
        date="2026-09-30",
        scope="合成口径",
        extra="",
        sources=sources,
        metrics=metrics,
        rules=rules,
    )


def pack_doc(**extra):
    doc = dict(
        format="resoft-cross-pack",
        formatVersion=1,
        id="case-pack",
        title="示例 · 测试包",
        regime="示例",
        kind="example",
        source="合成示例，不代表监管口径",
        sourceDate="2026-12-29",
        packVersion="1.0.0",
        disclaimer="示例规则只演示格式。",
        plans=[wide_plan(3)],
    )
    doc.update(extra)
    return doc


class CrossPack(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = workbench.Workbench(Path(temp.name))
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("甲实施组")["id"]

    def call(self, op, **data):
        body = dict(op=op, project=self.project, actor="张测试") | data
        access.guard(self.service, None, "/api/cross", body)
        return cross.handle(self.service, body)

    def upload(self, raw):
        binary = raw.encode("utf-8")
        item = materials.store(self.service, self.project, "输入.csv", len(binary), io.BytesIO(binary))
        return dict(id=item["id"])

    def test_builtin_packs_are_labeled_examples(self):
        catalog = self.call("packs")
        self.assertEqual(catalog["format"], "resoft-cross-pack")
        self.assertGreaterEqual(len(catalog["items"]), 6)
        for item in catalog["items"]:
            self.assertEqual(item["kind"], "example")
            self.assertIn("示例", item["title"] + item["source"] + item["disclaimer"])
            compiled = self.call("pack", id=item["id"])
            self.assertEqual(compiled["pack"]["sourceDate"], item["sourceDate"])
            self.assertTrue(compiled["plans"])
            for plan in compiled["plans"]:
                for rule in plan["rules"]:
                    self.assertIn("示例", rule["ref"])

    def test_import_requires_source_and_version_date(self):
        with self.assertRaisesRegex(ValueError, "来源日期"):
            cross_pack.parse(pack_doc(sourceDate=""))
        bad = pack_doc()
        bad["plans"][0]["rules"][0]["ref"] = "项目约定"
        with self.assertRaisesRegex(ValueError, "示例"):
            cross_pack.parse(bad)
        cited = pack_doc(kind="cited", title="引用包", source="示例文件", disclaimer="待核实")
        with self.assertRaisesRegex(ValueError, "出处"):
            cross_pack.parse(cited)

    def test_twenty_tables_normalize_and_run(self):
        plan = cross_plan.normalize(wide_plan(20))
        self.assertEqual(len(plan["sources"]), 20)
        compiled = cross_pack.compile_pack(pack_doc(plans=[wide_plan(20)]))
        self.assertEqual(len(compiled["plans"][0]["sources"]), 20)
        self.assertEqual(compiled["uncovered"], [])
        header = "报告日,机构,币种,余额,表号\n"
        bindings = {
            f"T{i:02d}": self.upload(header + f"2026-09-30,01,CNY,100,T{i:02d}\n") for i in range(1, 21)
        }
        prepared = self.call("packCheck", text=json.dumps(pack_doc(plans=[wide_plan(20)])), bindings=bindings)
        self.assertTrue(prepared["complete"])
        self.assertEqual(len(prepared["prepared"][0]["plan"]["sources"]), 20)
        checked = self.call("check", plan=plan, bindings=bindings)
        submitted = self.call("submit", plan=plan, bindings=bindings, confirmed=True, digest=checked["digest"])
        run = await_job(lambda: self.call("detail", id=submitted["id"]))
        self.assertEqual(run["state"], "ready", run["step"])
        self.assertEqual(run["summary"]["issues"], 0)

    def test_over_limit_splits_by_theme_and_lists_uncovered(self):
        left = wide_plan(15)
        right = wide_plan(15)
        for item in right["sources"]:
            item["id"] = "U" + item["id"][1:]
            item["theme"] = "存款"
        for item in right["metrics"]:
            item["id"] = "N" + item["id"][1:]
            item["source"] = "U" + item["source"][1:]
        for item in right["rules"]:
            item["id"] = "Y" + item["id"][1:]
            item["left"] = "N" + item["left"][1:]
            item["right"] = "N" + item["right"][1:]
        mixed = deepcopy(left)
        mixed["sources"].extend(right["sources"])
        mixed["metrics"].extend(right["metrics"])
        mixed["rules"].extend(right["rules"])
        compiled = cross_pack.compile_pack(pack_doc(plans=[mixed]))
        self.assertEqual(len(compiled["plans"]), 2)
        self.assertEqual(compiled["uncovered"], [])
        mixed["rules"].append(
            dict(
                id="BRIDGE",
                message="跨主题余额一致",
                left="M01",
                operator="=",
                right="N01",
                tolerance="0",
                level="阻断",
                ref="示例约定 BRIDGE",
            )
        )
        bridged = cross_pack.compile_pack(pack_doc(plans=[mixed]))
        rule_ids = [rule["id"] for plan in bridged["plans"] for rule in plan["rules"]]
        self.assertIn("BRIDGE", rule_ids)
        self.assertEqual(bridged["uncovered"], [])
        self.assertGreaterEqual(len(bridged["plans"]), 3)
        overflow = wide_plan(30)
        compiled = cross_pack.compile_pack(pack_doc(plans=[overflow]))
        self.assertEqual(len(compiled["plans"][0]["sources"]), 24)
        uncovered = [x["id"] for x in compiled["uncovered"]]
        self.assertEqual(uncovered[:6], [f"T{i:02d}" for i in range(25, 31)])
        self.assertEqual(uncovered[6:], [f"X{i:02d}" for i in range(24, 30)])

    def test_reject_twenty_fifth_source_in_one_plan(self):
        with self.assertRaisesRegex(ValueError, "24"):
            cross_plan.normalize(wide_plan(25))

    def test_in_limit_invalid_rule_is_rejected(self):
        plan = wide_plan(3)
        plan["rules"].append(
            dict(
                id="BAD",
                message="缺失指标",
                left="MISSING",
                operator="=",
                right="M01",
                tolerance="0",
                level="阻断",
                ref="示例约定 BAD",
            )
        )
        with self.assertRaisesRegex(ValueError, "未定义的指标"):
            cross_pack.compile_pack(pack_doc(plans=[plan]))
