"""Integration tests for the project ledger, deployment inventory and curated knowledge.

Only temporary databases, fictional inputs, and local, disposable sandbox artifacts
are used. No external models, SSH sessions or real deployment settings are used.
"""

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from server import knowledge, operations, test_close_support, workbench


class ProjectTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.config = self.root / "fixtures.json"
        stack.enter_context(patch.dict(os.environ, RESOFT_DEPLOY_CONFIG=""))
        stack.enter_context(
            patch.object(workbench.local_model, "_request", side_effect=AssertionError("禁止外部模型"))
        )
        stack.enter_context(
            patch.object(workbench.deploy.subprocess, "run", side_effect=AssertionError("禁止外部进程"))
        )
        self.service = workbench.Workbench(self.root / "state")
        stack.callback(self.service.workers.shutdown, wait=True)
        self.project = self.service.new_project("虚拟示例甲组")["id"]
        self.other = self.service.new_project("虚拟示例乙组")["id"]

    def worker(self, kind, project=None, **payload):
        # Synchronous execution through the same worker transaction as a queued run.
        project = project or self.project
        # These tests explicitly exercise the synthetic case set, even in a new project.
        payload = {f["key"]: f["value"] for f in workbench.templates()[kind]} | payload
        keys = self.service.submit(
            dict(project=project, jobs=[dict(kind=kind, payload=payload)]), seed_time=1797000000
        )
        return self.service.task(keys[0], project)

    def page(self, **kwargs):
        return operations.case_list(self.service, {"project": self.project, **kwargs})

    def manual(self, **kwargs):
        return operations.record(
            self.service,
            dict(
                project=self.project,
                title="人工发现的字段差异",
                category="产品问题",
                owner="测试员甲",
                actor="记录员乙",
                status="待处理",
                priority="高",
                due="2026-12-31",
                evidence="独立原始证据",
            )
            | kwargs,
        )

    def publish(self, **kwargs):
        return knowledge.handle(
            self.service,
            dict(
                project=self.project,
                op="publish",
                confirmed=True,
                title="明细匹配实践",
                kind="解决方案",
                area="报表比对",
                context="按批次比较余额",
                solution="按组合主键对齐记录",
                acceptance="核对差异清单与历史记录",
                status="已发布",
            )
            | kwargs,
        )


class OperationsTests(ProjectTests):
    def test_unknown_projects_do_not_produce_apparently_empty_reports(self):
        with self.assertRaisesRegex(ValueError, "项目不存在"):
            self.page(project="missing")
        for method in (operations.overview, operations.cases):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "项目不存在"):
                method(self.service, "missing")

    def test_non_integer_edit_versions_are_not_valid(self):
        original = self.manual()
        for value in (True, 1.0, "1", None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "更新"):
                operations.record(self.service, original | dict(project=self.project, version=value))

    def test_worker_captures_each_record_and_rule_and_supports_paging(self):
        data = "account_id,balance\n" + "\n".join(f"R{i:04},-1" for i in range(1, 32))
        rules = (
            "id,field,check,arg,message,severity\nA,balance,nonnegative,,金额不应为负,高\n"
            "B,balance,range,0|10,金额范围,中"
        )
        task = self.worker("test", data=data, rules=rules)
        self.assertEqual(task["status"], "waiting")
        self.assertEqual(task["issues"], 31)
        self.assertNotIn("_findingData", task["result"])
        pages = [self.page(page=i, task=task["id"]) for i in range(1, 5)]
        self.assertEqual([len(item["items"]) for item in pages], [25, 25, 12, 0])
        self.assertTrue(all(item["total"] == 62 for item in pages))
        items = [row for page in pages for row in page["items"]]
        self.assertEqual(len({item["id"] for item in items}), 62)
        self.assertTrue(all(item["owner"] == "待分派" and item["category"] == "数据问题" for item in items))
        self.assertEqual(self.page(project=self.other)["total"], 0)
        self.assertEqual(self.page(q="r0031", status="待处理", category="数据问题")["total"], 2)
        self.assertEqual(self.page(category="产品问题")["total"], 0)
        self.assertEqual(self.page(task="missing")["total"], 0)
        overview = operations.overview(self.service, self.project)
        self.assertEqual(overview["caseStats"], dict(total=62, closed=0, high=31, product=0))
        self.assertEqual(len(overview["cases"]), 50)
        self.assertEqual(len(operations.cases(self.service, self.project)), 62)
        for page in (0, True, "1", -1, 10000001):
            with self.subTest(page=page), self.assertRaises(ValueError):
                self.page(page=page)
        self.service.review(task["id"], self.project)
        self.assertEqual(self.page(status="待处理")["total"], 62)

    def test_automatic_capture_and_backfill_are_idempotent(self):
        task = self.worker("cause")
        case = self.page(task=task["id"])["items"][0]
        edited = operations.record(
            self.service, case | dict(project=self.project, status="修复中", owner="测试员", actor="分派员")
        )
        with self.service.db() as db:
            operations.capture(db, self.project, task["id"], "cause", task["result"], task["created"])
            operations.backfill(db)
        self.assertEqual(self.page()["total"], 7)
        self.assertIn(edited, self.page()["items"])
        with self.service.db() as db:
            db.execute("DELETE FROM indexed_tasks WHERE id=?", (task["id"],))
            db.execute("DELETE FROM cases WHERE id=?", (task["id"] + "-0",))
            operations.backfill(db)
            operations.backfill(db)
        self.assertEqual(self.page()["total"], 7)
        self.assertIn(edited, self.page()["items"])

    def test_etl_failure_cells_and_successful_checks(self):
        mapping = dict(
            format="mapping-v1",
            scope="虚构合成数据",
            rows=[
                dict(
                    sheet="映射",
                    rowNo=7,
                    targetTable="T_DEMO",
                    targetField="name",
                    targetType="CHAR(1)",
                    rule="常量:TEST",
                    sourceTable="",
                    sourceField="",
                    key="N",
                )
            ],
        )
        task = self.worker("etl", mapping=json.dumps(mapping), count="3")
        self.assertEqual(task["status"], "waiting", task["summary"])
        self.assertEqual(self.page(task=task["id"], category="实施问题")["total"], 3)
        self.assertNotIn("_findingData", task["result"])
        good = self.worker("test", data="id\n1", rules="id,field,check,arg,message\nA,id,unique,,唯一")
        self.assertEqual(good["status"], "done")
        self.assertEqual(self.page(task=good["id"])["total"], 0)

    def test_immutable_evidence_project_references_and_closure(self):
        task = self.worker("compare")
        other_task = self.worker("test", project=self.other)
        case = self.manual(task=task["id"])
        self.assertEqual(case["version"], 1)
        self.assertEqual(len(case["history"]), 1)
        initial = case | {"project": self.project}
        for changes in [
            dict(project=self.other, task=""),
            dict(evidence="更改原始内容"),
            dict(task=""),
            dict(retest=other_task["id"]),
            dict(retest="missing"),
            dict(version=2),
            dict(status="已关闭", note=""),
            dict(status="无效状态"),
            dict(category="未知"),
            dict(priority="严重"),
            dict(actor=""),
            dict(owner=""),
            dict(due="2026-02-29"),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                operations.record(self.service, initial | changes)
        for bad in [dict(project="missing"), dict(task=other_task["id"]), dict(task="missing")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.manual(**bad)
        retest = self.worker(
            "compare", data="code,balance\n01,1", history="code,balance\n01,1.00", dimensions="code"
        )
        test_close_support.enable_team(self.service)
        closed = operations.record(
            self.service,
            initial | dict(status="已关闭", note="复测通过", retest=retest["id"], actor="复核丙"),
        )
        self.assertEqual(closed["version"], 2)
        self.assertEqual([x["status"] for x in closed["history"]], ["待处理", "已关闭"])
        self.assertEqual(closed["evidence"], case["evidence"])
        self.assertEqual(self.page(status="已关闭")["items"], [closed])
        stats = operations.overview(self.service, self.project)["caseStats"]
        self.assertEqual((stats["closed"], stats["product"]), (1, 1))
        with self.assertRaises(ValueError):
            operations.record(self.service, initial)

    def test_concurrent_edits_have_one_winner(self):
        submitted = self.manual() | {"project": self.project}
        barrier = threading.Barrier(2, timeout=5)

        def edit(actor):
            barrier.wait()
            try:
                operations.record(self.service, submitted | dict(actor=actor, note="复核中"))
            except ValueError as exc:
                self.assertIn("更新", str(exc))
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(edit, ["经办甲", "经办乙"])), 1)
        self.assertEqual(self.page()["items"][0]["version"], 2)

    def test_inventory_scopes_aliases_and_hides_connection_details(self):
        config = {
            "targets": {
                "demo": {
                    "project": self.project,
                    "user": "fictional-user",
                    "host": "demo.invalid",
                    "artifacts": {"1.2.3": {"file": "/fictional/path"}},
                },
                "other": {"project": self.other, "artifacts": {"9.9.9": {}}},
            }
        }
        self.config.write_text(json.dumps(config), encoding="utf-8")
        self.config.chmod(0o600)
        with patch.dict(os.environ, RESOFT_DEPLOY_CONFIG=str(self.config)):
            inventory = operations.inventory(self.service, self.project)
            self.assertEqual(inventory["remote"], [dict(alias="demo", requireProof=True, versions=["1.2.3"])])
            self.assertNotIn("fictional", json.dumps(inventory))
            self.assertNotIn("demo.invalid", json.dumps(inventory))
            with self.assertRaisesRegex(ValueError, "项目不存在"):
                operations.inventory(self.service, "missing")
            self.config.write_text("{}", encoding="utf-8")
            self.assertTrue(operations.inventory(self.service, self.project)["error"])
        for version in ("1.0.0", "1.0.1"):
            self.assertEqual(self.worker("deploy", version=version)["status"], "done")
        local = operations.inventory(self.service, self.project)["local"]
        self.assertEqual(local, dict(current="1.0.1", previous="1.0.0", error=""))
        self.assertEqual(operations.inventory(self.service, self.other)["local"]["current"], "")
        (self.root / "state" / self.project / "sandbox-app" / "active.json").write_text("{", encoding="utf-8")
        self.assertTrue(operations.inventory(self.service, self.project)["local"]["error"])


class KnowledgeTests(ProjectTests):
    def test_reject_malformed_published_rules_and_non_integer_versions(self):
        header = "id,field,check,arg,message\n"
        for bad in (
            "R,a,execute,raw,未知",
            "R,a,range,1|0,错误区间",
            "R,,unique,,空字段",
            "R,a,sum,a|b,自引用",
            "R,a,unique,,重复\nR,b,required,,重复",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.publish(kind="测试规则", rules=header + bad)
        valid = self.publish(
            kind="测试规则", rules=header + "U,id,unique_with,batch|org,唯一\nS,total,sum,a|b,分项合计"
        )[0]
        for version in (True, 1.0, "1", None):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "更新"):
                knowledge.handle(
                    self.service, dict(project=self.other, op="adopt", id=valid["id"], version=version)
                )

    def test_share_only_curated_fields_and_pin_adoption(self):
        task = self.worker("test")
        case = self.manual(task=task["id"], evidence="仅项目内部可见的原始材料")
        item = self.publish(task=task["id"], ticket=case["id"])[0]
        self.assertTrue(item["own"])
        self.assertEqual(item["task"], task["id"])
        recipient = knowledge.handle(self.service, dict(project=self.other))[0]
        self.assertFalse(recipient["own"])
        self.assertNotIn("task", recipient)
        self.assertNotIn("ticket", recipient)
        self.assertNotIn("原始材料", json.dumps(recipient, ensure_ascii=False))
        self.assertNotIn(self.project, json.dumps(recipient))
        adopt = dict(project=self.other, op="adopt", id=item["id"], version=1)
        adopted = knowledge.handle(self.service, adopt)[0]
        self.assertEqual((adopted["adopted"], adopted["uses"]), (1, 1))
        self.assertEqual(knowledge.handle(self.service, adopt)[0]["uses"], 1)
        with self.assertRaisesRegex(ValueError, "仅来源项目"):
            self.publish(project=self.other, id=item["id"], version=1)
        updated = self.publish(id=item["id"], version=1, title="第二版实践", solution="加入报告日维度")[0]
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["history"][0]["title"], item["title"])
        self.assertEqual(updated["ticket"], case["id"])
        shown = knowledge.handle(self.service, dict(project=self.other))[0]
        self.assertEqual((shown["adopted"], shown["version"]), (1, 2))
        self.assertEqual(shown["snapshot"]["solution"], item["solution"])
        with self.assertRaisesRegex(ValueError, "更新"):
            knowledge.handle(self.service, adopt)
        refreshed = knowledge.handle(self.service, adopt | {"version": 2})[0]
        self.assertEqual(refreshed["snapshot"]["solution"], updated["solution"])
        self.assertEqual((refreshed["adopted"], refreshed["uses"]), (2, 1))

    def test_publication_requires_sanitization_and_valid_scope(self):
        foreign = self.manual(project=self.other)
        foreign_task = self.worker("detail", project=self.other)
        for bad in [
            dict(project="missing"),
            dict(confirmed=False),
            dict(confirmed=1),
            dict(context=""),
            dict(acceptance=""),
            dict(kind="备注"),
            dict(status="待验收"),
            dict(ticket=foreign["id"]),
            dict(task=foreign_task["id"]),
            dict(solution="虚拟示例乙组"),
            dict(context="号码 00000000000"),
            dict(solution="service@example.invalid"),
            dict(acceptance="地址 192.0.2.1"),
            dict(acceptance="密码=示意"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.publish(**bad)
        self.assertEqual(knowledge.handle(self.service, dict(project=self.project)), [])

    def test_product_lifecycle_and_rule_pack_headers(self):
        product = self.publish(kind="产品需求", status="待评估", rules="不应保存此字段")[0]
        self.assertFalse(product["rules"])
        queued = self.publish(
            kind="产品需求", status="已排期", release="1.2.3", id=product["id"], version=product["version"]
        )[0]
        self.assertEqual(queued["history"][0]["status"], "待评估")
        with self.assertRaisesRegex(ValueError, "类别"):
            self.publish(id=product["id"], version=2)
        with self.assertRaises(ValueError):
            self.publish(kind="测试规则", rules="id,field\nX,id")
        rules = "id,field,check,arg,message\nEX-1,amount,nonnegative,,金额不得小于零"
        items = self.publish(kind="测试规则", rules=rules)
        pack = next(row for row in items if row["kind"] == "测试规则")
        self.assertEqual(pack["rules"], rules)
        self.assertEqual(len(items), 2)
