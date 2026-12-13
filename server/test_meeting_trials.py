"""Synthetic, independently specified acceptance tests run on the production ETL interpreter."""

from __future__ import annotations
import base64
from copy import deepcopy
import io
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from . import test_meetings, test_meeting_links, team, trial_sheet as form, mapping_excel, meta_lineage


def upload(raw):
    return dict(mode="upload", file=dict(name="业务例子.xlsx", encoded=base64.b64encode(raw).decode()))


def encode(sample):
    return upload(mapping_excel.write_workbook(form.sheets(sample["schema"], sample["data"])))


def read(raw):
    return mapping_excel.read_workbook(**upload(raw)["file"])["sheets"]


class Verification(TestCase):
    setUp = test_meetings.Meeting.setUp
    analyze = test_meetings.Meeting.analyze
    complete = test_meetings.Meeting.complete
    approve = test_meetings.Meeting.approve
    op = test_meetings.Meeting.op

    def inspect(self, d, **fields):
        return self.op("trialInspect", self.eng, **d, **(fields or dict(mode="practice")))

    def run_case(self, d, **fields):
        checked = self.inspect(d, **fields)
        record = self.op(
            "trialRun",
            self.eng,
            **d,
            token=checked["token"],
            confirmed=True,
            **(fields or dict(mode="practice")),
        )
        self.assertEqual(record["record"]["state"], "草稿")
        d["revision"] = record["record"]["revision"]
        return record["trial"]

    def test_approval_replays_the_pinned_result_and_persists_inputs_without_publishing_a_draft(self):
        d = self.complete()
        x = self.inspect(d)
        self.assertEqual(x["data"]["cases"][0]["values"][2], "90071992547409.93")
        self.assertEqual(self.op("list")["total"], 0)
        with self.assertRaisesRegex(ValueError, "重新检查"):
            self.op("trialRun", self.eng, **d, mode="practice", token="", confirmed=True)
        run = self.run_case(d, **encode(x))
        h = run["header"]
        self.assertEqual(h["state"], "通过")
        self.assertEqual((h["stats"]["covered"], h["stats"]["checked"], h["stats"]["passed"]), (6, 18, 6))
        self.assertTrue(h["demo"])
        self.assertEqual(run["result"]["items"][-1]["actual"], "拦截")
        self.assertEqual(run["result"]["items"][0]["values"][0], "0001")
        self.assertEqual(run["result"]["items"][1]["values"][-1], "48.21")
        self.assertEqual(run["result"]["items"][2]["values"][2], "-0.01")
        self.assertEqual(run["result"]["items"][0]["values"][-1], None)
        self.assertIn("PRIN_FEN", run["quotes"]["P9"])
        with self.s.db() as db:
            self.assertEqual(meta_lineage.load(db, self.p)[0], 0)
        self.assertEqual(self.op("trialDetail", trialId=h["id"]), run)
        self.assertFalse(any(self.s.root.glob(".trial-*")))
        with self.op("trialData", self.eng, trialId=h["id"]).stream as f:
            replay = self.inspect(d, **upload(f.read()))
        self.assertEqual(replay["data"], x["data"])
        self.assertTrue(replay["comparison"]["same"])
        submitted = self.op("submit", self.eng, **self.approve(d))
        sign = submitted | dict(note="核对样例源格后同意生成", acceptImpact=True, confirmed=True)
        with patch("server.trial_compute.evaluate", return_value={}):
            with self.assertRaisesRegex(ValueError, "不一致"):
                self.op("sign", self.reviewer, **sign)
        signed = self.op("sign", self.reviewer, **sign)
        self.assertEqual(signed["version"], 1)
        p = self.op("detail", id=signed["id"])
        self.assertTrue(p["impact"]["trial"]["current"])
        self.assertEqual(p["impact"]["trial"]["digest"], h["digest"])
        with self.op("word", id=signed["id"]).stream as f, ZipFile(f) as z:
            doc = z.read("word/document.xml").decode()
            self.assertIn("业务验算", doc)
            self.assertIn("符合 6/6", doc)
            self.assertNotIn("9007199254740993", doc)
        with self.op("trialReport", self.eng, trialId=h["id"]).stream as f:
            sheets = read(f.read())
        self.assertEqual(len(sheets), 6)
        self.assertIn("主表输入 E5", str(sheets[2]["rows"]))
        self.assertIn("P9", str(sheets[-1]))
        self.assertIn("90071992547409.93", str(sheets[2]))
        self.assertNotIn("【空串】", str(sheets[2]))

    def test_predicate_error_and_remediation_with_identical_business_inputs(self):
        d = self.complete()
        correct = d["plan"]["predicate"]
        d["plan"]["predicate"] = correct.replace("= 'SELF'", "IN ('SELF','AGENT')")
        first = self.run_case(d)
        header = first["header"]
        self.assertEqual(header["state"], "未通过")
        self.assertEqual(first["result"]["items"][3]["issue"], "应排除，实为纳入")
        with self.assertRaisesRegex(ValueError, "全部通过"):
            self.op("submit", self.eng, **self.approve(d))
        d["plan"]["predicate"] = correct
        self.assertFalse(self.op("preview", self.eng, **d)["trial"]["current"])
        with self.assertRaisesRegex(ValueError, "重新验算"):
            self.op("submit", self.eng, **self.approve(d))
        repeat = dict(mode="repeat", trialId=header["id"])
        second = self.run_case(d, **repeat)
        self.assertTrue(second["comparison"]["same"])
        self.assertEqual(second["comparison"]["fixed"], ["A04"])
        self.assertEqual(second["header"]["state"], "通过")
        d["plan"]["predicate"] = correct.replace("= 'SELF'", "IN ('SELF','AGENT')")
        third = self.run_case(d, **repeat)
        self.assertEqual(third["comparison"]["regressed"], ["A04"])
        self.assertEqual(third["header"]["number"], 3)
        rows = self.op("trialList", trialId=header["id"])["items"]
        self.assertEqual([x["state"] for x in rows], ["未通过", "通过", "未通过"])
        self.assertEqual(first, self.op("trialDetail", trialId=header["id"]))

    def test_expectation_changes_are_not_a_fix_and_zero_is_not_empty(self):
        d = self.complete()
        data = self.inspect(d)
        cases = data["data"]["cases"]
        cases[0]["values"][2] = "90071992547409.92"
        cases[1]["values"][0] = "2"
        cases[2]["values"][-1] = "0"
        cases[-1]["reason"] = "源代码无对应值"
        wrong = self.run_case(d, **encode(data))
        r = wrong["result"]
        self.assertEqual([v["wrong"] for v in r["items"][:3]], [[2], [0], [5]])
        self.assertEqual(r["stats"]["changed"], 3)
        self.assertEqual(r["stats"]["failed"], 4)
        self.assertIn("拦截字段", r["items"][-1]["issue"])
        next_run = self.run_case(d)
        self.assertEqual(next_run["header"]["state"], "通过")
        self.assertEqual(next_run["comparison"]["edited"], ["A01", "A02", "A03", "A06"])
        self.assertNotIn("fixed", next_run["comparison"])
        self.assertTrue(any("原差异" in v for v in self.op("preview", **d)["risk"]))

    def test_filtered_scene_needs_an_exclusion_and_a_guide_without_customer_values(self):
        d = self.complete()
        x = self.inspect(d)
        data = x["data"]
        data["owner"] = "仅限本岗值"
        data["cases"] = data["cases"][:3]
        data["inputs"][0] = data["inputs"][0][:3]
        run = self.run_case(d, **encode(x))
        h = run["header"]
        self.assertEqual(h["state"], "待补例")
        self.assertEqual(h["stats"]["passed"], 3)
        with patch("server.local_model._generate", return_value={"kind": "不存在"}) as prompt:
            answer = self.op("trialGuide", self.eng, trialId=h["id"], model=True)
            self.assertNotIn(data["owner"], str(prompt.call_args))
            self.assertNotIn("LOAN_ID", str(prompt.call_args))
            self.assertNotIn("9007199254740993", str(prompt.call_args))
            self.assertIn("保留", answer["mode"])
        with self.assertRaisesRegex(ValueError, "重新验算"):
            self.op("submit", self.eng, **self.approve(d))

    # A lookup row belongs to the business key, not to the corresponding input column.
    def test_multisource_key_order_fallback_and_blocked_join(self):
        self.input = self.op("sample", multi=True)
        d = test_meeting_links.MultiMeeting.ready(self)
        x = self.inspect(d)
        run = self.run_case(d, **encode(x))
        r = run["result"]
        self.assertEqual(r["items"][0]["joins"], ["B02"])
        self.assertEqual(r["items"][1]["joins"], ["B01"])
        self.assertEqual(r["items"][2]["joins"], [""])
        self.assertEqual(r["items"][1]["fallback"], [6])
        self.assertEqual(r["stats"]["covered"], 7)
        self.assertEqual(r["links"][-1]["source"], [[0, 4], [1, 1]])
        self.assertEqual(r["items"][0]["values"][-1], "0003")
        self.assertEqual(r["items"][1]["values"][-1], "0007")
        linked = x["data"]["inputs"][1]
        linked[1]["values"] = linked[0]["values"][:]
        broken = self.run_case(d, **encode(x))
        self.assertEqual(broken["header"]["state"], "未通过")
        self.assertEqual(broken["result"]["stats"]["failed"], 6)
        self.assertTrue(all(v["actual"] == "未执行" for v in broken["result"]["items"]))
        self.assertEqual({v["id"] for v in broken["result"]["problems"]}, {"B01", "B02"})
        self.assertFalse(broken["comparison"]["sameInput"])
        self.assertNotIn("regressed", broken["comparison"])

    def test_file_text_requirements_formula_guard_and_isolated_projects(self):
        d = self.complete()
        reader = team.Principal("read", "只读", False, {self.p: "reader"})
        with self.assertRaises(team.Denied):
            self.op("trialTemplate", reader, **d)
        with self.op("trialTemplate", self.eng, **d).stream as f:
            sheets = read(f.read())
            self.assertEqual(len(sheets), 4)
            self.assertEqual(sheets[-1]["freeze"], "E3")
        x = self.inspect(d)
        file = encode(x)
        for text, fragment in [("文本", "<v>1</v>"), ("公式", "<f>3-2</f><v>1</v>")]:
            original = io.BytesIO(base64.b64decode(file["file"]["encoded"]))
            result = io.BytesIO()
            with ZipFile(original) as z, ZipFile(result, "w") as out:
                for name in z.namelist():
                    raw = z.read(name)
                    if name == "xl/worksheets/sheet3.xml":
                        self.assertIn(b'<c r="E3" s="7"', raw)
                        start = raw.index(b'<c r="E3"')
                        end = raw.index(b"</c>", start) + 4
                        raw = raw[:start] + f'<c r="E3" s="7">{fragment}</c>'.encode() + raw[end:]
                    out.writestr(name, raw)
            with self.assertRaisesRegex(ValueError, "E3.*" + text):
                self.inspect(d, **upload(result.getvalue()))
        with self.assertRaisesRegex(ValueError, "当前项目"):
            self.inspect(d | dict(series="f" * 32), **file)
        for change, msg in [
            (lambda v: v[2].update(hidden=True), "可见"),
            (lambda v: v[1]["rows"][0].__setitem__(1, "手改"), "不符"),
            (lambda v: v[2]["rows"][2].__setitem__(4, ""), "未填"),
            (lambda v: v[3]["rows"][2].__setitem__(7, "999"), "不应有值"),
        ]:
            work = form.sheets(x["schema"], x["data"])
            change(work)
            with self.assertRaisesRegex(ValueError, msg):
                self.inspect(d, **upload(mapping_excel.write_workbook(work)))
        run = self.run_case(d)
        key = run["header"]["id"]
        with self.assertRaises(ValueError):
            self.op("trialData", project=self.q, trialId=key)
        with self.assertRaises(team.Denied):
            self.op("trialRun", reader, **d, mode="practice", confirmed=True)
        with self.assertRaises(team.Denied):
            self.op("trialReport", reader, trialId=key)
        with self.assertRaisesRegex(ValueError, "不属于"):
            self.inspect(d | dict(revision=0, series="f" * 32), mode="repeat", trialId=key)
        self.assertEqual(self.op("trialList", reader, trialId=key)["items"][0]["number"], 1)

    def test_stale_input_conflict_and_archive_integrity(self):
        d = self.complete()
        x = self.inspect(d)
        changed = deepcopy(x)
        changed["data"]["cases"][0]["values"][2] = "999"
        with self.assertRaisesRegex(ValueError, "重新检查"):
            self.op("trialRun", self.eng, **d, **encode(changed), token=x["token"], confirmed=True)
        old = deepcopy(d)
        run = self.run_case(d)
        with self.assertRaisesRegex(ValueError, "另存新版"):
            self.op("trialRun", self.eng, **old, **encode(x), token=x["token"], confirmed=True)
        proof = self.approve(d)
        with self.s.db() as db:
            db.execute("UPDATE meeting_trials SET actor='条件被改写' WHERE id=?", (run["header"]["id"],))
        with self.assertRaisesRegex(ValueError, "摘要不一致"):
            self.op("submit", self.eng, **proof)
        with self.assertRaisesRegex(ValueError, "摘要不一致"):
            self.op("trialReport", self.eng, trialId=run["header"]["id"])

    def test_expected_anomaly_checks_all_reasons_and_detects_key_collision(self):
        d = self.complete()
        x = self.inspect(d)
        x["data"]["inputs"][0][-1]["values"][0] = "0001"
        run = self.run_case(d, **encode(x))
        self.assertEqual(run["header"]["state"], "未通过")
        a = run["result"]["items"]
        self.assertEqual({q["reason"] for q in a[-1]["issues"]}, {"主键重复", "必填字段为空"})
        self.assertIn("异常数量", a[-1]["issue"])
        self.assertEqual(a[0]["actual"], "拦截")
        self.assertEqual(run["result"]["stats"]["failed"], 2)

    # Reports count activity, not the number of times a previously failing record was fixed.
    def test_worklist_and_weekly_summary_do_not_leak_input_values(self):
        from . import worklist, progress_report
        import datetime as dt

        d = self.complete()

        def queue():
            return [
                v
                for v in worklist.handle(self.s, dict(project=self.p, op="inbox"))["items"]
                if v["kind"] == "meeting"
            ]

        example = self.inspect(d)
        data = example["data"]
        data["cases"][0]["values"][1] = "07"
        self.run_case(d, **encode(example))
        self.assertEqual(queue()[0]["action"], "验算未通过")
        self.run_case(d)
        self.assertFalse(queue())
        history = progress_report.events(self.s, self.p)
        self.assertNotIn("9007199254740993", str(history))
        current = history["trials"]

        def progress():
            blocks, stats = [], {}
            progress_report.append(history, dt.date(2000, 1, 1), dt.date(2200, 1, 1), blocks, [], stats)
            return stats["trials"], str(blocks)

        stats, doc = progress()
        self.assertEqual(stats["sample"], 2)
        self.assertEqual(stats["runs"], 0)
        self.assertNotIn(data["basis"], doc)
        for r in current:
            r["demo"] = 0
        stats, doc = progress()
        self.assertEqual(stats, dict(runs=2, examples=12, checked=36, failedRounds=1, sample=0, pending=0))
        self.assertIn("逐格核对 36 格", doc)
        self.op("draft", self.eng, **d)
        self.assertEqual(queue()[0]["action"], "待重新验算")

    # Start with an empty template for a project-specific (non-built-in) interface.
    def test_distinct_project_interface_and_manual_control(self):
        from . import progress_report, dossier_sources
        import datetime as dt

        self.input["title"] = "存量明细访谈"
        self.input["table"].update(table="OUT_DEMO_023", label="已脱敏明细")
        d = self.complete()
        with self.assertRaisesRegex(ValueError, "回填"):
            self.inspect(d)
        with self.op("trialTemplate", self.eng, **d).stream as f:
            book = read(f.read())
        meta, cases, src, expect = [s["rows"] for s in book]
        meta[1][1], meta[2][1], meta[3][1] = "2026-11-30", "复算乙", "按部门提供的独立底稿"
        cases[1][1:4] = ["纳入", "正常", "包含日终存量"]
        cases[2][1:4] = ["排除", "跨期", "排除上日记录"]
        source = {
            "NOTE_NO": "008",
            "BRANCH_ID": " 007 ",
            "PRIN_FEN": "501",
            "CURRENCY": "cny",
            "MANUAL_AMT": form.NULL,
            "LEDGER_DAY": "2026-11-30",
            "BUSINESS_TYPE": "SELF",
        }
        for row in src[2:]:
            v = source[row[0]]
            row[4:6] = [v, "2026-11-29" if row[0] == "LEDGER_DAY" else v]
        for row, value in zip(
            expect[2:], ["008", "007", "5.01", "CNY", "2026-11-30", form.NULL], strict=True
        ):
            row[4:5] = [value]
        answer = self.run_case(d, **upload(mapping_excel.write_workbook(book)))
        self.assertEqual(answer["header"]["state"], "通过")
        self.assertFalse(answer["header"]["demo"])
        stats = {}
        progress_report.append(
            progress_report.events(self.s, self.p), dt.date(2000, 1, 1), dt.date(2200, 1, 1), [], [], stats
        )
        self.assertEqual(stats["trials"]["runs"], 1)
        submitted = self.op("submit", self.eng, **self.approve(d))
        self.op(
            "sign",
            self.reviewer,
            **(submitted | dict(note="核实全部依据", acceptImpact=True, confirmed=True)),
        )
        with self.s.db() as db:
            item = next(r for r in dossier_sources.inventory(db, self.p).values() if r["kind"] == "meeting")
            self.assertFalse(item["sample"])
            self.assertIn("验算第 1 轮通过", item["summary"])
            dossier_sources.check_files(self.s, db, self.p, [item])
            db.execute("UPDATE meeting_trials SET state='待补例'")
            with self.assertRaisesRegex(ValueError, "摘要不一致"):
                dossier_sources.check_files(self.s, db, self.p, [item])
