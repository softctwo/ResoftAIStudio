"""外部台账导入关闭须绑定复测轮次或例外理由。作者：张彦龙"""

from __future__ import annotations

import io
import tempfile
import unittest

from . import dossier_sources, issues, materials, operations, team, workbench

HEADER = "缺陷ID,摘要,类型,负责人,严重程度,进展,描述,解决情况,创建时间,到期日,模块,根因,版本,阶段\n"
HIGH_CLOSED = "H-01,合成高优先级尾差,数据,赵甲,P1,已关闭,合成样本,外部声称已关闭,,,,,,\n"
OPEN = "H-02,合成未关闭差异,产品,何乙,P1,处理中,合成样本,已定位,,,,,,\n"


class ImportClose(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = workbench.Workbench(folder.name)
        self.addCleanup(self.service.workers.shutdown)
        self.project = self.service.new_project("合成客户项目")["id"]

    def op(self, project, op, person=None, **data):
        return issues.handle(
            self.service,
            dict(project=project, op=op, confirmed=True, actor="测试员") | data,
            person,
        )

    def prepare(self, project, raw, tracker="SIT"):
        data = raw.encode()
        doc = materials.store(self.service, project, "合成台账.csv", len(data), io.BytesIO(data))
        source = dict(id=doc["id"], sheet="")
        auto = self.op(project, "match", source=source)["fields"]
        return dict(
            tracker=tracker,
            source=source,
            bind={f["key"]: f["header"] for f in auto if f["header"]},
        )

    def add(self, project, args=None, person=None, **extra):
        args = args or self.prepare(project, HEADER + HIGH_CLOSED)
        plan = self.op(project, "preview", person, **args)
        return self.op(
            project,
            "submit",
            person,
            **(args | dict(digest=plan["digest"], confirmedClosed=True) | extra),
        )

    def items(self, project, **kw):
        return operations.case_list(self.service, dict(project=project) | kw)["items"]

    def ledger(self, project):
        with self.service.db() as db:
            return dossier_sources.ledger(db, project)[0]

    def test_import_close_without_evidence_stays_pending_review(self):
        self.add(self.project)
        item = self.items(self.project)[0]
        self.assertEqual(item["status"], "待复核")
        self.assertNotEqual(item["status"], "已关闭")
        self.assertFalse(item.get("closure"))
        counts = self.ledger(self.project)
        self.assertEqual(counts["high"], 1)
        self.assertEqual(counts["open"], 1)

    def test_practice_without_evidence_stays_pending_review(self):
        self.add("huadong")
        item = self.items("huadong", q="H-01")[0]
        self.assertEqual(item["status"], "待复核")
        self.assertFalse(item.get("closure"))
        with self.service.db() as db:
            opened = dossier_sources.ledger(db, "huadong")[1]
        self.assertTrue(any(row["id"] == item["id"] for row in opened))

    def test_customer_standalone_cannot_close_even_with_exception(self):
        self.add(self.project, exception="业务已接受合成差异", retestRound="SIT-2")
        item = self.items(self.project)[0]
        self.assertEqual(item["status"], "待复核")
        self.assertEqual(self.ledger(self.project)["high"], 1)

    def test_practice_exception_or_retest_round_can_close(self):
        self.add("huadong", exception="演练项目接受合成差异")
        closed = self.items("huadong", q="H-01")[0]
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["closure"]["kind"], "例外关闭")
        self.assertEqual(closed["closure"]["reason"], "演练项目接受合成差异")
        with self.service.db() as db:
            opened = dossier_sources.ledger(db, "huadong")[1]
        self.assertFalse(any(row["id"] == closed["id"] for row in opened))

        other = self.prepare("huadong", HEADER + HIGH_CLOSED.replace("H-01", "H-09"), tracker="UAT")
        self.add("huadong", other, retestRound="UAT-复测")
        again = self.items("huadong", q="H-09")[0]
        self.assertEqual(again["status"], "已关闭")
        self.assertEqual(again["closure"]["kind"], "外部复测")
        self.assertEqual(again["closure"]["reason"], "UAT-复测")
        self.assertEqual(closed["history"][-1]["closure"]["kind"], "例外关闭")

    def test_metadata_reimport_keeps_existing_closure(self):
        args = self.prepare("huadong", HEADER + HIGH_CLOSED, tracker="KEEP")
        self.add("huadong", args, exception="演练项目接受合成差异")
        closed = self.items("huadong", q="H-01")[0]
        changed = self.prepare(
            "huadong",
            HEADER + HIGH_CLOSED.replace("赵甲", "钱甲"),
            tracker="KEEP",
        )
        plan = self.op("huadong", "preview", **changed)
        self.add("huadong", changed, accept=[row["line"] for row in plan["rows"] if row["action"] == "待核对"])
        again = self.items("huadong", q="H-01")[0]
        self.assertEqual(again["status"], "已关闭")
        self.assertEqual(again["owner"], "钱甲")
        self.assertEqual(again["closure"]["kind"], "例外关闭")
        self.assertEqual(again["closure"]["reason"], closed["closure"]["reason"])

    def test_pending_review_reimport_can_close_with_exception(self):
        args = self.prepare("huadong", HEADER + HIGH_CLOSED, tracker="RETRY")
        self.add("huadong", args)
        self.assertEqual(self.items("huadong", q="H-01")[0]["status"], "待复核")
        self.add("huadong", args, exception="补交例外关闭理由")
        closed = self.items("huadong", q="H-01")[0]
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["closure"]["reason"], "补交例外关闭理由")

    def test_pending_review_metadata_reimport_can_close_with_exception(self):
        args = self.prepare("huadong", HEADER + HIGH_CLOSED, tracker="META")
        self.add("huadong", args)
        self.assertEqual(self.items("huadong", q="H-01")[0]["status"], "待复核")
        changed = self.prepare(
            "huadong",
            HEADER + HIGH_CLOSED.replace("赵甲", "钱甲"),
            tracker="META",
        )
        plan = self.op("huadong", "preview", **changed)
        self.add(
            "huadong",
            changed,
            accept=[row["line"] for row in plan["rows"] if row["action"] == "待核对"],
            exception="补交例外关闭理由",
        )
        closed = self.items("huadong", q="H-01")[0]
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["owner"], "钱甲")
        self.assertEqual(closed["closure"]["reason"], "补交例外关闭理由")

    def test_reopen_keeps_import_closure_in_history(self):
        self.add("huadong", exception="演练项目接受合成差异")
        closed = self.items("huadong", q="H-01")[0]
        operations.record(
            self.service,
            closed
            | dict(
                project="huadong",
                status="修复中",
                actor="测试员",
                note="合成重开",
            ),
        )
        again = self.items("huadong", q="H-01")[0]
        self.assertEqual(again["status"], "修复中")
        self.assertFalse(again.get("closure"))
        self.assertEqual(again["history"][-2]["closure"]["kind"], "例外关闭")
        self.assertEqual(again["history"][-2]["closure"]["reason"], "演练项目接受合成差异")

    def test_update_to_closed_without_evidence_stays_pending_review(self):
        args = self.prepare(self.project, HEADER + OPEN)
        self.add(self.project, args)
        changed = self.prepare(
            self.project,
            HEADER + OPEN.replace("处理中", "已关闭").replace("已定位", "外部声称已关闭"),
        )
        plan = self.op(self.project, "preview", **changed)
        self.add(self.project, changed, accept=[plan["rows"][0]["line"]])
        item = self.items(self.project)[0]
        self.assertEqual(item["status"], "待复核")
        self.assertEqual(self.ledger(self.project)["high"], 1)

    def test_legacy_closed_without_closure_still_blocks_handover(self):
        opened = operations.record(
            self.service,
            dict(
                project=self.project,
                title="合成遗留关闭",
                category="数据问题",
                owner="测试员甲",
                actor="记录员乙",
                status="待处理",
                priority="高",
                note="",
                evidence="合成原始证据",
            ),
        )
        with self.service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            operations.write_ticket(
                db,
                opened["id"],
                opened | dict(status="已关闭", note="外部导入关闭", history=opened["history"]),
                opened["updated"],
            )
        counts = self.ledger(self.project)
        self.assertEqual(counts["high"], 1)
        self.assertEqual(counts["open"], 1)

    def test_team_mode_import_close_needs_reviewer_exception(self):
        team.bootstrap(self.service.root, "管理员甲")
        engineer = team.Principal("e", "实施丁", False, {self.project: "engineer"})
        reviewer = team.Principal("r", "复核丙", False, {self.project: "reviewer"})
        self.add(self.project, person=engineer, exception="实施人员自行关闭")
        self.assertEqual(self.items(self.project)[0]["status"], "待复核")
        self.assertEqual(self.ledger(self.project)["high"], 1)
        other = self.prepare(self.project, HEADER + HIGH_CLOSED.replace("H-01", "H-03"), tracker="UAT")
        self.add(self.project, other, person=reviewer, exception="团队复核接受合成差异")
        closed = self.items(self.project, q="H-03")[0]
        self.assertEqual(closed["status"], "已关闭")
        self.assertEqual(closed["closure"]["kind"], "例外关闭")
        self.assertEqual(closed["closure"]["approver"], "测试员")
