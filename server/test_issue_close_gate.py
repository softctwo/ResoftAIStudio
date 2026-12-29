"""客户项目关闭正式问题须团队模式。作者：张彦龙"""

from __future__ import annotations

import tempfile
import unittest

from . import issue_closure, operations, team, workbench


NOTICE = "团队模式"


class CloseGate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.service = workbench.Workbench(self.root)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("合成客户项目")["id"]

    def ticket(self, project=None, **kwargs):
        return operations.record(
            self.service,
            dict(
                project=project or self.project,
                title="合成字段差异",
                category="数据问题",
                owner="测试员甲",
                actor="记录员乙",
                status="待处理",
                priority="中",
                note="",
                evidence="合成原始证据",
            )
            | kwargs,
        )

    def close(self, ticket, project=None, person=None, **kwargs):
        return operations.record(
            self.service,
            ticket
            | dict(
                project=project or ticket.get("project") or self.project,
                status="已关闭",
                note="合成复测通过",
            )
            | kwargs,
            person,
        )

    def test_customer_standalone_close_is_blocked(self):
        opened = self.ticket()
        with self.assertRaisesRegex(ValueError, NOTICE):
            self.close(opened)
        current = operations.cases(self.service, self.project)[0]
        self.assertEqual(current["status"], "待处理")

    def test_customer_standalone_can_still_retest_and_reopen_path(self):
        opened = self.ticket()
        waiting = operations.record(
            self.service,
            opened | dict(project=self.project, status="待复测", note="已提交复测"),
        )
        self.assertEqual(waiting["status"], "待复测")

    def test_customer_cannot_register_already_closed(self):
        with self.assertRaisesRegex(ValueError, NOTICE):
            self.ticket(status="已关闭", note="直接登记关闭")

    def test_practice_project_can_close_standalone(self):
        opened = self.ticket(project="huadong")
        closed = self.close(opened, project="huadong")
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["closure"]["kind"], "人工核实")

    def test_customer_team_close_requires_another_member(self):
        team.bootstrap(self.root, "管理员甲")
        opened = self.ticket()
        reviewer = team.Principal("r", "复核丙", False, {self.project: "reviewer"})
        with self.assertRaises(team.Denied):
            self.close(opened, person=reviewer, actor="记录员乙")
        closed = self.close(opened, person=reviewer, actor="复核丙")
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["closure"]["approver"], "复核丙")

    def test_require_team_skips_practice_and_blocks_customer(self):
        with self.service.db() as db:
            issue_closure.require_team(db, "huadong")
            with self.assertRaisesRegex(ValueError, NOTICE):
                issue_closure.require_team(db, self.project)
