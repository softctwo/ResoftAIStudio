"""End-to-end tests for immutable project inputs, reconciliation, regression and sign-off."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from xml.etree import ElementTree as ET

from . import batches, handover, local_model, mapping_excel, materials, operations, report, workbench


def pair(x, y=None):
    return dict(left=x, right=y or x)


def rule(op, arg="", field="tag"):
    return dict(id="T" + op, field=field, check=op, arg=arg, message="检查" + op)


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, RESOFT_OLLAMA_PORT="0")
        env.start()
        self.addCleanup(env.stop)
        self.s = workbench.Workbench(tmp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("验收测试")["id"]
        self.q = self.s.new_project("无关项目")["id"]

    def call(self, op, **kw):
        return batches.handle(self.s, dict(op=op, actor="经办甲", project=self.p) | kw)

    def upload(self, content, name="输入.csv", project=None):
        if isinstance(content, str):
            content = content.encode("utf-8-sig")
        return materials.store(self.s, project or self.p, name, len(content), io.BytesIO(content))

    def source(self, rows, name="输入.csv", header="key,amt"):
        return dict(id=self.upload(header + "\n" + rows, name)["id"])

    def config(self, a, b, header="key,amt", **kw):
        return (
            dict(
                name="报送口径同步",
                date="2026-11-30",
                mode="detail",
                scheme="历史报送",
                units=pair("元"),
                keys=[pair("key")],
                value=pair("amt"),
                left=self.source(a, "本期明细.csv", header),
                right=self.source(b, "基准明细.csv", header),
            )
            | kw
        )

    def done(self, submitted, expected="ready"):
        stop = time.monotonic() + 12
        while time.monotonic() < stop:
            status = self.call("detail", id=submitted["id"])
            if status["state"] not in batches.RUNNING:
                self.assertEqual(status["state"], expected, status["step"])
                return status
            time.sleep(0.005)
        self.fail("核对未结束")

    def start(self, cfg, expected="ready"):
        return self.done(self.call("submit", config=cfg), expected)

    def again(self, prior, rows, header="key,amt", expected="ready"):
        return self.done(
            self.call("submit", parent=prior["id"], left=self.source(rows, header=header)), expected
        )

    def items(self, run, **options):
        return self.call("records", id=run["id"], **options)["items"]

    def confirm(self, run, op="review", **extras):
        values = dict(
            id=run["id"],
            actor="复核乙",
            confirmed=True,
            note="内部意见甲",
            versions=batches.batch_cases.revisions(run["links"]),
        )
        self.call(op, **(values | extras))
        return self.call("detail", id=run["id"])

    def archive(self, run, scope="client", **kw):
        bundle = handover.build(self.s, dict(id=run["id"], project=self.p, scope=scope, actor="甲") | kw)
        with bundle.stream as f:
            data = f.read()
            self.assertEqual(len(data), bundle.size)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            files = {k: z.read(k) for k in z.namelist()}
        manifest = json.loads(files["manifest.json"])
        self.assertEqual(manifest["scope"], scope)
        for entry in manifest["files"]:
            content = files[entry["name"]]
            self.assertEqual(entry["bytes"], len(content))
            self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())
        return files

    def test_manual_reuse_retains_synthetic_flag(self):
        first = self.upload(batches._exercise_bytes(3), "重新命名.csv")
        right = self.upload(batches._exercise_bytes(0), "原基准.csv")
        config = self.config(
            "A,1",
            "A,2",
            keys=[pair("业务编号", "记录号")],
            left=dict(id=first["id"]),
            right=dict(id=right["id"]),
            value=pair("余额", "历史余额"),
            dates=pair("报送日期", "数据日期"),
            groups=[pair("币种")],
        )
        run = self.start(config)
        self.assertEqual(run["demo"], 4)
        self.assertEqual(run["summary"]["diff"], 0)

    def test_import_encoding_header_delimiter_and_text_keys(self):
        raw = "内部工作底表\n业务号|余额\n0001|900\n0002|80".encode("gb18030")
        doc = self.upload(raw, "机构测试.txt")
        self.assertEqual(doc["encoding"], "gb18030")
        selected = dict(id=doc["id"], header=2, delimiter="|")
        sample = self.call("preview", source=selected)
        self.assertEqual(sample["headers"], ["业务号", "余额"])
        self.assertEqual(sample["rows"][0], dict(line=3, values=["0001", "900"]))
        doc = self.upload("键\t值\n0003\t11\n".encode("utf-16"), "资料.tsv")
        self.assertEqual(self.call("preview", source=doc)["rows"][0]["values"][0], "0003")

    def test_project_dedup_and_retain_referenced_inputs(self):
        a = self.upload("key,amt\n1,1")
        again = self.upload("key,amt\n1,1")
        self.assertEqual(a["id"], again["id"])
        other = self.upload("key,amt\n1,1", project=self.q)
        self.assertNotEqual(a["id"], other["id"])
        with self.assertRaises(ValueError):
            self.call("preview", source=other)
        self.call("drop", id=a["id"])
        self.assertEqual(self.call("materials")["items"], [])
        cfg = self.config("a,2", "a,1")
        self.start(cfg)
        with self.assertRaisesRegex(ValueError, "原始证据"):
            self.call("drop", id=cfg["left"]["id"])

    def test_reject_paths_binary_and_short_reads(self):
        for n, data in (("../x.csv", b"x"), ("a.xls", b"x"), ("x.csv", b"\x00\x00bad"), ("file.csv", b"")):
            with self.assertRaises(ValueError):
                self.upload(data, n)
        with self.assertRaisesRegex(ValueError, "传输不完整"):
            materials.store(self.s, self.p, "input.csv", 100, io.BytesIO(b"no"))
        self.assertFalse(list((self.s.root / self.p).rglob(".receiving-*")))

    def test_xlsx_supports_two_sheets_with_different_field_names(self):
        book = mapping_excel.write_workbook(
            [
                dict(name="说明", rows=[["标题"]]),
                dict(name="本次", headerRow=2, rows=[["版本"], ["发放编号", "余额"], ["00021", "120000"]]),
                dict(name="历史", rows=[["借据号", "历史额"], ["00021", "12"]]),
            ]
        )
        item = self.upload(book, "比较.xlsx")
        cfg = self.config(
            "1,0",
            "1,0",
            left=dict(id=item["id"], header=2, sheet="本次"),
            right=dict(id=item["id"], sheet="历史"),
            keys=[pair("发放编号", "借据号")],
            value=pair("余额", "历史额"),
            units=pair("元", "万元"),
        )
        run = self.start(cfg)
        self.assertEqual(run["summary"]["diff"], 0)
        row = self.items(run)[0]
        self.assertEqual((row["key"], row["ll"], row["rl"]), (["00021"], 3, 2))

    def test_clean_same_bytes_requires_independence_explanation(self):
        cfg = self.config("a,1", "a,1")
        with self.assertRaisesRegex(ValueError, "独立基准"):
            self.call("submit", config=cfg | dict(left=cfg["right"]))
        run = self.start(cfg)
        with self.assertRaisesRegex(ValueError, "例外"):
            self.confirm(run)
        signed = self.confirm(run, allowException=True, exception="独立渠道导出，复核两次结果一致")
        self.assertEqual(signed["reviewed"], "附说明签收")

    def test_reject_hidden_formula_workbook(self):
        original = mapping_excel.write_workbook([dict(name="数据", rows=[["key", "amt"], ["1", "2"]])])
        modified = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as src, zipfile.ZipFile(modified, "w") as dest:
            for entry in src.namelist():
                xml = src.read(entry)
                if entry.endswith("sheet1.xml"):
                    xml = xml.replace(b"</c>", b"<f>1+1</f></c>", 1)
                dest.writestr(entry, xml)
        with self.assertRaisesRegex(ValueError, "公式"):
            self.upload(modified.getvalue(), "输入.xlsx")

    def test_invalid_header_and_length_mismatch_do_not_create_findings(self):
        for header, rows in (("key,key", "1,1"), ("key,amt", "1,1,1"), ("key,amt", "")):
            self.start(self.config(rows, "1,3", header), "failed")
        self.assertEqual(operations.cases(self.s, self.p), [])

    def test_dates_and_currencies_must_be_comparable(self):
        cfg = self.config("A,1,20261130", "A,1,20261129", "key,amt,报送日期")
        self.assertIn("日期列", self.start(cfg, "failed")["step"])
        self.assertIn("基准第 2 行", self.start(cfg | dict(dates=pair("报送日期")), "failed")["step"])
        c = self.config("A,100,CNY", "A,1,USD", "key,amt,ccy")
        self.assertIn("币种", self.start(c, "failed")["step"])
        r = self.start(c | dict(groups=[pair("ccy")]))
        self.assertEqual(r["summary"]["groupDiff"], 2)
        self.assertIsNone(self.items(r)[0]["delta"])

    def test_decimal_precision_tolerance_and_group_overflow(self):
        a = 'a,"999,999,999,999,999,999,999,999.12000001"\nb,1.00000001'
        b = "a,999999999999999999999999.12\nb,1"
        run = self.start(self.config(a, b, tolerance="0.00000001", groupTolerance="0.00000001"))
        self.assertEqual(run["summary"]["diff"], 0)
        self.assertEqual(run["summary"]["groupDiff"], 1)
        self.assertEqual(self.items(run, view="rollups")[0]["delta"], "0.00000002")
        self.assertEqual(run["links"][0]["reason"], "汇总不平")

    def test_opposite_differences_are_not_hidden_by_zero_group_delta(self):
        cfg = self.config("aa,5\nbb,25", "aa,10\nbb,20")
        run = self.start(cfg)
        self.assertEqual(run["summary"]["diff"], 2)
        self.assertEqual(run["summary"]["groupDiff"], 0)
        self.assertEqual(self.call("analyze", id=run["id"])["offset"], 1)

    def test_null_amount_duplicate_key_and_source_evidence(self):
        cfg = self.config("001,1\n001,3\n,9\nk,abc\n003,100", "001,4\nk,0\n003,1\nonly,3")
        r = self.start(cfg)
        self.assertEqual(
            r["summary"]["reasons"],
            {"主键重复": 1, "主键缺失": 1, "金额无效": 1, "疑似单位偏差": 1, "本次缺失": 1},
        )
        items = self.items(r, q="001")
        self.assertEqual(len(items), 1)
        self.assertIsNone(items[0]["lv"])
        evidence = self.call("evidence", id=r["id"], k=items[0]["k"], size=1, page=2)
        self.assertEqual(evidence["sources"]["left"][0]["line"], 3)
        g = self.items(r, view="rollups")[0]
        self.assertIsNone(g["lv"])
        self.assertEqual(len(self.items(r, group=g["k"])), 5)

    def test_total_mode_compares_different_input_grains(self):
        cfg = self.config("HQ,30\nHQ,20\nX,30", "HQ,50\nX,31", mode="total", keys=[], groups=[pair("key")])
        r = self.start(cfg)
        self.assertEqual(r["summary"]["total"], 2)
        self.assertEqual(r["summary"]["diff"], 1)
        self.assertEqual(self.items(r, filter="ok")[0]["lc"], 2)
        self.assertEqual(self.items(r, view="rollups", filter="diff")[0]["delta"], "-1")

    def test_rules_and_attributes_preserve_all_violations(self):
        r = self.start(
            self.config(
                "a,1,Z\nb,2,Z",
                "a,1,Y\nb,2,Y",
                "key,amt,tag",
                fields=[pair("tag")],
                rules=[rule("unique"), rule("enum", "Y|N"), rule("required")],
            )
        )
        self.assertEqual(r["summary"]["ruleCounts"], {"Tunique": 2, "Tenum": 2})
        self.assertEqual(len(self.items(r, view="checks")), 4)
        self.assertEqual(len(self.items(r, view="checks", filter="Tunique", size=1, page=2)), 1)
        self.assertEqual(r["summary"]["reasons"], {"属性差异": 2})
        self.assertEqual(len(r["links"]), 3)

    def test_locked_config_no_branch_or_wrong_project_access(self):
        r = self.start(self.config("a,1", "a,3"))
        with self.assertRaisesRegex(ValueError, "只允许"):
            self.call("submit", parent=r["id"], left=self.source("a,4"), config={})
        with self.assertRaisesRegex(ValueError, "上一版相同"):
            self.call("submit", parent=r["id"], left=self.source("a,1"))
        for op in ("detail", "records", "evidence", "analyze", "review", "stop"):
            with self.assertRaises(ValueError):
                self.call(op, id=r["id"], project=self.q)
        source = self.source("a,3.0")

        def submit(_):
            try:
                return self.call("submit", parent=r["id"], left=source)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [resp for resp in pool.map(submit, range(2)) if resp]
        self.assertEqual(len(jobs), 1)
        next_run = self.done(jobs[0])
        self.assertEqual(next_run["config"]["right"], r["config"]["right"])
        with self.assertRaisesRegex(ValueError, "最新批次"):
            self.confirm(r)

    def test_revision_diff_recurrent_and_disappeared(self):
        r = self.start(self.config("a,2\nb,3\nc,1\nx,1", "a,1\nb,1\nc,1"))
        second = self.again(r, "c,2\nb,4\na,1")
        self.assertEqual(second["summary"]["changes"], {"新增": 1, "未再检出": 1, "已移除": 1, "有变化": 1})
        third = self.again(second, "b,4\na,2\nc,1")
        self.assertEqual(third["summary"]["changes"], {"复发": 1, "未再检出": 1, "持续": 1})
        self.assertEqual(len(self.items(second, view="changes")), 4)
        self.assertEqual(len(self.items(second)), 3)
        link = next(ref for ref in third["links"] if ref["reason"] == "金额差异")
        self.assertEqual(len(link["ticket"]["history"]), 3)

    def test_field_only_change_and_reordering(self):
        header = "key,amt,tag"
        r = self.start(self.config("a,2,Z\nb,1,Q", "a,2,A\nb,1,B", header, fields=[pair("tag")]))
        nxt = self.again(r, "b,1,Q\na,2,T", header)
        self.assertEqual(nxt["summary"]["changes"], {"有变化": 1, "持续": 1})

    def test_manual_signoff_immutability_and_reopened_case(self):
        r = self.start(self.config("a,8", "a,6"))
        with self.assertRaisesRegex(ValueError, "未通过"):
            self.confirm(r)
        second = self.again(r, "a,6.0")
        self.assertTrue(all(ref["ticket"]["status"] == "待复测" for ref in second["links"]))
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.confirm(second, "close", versions={})
        closed = self.confirm(second, "close")
        with self.assertRaisesRegex(ValueError, "不同人员"):
            self.confirm(closed, actor=r["actor"])
        signed = self.confirm(closed)
        with self.assertRaisesRegex(ValueError, "已锁定"):
            self.confirm(signed)
        third = self.again(signed, "a,9")
        self.assertEqual(third["summary"]["changes"], {"复发": 1})
        self.assertTrue(all(ref["ticket"]["status"] != "已关闭" for ref in third["links"]))
        frozen = self.call("detail", id=signed["id"])
        self.assertTrue(all(ref["ticket"]["status"] == "已关闭" for ref in frozen["links"]))
        ledger = operations.case_list(self.s, dict(project=self.p))
        self.assertEqual(ledger["items"][0]["batchRun"]["revision"], 3)

    def test_storage_integrity_prior_to_review_and_download(self):
        r = self.start(self.config("a,4", "a,4.0"))
        file = materials.verify(self.s, self.p, r["docs"]["left"])
        file.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "材料缺失"):
            self.confirm(r)
        self.source("a,4", name="本期明细.csv")
        path = batches.result(self.s, self.p, r["id"])
        with path.open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.archive(r)

    def test_package_boundaries_safe_formulae_and_xml(self):
        r = self.start(self.config("=FORMULA,100.11", "=FORMULA,200.11"))
        with self.assertRaisesRegex(ValueError, "敏感"):
            self.archive(r, "internal")
        internal = self.archive(r, "internal", confirmed=True)
        self.assertIn("'=FORMULA", internal["底稿/核对全量.csv"].decode())
        external = self.archive(r)
        self.assertEqual(len(external), 3)
        for name, data in external.items():
            if name.endswith((".docx", ".xlsx")):
                with zipfile.ZipFile(io.BytesIO(data)) as office:
                    for member in office.namelist():
                        xml = office.read(member)
                        ET.fromstring(xml)
                        for term in ("FORMULA", "本期明细.csv", "经办甲", "100.11", "200.11", "内部意见甲"):
                            self.assertNotIn(term.encode(), xml)

    def test_only_aggregate_evidence_to_local_ranker(self):
        r = self.start(self.config("account-secret,100\nprivate,2", "account-secret,1\nprivate,1"))
        with patch.object(local_model, "_generate", return_value={"reason": "金额差异"}) as mock:
            res = self.call("analyze", id=r["id"], model=True)
            self.assertNotIn("account-secret", str(mock.call_args))
            self.assertNotIn("private", str(mock.call_args))
            self.assertEqual(res["options"][0]["reason"], "金额差异")
        with patch.object(local_model, "_generate", return_value={"reason": "虚构"}):
            self.assertEqual(self.call("analyze", id=r["id"], model=True)["mode"], "内置分析")

    def test_cancel_and_recover_stopped_queue_after_restart(self):
        with patch.object(self.s.workers, "submit"):
            first = self.call("submit", config=self.config("a,2", "a,3"))
            self.call("stop", **first)
            batches.execute(self.s, self.p, first["id"])
            self.done(first, "cancelled")
            pending = self.call("submit", config=self.config("a,4", "a,5"))
        with self.s.db() as db:
            batches.init(db)
        self.done(pending, "failed")

    def test_weekly_report_latest_and_period_cutoff(self):
        r = self.start(self.config("private-id,5", "private-id,6"))
        second = self.again(r, "private-id,6.0")
        signed = self.confirm(self.confirm(second, "close"))
        day = dt.datetime.fromtimestamp(signed["completed"], report.CST).date().isoformat()
        out = report.run(
            "weekly",
            dict(start=day, end=day),
            dict(project="验收", tasks=[], batches=batches.report_rows(self.s, self.p)),
        )
        self.assertEqual(out["reportStats"]["batchVersions"], 2)
        self.assertEqual(out["reportStats"]["batchSigned"], 1)
        self.assertEqual(out["reportStats"]["batchCount"], 1)
        self.assertNotIn("private-id", out["content"])
        self.assertIn("V2", out["content"])
        self.assertNotIn("V1", out["content"])
