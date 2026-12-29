"""One policy, reusable analysis, field proofs, sign-off history and independent team review."""

import base64
from copy import deepcopy
import tempfile
import unittest
import time

from . import blueprint, mapping_excel, mapping_store, report, requirements, workbench, worklist, operations


class RegisterTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.s = workbench.Workbench(d.name)
        self.addCleanup(self.s.workers.shutdown)
        self.project = "huadong"
        self.other = self.s.new_project("第二实施组")["id"]
        self.doc = self.op("index")["items"][0]
        self.rows = self.op("matrix", asset=self.doc["id"])["items"]

    def op(self, op, **body):
        return requirements.handle(
            self.s, dict(op=op, project=self.project, actor="顾问甲", confirmed=True) | body
        )

    def task(self, kind):
        return next(t for t in self.s.tasks(self.project) if t["kind"] == kind)

    def entry(self, i):
        return self.op("detail", id=self.rows[i]["id"])

    def direct(self, current, op, **body):
        return self.op(op, id=current["id"], version=current["version"], **body)

    def book(self):
        self.data = dict(name="内部工作簿.xlsx", sheets=blueprint.sample())
        mapping_store.save(self.s, self.project, self.data, 0, "初版")

    def prepare(self, index=2):
        self.s.submit(
            dict(
                project=self.project,
                title="账户编号复测",
                jobs=[
                    dict(
                        kind="test",
                        payload=dict(
                            data="account_id,org_code\n001,A\n002,B",
                            rules="id,field,check,arg,message\nR1,account_id,required,,账户必填",
                        ),
                    )
                ],
            ),
            seed_time=int(time.time()),
        )
        entry = self.entry(index)
        fields = self.op("mappings", id=entry["id"], q="account_id")
        account = next(r for r in fields["items"] if r["scene"] == "S03")
        self.assertTrue(account["why"])
        details = entry["details"] | dict(
            owner="数据甲",
            due="2027-02-01",
            category="字段与取数",
            criteria="账户编号不能为空",
            conclusion="核实样例中标识均已填写，须独立确认测试覆盖",
            fields=[account],
            evidence=[dict(kind="task", id=self.task("test")["id"])],
        )
        return details

    def test_deduplicate_and_preserve_decisions_and_index(self):
        self.assertEqual(self.doc["total"], 6)
        self.assertEqual(self.doc["analyses"], 2)
        self.assertEqual(len(self.rows), 6)
        x = self.entry(0)
        arg = dict(id=x["id"], version=1)
        self.op("assign", owner="实施乙", due="2020-01-01", items=[arg], asset=self.doc["id"])
        old = self.task("policy")
        self.s.submit(
            dict(
                project=self.project,
                jobs=[dict(kind="policy", payload=self.s.task(old["id"], self.project)["payload"])],
            ),
            seed_time=int(time.time()),
        )
        self.assertEqual(self.op("index")["items"][0]["analyses"], 3)
        self.assertEqual(self.entry(0)["owner"], "实施乙")
        self.assertTrue(self.entry(0)["late"])
        self.assertEqual(self.op("snapshot", **arg)["details"]["owner"], "")
        self.assertEqual(len(self.entry(0)["history"]), 2)
        self.assertEqual(self.op("index", task=old["id"])["selected"], self.doc["id"])
        self.assertFalse(self.op("index", project=self.other)["items"])
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("detail", id=x["id"], project=self.other)
        results = worklist.handle(self.s, dict(project=self.project, q="实施乙", op="search"))["items"]
        self.assertEqual(results[0]["kind"], "requirement")
        self.assertEqual(results[0]["term"], self.doc["id"])
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.op(
                "assign",
                owner="甲",
                asset=self.doc["id"],
                items=[dict(id=self.entry(1)["id"], version=1), arg],
            )
        self.assertEqual(self.entry(1)["version"], 1)

    def test_check_and_versioned_decisions(self):
        self.book()
        target = self.entry(2)
        details = self.prepare()
        for change in [
            dict(owner=""),
            dict(due=""),
            dict(criteria=""),
            dict(conclusion=""),
            dict(fields=[]),
            dict(evidence=[]),
        ]:
            with self.subTest(change=change):
                test = self.direct(target, "check", details=details | change)
                self.assertTrue(test["problems"])
                with self.assertRaises(ValueError):
                    self.direct(target, "submit", details=details | change)
        self.assertEqual(self.direct(target, "check", details=details)["problems"], [])
        generated = details | dict(evidence=[dict(kind="task", id=self.task("etl")["id"])])
        blocked = self.direct(target, "check", details=generated)["problems"]
        self.assertIn("合成或造数结果仅可作补充，请关联实际范围的核对、测试或联调成果", blocked)
        with self.assertRaises(ValueError):
            self.direct(target, "submit", details=generated)
        mixed = details | dict(
            evidence=details["evidence"] + [dict(kind="task", id=self.task("etl")["id"])]
        )
        self.assertEqual(self.direct(target, "check", details=mixed)["problems"], [])
        v = self.direct(target, "save", details=details)
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.direct(target, "save", details=details)
        sub = self.direct(v, "submit", details=details)
        with self.assertRaisesRegex(ValueError, "不能编辑"):
            self.direct(sub, "save", details=details)
        back = self.direct(sub, "return", actor="负责人", note="复核口径")
        self.assertEqual(back["state"], "已退回")
        self.direct(back, "submit", details=details)
        approved = self.direct(self.entry(2), "review", actor="负责人", note="已核对字段和数据范围")
        self.assertEqual(approved["state"], "已验收")
        self.assertEqual(self.entry(2)["state"], "已验收")
        self.assertTrue(self.entry(2)["closed"])
        self.assertEqual(len(self.entry(2)["history"]), 6)
        locked = self.direct(approved, "snapshot")
        self.assertEqual(locked["details"]["fields"][0]["target"], "RPT_G01.account_id")
        with self.assertRaisesRegex(ValueError, "重开"):
            self.direct(approved, "reopen", note="")
        self.direct(approved, "reopen", note="制度补充说明")
        self.assertEqual(self.entry(2)["state"], "实施中")

    def test_affected_fields_trigger_revalidation_and_unrelated_rows_do_not(self):
        self.book()
        details = self.prepare()
        sub = self.direct(self.entry(2), "submit", details=details)
        decision = self.direct(sub, "review", actor="负责人", note="已核查")
        before = deepcopy(self.data)
        self.data["sheets"][4]["rows"][1][3] = "不相关名称"
        mapping_store.save(self.s, self.project, self.data, 1, "无关变动")
        self.assertEqual(self.entry(2)["state"], "已验收")
        row = details["fields"][0]["row"]
        before["sheets"][3]["rows"][row - 1][5] = "固定值"
        mapping_store.save(self.s, self.project, before, 2, "改变取数逻辑")
        fresh = self.entry(2)
        self.assertEqual(fresh["state"], "待重验")
        self.assertFalse(fresh["closed"])
        self.assertEqual(fresh["recorded"], "已验收")
        self.assertTrue(fresh["details"]["fields"][0]["stale"])
        self.assertFalse(self.direct(decision, "snapshot")["details"]["fields"][0].get("stale"))
        self.assertEqual(self.op("matrix", asset=self.doc["id"])["summary"]["stale"], 1)
        self.assertEqual(self.entry(1)["state"], "待研判")
        ctx = dict(project="虚拟项目", tasks=[], requirements=requirements.report_rows(self.s, self.project))
        result = report.run("delivery", dict(end=requirements.today()), ctx)
        self.assertIn("监管要求", result["content"])
        self.assertNotIn("account_id", result["content"])
        self.assertEqual(result["reportStats"]["acceptedRequirements"], 0)

    def test_no_wrong_type_stale_or_foreign_proof(self):
        self.book()
        details = self.prepare()
        current = self.entry(2)
        with self.assertRaises(ValueError):
            self.direct(current, "save", details=details | dict(fields=details["fields"] * 2))
        with self.assertRaisesRegex(ValueError, "已变更"):
            self.direct(
                current, "save", details=details | dict(fields=[details["fields"][0] | dict(version=99)])
            )
        with self.assertRaisesRegex(ValueError, "跨制度"):
            self.direct(current, "submit", details=details | dict(category="跨制度核对"))
        with self.assertRaisesRegex(ValueError, "提示|复核"):
            self.direct(
                current,
                "submit",
                details=details | dict(evidence=[dict(kind="task", id=self.task("compare")["id"])]),
            )
        other = self.s.submit(
            dict(project=self.other, jobs=[dict(kind="policy", payload=dict(document="第一条 按月核实。"))]),
            seed_time=int(time.time()),
        )[0]
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.direct(current, "save", details=details | dict(evidence=[dict(kind="task", id=other)]))
        with self.assertRaisesRegex(ValueError, "日期"):
            self.direct(current, "save", details=details | dict(due="2026-02-29"))
        with self.assertRaisesRegex(ValueError, "问题未关闭"):
            issue = next(r for r in operations.cases(self.s, self.project) if r["status"] != "已关闭")
            self.direct(
                current,
                "submit",
                details=details | dict(evidence=details["evidence"] + [dict(kind="case", id=issue["id"])]),
            )

    def test_nonapplicable_review_and_internal_excel(self):
        x = self.entry(0)
        details = x["details"] | dict(
            owner="业务复核人",
            due="2026-12-30",
            category="不适用",
            conclusion="标题，无实施动作",
            title="=1+1",
        )
        v = self.direct(x, "submit", details=details)
        self.direct(v, "review", actor="负责人", note="确认为标题")
        summary = self.op("matrix", asset=self.doc["id"])["summary"]
        self.assertEqual((summary["accepted"], summary["excluded"]), (0, 1))
        with self.assertRaisesRegex(ValueError, "导出"):
            self.op("export", asset=self.doc["id"], confirmed=False)
        with self.op("export", asset=self.doc["id"]).stream as stream:
            book = mapping_excel.read_workbook("matrix.xlsx", base64.b64encode(stream.read()).decode())[
                "sheets"
            ]
        self.assertEqual(len(book), 6)
        self.assertEqual(book[1]["rows"][1][3], "'=1+1")
        self.assertEqual(len(book[1]["rows"]), 7)
        self.assertEqual(len(book[-1]["rows"]), 9)

    def test_only_exact_unambiguous_new_clauses_can_reuse_a_plan(self):
        def add(text):
            self.s.submit(
                dict(
                    project=self.project,
                    jobs=[dict(kind="policy", payload=dict(document=text, mapping="", dictionary=""))],
                ),
                seed_time=int(time.time()),
            )
            return self.op("index")["items"][0]["id"]

        common = "第一条 每日完成汇总。"
        duplicate = "第二条 需复核。"
        old = add(common + duplicate + "第三条 期限 30 日。")
        item = self.op("matrix", asset=old)["items"][0]
        fields = self.op("detail", id=item["id"])["details"]
        fields.update(
            category="流程与交付",
            owner="实施组",
            due="2026-12-23",
            criteria="核实汇总清单",
            proof="会议纪要 A01",
            conclusion="已完成",
        )
        approved = self.direct(self.direct(item, "submit", details=fields), "review", actor="负责人", note="核实")
        target = add(common + duplicate + duplicate + "第三条 期限 20 日。")
        params = {"from": old, "asset": target}
        proposal = self.op("suggest", **params)
        self.assertEqual((proposal["ambiguous"], proposal["unmatched"], len(proposal["items"])), (2, 1, 1))
        key = proposal["items"][0]["id"]
        with self.assertRaisesRegex(ValueError, "匹配范围"):
            self.op("reuse", **params, ids=[key], token="expired")
        with self.assertRaisesRegex(ValueError, "可沿用"):
            self.op("reuse", **params, ids=[approved["id"]], token=proposal["token"])
        self.assertEqual(self.op("reuse", **params, ids=[key], token=proposal["token"])["count"], 1)
        result = self.op("detail", id=key)
        self.assertEqual((result["state"], result["owner"], result["due"]), ("实施中", "实施组", ""))
        for f in ("proof", "conclusion", "fields", "evidence"):
            self.assertFalse(result["details"][f])
        self.assertEqual(result["history"][0]["verb"], "沿用方案")
        self.assertFalse(self.op("suggest", **params)["items"])
        with self.assertRaisesRegex(ValueError, "匹配范围"):
            self.op("reuse", **params, ids=[key], token=proposal["token"])

    def test_reopened_issue_requires_new_assessment_even_if_closed_later(self):
        self.book()
        opts = dict(
            project=self.project,
            title="账户编号核对",
            category="数据问题",
            actor="实施代表",
            owner="业务组",
            status="已关闭",
            priority="中",
            note="已核实",
        )
        case = operations.record(self.s, opts)
        details = self.prepare()
        details["evidence"].append(dict(kind="case", id=case["id"]))
        sub = self.direct(self.entry(2), "submit", details=details)
        self.direct(sub, "review", actor="负责人", note="批准")
        self.assertTrue(self.entry(2)["closed"])
        reopened = operations.record(
            self.s, opts | dict(id=case["id"], version=case["version"], status="修复中", note="重现")
        )
        self.assertEqual(self.entry(2)["state"], "待重验")
        operations.record(self.s, opts | dict(id=case["id"], version=reopened["version"]))
        self.assertEqual(self.entry(2)["state"], "待重验")
        self.assertIn("问题记录已有改动", self.entry(2)["problems"][0])
