"""Synthetic cross-regime plans. No project data or network access required."""

import base64
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from . import (
    access,
    cross,
    cross_demo,
    cross_plan,
    materials,
    operations,
    quality,
    report,
    team,
    trace_proof,
    workbench,
)


def simple():
    plan = cross_demo.plan()
    plan["sources"] = plan["sources"][:2]
    plan["metrics"] = [plan["metrics"][0], plan["metrics"][3]]
    plan["rules"] = plan["rules"][:1]
    return cross_plan.normalize(plan)


LEFT = "报告日,报送机构,币种,贷款余额\n"
RIGHT = "业务日,机构号,原币,余额分\n"
A1 = "2026-09-30,01,CNY,0.30\n"
B1 = "20260930,01,CNY,10\n20260930,01,CNY,20\n"
A2 = "2026-09-30,02,USD,200\n"
B2 = "20260930,02,USD,20000\n"


class Cross(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = workbench.Workbench(self.root)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("甲实施组")["id"]
        self.other = self.service.new_project("乙实施组")["id"]

    def call(self, op, person=None, **data):
        body = dict(op=op, project=self.project, actor="张测试") | data
        access.guard(self.service, person, "/api/cross", body)
        return cross.handle(self.service, body, person)

    def upload(self, raw):
        binary = raw.encode("gb18030")
        m = materials.store(self.service, self.project, "输入.csv", len(binary), io.BytesIO(binary))
        return dict(id=m["id"])

    def pair(self, a=A1, b=B1, plan=None):
        return dict(plan=plan or simple(), bindings=dict(A=self.upload(LEFT + a), B=self.upload(RIGHT + b)))

    def demo(self, n):
        demo = self.call("demo", stage=n)
        return dict(plan=demo["plan"], bindings={k: dict(id=v["id"]) for k, v in demo["docs"].items()})

    def start(self, data, parent="", person=None, status="ready"):
        checked = self.call("check", person, **data, parent=parent)
        submission = self.call(
            "submit", person, **data, confirmed=True, digest=checked["digest"], parent=parent
        )
        until = time.monotonic() + 8
        while time.monotonic() < until:
            run = self.call("detail", person, id=submission["id"])
            if run["state"] not in ("queued", "running", "stopping"):
                self.assertEqual(run["state"], status, run["step"])
                return run
            time.sleep(0.01)
        self.fail("超时")

    def close(self, r, person=None):
        return self.call(
            "close",
            person,
            id=r["id"],
            confirmed=True,
            note="核验完成",
            versions={i["id"]: i["version"] for i in r["tickets"]},
        )

    def test_attachment_uses_uri_for_parent_on_non_default_sqlite(self):
        # Use a real report and re-test. Record how the proof connection is opened
        # even on platforms that enable SQLITE_OPEN_URI globally by default.
        import sqlite3
        from . import cross_core

        original = sqlite3.connect
        connections = []

        def record(name, *args, **kwargs):
            if kwargs.get("uri") and "quality" in str(name):
                connections.append(str(name))
            return original(name, *args, **kwargs)

        previous = self.start(self.pair())
        with patch.object(cross_core.sqlite3, "connect", side_effect=record):
            current = self.start(self.pair(), previous["id"])
        self.assertTrue(current["summary"]["coverage"]["covered"])
        self.assertTrue(any(name.startswith("file:") and "?mode=ro" not in name for name in connections))

    def test_demo_and_previous_rows(self):
        r1 = self.start(self.demo(1))
        self.assertEqual([r1["summary"][k] for k in ("checks", "groups", "issues", "bad")], [40, 8, 8, 4])
        self.assertEqual(len(r1["tickets"]), 5)
        self.assertEqual(self.call("runs")[0]["issues"], 8)
        self.assertEqual(quality.handle(self.service, dict(project=self.project, op="runs", kind="test")), [])
        with self.assertRaisesRegex(ValueError, "跨表勾稽"):
            quality.handle(self.service, dict(project=self.project, op="rows", id=r1["id"]))
        with self.service.db() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM material_uses WHERE run=?", (r1["id"],)).fetchone()[0], 3
            )
        with patch("server.cross.local_model._generate", return_value={"reason": "超出容差"}) as generate:
            hints = self.call("analyze", id=r1["id"], model=True)
            self.assertEqual(hints["options"][0]["reason"], "超出容差")
            self.assertEqual(generate.call_args.args[1], {"候选异常": {"单值重复": 2, "超出容差": 6}})
        r2 = self.start(self.demo(2), r1["id"])
        self.assertEqual(r2["issues"], 2)
        items = self.call("rows", id=r2["id"], q="0104", change="本轮消除", state="pass")
        self.assertEqual(items["total"], 2)
        row = items["items"][0]
        self.assertEqual(row["prior"]["reason"], "单值重复")
        b = dict(id=r2["id"], g=row["g"], rule=row["rule"], src="C")
        self.assertEqual(self.call("inspect", **b)["total"], 1)
        old = self.call("inspect", **b, previous=True)
        self.assertEqual(old["total"], 2)
        self.assertEqual(old["totals"]["C1"]["issue"], "单值重复")
        self.assertEqual(self.call("inspect", **(b | dict(src="B", metric="B2")))["total"], 1)
        with self.assertRaisesRegex(ValueError, "有效指标"):
            self.call("inspect", **b, metric="B1")
        with self.assertRaisesRegex(ValueError, "清零"):
            self.close(r2)
        r3 = self.start(self.demo(3), r2["id"])
        self.assertEqual(r3["issues"], 0)
        self.assertEqual(self.close(r3), dict(changed=5))
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.close(r3)
        with self.service.db() as db:
            proof = trace_proof.Proof(db, self.project).one("task", r3["id"])
            self.assertTrue(proof["sample"])
            self.assertIn("合成演练不能作为本项目验收依据", proof["issues"])
        r4 = self.start(self.demo(1), r3["id"])
        self.assertEqual(r4["summary"]["changes"]["复发"], 8)
        self.assertEqual({t["id"] for t in r1["tickets"]}, {t["id"] for t in r4["tickets"]})
        self.assertTrue(all(t["status"] == "修复中" for t in r4["tickets"]))
        ctx = dict(project="甲实施组", tasks=[], quality=quality.report_rows(self.service, self.project))
        now = report.dt.datetime.now(report.CST).date().isoformat()
        weekly = report.run("weekly", dict(start=now, end=now), ctx)["content"]
        self.assertIn("4 轮跨表勾稽", weekly)
        self.assertIn("R4", weekly)
        self.assertNotIn("单表测试", weekly)

    def test_exact_sum_precision_signs_and_units(self):
        a = self.start(self.pair())
        self.assertFalse(a["demo"])
        self.assertEqual(a["issues"], 0)
        row = self.call("rows", id=a["id"], state="all")["items"][0]
        self.assertEqual(
            (row["keys"], row["lv"], row["rv"], row["delta"]), (["01", "CNY"], "0.3", "0.3", "0")
        )
        plan = simple()
        plan["rules"][0].update(operator=">=", tolerance="0.01")
        self.assertEqual(self.start(self.pair(A1.replace("0.30", "0.29"), B1, plan))["issues"], 0)
        self.assertEqual(self.start(self.pair(A1.replace("0.30", "0.28999999"), B1, plan))["issues"], 1)
        r = self.start(self.pair(A1.replace("0.30", "-0.30"), B1.replace(",10", ",-50")))
        self.assertEqual(r["issues"], 0)
        with self.service.db() as db:
            self.assertEqual(trace_proof.Proof(db, self.project).one("task", r["id"])["issues"], [])

    def test_group_gaps_are_carried_and_recounted(self):
        first = self.start(self.pair(A1 + A2, B1 + B2.replace("20000", "20001")))
        second = self.start(self.pair(), first["id"])
        third = self.start(self.pair(), second["id"])
        for r in (second, third):
            self.assertEqual(r["summary"]["coverage"], dict(priorRows=2, missing=1, covered=False))
            self.assertEqual(r["summary"]["reasons"]["复测缺组"], 1)
            with self.assertRaisesRegex(ValueError, "最新" if r == second else "覆盖"):
                self.close(r)
        partial = self.start(self.pair(A1 + A2, B1), third["id"])
        self.assertEqual(partial["summary"]["reasons"]["无匹配"], 1)
        fixed = self.start(self.pair(A1 + A2, B1 + B2), partial["id"])
        self.assertEqual(self.close(fixed), dict(changed=1))
        with self.service.db() as db:
            self.assertIn(
                "已有更新的跨表勾稽结果",
                trace_proof.Proof(db, self.project).one("task", partial["id"])["issues"],
            )
        self.assertEqual(len(operations.cases(self.service, self.project)), 1)

    def test_invalid_values_including_unmatched_filter(self):
        bad = self.start(self.pair(b=B1.replace(",10", ",无效")))
        self.assertEqual(bad["summary"]["metrics"]["B1"]["invalid"], 1)
        item = self.call("rows", id=bad["id"], reason="数值无效")["items"][0]
        self.assertIsNone(item["delta"])
        raw = self.call("inspect", id=bad["id"], g=item["g"], rule="X01", src="B", metric="B1")
        self.assertEqual(raw["total"], 2)
        self.assertIsNone(raw["items"][0]["matched"]["B1"])
        empty = simple()
        empty["metrics"][1].update(where="机构号", values="06|02")
        excluded = self.start(self.pair(plan=empty))
        self.assertEqual(excluded["summary"]["profiles"]["B"]["excluded"], 2)
        self.assertEqual(excluded["summary"]["reasons"], {"无匹配": 1})
        for a, msg in [(A1.replace("09-30", "09-29"), "报告日"), (A1.replace("01", ""), "维度")]:
            failed = self.start(self.pair(a), status="failed")
            self.assertIn(msg, failed["step"])

    def test_additional_dimension_stays_distinct(self):
        plan = simple()
        plan["extra"] = "产品"
        plan["sources"][0]["extra"] = "类型"
        plan["sources"][1]["extra"] = "分类"
        a = self.upload(LEFT.rstrip() + ",类型\n" + A1.rstrip() + ",甲\n" + A1.rstrip() + ",乙\n")
        b = self.upload(RIGHT.rstrip() + ",分类\n20260930,01,CNY,20,甲\n20260930,01,CNY,40,乙\n")
        run = self.start(dict(plan=plan, bindings=dict(A=a, B=b)))
        self.assertEqual(run["issues"], 2)
        page = self.call("rows", id=run["id"])
        self.assertEqual({r["delta"] for r in page["items"]}, {"0.1", "-0.1"})
        self.assertEqual({r["keys"][2] for r in page["items"]}, {"甲", "乙"})

    def test_renamed_demo_is_a_sample_in_single_file_mode(self):
        raw = cross_demo.files(2)["B"]
        m = materials.store(self.service, self.project, "明细.csv", len(raw), io.BytesIO(raw))
        self.assertTrue(quality._material(self.service, self.project, dict(source=dict(id=m["id"])))["demo"])

    def test_guard_schema_scope_and_digest(self):
        data = self.pair()
        with self.assertRaisesRegex(ValueError, "项目"):
            self.call("check", **data, project=self.other)
        with self.assertRaisesRegex(ValueError, "相同"):
            self.call(
                "check", plan=data["plan"], bindings=dict(A=data["bindings"]["A"], B=data["bindings"]["A"])
            )
        digest = self.call("check", **data)["digest"]
        data["plan"]["rules"][0]["ref"] = "更改"
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("submit", **data, digest=digest, confirmed=True)
        first = self.start(data)
        with self.assertRaisesRegex(ValueError, "须保留"):
            self.call("check", **self.pair(), parent=first["id"])
        v = deepcopy(data)
        v["bindings"]["B"] = self.upload(RIGHT.replace("余额分", "余额元") + B1)
        with self.assertRaisesRegex(ValueError, "缺少字段"):
            self.call("check", **v)
        v["bindings"]["B"] = self.upload((RIGHT + B1).replace("\n", ",x\n"))
        with self.assertRaisesRegex(ValueError, "字段"):
            self.call("check", **v, parent=first["id"])
        v["bindings"]["B"] = self.demo(1)["bindings"]["B"]
        with self.assertRaisesRegex(ValueError, "合成演练"):
            self.call("check", **v)
        with self.assertRaisesRegex(ValueError, "项目"):
            self.call("detail", project=self.other, id=first["id"])
        path = self.root / self.project / "quality" / (first["id"] + ".sqlite3")
        with path.open("ab") as f:
            f.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("rows", id=first["id"])

    def test_reject_unsafe_or_incomplete_plans(self):
        for patch_data in [
            dict(left="MISSING"),
            dict(left="A1-B1"),
            dict(left="A1*1"),
            dict(ref=""),
            dict(tolerance="-1"),
            dict(left="A3"),
            dict(operator="!="),
        ]:
            p = cross_demo.plan()
            p["rules"][0].update(**patch_data)
            with self.subTest(patch_data), self.assertRaises(ValueError):
                cross_plan.normalize(p)
        for patch_data in [
            dict(source="C"),
            dict(unit="笔"),
            dict(where="区域"),
            dict(values="X||Y"),
            dict(field="业务日"),
        ]:
            p = simple()
            p["metrics"][1].update(**patch_data)
            with self.subTest(patch_data), self.assertRaises(ValueError):
                cross_plan.normalize(p)

    def test_team_review_and_excel(self):
        owner = team.Principal("o", "经办", False, {self.project: "owner"})
        approver = team.Principal("a", "复核", False, {self.project: "reviewer"})
        reader = team.Principal("v", "查阅", False, {self.project: "viewer"})
        for op in ("demo", "submit", "import", "check", "plan", "download", "close", "stop", "unknown"):
            with self.subTest(op), self.assertRaises(team.Denied):
                self.call(op, reader)
        first = self.start(self.pair(A1 + A1), person=owner)
        second = self.start(self.pair(), first["id"], person=owner)
        self.assertEqual(second["actor"], owner.name)
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.close(second, owner)
        self.assertEqual(self.close(second, approver), dict(changed=1))
        with self.assertRaisesRegex(ValueError, "确认"):
            self.call("download", owner, id=second["id"])
        stream = self.call("download", owner, id=second["id"], confirmed=True).stream
        with stream, zipfile.ZipFile(stream) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("明细/B.csv", archive.namelist())
            self.assertIn("上轮结果", archive.read("03_逐组结果.csv").decode())
            self.assertEqual(json.loads(archive.read("manifest.json"))["scope"], "internal")
            encoded = base64.b64encode(archive.read("02_复用计划.xlsx")).decode()
            self.assertEqual(self.call("import", owner, encoded=encoded)["plan"], simple())
        for op, plan in [("template", cross_demo.plan()), ("plan", simple())]:
            with self.call(op, owner, id=second["id"]).stream as file:
                encoded = base64.b64encode(file.read()).decode()
                self.assertEqual(self.call("import", owner, encoded=encoded)["plan"], plan)
