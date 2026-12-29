"""关闭正式问题前核对复测范围。作者：张彦龙"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from .test_job_wait import await_job
from . import issue_scope, materials, operations, quality, test_close_support, workbench
from .test_quality_population import GOOD, group, plan


class ScopeClose(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.service = workbench.Workbench(self.root)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("合成客户范围项目")["id"]
        test_close_support.enable_team(self.service)

    def source(self, raw):
        data = raw.encode()
        item = materials.store(self.service, self.project, "日终.csv", len(data), io.BytesIO(data))
        return {"id": item["id"]}

    def start(self, raw, spec=None, parent=""):
        body = dict(source=self.source(raw), parent=parent, confirmed=True, actor="测试甲", project=self.project)
        if spec is not None or not parent:
            body["plan"] = spec or plan()
        preview = quality.handle(self.service, body | dict(op="check"))
        submitted = quality.handle(
            self.service,
            body
            | dict(op="submit", digest=preview["digest"], populationProof=preview.get("populationProof", "")),
        )
        result = await_job(
            lambda: quality.handle(self.service, dict(op="detail", project=self.project, id=submitted["id"]))
        )
        self.assertEqual(result["state"], "ready", result["step"])
        return result

    def ticket(self):
        items = operations.cases(self.service, self.project)
        self.assertTrue(items)
        return items[0]

    def close(self, ticket, retest, **kwargs):
        return operations.record(
            self.service,
            ticket
            | dict(
                project=self.project,
                status="已关闭",
                note="合成复测通过",
                retest=retest,
                actor="复核丙",
            )
            | kwargs,
        )

    def test_narrower_org_scope_blocks_close_without_reason(self):
        first = self.start(GOOD)
        ticket = self.ticket()
        self.assertEqual(ticket["task"], first["id"])
        narrow = self.start(GOOD.replace("abc", "1.5"), plan(groups=[group("org", "0001"), group("ccy", "CNY")]))
        ticket = self.ticket()
        with self.assertRaisesRegex(ValueError, "范围"):
            self.close(ticket, narrow["id"])
        current = operations.cases(self.service, self.project)[0]
        self.assertNotEqual(current["status"], "已关闭")

    def test_narrower_org_scope_closes_when_reason_is_given(self):
        self.start(GOOD)
        self.ticket()
        narrow = self.start(GOOD.replace("abc", "1.5"), plan(groups=[group("org", "0001"), group("ccy", "CNY")]))
        ticket = self.ticket()
        closed = self.close(ticket, narrow["id"], scopeReason="0002 本轮改由另一计划核对")
        self.assertEqual(closed["status"], "已关闭")
        self.assertIn("0002 本轮改由另一计划核对", closed["closure"]["reason"])
        self.assertTrue(closed["closure"]["scope"]["shrink"])

    def test_same_day_and_orgs_with_new_material_can_close(self):
        first = self.start(GOOD)
        self.ticket()
        fixed = self.start(GOOD.replace("abc", "1.5"), parent=first["id"])
        ticket = self.ticket()
        closed = self.close(ticket, fixed["id"])
        self.assertEqual(closed["status"], "已关闭")
        scope = closed["closure"]["scope"]
        self.assertFalse(scope["shrink"])
        self.assertEqual(scope["origin"]["day"], "2026-11-30")
        self.assertEqual(scope["retest"]["day"], "2026-11-30")
        self.assertEqual(scope["origin"]["orgs"], ["0001", "0002"])
        self.assertEqual(scope["retest"]["orgs"], ["0001", "0002"])
        self.assertNotEqual(scope["origin"]["sha"], scope["retest"]["sha"])

    def test_different_report_day_blocks_close_without_reason(self):
        self.start(GOOD)
        self.ticket()
        other_day = GOOD.replace("20261130", "20261031")
        later = self.start(other_day.replace("abc", "1.5"), plan(asOf="2026-10-31"))
        ticket = self.ticket()
        with self.assertRaisesRegex(ValueError, "报告日"):
            self.close(ticket, later["id"])

    def test_compare_records_day_orgs_and_digest(self):
        first = self.start(GOOD)
        later = self.start(GOOD.replace("abc", "1.5"), parent=first["id"])
        with self.service.db() as db:
            origin = issue_scope.snapshot(db, self.project, first["id"])
            retest = issue_scope.snapshot(db, self.project, later["id"])
            compared = issue_scope.compare(origin, retest)
        self.assertEqual(origin["day"], "2026-11-30")
        self.assertEqual(origin["orgs"], ["0001", "0002"])
        self.assertEqual(len(origin["sha"]), 64)
        self.assertFalse(compared["shrink"])
        self.assertNotEqual(origin["sha"], retest["sha"])
