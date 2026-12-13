"""Report planning, review and handover using independent project runs and genuine files."""

from __future__ import annotations
import base64
import unittest
from unittest.mock import patch
from . import (
    test_quality,
    test_dossiers,
    test_batches,
    test_extracts,
    test_rulebooks,
    scope_plan as plan,
    scope_evidence as proof,
)
from . import team, materials, scope_store, mapping_excel


def row(code="R01", **values):
    return (
        dict(
            code=code,
            title="贷款报表" + code,
            regime="示例报送",
            owner="负责人乙",
            unit="0017",
            due="2026-12-05",
            stages=["test"],
            note="仅回查测试，其他环节由总部另案验收",
        )
        | values
    )


class Scope(unittest.TestCase):
    fixture = test_dossiers.DossierTest.fixture
    setUp = test_dossiers.DossierTest.setUp
    op = test_dossiers.DossierTest.op
    form = test_dossiers.DossierTest.form
    submit = test_dossiers.DossierTest.submit
    ref = test_dossiers.DossierTest.ref
    date = "2026-11-30"

    def run_op(self, op, member=None, **payload):
        return self.op(
            "scope" + op,
            member or self.owner,
            **(
                dict(
                    version=getattr(self, "version", 0),
                    date=self.date,
                    confirmed=True,
                    note="测试材料按同一报告期人工核实",
                )
                | payload
            ),
        )

    def get(self):
        return self.run_op("Board")

    def publish(self, rows, remove=False):
        preview = self.run_op("Preview", rows=rows)
        submitted = self.run_op("Publish", rows=preview["rows"], stamp=preview["digest"], remove=remove)
        self.version = submitted["version"]
        return self.get()

    def selected(self):
        return [{k: r[k] for k in ("id", "revision")} for r in self.get()["rows"]]

    def options(self, stage="test"):
        return self.run_op("Options", id=self.selected()[0]["id"], stage=stage)["options"]

    def act(self, op, member=None, **kw):
        body = dict(selection=self.selected()) | kw
        if op in ("Submit", "Sign", "Return", "Reopen") and "stamp" not in body:
            body["stamp"] = self.run_op("Audit", member, selection=body["selection"])["stamp"]
        return self.run_op(op, member, **body)

    def test_approval_with_live_file_check_scope_fingerprint_and_handover(self):
        first = self.q.start("id,amt\n01,12\n02,0\n", test_quality.config() | dict(name="R01 贷款报表"))
        self.publish([row()])
        self.assertEqual(self.get()["summary"]["待补齐"], 1)
        opt = self.options()[0]
        self.assertTrue(opt["warnings"])
        suggestion = self.act("Assist")
        self.assertFalse(suggestion["proposals"])
        with self.assertRaisesRegex(ValueError, "至少 8 字"):
            self.act("Bind", stage="test", refs=[opt], note="")
        self.act("Bind", stage="test", refs=[opt])
        self.assertEqual(self.get()["rows"][0]["cells"]["test"]["state"], "已说明")
        with self.assertRaisesRegex(ValueError, "重新展开"):
            self.act("Submit", stamp="")
        self.act("Submit")
        with self.assertRaisesRegex(ValueError, "独立复核"):
            self.act("Sign")
        with self.assertRaises(team.Denied):
            self.act("Sign", self.reader)
        self.act("Sign", self.reviewer)
        complete = self.get()
        self.assertEqual(complete["summary"]["已核验"], 1)
        self.assertEqual(complete["summary"]["late"], 0)
        item = next(x for x in self.op("index")["items"] if x["kind"] == "scope")
        self.assertFalse(item["blocks"])
        key = self.submit(stage="专项交接", selected=[item["key"]])
        self.op("sign", self.reviewer, **self.ref(key), comment="完成报表独立核验")
        later = self.q.start("id,amt\n01,13\n02,0\n", parent=first["id"])
        self.assertEqual(self.get()["summary"]["待重核"], 1)
        with self.assertRaisesRegex(ValueError, "变"):
            self.op("client", self.reviewer, **self.ref(key))
        with self.assertRaisesRegex(ValueError, "状态已变化"):
            self.act("Bind", stage="test", refs=[opt])
        new = self.options()[0]
        self.assertEqual(new["id"], later["id"])
        self.act("Bind", stage="test", refs=[new])
        self.act("Submit")
        with self.s.db() as db:
            doc = materials.get(db, self.p, later["config"]["source"]["id"])
        materials.verify(self.s, self.p, doc).write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "材料缺失"):
            self.act("Sign", self.reviewer)
        self.assertEqual(self.get()["summary"]["待复核"], 1)

    def test_planning_is_versioned_and_new_period_does_not_keep_evidence(self):
        self.q.start("id,amt\n01,12\n")
        rows = [row(), row("R02")]
        self.publish(rows)
        self.act("Bind", stage="test", refs=self.options())
        old = self.selected()
        self.act("Submit")
        self.act("Sign", self.reviewer)
        rows[0].update(owner="项目组丙", due="2026-12-10")
        second = self.publish(rows)
        self.assertEqual(second["summary"]["已核验"], 2)
        self.assertEqual(second["versions"][0]["summary"], {"排期调整": 1})
        with self.assertRaisesRegex(ValueError, "核验状态"):
            self.act("Reopen", self.reviewer, selection=old)
        with self.assertRaisesRegex(ValueError, "移出"):
            self.publish(rows[:1])
        self.publish(rows[:1], True)
        moved = self.publish(rows)
        self.assertEqual(moved["summary"]["已核验"], 1)
        self.assertEqual(moved["rows"][1]["revision"], 0)
        self.assertFalse(self.run_op("Row", id=moved["rows"][1]["id"])["history"][0]["current"])
        rows[0]["title"] = "另一口径"
        self.publish(rows)
        rows[0] = row()
        latest = self.publish(rows)
        self.assertEqual(latest["summary"]["待补齐"], 2)
        self.assertEqual(self.run_op("Archived", number=1)["rows"][0]["owner"], "负责人乙")
        prev = self.date
        self.date = "2026-12-31"
        self.version = 0
        nxt = self.run_op("Preview", copy=prev)
        self.assertEqual(nxt["rows"][0]["due"], "2027-01-05")
        third = self.publish(nxt["rows"])
        self.assertEqual(third["summary"]["done"], 0)
        self.assertFalse(self.run_op("Row", id=third["rows"][0]["id"])["history"])

    def test_assisted_matching_scope_limit_replacement_and_approval(self):
        b = test_batches.BatchTests()
        b.s, b.p = self.s, self.p
        config = b.config("01,12", "01,12.0", name="R01 初始化留档")
        r = b.start(config)
        b.confirm(r)
        self.publish([row(stages=["batch"]), row("R010", stages=["batch"])])
        offer = self.act("Assist")
        self.assertEqual(len(offer["proposals"]), 1)
        p = offer["proposals"][0]
        chosen = [self.selected()[0]]
        with self.assertRaisesRegex(ValueError, "建议"):
            self.act("Adopt", selection=chosen, proposals=[p | dict(ref={})])
        self.act("Adopt", selection=chosen, proposals=[p])
        self.assertEqual(self.get()["summary"]["done"], 1)
        with self.assertRaisesRegex(ValueError, "状态"):
            self.act("Adopt", selection=chosen, proposals=[p])
        with self.assertRaisesRegex(ValueError, "证据"):
            self.act("Submit")
        self.assertEqual(self.get()["summary"]["待提交"], 1)
        self.date = "2026-12-31"
        self.version = 0
        self.publish([row(stages=["batch"])])
        self.assertFalse(self.options("batch"))
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.act("Bind", stage="batch", refs=[p["ref"]])

    def test_atomic_edits_return_reopen_and_project_access(self):
        self.q.start("id,amt\n01,12\n")
        with self.assertRaises(team.Denied):
            self.run_op("Preview", self.reader, rows=[row()])
        with self.assertRaises(team.Denied):
            self.run_op("Board", self.reader, project=self.q.other)
        self.publish([row(), row("R02", stages=["compliance"])])
        with self.assertRaisesRegex(ValueError, "适用环节"):
            self.act("Bind", stage="test", refs=self.options())
        self.assertEqual(self.get()["summary"]["done"], 0)
        self.publish([row()], True)
        self.act("Bind", stage="test", refs=self.options())
        self.act("Submit")
        self.act("Return", self.reviewer)
        self.assertEqual(self.get()["summary"]["已退回"], 1)
        self.act("Submit")
        self.act("Sign", self.reviewer)
        self.act("Reopen", self.reviewer)
        self.act("Bind", stage="test", refs=[])
        self.assertEqual(self.get()["summary"]["待补齐"], 1)
        self.assertEqual(len(self.run_op("Row", id=self.selected()[0]["id"])["history"]), 7)

    def test_export_round_trip_and_conflict(self):
        with self.run_op("Template").stream as f:
            base = base64.b64encode(f.read()).decode()
        self.assertEqual(mapping_excel.read_workbook("a.xlsx", base)["sheets"][0]["rows"][1], plan.HEAD)
        rows = [row()]
        x = self.publish(rows)
        with self.run_op("Excel", digest=x["digest"]).stream as f:
            contents = f.read()
        q = self.run_op("Preview", source=dict(name="a.xlsx", encoded=base64.b64encode(contents).decode()))
        self.assertFalse(q["changes"])
        with self.assertRaisesRegex(ValueError, "相同"):
            self.publish(rows)
        preview = self.run_op("Preview", rows=[row("B01")])
        self.publish([row(), row("B01")])
        with self.assertRaisesRegex(ValueError, "新版本"):
            self.run_op("Publish", version=1, stamp=preview["digest"], rows=preview["rows"])
        with self.assertRaisesRegex(ValueError, "进度"):
            self.run_op("Excel", digest=x["digest"])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.run_op("Preview", rows=[row(), row("Ｒ０１")])
        with self.assertRaisesRegex(ValueError, "不适用"):
            self.run_op("Preview", rows=[row(note="")])
        merged = plan.sheet([row()])
        merged["merges"].append("G3:H3")
        book = mapping_excel.write_workbook([merged])
        with self.assertRaisesRegex(ValueError, "合并"):
            self.run_op("Preview", source=dict(name="b.xlsx", encoded=base64.b64encode(book).decode()))
        with self.assertRaisesRegex(ValueError, "未知|适用"):
            self.run_op("Preview", rows=[row(stages=["foo"])])

    def test_design_and_rule_editions_follow_current_sources(self):
        x = self.fixture(test_extracts.ExtractTests)
        with x.s.db() as db:
            matches = proof.catalog(db, x.p, self.date)
            self.assertTrue(any(r["kind"] == "mapping" and r["scene"] == "S03" for r in matches.values()))
        w = self.fixture(test_rulebooks.Workflow)
        d = w.base()
        old = w.op("submit", **w.confirmed(d))
        d["plan"]["start"] = "2026-06-30"
        new = w.op("submit", **w.confirmed(d | dict(revision=1)))
        with w.service.db() as db:
            for period, key in (("2026-06-29", old["id"]), ("2026-06-30", new["id"])):
                catalog = proof.catalog(db, w.project, period)
                r = next(v for v in catalog.values() if v["stage"] == "rulebook")
                self.assertEqual(r["id"], key)
                self.assertTrue(r["sample"])
        w.resolve("stop", new)
        with w.service.db() as db:
            r = next(r for r in proof.rules(db, w.project, self.date))
            self.assertTrue(r["blocks"])

    def test_model_receives_only_bucket_counts_and_must_choose_an_offered_category(self):
        self.publish([row(title="客户代号不可传", stages=["mapping", "batch"])])
        with patch("server.local_model._generate", return_value=dict(priority="伪造")) as model:
            result = self.act("Assist", model=True)
            self.assertIn("内置", result["mode"])
            self.assertNotIn("客户代号", str(model.call_args))
        self.assertFalse(result["proposals"])

    def test_file_integrity_and_unauthorized_event_tampering(self):
        self.q.start("id,amt\n01,12\n")
        self.publish([row()])
        self.act("Bind", stage="test", refs=self.options())
        with self.s.db() as db:
            db.execute("UPDATE scope_actions SET note='另一经办人修改'")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            self.get()
        with self.s.db() as db:
            db.execute("UPDATE scope_plans SET actor='伪造'")
            with self.assertRaisesRegex(ValueError, "校验不一致"):
                scope_store.head(db, self.p, self.date)

    # Real reports retain historical sign-off even when a later retest invalidates a live link.
    def test_historical_signoffs_and_live_worklist(self):
        import datetime as dt
        from zipfile import ZipFile
        from . import assistant, worklist, progress_report, scope_progress, report

        def ask():
            return assistant.handle(
                self.s, dict(op="ask", project=self.p, actor="核实员", prompt="哪些表没做")
            )["answer"]

        def search(project):
            found = worklist.handle(self.s, dict(op="inbox", project=project, q="0017"))
            return [r for r in found["items"] if r["kind"] == "register"]

        self.assertIn("未发布", ask()["summary"])
        first = self.q.start("id,amt\n01,12\n")
        self.publish([row()])
        secret = "客户签认材料凭证只限本岗"
        self.act("Bind", stage="test", refs=self.options(), note=secret)
        self.act("Submit")
        pending = ask()
        self.assertEqual(pending["scope"], "register")
        self.assertEqual(pending["sections"][0]["items"][0]["id"], search(self.p)[0]["id"])
        self.assertFalse(search(self.q.other))
        self.act("Sign", self.reviewer)
        self.assertFalse(search(self.p))
        with self.assertRaises(ValueError):
            assistant.handle(self.s, pending | dict(op="save"))
        self.act("Reopen", self.reviewer)
        self.act("Submit")
        self.act("Sign", self.reviewer)
        self.q.start("id,amt\n01,13\n", parent=first["id"])
        latest = ask()
        self.assertEqual(latest["metrics"][1]["value"], 1)
        self.assertIn("待重核", search(self.p)[0]["meta"])
        self.assertNotIn(secret, str(latest))
        saved = assistant.handle(self.s, latest | dict(op="save"))
        with (
            assistant.handle(self.s, dict(op="export", id=saved["id"], project=self.p)).stream as f,
            ZipFile(f) as z,
        ):
            content = z.read("word/document.xml").decode()
            self.assertIn("待办报表", content)
            self.assertNotIn(secret, content)
        self.publish([row(stages=["test", "batch"])])
        history = progress_report.events(self.s, self.p)
        self.assertNotIn(secret, str(history["register"]))

        def date(d):
            return dt.date(2025, 11, d)

        def stamp(d):
            return int(dt.datetime(2025, 11, d, 14, tzinfo=report.CST).timestamp())

        raw = history["register"]
        for p in raw["plans"]:
            p["created"] = stamp(2 if p["version"] == 1 else 29)
        for r, day in zip(raw["actions"], [3, 4, 11, 17, 24, 25]):
            r["created"] = stamp(day)
        self.assertIsNone(scope_progress.period(raw, date(1), date(1)))
        self.assertEqual(scope_progress.period(raw, date(1), date(7))["review"], 1)
        blocks, sections, stats = [], [], {}
        progress_report.append(history, date(8), date(14), blocks, sections, stats)
        self.assertEqual(stats["register"]["signed"], 1)
        self.assertIn("核验通过 1 次", str(blocks))
        self.assertNotIn(secret, str(blocks))
        third = scope_progress.period(raw, date(15), date(21))
        self.assertEqual(third["signed"], 0)
        self.assertEqual(third["changes"], {"重开核验": 1})
        self.assertEqual(scope_progress.period(raw, date(22), date(28))["signed"], 1)
        last = scope_progress.period(raw, date(22), date(30))
        self.assertEqual(last["periods"][0]["version"], 2)
        self.assertEqual(last["signed"], 0)

    def test_ambiguous_binding_is_not_suggested_by_narrowing_the_selection(self):
        b = test_batches.BatchTests()
        b.s, b.p = self.s, self.p
        receipt = b.start(b.config("01,12", "01,12.0", name="R01 初始化留档"))
        b.confirm(receipt)
        self.publish([row(stages=["batch"]), row(unit="2273", stages=["batch"])])
        res = self.act("Assist", selection=self.selected()[:1])
        self.assertFalse(res["proposals"])
        self.assertIn("多个机构", str(res["others"]))
        self.assertEqual(proof.rank(row(code="12"), dict(title="共 12 项", summary=""))[0], 0)
        self.assertEqual(proof.rank(row(code="12"), dict(title="共 12 项", summary="", code="12"))[0], 10)
