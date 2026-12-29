"""End-to-end quality plan, evidence, reuse and review tests. All inputs are synthetic."""

import base64
import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from .test_job_wait import await_job
from . import (
    access,
    blueprint,
    customer,
    diagnosis,
    knowledge,
    mapping_store,
    materials,
    operations,
    quality,
    quality_core,
    quality_plan,
    report,
    team,
    test_close_support,
    trace_proof,
    workbench,
)
from .test_customer import BASE, BIND


def rule(check="money", field="amt", arg="", **opts):
    return dict(id="A01", field=field, check=check, arg=arg, message="核对金额口径") | opts


def config(*rules, keys=None):
    return dict(name="信贷日终", keys=["id"] if keys is None else keys, rules=list(rules) or [rule()])


class Quality(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.service = workbench.Workbench(self.root)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("甲方实施组")["id"]
        self.other = self.service.new_project("乙方实施组")["id"]

    def call(self, op, member=None, **data):
        body = dict(op=op, actor="测试甲", project=self.project) | data
        access.guard(self.service, member, "/api/quality", body)
        return quality.handle(self.service, body, member)

    def source(self, raw, project=None, codec="utf8"):
        data = raw.encode(codec)
        item = materials.store(self.service, project or self.project, "日终.csv", len(data), io.BytesIO(data))
        return {"id": item["id"]}

    def prepare(self, source, plan=None, parent=""):
        body = dict(source=source, parent=parent, confirmed=True)
        if plan is not None or not parent:
            body["plan"] = plan or config()
        return body | dict(digest=self.call("check", **body)["digest"])

    def finish(self, ident):
        return await_job(lambda: self.call("detail", id=ident))

    def start(self, source, plan=None, parent="", member=None):
        source = self.source(source) if isinstance(source, str) else source
        ident = self.call("submit", member, **self.prepare(source, plan, parent))["id"]
        result = self.finish(ident)
        self.assertEqual(result["state"], "ready", result["step"])
        return result

    def close(self, run, person=None):
        test_close_support.enable_team(self.service)
        extra = {} if person else dict(actor="复核乙")
        return self.call(
            "close",
            person,
            id=run["id"],
            confirmed=True,
            note="完成全量核查",
            versions={t["id"]: t["version"] for t in run["tickets"]},
            **extra,
        )

    def test_regression_proof_and_reopening(self):
        first = self.start("id,amt\n001,33.3\n002,x\n003,b\n")
        second = self.start("amt,id\n0,002\na,003\n1,001\n2,004\n", parent=first["id"])
        self.assertEqual(second["summary"]["changes"], {"持续": 1, "本轮未检出": 1})
        self.assertEqual(second["summary"]["coverage"]["added"], 1)
        fixed = self.call("rows", id=second["id"], change="本轮未检出", q="002")["items"][0]
        proof = self.call("inspect", id=second["id"], hit=fixed["id"])
        self.assertEqual(proof["previous"]["values"]["amt"], "x")
        self.assertEqual(proof["current"]["values"]["amt"], "0")
        self.assertEqual(proof["current"]["line"], 2)
        done = self.start("id,amt\n001,0\n002,1\n003,2\n004,3\n", parent=second["id"])
        self.assertEqual(done["tickets"][0]["status"], "待复测")
        with self.service.db() as db:
            self.assertTrue(trace_proof.Proof(db, self.project).one("task", done["id"])["issues"])
        self.assertEqual(self.close(done), {"changed": 1})
        with self.service.db() as db:
            self.assertEqual(trace_proof.Proof(db, self.project).one("task", done["id"])["issues"], [])
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.close(done)
        last = self.start("id,amt\n002,x\n001,a\n003,0\n004,0\n", parent=done["id"])
        self.assertEqual(last["summary"]["changes"], {"复发": 1, "新增": 1})
        ticket = operations.cases(self.service, self.project)[0]
        self.assertEqual(
            (ticket["task"], ticket["status"], ticket["retest"], len(ticket["history"])),
            (first["id"], "修复中", last["id"], 5),
        )
        with self.service.db() as db:
            proof = trace_proof.Proof(db, self.project).one("task", done["id"])
            self.assertIn("已有更新的单表测试结果", proof["issues"])
            operations.backfill(db)
        self.assertEqual(len(operations.cases(self.service, self.project)), 1)
        with self.assertRaisesRegex(ValueError, "最新一轮"):
            self.close(done)

    def test_skip_blank_is_not_confirmation_of_repair(self):
        first = self.start("id,amt\n01,错\n02,1", config(rule(skipBlank=True)))
        current = self.start("id,amt\n01,  \n02,1", parent=first["id"])
        self.assertEqual(current["summary"]["changes"], {"本轮跳过": 1})
        self.assertFalse(current["summary"]["coverage"]["covered"])
        with self.assertRaisesRegex(ValueError, "覆盖"):
            self.close(current)
        empty = self.start("id,amt\n01,\n02, ", config(rule(skipBlank=True)))
        self.assertEqual((empty["summary"]["unchecked"], empty["summary"]["evaluated"]), (1, 0))
        with self.service.db() as db:
            self.assertIn(
                "存在未实际执行的规则", trace_proof.Proof(db, self.project).one("task", empty["id"])["issues"]
            )

    def test_composite_and_ambiguous_keys(self):
        first = self.start(
            "id,opt,amt\n01,a,a\n01,b,2\n01,a,a",
            config(rule(), rule("unique_with", "id", "opt", id="B"), keys=["id", "opt"]),
        )
        self.assertEqual((first["issues"], first["summary"]["bad"]), (4, 2))
        second = self.start("id,opt,amt\n01,b,2\n01,a,b", parent=first["id"])
        self.assertEqual(second["summary"]["changes"], {"未对齐": 1, "上轮未对齐": 4})
        self.assertFalse(second["summary"]["coverage"]["covered"])
        run = self.start("id,amt\nA,no\nB,2")
        dup = self.start("id,amt\nA,1\nA,2\nB,2", parent=run["id"])
        self.assertEqual(dup["summary"]["changes"], {"未对齐": 1})
        for prior, text in [
            (self.start("id,amt\nA,no\nB,2"), "id,amt\nB,2"),
            (self.start("id,amt\nA,no\nB,2", config(keys=[])), "id,amt\nA,1\nB,2"),
        ]:
            result = self.start(text, parent=prior["id"])
            self.assertFalse(result["summary"]["coverage"]["covered"])
            with self.assertRaisesRegex(ValueError, "覆盖"):
                self.close(result)

    def test_marker_and_exports_are_scoped_and_inert(self):
        first = self.start("id,amt\n=LEFT(),+9\n'01,-3.12")
        for op in ("inspect", "download", "detail", "close", "rules", "stop", "rows"):
            with self.subTest(op=op), self.assertRaisesRegex(ValueError, "当前项目"):
                self.call(op, project=self.other, id=first["id"])
        with self.assertRaisesRegex(ValueError, "授权"):
            self.call("download", id=first["id"])
        with (
            self.call("download", id=first["id"], confirmed=True).stream as handle,
            zipfile.ZipFile(handle) as z,
        ):
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(set(z.namelist()), {x["name"] for x in manifest["files"]} | {"manifest.json"})
            for f in manifest["files"]:
                self.assertEqual(f["sha256"], hashlib.sha256(z.read(f["name"])).hexdigest())
            detail = list(csv.reader(io.StringIO(z.read("异常及复测明细.csv").decode("utf-8-sig"))))
            self.assertEqual(detail[1][-2], "'+9")
            self.assertEqual(json.loads(detail[1][3]), ["=LEFT()"])
            self.assertEqual(
                quality_plan.parse_excel(base64.b64encode(z.read("测试底稿.xlsx")).decode(), ["id", "amt"]),
                first["config"]["plan"]["rules"],
            )
        with self.assertRaisesRegex(ValueError, "保留"):
            materials.drop(self.service, self.project, first["config"]["source"]["id"])
        file = self.root / self.project / "quality" / (first["id"] + ".sqlite3")
        with file.open("ab") as f:
            f.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.call("rows", id=first["id"])
        result = self.finish(
            self.call("submit", **self.prepare(self.source("id,amt\n1,1"), parent=first["id"]))["id"]
        )
        self.assertEqual(result["state"], "failed")

    def test_approval_and_version_guard(self):
        owner = team.Principal("m", "经办人", False, {self.project: "owner"})
        reviewer = team.Principal("u", "复核人", False, {self.project: "reviewer"})
        tester = team.Principal("t", "测试", False, {self.project: "tester"})
        observer = team.Principal("o", "查阅", False, {self.project: "viewer"})
        source = self.source("id,amt\na,x")
        args = self.prepare(source)
        for op in ("submit", "demo", "download", "stop", "close", "rules", "unknown"):
            with self.subTest(op=op), self.assertRaises(team.Denied):
                self.call(op, observer, **args)
        with self.assertRaises(team.Denied):
            self.call("runs", owner, project=self.other, kind="test")
        with self.assertRaisesRegex(ValueError, "确认"):
            self.call("submit", **(args | dict(confirmed=False)))
        with self.assertRaisesRegex(ValueError, "预检"):
            self.call("submit", **(args | dict(plan=config(rule("required")))))
        run = self.start(source, member=tester)
        self.assertEqual(run["actor"], tester.name)
        with self.assertRaisesRegex(ValueError, "沿用"):
            self.prepare(source, config(rule("required")), run["id"])
        with self.assertRaisesRegex(ValueError, "列定义"):
            self.prepare(self.source("id,amt,org\na,0,2"), parent=run["id"])
        done = self.start("id,amt\na,0", parent=run["id"], member=owner)
        with self.assertRaisesRegex(ValueError, "另一位"):
            self.close(done, owner)
        with self.assertRaises(team.Denied):
            self.close(done, tester)
        self.assertEqual(self.close(done, reviewer), {"changed": 1})
        self.assertEqual(operations.cases(self.service, self.project)[0]["actor"], reviewer.name)

    def test_demo_trace_and_excel_round_trip(self):
        demo = self.call("demo")
        source = demo["preview"]["source"]
        template = self.call("template")
        data = base64.b64encode(template.stream.read()).decode()
        parsed = self.call("import", source=source, encoded=data)
        self.assertEqual(parsed["rules"], demo["plan"]["rules"])
        a = self.start(source, demo["plan"])
        self.assertEqual((a["summary"]["bad"], a["summary"]["issues"], len(a["tickets"])), (9, 10, 4))
        grouped = diagnosis.handle(self.service, dict(project=self.project, op="index"))
        self.assertEqual(
            {g["theme"] for g in grouped["groups"]}, {"关键值缺失", "码值与字典", "日期与时点", "金额与加总"}
        )
        b = self.start(self.call("demo", stage=3)["preview"]["source"], parent=a["id"])
        self.close(b)
        with self.service.db() as db:
            proof = trace_proof.Proof(db, self.project).one("task", b["id"])
            self.assertTrue(proof["sample"])
            self.assertEqual(proof["issues"], [])
        raw = ",".join(a["config"]["headers"]) + "\n" + ",".join(demo["preview"]["rows"][0]["values"])
        with self.assertRaisesRegex(ValueError, "合成演练"):
            self.prepare(self.source(raw), parent=b["id"])
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.call("check", source=source, project=self.other, plan=demo["plan"])
        info = quality.report_rows(self.service, self.project)
        self.assertEqual(quality.report_rows(self.service, self.other), [])
        now = report.dt.datetime.now(report.CST).date().isoformat()
        ctx = dict(project="示范甲", tasks=[], quality=info)
        output = report.run("weekly", dict(start=now, end=now), ctx)["content"]
        self.assertIn("单表测试与复测", output)
        self.assertIn("R2", output)
        self.assertNotIn("HT00001", output)
        self.assertNotIn(
            "单表测试", report.run("weekly", dict(start="2000-01-01", end="2000-02-10"), ctx)["content"]
        )

    def test_demo_quality_can_supplement_actual_scope_evidence(self):
        first = self.start("id,amt\n001,33.3\n002,x\n003,b\n")
        actual = self.start("id,amt\n001,0\n002,1\n003,2\n", parent=first["id"])
        self.close(actual)
        demo = self.call("demo")
        opened = self.start(demo["preview"]["source"], demo["plan"])
        closed = self.start(self.call("demo", stage=3)["preview"]["source"], parent=opened["id"])
        self.close(closed)
        details = dict(
            owner="甲",
            due="2027-01-01",
            conclusion="已核对实际范围结果",
            action="复测金额口径",
            criteria="异常清零",
            category="数据校验",
        )
        with self.service.db() as db:
            proof = trace_proof.Proof(db, self.project)
            actual_ev = proof.one("task", actual["id"])
            demo_ev = proof.one("task", closed["id"])
            self.assertFalse(actual_ev["sample"])
            self.assertTrue(demo_ev["sample"])
            self.assertEqual(proof.check(details, [actual_ev, demo_ev], []), [])
            only_demo = proof.check(details, [demo_ev], [])
            self.assertTrue(any("仅可作补充" in item for item in only_demo))

    def test_typed_suggestions_and_private_scope(self):
        src = self.source("acct_no,balance_fen,biz_date\n01,1,20261201")
        spec = dict(
            system="核心", source=self.source(BASE), columns=BIND, actor="实施人员", project=self.project
        )
        review = customer.handle(self.service, dict(op="preview", **spec))
        ident = customer.handle(
            self.service,
            dict(op="save", parent=review["parent"], token=review["token"], confirmed=True, **spec),
        )["id"]
        options = self.call("choices", asset=ident, q="ledger")
        self.assertEqual([r["id"] for r in options], ["T_LEDGER"])
        offer = self.call("suggest", source=src, asset=ident, table="T_LEDGER")
        self.assertEqual(offer["keys"], ["acct_no", "biz_date"])
        self.assertIn("18|0", [r["arg"] for r in offer["rules"]])
        self.assertTrue(offer["warnings"])
        self.assertFalse(
            self.call(
                "suggest", source=self.source("acct_no,balance_fen\n01,1"), asset=ident, table="T_LEDGER"
            )["keys"]
        )
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.call("choices", asset=ident, project=self.other)
        book = dict(name="合成工作簿.xlsx", sheets=blueprint.sample())
        mapping_store.save(self.service, self.project, book, 0, "初版")
        table = self.source(
            "as_of,account_id,org_code,item_code,currency,balance\n2026-10-30,001,3,A,CNY,0.00"
        )
        proposal = self.call("suggest", source=table, version=1, scene="S03")
        self.assertEqual(proposal["keys"], ["account_id", "as_of"])
        self.assertTrue(any(r["check"] == "decimal" and r["arg"] == "18|2" for r in proposal["rules"]))
        plan = config(*proposal["rules"], keys=proposal["keys"])
        self.assertEqual(self.start(table, plan)["issues"], 0)

    def test_only_adopted_rule_snapshot_is_used(self):
        raw = dict(
            kind="测试规则",
            title="金额口径校验",
            area="监管数据",
            context="金额测试",
            solution="金额核验",
            acceptance="金额格式正确",
            status="已发布",
            rules="id,field,check,arg,message\nA,amt,money,,金额格式",
            confirmed=True,
        )
        item = knowledge.handle(self.service, dict(op="publish", project=self.other, **raw))[0]
        source = self.source("id,amt\n1,a")
        ref = dict(source=source, knowledge=item["id"], edition=1)
        self.assertEqual([], self.call("choices")["library"])
        with self.assertRaisesRegex(ValueError, "版本"):
            self.call("suggest", **ref)
        knowledge.handle(self.service, dict(op="adopt", id=item["id"], version=1, project=self.project))
        knowledge.handle(
            self.service,
            dict(
                op="publish",
                project=self.other,
                id=item["id"],
                version=1,
                **(raw | dict(rules=raw["rules"].replace("money", "nonnegative"))),
            ),
        )
        self.assertEqual(self.call("suggest", **ref)["rules"][0]["check"], "money")
        self.assertEqual(self.call("choices")["library"][0]["version"], 1)
        knowledge.handle(self.service, dict(op="adopt", id=item["id"], version=2, project=self.project))
        with self.assertRaisesRegex(ValueError, "版本"):
            self.call("suggest", **ref)
        self.assertEqual(self.call("suggest", **(ref | dict(edition=2)))["rules"][0]["check"], "nonnegative")

    def test_csv_encodings_column_reorder_and_exact_types(self):
        src = self.source(
            "id,amt\n001,0.20\n002,000.10\n003,1e2\n004,-100.00\n005,0.234\n006,0.01", codec="gb18030"
        )
        result = self.start(src, config(rule("decimal", arg="4|2")))
        self.assertEqual(result["issues"], 3)
        utf16 = self.source("编号,金额\n001,100\n002,+.03\n003,1", codec="utf16")
        r = self.start(utf16, config(rule("decimal", "金额", "2|0"), keys=["编号"]))
        self.assertEqual(r["issues"], 2)
        r = self.start("id,amt\nB,0.11\nA,0\nC,1.22", config(rule("decimal", arg="2|2")))
        self.assertEqual(r["issues"], 1)
        self.assertEqual(self.call("rows", id=r["id"])["items"][0]["line"], 4)

    def test_stop_and_malformed_input_leave_no_partial_receipt(self):
        src = self.source("id,amt\nA,x\nB,y\n")
        started, release = Event(), Event()
        real = quality_core.execute

        def wait(*args):
            started.set()
            release.wait(3)
            return real(*args)

        with patch.object(quality_core, "execute", wait):
            ident = self.call("submit", **self.prepare(src))["id"]
            self.assertTrue(started.wait(3))
            self.call("stop", id=ident)
            release.set()
            self.assertEqual(self.finish(ident)["state"], "cancelled")
        bad = self.source("id,amt\nA,5\nb,1,wrong")
        ident = self.call("submit", **self.prepare(bad))["id"]
        case = self.finish(ident)
        self.assertEqual(case["state"], "failed")
        self.assertIn("第 3 行", case["step"])
        self.assertEqual(operations.cases(self.service, self.project), [])
        self.assertFalse(list((self.root / self.project / "quality").glob("*.sqlite3")))
        with patch.object(quality_core, "MAX_FINDINGS", 1):
            over = self.finish(self.call("submit", **self.prepare(src))["id"])
        self.assertEqual(over["state"], "failed")
        self.assertEqual(operations.cases(self.service, self.project), [])

    def test_syntax_invalid_references_and_lookup(self):
        src = self.source("id,amt\n01,0")
        invalid = [
            config(rule("decimal", arg="39|2")),
            config(rule("decimal", arg="2|3")),
            config(rule("decimal", arg="18")),
            config(rule("required", skipBlank=True)),
            config(rule("unique", skipBlank="是")),
            config(rule("amount>0")),
            config(rule("required", field="unbound")),
            config(rule(id="R"), rule(id="r")),
            config(rule(level="通过")),
            config(rule("unique_with", arg="amt")),
            config(rule("sum", arg="other1|other2")),
            config(keys=["id", "id"]),
            config(keys=["term"]),
        ]
        for plan in invalid:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.prepare(src, plan)
        run = self.start("id,amt\n" + "".join(f"{i:04d},err\n" for i in range(30)))
        self.assertEqual(len(self.call("rows", id=run["id"], page=2)["items"]), 5)
        self.assertEqual(self.call("rows", id=run["id"], rule="' OR 1=1 --")["total"], 0)
        self.assertEqual(self.call("rows", id=run["id"], q="0019")["total"], 1)
        with self.assertRaises(ValueError):
            self.call("inspect", id=run["id"], hit=31)

    def test_amount_precision_and_range_keep_separate_digit_limits(self):
        text = "id,amt\n1,1234567890123456.12\n2,12345678901234567\n3,1.234\n"
        money = self.start(text, config(rule("money")))
        self.assertEqual(money["issues"], 2)
        precise = self.start(text, config(rule("decimal", arg="20|3")))
        self.assertEqual(precise["issues"], 0)
        bounded = self.start(text, config(rule("range", arg="0|99999999999999999")))
        self.assertEqual(bounded["issues"], 0)
