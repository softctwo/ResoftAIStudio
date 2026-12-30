"""Real input binding, structural audit, row evidence and independent offline replay."""

import csv
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from .test_job_wait import await_job
from . import (
    batches,
    blueprint,
    etl_design,
    etl_runtime,
    extracts,
    mapping_excel,
    mapping_store,
    materials,
    operations,
    test_close_support,
    workbench,
)


def example():
    return dict(name="合成工作簿.xlsx", sheets=blueprint.sample())


class DesignTests(unittest.TestCase):
    def test_full_workbook_never_runs_an_incomplete_projection(self):
        obj = example()
        review = etl_design.Workbook(obj, 1, "2026-11-30").review()
        self.assertEqual(
            (review["tables"], len(review["scenes"]), review["ready"], review["eligible"], review["fields"]),
            (2, 3, 2, 22, 34),
        )
        self.assertEqual(review["pending"], 1)
        self.assertEqual(review["scenes"][1]["reason"], "缺少加工逻辑")
        obj["sheets"][3]["rows"].pop()
        blocked = etl_design.Workbook(obj, 1, "2026-11-30").scene("S03")
        self.assertFalse(blocked.info["ready"])
        self.assertEqual(blocked.sql, "")
        with self.assertRaisesRegex(ValueError, "缺少字段映射"):
            blocked.require()

    def test_checklist_compresses_diagnostics_and_links_target_name_to_definition(self):
        data = example()
        data["sheets"][0]["rows"][1][1] = ""
        book = etl_design.Workbook(data, 1, "2026-11-30")
        d = book.scene("S02")
        self.assertFalse(d.info["ready"])
        self.assertEqual(sum(item["count"] for item in d.actions), len(d.issues))
        self.assertLess(len(d.actions), len(d.issues))
        physical = [x for x in d.actions if x["sheet"] == "目标表目录"]
        self.assertEqual(len(physical), 1)
        self.assertEqual(physical[0]["rows"], [2])
        self.assertGreater(physical[0]["count"], 10)
        self.assertTrue(all(t["rowNo"] == min(t["rows"]) for t in d.actions))
        info = book.review()
        self.assertEqual(len(info["fixes"]), info["fixCount"])

    def test_conflict_only_blocks_dependent_scenarios(self):
        obj = example()
        source = obj["sheets"][4]["rows"]
        source.append(source[1].copy())
        source[-1][2] = source[-1][2].lower()
        review = etl_design.Workbook(obj, 1, "2026-11-30").review()
        self.assertEqual(review["issueCount"], 1)
        self.assertEqual([s["ready"] for s in review["scenes"]], [False, False, True])
        obj["sheets"][1]["rows"][0][2] = "错误的表头"
        with self.assertRaisesRegex(ValueError, "表头"):
            etl_design.Workbook(obj, 1, "2026-11-30")

    def test_filters_are_parsed_and_rebuilt(self):
        predicate, names = etl_runtime.predicate(
            "WHERE s.biz_date = :day8 AND ccy NOT IN ('CNY','USD') and branch IS NOT NULL AND type <> 'can''t'",
            "ledger",
            "2026-11-30",
        )
        self.assertEqual(names, ["biz_date", "ccy", "branch", "type"])
        self.assertIn("'20261130'", predicate)
        self.assertIn("'can''t'", predicate)
        self.assertIn('s."branch" IS NOT NULL', predicate)
        for value in [
            "cond = 12",
            "cond IN ()",
            "cond='2' or cond='3'",
            "cond = :wrong",
            "cond = :date -- old",
            "a.b = 'x'",
            "cond = ?",
            "cond = 'abc';",
            "cond = abs('1')",
            "示例说明",
            "WHERE",
            "'aa' = 'aa'",
            "cond IS EMPTY",
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                etl_runtime.predicate(value, "ledger", "2026-11-30")
        self.assertEqual(etl_runtime.safe_cell(" =1+2"), "' =1+2")
        self.assertEqual(etl_runtime.safe_cell("-12.01"), "-12.01")

    def test_missing_key_date_and_ambiguous_filter_fail_closed(self):
        for date in ("2026-02-29", "20261130", ""):
            with self.assertRaisesRegex(ValueError, "日期"):
                etl_design.Workbook(example(), 1, date)
        obj = example()
        for field in obj["sheets"][1]["rows"][1:]:
            if field[0] == "T02":
                field[5] = "N"
        obj["sheets"][2]["rows"][3][3] = "请参考历史报送范围"
        d = etl_design.Workbook(obj, 1, "2026-11-30").scene("S03")
        self.assertFalse(d.info["ready"])
        self.assertIn("未声明目标主键", str(d.issues))
        self.assertIn("过滤条件需核实", str(d.issues))


class ExtractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = workbench.Workbench(self.root)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("联调甲组")["id"]
        self.q = self.s.new_project("联调乙组")["id"]
        mapping_store.save(self.s, self.p, example(), 0, "首版")

    def op(self, op, **data):
        if op == "close":
            test_close_support.enable_team(self.s)
            data = dict(actor="复核乙") | data
        return extracts.handle(
            self.s,
            dict(
                op=op,
                project=self.p,
                actor="实施人员",
                date="2026-11-30",
                version=1,
                scene="S03",
                confirmed=True,
            )
            | data,
        )

    def upload(self, raw, project=None):
        value = raw.encode()
        return materials.store(self.s, project or self.p, "源表.csv", len(value), io.BytesIO(value))

    def prepare(self, doc=None, **fields):
        source = doc or self.op("demo")["input"]
        return (
            dict(
                bindings=[dict(key="t_ledger", source=dict(id=source["id"]))],
                digest=self.op("review", **fields)["digest"],
            )
            | fields
        )

    def done(self, key, state="ready"):
        v = await_job(lambda: self.op("detail", id=key), extracts.ACTIVE)
        self.assertEqual(v["state"], state, v["step"])
        return v

    def start(self, state="ready", **opts):
        return self.done(self.op("submit", **opts)["id"], state)

    def test_empty_book_for_a_new_project_and_authorization(self):
        data = mapping_store.handle(self.s, "sample", dict(project=self.p, blank=True))
        self.assertEqual(len(data["sheets"]), 8)
        self.assertEqual([len(t["rows"]) for t in data["sheets"][:7]], [1] * 7)
        with self.assertRaisesRegex(ValueError, "授权范围"):
            self.op("package", confirmed=False)
        with self.assertRaisesRegex(ValueError, "待复核"):
            self.op("package", confirmed=True)

    def test_output_is_an_immutable_batch_material_with_an_attributed_task(self):
        samples = self.op("demo")
        arguments = self.prepare(samples["input"])
        result = self.start(**arguments)
        self.assertEqual((result["rows"], result["issues"]), (12, 0))
        self.assertEqual(result["output"]["extractId"], result["id"])
        self.assertEqual(result["config"]["digest"], arguments["digest"])
        self.assertEqual(self.s.task(result["id"], self.p)["status"], "done")
        self.assertEqual(self.op("runs")[0]["id"], result["id"])
        data = self.op("records", id=result["id"], q="AC0003")
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["values"][4], "8750.00")
        self.assertEqual(data["items"][0]["refs"], [4])

        def pair(v):
            return dict(left=v, right=v)

        cfg = dict(
            name="回归",
            scheme="历史报送",
            mode="detail",
            date=samples["date"],
            units=pair("元"),
            keys=[pair("account_id")],
            groups=[pair("org_code"), pair("item_code"), pair("currency")],
            dates=pair("as_of"),
            value=pair("balance"),
            left=dict(id=result["output"]["id"]),
            right=dict(id=samples["history"]["id"]),
        )
        run = batches.submit(self.s, self.p, dict(actor="实施甲", config=cfg))
        self.s.workers.shutdown()
        batch = batches.detail(self.s, self.p, run["id"])
        self.assertEqual(batch["state"], "ready", batch["step"])
        self.assertGreater(batch["diff"], 0)
        for key in (samples["input"]["id"], result["output"]["id"]):
            with self.assertRaisesRegex(ValueError, "保留原始"):
                materials.drop(self.s, self.p, key)

    def test_data_findings_have_all_line_references_and_are_grouped_in_ledger(self):
        broken = self.op("demo", invalid=True)["input"]
        run = self.start("blocked", **self.prepare(broken))
        self.assertIsNone(run["output"])
        self.assertEqual(run["issues"], 3)
        self.assertEqual(self.s.task(run["id"], self.p)["status"], "waiting")
        self.assertEqual(len(operations.cases(self.s, self.p)), 2)
        self.assertTrue(all(t["status"] == "待处理" for t in run["tickets"]))
        rows = self.op("records", id=run["id"], issues=True, reason="主键重复")
        self.assertEqual([r["line"] for r in rows["items"]], [3, 4])
        rows = self.op("records", id=run["id"], issues=True, field="balance")
        self.assertEqual(rows["items"][0]["actual"], "异常金额")
        self.assertEqual(self.op("records", id=run["id"], q="AC0003")["items"][0]["values"][4], "")
        with self.assertRaisesRegex(ValueError, "尚未通过"):
            self.op("download", id=run["id"], artifact="output")
        with self.op("download", id=run["id"], artifact="issues").stream as stream:
            self.assertEqual(len(list(csv.reader(io.StringIO(stream.read().decode("utf-8-sig"))))), 4)
        clean = self.start(**self.prepare())
        self.assertEqual(len(operations.cases(self.s, self.p)), 2)
        self.assertNotEqual(clean["id"], run["id"])

    def test_regression_reuses_closes_and_reopens_tickets_without_erasing_history(self):
        failed = self.op("demo", invalid=True)["input"]
        first = self.start("blocked", **self.prepare(failed))
        second = self.start("blocked", **self.prepare(failed, parent=first["id"]))
        ids = [t["id"] for t in first["tickets"]]
        self.assertEqual([t["id"] for t in second["tickets"]], ids)
        self.assertEqual(len(operations.cases(self.s, self.p)), 2)
        self.assertEqual([t["prior"] for t in second["tickets"]], [2, 1])
        with self.assertRaisesRegex(ValueError, "更新的联调"):
            self.op("submit", **self.prepare(parent=first["id"]))
        with self.assertRaisesRegex(ValueError, "仍有异常"):
            self.op("close", id=second["id"], note="误操作")
        third = self.start(**self.prepare(parent=second["id"]))
        self.assertEqual([third["family"], third["round"], third["parent"]], [first["id"], 3, second["id"]])
        self.assertTrue(third["summary"]["comparison"]["covered"])
        self.assertTrue(all(t["status"] == "待复测" and t["count"] == 0 for t in third["tickets"]))
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.op(
                "close",
                id=third["id"],
                versions={t["id"]: t["version"] for t in second["tickets"]},
                note="版本冲突",
            )
        match = dict(
            id=third["id"],
            versions={t["id"]: t["version"] for t in third["tickets"]},
            note="已逐条核实金额和重复键",
        )
        self.assertEqual(self.op("close", **match)["changed"], 2)
        for t in operations.cases(self.s, self.p):
            self.assertEqual((t["status"], t["task"], t["retest"]), ("已关闭", first["id"], third["id"]))
            self.assertEqual(len(t["history"]), 4)
        fourth = self.start("blocked", **self.prepare(failed, parent=third["id"]))
        self.assertTrue(all(t["status"] == "修复中" for t in fourth["tickets"]))
        self.assertEqual([t["id"] for t in fourth["tickets"]], ids)
        self.assertEqual(self.op("detail", id=first["id"])["latest"], fourth["id"])
        self.assertTrue(all(len(t["history"]) == 5 for t in operations.cases(self.s, self.p)))
        with self.assertRaisesRegex(ValueError, "最新一轮"):
            self.op("close", **match)

    def test_cannot_bulk_close_after_silently_dropping_a_key(self):
        header = "acct_no,branch_no,gl_item,ccy,balance_fen,biz_date\n"
        ok = "001,A,10,CNY,450,20261130\n"
        bad = "002,A,10,CNY,x,20261130\n"
        original = self.start("blocked", **self.prepare(self.upload(header + ok + bad)))
        subset = self.start(**self.prepare(self.upload(header + ok), parent=original["id"]))
        self.assertEqual(subset["summary"]["comparison"]["removed"], 1)
        self.assertFalse(subset["summary"]["comparison"]["covered"])
        more = self.start(
            **self.prepare(self.upload(header + ok + bad.replace(",x,", ",50,")), parent=subset["id"])
        )
        self.assertEqual(more["summary"]["comparison"]["added"], 1)
        with self.assertRaisesRegex(ValueError, "未覆盖"):
            self.op("close", id=more["id"], note="未复核")
        for change in [dict(parent=more["id"], date="2026-12-01"), dict(parent="unknown")]:
            with self.assertRaisesRegex(ValueError, "复测"):
                self.op("submit", **self.prepare(self.upload(header + ok), **change))
        with self.assertRaisesRegex(ValueError, "数据性质"):
            self.op("submit", **self.prepare(parent=more["id"]))

    def test_cross_project_binding_task_lookup_and_tamper(self):
        cfg = self.prepare(self.upload("a,b\n1,2", self.q))
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.op("submit", **cfg)
        cfg = self.prepare()
        for change in (
            dict(confirmed=False),
            dict(digest="old"),
            dict(scene="S02"),
            dict(scene="missing"),
            dict(bindings=[]),
            dict(version=True),
            dict(bindings=[cfg["bindings"][0] | dict(columns={"ccy": "acct_no"})]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.op("submit", **(cfg | change))
        run = self.start(**cfg)
        for op in ("records", "detail", "download", "stop"):
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.op(op, id=run["id"], project=self.q)
        with self.assertRaisesRegex(ValueError, "授权|获准"):
            self.op("download", id=run["id"], artifact="output", confirmed=False)
        proof = self.root / self.p / "extracts" / (run["id"] + ".sqlite3")
        with proof.open("ab") as f:
            f.write(b"tamper")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("records", id=run["id"])

    def test_filter_alias_and_precise_amount_and_leading_zeroes(self):
        cfg = example()
        cfg["sheets"][2]["rows"][3][3] = "biz_date = :day8 AND record_type IN ('A','B')"
        mapping_store.save(self.s, self.p, cfg, 1, "日期过滤")
        source = self.upload(
            "账号,branch_no,gl_item,ccy,balance_fen,biz_date,record_type\n 000123 ,001,code,cny,-123456789012345678,20261130,A\nother,001,code,cny,abc,20261130,C"
        )
        submission = self.prepare(source, version=2)
        submission["bindings"][0]["columns"] = {"acct_no": "账号"}
        run = self.start(**submission)
        self.assertEqual(run["summary"]["excluded"], 1)
        self.assertEqual(
            self.op("records", id=run["id"])["items"][0]["values"],
            ["000123", "001", "CODE", "CNY", "-1234567890123456.78", "2026-11-30"],
        )
        self.assertEqual(
            self.op("detail", id=run["id"])["config"]["where"],
            """s."biz_date" = '20261130' AND s."record_type" IN ('A', 'B')""",
        )
        with self.op("download", id=run["id"], artifact="output").stream as f:
            self.assertIn("-1234567890123456.78", f.read().decode("utf-8-sig"))

    def test_join_rejects_nonunique_keys_and_only_fills_missing_primary(self):
        plan = self.op("plan", scene="S01")
        cols = plan["sources"][0]["fields"]
        demo = dict(ID_TYPE="A", PHONE="", OPEN_DATE="20261129", CAP_FEN="12345", CCY="cny")
        primary = self.upload(
            ",".join(cols)
            + "\n"
            + ",".join(demo.get(c, "01") for c in cols)
            + "\n"
            + ",".join((demo | dict(CUST_ID="02", PHONE="first")).get(c, "02") for c in cols)
        )

        def prepare(rows):
            return dict(
                scene="S01",
                digest=self.op("review")["digest"],
                bindings=[
                    dict(key="t_cust", source=dict(id=primary["id"])),
                    dict(key="t_addr", source=dict(id=self.upload("CUST_ID,MOBILE\n" + rows)["id"])),
                ],
            )

        blocked = self.start("blocked", **prepare("01,other\n01,duplicate"))
        self.assertEqual(blocked["summary"]["groups"][0]["reason"], "关联键重复")
        self.assertEqual((blocked["rows"], blocked["issues"]), (0, 2))
        clean = self.start(**prepare("01,fallback\n02,secondary"))
        rows = self.op("records", id=clean["id"])["items"]
        self.assertEqual([r["values"][7] for r in rows], ["fallback", "first"])
        self.assertEqual(rows[0]["refs"], [2, 2])
        self.assertEqual(rows[0]["values"][-1], "20261130")

    def test_stop_and_worker_failure_are_visible_and_do_not_release_materials(self):
        cfg = self.prepare()
        with patch.object(self.s.workers, "submit"):
            key = self.op("submit", **cfg)["id"]
            with self.assertRaisesRegex(ValueError, "相同联调"):
                self.op("submit", **cfg)
        self.op("stop", id=key)
        extracts.execute(self.s, self.p, key)
        cancelled = self.done(key, "cancelled")
        self.assertEqual(cancelled["passLabel"], "")
        bad = self.prepare(self.upload("id,currency\n1,CNY"))
        v = self.start("failed", **bad)
        self.assertIn("缺少列", v["step"])
        self.assertFalse(v["output"])
        self.assertEqual(v["passLabel"], "")
        self.assertEqual(self.op("runs")[0]["passLabel"], "")

    def test_unreviewed_extract_is_marked_and_still_runs(self):
        result = self.start(**self.prepare())
        self.assertIn("待复核", result["reviewNote"])
        self.assertEqual(result["state"], "ready")

    def test_ready_state_distinguishes_fixture_and_project_material(self):
        fixture = self.start(**self.prepare())
        self.assertTrue(fixture["demo"])
        self.assertEqual(fixture["passKind"], "fixture")
        self.assertEqual(fixture["passLabel"], "合成夹具通过")
        self.assertEqual(fixture["step"], "合成夹具通过")
        self.assertIn("合成夹具通过", self.s.task(fixture["id"], self.p)["summary"])
        self.assertNotIn("项目材料通过", self.s.task(fixture["id"], self.p)["summary"])
        raw = extracts._sample(False)[0].decode().replace(" AC0001 ", " SY0001 ", 1)
        material = self.start(**self.prepare(self.upload(raw)))
        self.assertFalse(material["demo"])
        self.assertEqual(material["passKind"], "material")
        self.assertEqual(material["passLabel"], "项目材料通过")
        self.assertEqual(material["step"], "项目材料通过")
        self.assertIn("项目材料通过", self.s.task(material["id"], self.p)["summary"])
        blocked = self.start("blocked", **self.prepare(self.op("demo", invalid=True)["input"]))
        self.assertEqual(blocked["passLabel"], "")
        with patch.object(self.s.workers, "submit"):
            queued = self.op("detail", id=self.op("submit", **self.prepare())["id"])
        self.assertEqual(queued["state"], "queued")
        self.assertEqual(queued["passLabel"], "")

    def test_package_replays_in_an_isolated_directory_and_does_not_ship_evidence(self):
        mapping_store.handle(
            self.s,
            "review",
            dict(
                project=self.p,
                version=1,
                decision="已复核",
                opinion="已核对合成口径",
                confirmed=True,
                actor="复核乙",
            ),
        )
        samples = self.op("demo")
        original = self.start(**self.prepare())
        repo = self.root / "delivery"
        with self.op("package").stream as stream, zipfile.ZipFile(stream) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual([s["ready"] for s in manifest["scenes"]], [True, False, True])
            self.assertNotIn("scenes/002/transform.sql", archive.namelist())
            for file, expected in manifest["hashes"].items():
                data = archive.read(file)
                self.assertNotIn(b"AC0003", data)
                self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
            archive.extractall(repo)

        def replay(doc, num):
            input_path = repo / "inputs"
            input_path.mkdir(exist_ok=True)
            (input_path / "source_1.csv").write_bytes(materials.verify(self.s, self.p, doc).read_bytes())
            run = subprocess.run(
                [sys.executable, "run.py", "--scene", "003", "--source-dir", "inputs", "--out", num],
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=12,
            )
            return run

        passed = replay(samples["input"], "ok")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(
            (repo / "ok/output.csv").read_bytes(),
            materials.verify(self.s, self.p, original["output"]).read_bytes(),
        )
        failed = replay(self.op("demo", invalid=True)["input"], "bad")
        self.assertEqual(failed.returncode, 2, failed.stderr)
        self.assertFalse((repo / "bad/output.csv").is_file())
        with closing(sqlite3.connect(repo / "bad/proof.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM issues").fetchone()[0], 3)
        self.assertEqual(replay(samples["input"], "ok").returncode, 1)
        (repo / "scenes/003/program.json").write_text("{}", encoding="utf-8")
        self.assertIn("摘要", replay(samples["input"], "tampered").stderr)

    def occupy_queue(self, project, count=6):
        now = 1_700_000_000
        with self.s.db() as db:
            for i in range(count):
                key = uuid4().hex
                db.execute(
                    """INSERT INTO tasks(id,project,batch,kind,title,created,status,prompt,payload)
                       VALUES(?,?,?,'etl',?,?,'queued','合成排队',?)""",
                    (key, project, key, f"排队{i}", now + i, "{}"),
                )
                db.execute(
                    """INSERT INTO extract_runs(id,project,actor,created,state,step,config,fingerprint)
                       VALUES(?,?,?,?,'queued','排队中','{}',?)""",
                    (key, project, "实施人员", now + i, key),
                )

    def ledger(self):
        return self.upload(
            "acct_no,branch_no,gl_item,ccy,balance_fen,biz_date\n"
            "AC0001,0101,A01,CNY,10000,20261130\n"
        )

    def history_file(self, body, name="上期输出.csv"):
        raw = ("account_id,org_code,item_code,currency,balance,as_of\n" + body).encode()
        return materials.store(self.s, self.p, name, len(raw), io.BytesIO(raw))

    def test_project_can_bind_previous_output_or_authorized_history(self):
        first = self.start(**self.prepare(self.ledger()))
        history = self.history_file("AC0001,0101,A01,CNY,90.00,2026-10-31\n")
        bound = self.start(**self.prepare(self.ledger(), history=history["id"]))
        self.assertEqual(bound["history"]["id"], history["id"])
        previous = self.start(**self.prepare(self.ledger(), history=first["output"]["id"]))
        self.assertEqual(previous["history"]["id"], first["output"]["id"])
        compact = self.history_file("AC0001,0101,A01,CNY,90.00,20261031\n")
        dated = self.start(**self.prepare(self.ledger(), history=compact["id"]))
        self.assertEqual(dated["history"]["id"], compact["id"])
        stamped = self.history_file("AC0001,0101,A01,CNY,90.00,2026-10-31 08:00:00\n")
        clocked = self.start(**self.prepare(self.ledger(), history=stamped["id"]))
        self.assertEqual(clocked["history"]["id"], stamped["id"])
        samples = self.op("demo")
        demo = self.start(**self.prepare(samples["input"], history=samples["history"]["id"]))
        self.assertEqual(demo["history"]["id"], samples["history"]["id"])

    def test_history_binding_checks_keys_dates_and_project_scope(self):
        source = self.ledger()
        missing = self.upload("org_code,balance,as_of\n0101,90.00,2026-10-31\n")
        with self.assertRaisesRegex(ValueError, "主键"):
            self.op("submit", **self.prepare(source, history=missing["id"]))
        duplicated = self.history_file(
            "AC0001,0101,A01,CNY,90.00,2026-10-31\nAC0001,0101,A01,CNY,91.00,2026-10-31\n"
        )
        with self.assertRaisesRegex(ValueError, "重复"):
            self.op("submit", **self.prepare(source, history=duplicated["id"]))
        future = self.history_file("AC0001,0101,A01,CNY,90.00,2026-12-31\n")
        with self.assertRaisesRegex(ValueError, "日期"):
            self.op("submit", **self.prepare(source, history=future["id"]))
        blank = self.history_file(",0101,A01,CNY,90.00,2026-10-31\n")
        with self.assertRaisesRegex(ValueError, "主键为空"):
            self.op("submit", **self.prepare(source, history=blank["id"]))
        invalid = self.history_file("AC0001,0101,A01,CNY,90.00,2026-13-40\n")
        with self.assertRaisesRegex(ValueError, "日期"):
            self.op("submit", **self.prepare(source, history=invalid["id"]))
        nodate = self.upload("account_id,org_code,balance\nAC0001,0101,90.00\n")
        with self.assertRaisesRegex(ValueError, "as_of"):
            self.op("submit", **self.prepare(source, history=nodate["id"]))
        with self.assertRaisesRegex(ValueError, "源表"):
            self.op("submit", **self.prepare(source, history=source["id"]))
        foreign = self.upload(
            "account_id,org_code,item_code,currency,balance,as_of\nAC0001,0101,A01,CNY,90.00,2026-10-31\n",
            self.q,
        )
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("submit", **self.prepare(source, history=foreign["id"]))

    def history_book(self, rows, name="上期输出.xlsx", header_row=1):
        raw = mapping_excel.write_workbook([dict(name="上期", headerRow=header_row, rows=rows)])
        return materials.store(self.s, self.p, name, len(raw), io.BytesIO(raw))

    def loosen_as_of(self, required):
        obj = example()
        for field in obj["sheets"][1]["rows"][1:]:
            if field[0] == "T02" and field[2] == "as_of":
                field[5] = "N"
                field[6] = required
        mapping_store.save(self.s, self.p, obj, 1, "调整报告日约束")

    def test_xlsx_history_uses_first_visible_sheet_and_header(self):
        source = self.ledger()
        book = self.history_book(
            [
                ["account_id", "org_code", "item_code", "currency", "balance", "as_of"],
                ["AC0001", "0101", "A01", "CNY", "90.00", "2026-10-31"],
            ]
        )
        bound = self.start(**self.prepare(source, history=book["id"]))
        self.assertEqual(bound["history"]["id"], book["id"])
        headed = self.history_book(
            [
                ["合成说明"],
                ["account_id", "org_code", "item_code", "currency", "balance", "as_of"],
                ["AC0001", "0101", "A01", "CNY", "90.00", "2026-10-31"],
            ],
            name="上期表头.xlsx",
            header_row=2,
        )
        titled = self.start(**self.prepare(source, history=headed["id"]))
        self.assertEqual(titled["history"]["id"], headed["id"])

    def test_optional_history_dates_may_be_blank(self):
        self.loosen_as_of("N")
        source = self.ledger()
        blank = self.history_file("AC0001,0101,A01,CNY,90.00,\n")
        bound = self.start(**self.prepare(source, version=2, history=blank["id"]))
        self.assertEqual(bound["history"]["id"], blank["id"])
        future = self.history_file("AC0001,0101,A01,CNY,90.00,2026-12-31\n")
        with self.assertRaisesRegex(ValueError, "日期"):
            self.op("submit", **self.prepare(source, version=2, history=future["id"]))

    def test_required_history_dates_cannot_be_blank(self):
        self.loosen_as_of("Y")
        source = self.ledger()
        blank = self.history_file("AC0001,0101,A01,CNY,90.00,\n")
        with self.assertRaisesRegex(ValueError, "日期"):
            self.op("submit", **self.prepare(source, version=2, history=blank["id"]))

    def test_extract_queue_is_isolated_by_project_and_names_wait(self):
        mapping_store.save(self.s, self.q, example(), 0, "乙组首版")
        self.occupy_queue(self.p, 6)
        book_p = etl_design.Workbook.load(
            self.s, self.p, dict(version=1, date="2026-11-30", scene="S03")
        )
        book_q = etl_design.Workbook.load(
            self.s, self.q, dict(version=1, date="2026-11-30", scene="S03")
        )
        with self.s.db() as db:
            with self.assertRaisesRegex(ValueError, "联调甲组"):
                extracts.queue_slot(db, self.p, book_p)
            with self.assertRaisesRegex(ValueError, "等待"):
                extracts.queue_slot(db, self.p, book_p)
            extracts.queue_slot(db, self.q, book_q)
