"""Exercise time boundaries, task provenance, and both export formats."""

import base64
import datetime
import io
import unittest
import xml.etree.ElementTree as ET
import zipfile

from server import report


def _task(number, when="2026-12-10T12:00:00+08:00", **kwargs):
    task = {
        "id": f"T-{number}",
        "kind": "detail",
        "title": f"核对任务 {number}",
        "agent": "明细比对",
        "created": int(datetime.datetime.fromisoformat(when).timestamp()),
        "status": "done",
        "summary": "按月末余额核对",
        "issues": 0,
        "filename": f"detail-{number}.md",
    }
    task.update(kwargs)
    return task


def _run(tasks, kind="weekly", **kwargs):
    fields = {"start": "2026-12-07", "end": "2026-12-13"}
    fields.update(kwargs)
    return report.run(kind, fields, {"project": "测试项目 A", "tasks": tasks})


class ReportTests(unittest.TestCase):
    def test_china_day_boundaries_and_no_recounting_reports(self):
        result = _run(
            [
                _task(1, "2026-12-06T15:59:59+00:00"),
                _task(2, "2026-12-06T16:00:00+00:00"),
                _task(3, "2026-12-13T15:59:59+00:00", issues=2),
                _task(4, "2026-12-13T16:00:00+00:00"),
                _task(5, kind="weekly"),
                _task(6, kind="delivery"),
            ]
        )
        self.assertEqual([row[0] for row in result["rows"]], ["2026-12-13 23:59", "2026-12-07 00:00"])
        self.assertEqual([m["value"] for m in result["metrics"]], ["2", "2", "1"])
        self.assertNotIn("detail-5", result["content"])
        self.assertIn("按主键追溯明细差异", result["content"])
        self.assertIn("T-3", result["content"])
        self.assertIn("2 条问题提示", result["content"])

    def test_delivery_empty_start_includes_earlier_records(self):
        result = _run([_task(1, "2025-03-01T12:00:00+08:00")], "delivery", start="", owner="交付小组")
        self.assertIn("交付小组", result["content"])
        self.assertIn("验收意见", result["content"])
        self.assertIn("2025-03-01", result["content"])
        self.assertIn("项目开始", result["content"])
        self.assertEqual(result["filename"], "delivery-2026-12-13.md")

    def test_no_invented_progress(self):
        result = _run([])
        self.assertEqual(result["rows"], [])
        self.assertIn("本期未找到实施任务记录", result["content"])
        self.assertNotIn("验收通过", result["content"])

    def test_reviewed_issues_remain_visible_without_reopening_tasks(self):
        result = _run([_task(1, issues=5, reviewed=1766600000), _task(2, issues=2, status="waiting")])
        self.assertIn("已复核 / 5", result["content"])
        self.assertIn("待复核 / 2", result["content"])
        self.assertIn("7 条问题提示", result["content"])
        self.assertEqual(result["metrics"][2]["value"], "1")

    def test_ssh_preview_does_not_imply_live_release(self):
        result = _run([_task(1, kind="ssh", summary="SSH 本地预检通过，尚未连接 uat。")])
        self.assertIn("实际发布需操作人确认", result["content"])
        self.assertEqual(result["metrics"][2]["value"], "1")

    def test_followup_counts(self):
        result = _run(
            [
                _task(1, status="running"),
                _task(2, status="waiting"),
                _task(3, status="failed", issues=2),
                _task(4, issues=3),
                _task(5),
            ]
        )
        self.assertEqual([m["value"] for m in result["metrics"]], ["5", "2", "4"])
        self.assertIn("核对失败日志", result["content"])
        self.assertIn("5 条问题提示", result["content"])
        self.assertIn("下周计划", result["content"])
        self.assertEqual(result["issues"], 0)

    def test_docx_and_markdown_escape_untrusted_values(self):
        result = _run(
            [_task(1, title="核对|字段\x00A", summary="<script> & 余额", data="敏感数据")],
            notes="跟进[明细](link)\n核实 & 复测",
        )
        self.assertNotIn("敏感数据", result["content"])
        self.assertIn(r"核对\|字段", result["content"])
        self.assertNotIn("<script>", result["content"])
        self.assertIn(r"跟进\[明细\]", result["content"])
        binary = base64.b64decode(result["docxBase64"], validate=True)
        with zipfile.ZipFile(io.BytesIO(binary)) as archive:
            self.assertIsNone(archive.testzip())
            for name in archive.namelist():
                ET.fromstring(archive.read(name))
            xml = ET.fromstring(archive.read("word/document.xml"))
            text = "".join(xml.itertext())
            self.assertIn("核对|字段 A", text)
            self.assertIn("<script> & 余额", text)
            self.assertIn("核实 & 复测", text)
            self.assertNotIn("敏感数据", text)
            self.assertEqual(len(xml.findall(".//{*}tbl")), 2)

    def test_invalid_fields(self):
        for value in ["", "2026-02-31", "2026-12-14", "2026-1-1", "20260101", 123]:
            with self.assertRaises(ValueError):
                _run([], start=value)
        with self.assertRaises(ValueError):
            _run([], notes="a" * 4001)
        with self.assertRaises(ValueError):
            _run([_task(4, status="unknown")])

    def test_historical_issue_snapshot_and_forward_plan(self):
        def when(day):
            return int(datetime.datetime.fromisoformat(f"2026-12-{day:02}T12:00:00+08:00").timestamp())

        issue = dict(
            id="I-1",
            title="待核对余额",
            task="T-1",
            owner="小组甲",
            priority="高",
            status="待复测",
            due="2026-12-06",
            note="核实单位",
            created=when(4),
            evidence="私有明细",
        )
        issue["history"] = [
            dict(issue, time=when(4)),
            dict(issue, time=when(12), status="已关闭", note="后续复测结论"),
        ]
        cases = [
            issue,
            dict(issue, id="I-2", history=[], created=when(12), title="未来问题"),
            dict(issue, id="I-3", history=[], created=when(4), status="已关闭", title="以前已关闭"),
            dict(issue, id="I-4", history=[], created=when(8), status="已关闭", title="本期已关闭"),
        ]
        result = report.run(
            "weekly",
            dict(start="2026-12-07", end="2026-12-10"),
            dict(project="测试", tasks=[_task(1)], cases=cases),
        )
        stats = result["reportStats"]
        self.assertEqual(
            [
                stats[key]
                for key in ("openCases", "pendingRetest", "carried", "highPriority", "closedCases")
            ],
            [1, 1, 1, 1, 1],
        )
        self.assertEqual(result["followUps"][0]["owner"], "小组甲")
        self.assertEqual(result["followUps"][0]["due"], "2026-12-06")
        self.assertIn("核实单位", result["content"])
        self.assertIn("本期已关闭", result["content"])
        for absent in ("后续复测结论", "私有明细", "未来问题", "以前已关闭"):
            self.assertNotIn(absent, str(result))
        sections = {s["title"]: s for s in result["sections"]}
        self.assertEqual(sections["问题台账"]["total"], 2)
        self.assertEqual(sections["未结事项安排"]["total"], 1)

    def test_stage_summary_and_signoff_do_not_assume_completion(self):
        result = _run(
            [_task(1, kind="etl", generated=True), _task(2, kind="deploy", status="failed", filename="")],
            "delivery",
        )
        self.assertEqual(result["reportStats"]["completionRate"], 50.0)
        self.assertEqual(result["reportStats"]["samples"], 1)
        self.assertEqual(result["reportStats"]["artifacts"], 1)
        self.assertEqual(result["reportStats"]["stages"][-1]["failed"], 1)
        self.assertIn("待签认", result["content"])
        self.assertIn("本期无记录，请确认范围", result["content"])
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["docxBase64"]))) as archive:
            self.assertIn("测试项目 A", archive.read("word/header.xml").decode())
            self.assertIn("NUMPAGES", archive.read("word/footer.xml").decode())
            self.assertIn("核对映射版本", archive.read("word/document.xml").decode())

    def test_prior_period_comparison_excludes_document_jobs(self):
        result = _run(
            [_task(1, "2026-12-01T12:00:00+08:00"), _task(2), _task(3), _task(4, kind="delivery")]
        )
        self.assertIn("本期新建任务数变化 +1 项", result["content"])
        self.assertNotIn("T-1", result["content"])
        self.assertEqual(result["reportStats"]["total"], 2)


if __name__ == "__main__":
    unittest.main()
