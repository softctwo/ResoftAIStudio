import base64
import tempfile
import time
import unittest
from unittest.mock import patch

from . import (
    access,
    blueprint,
    local_model,
    mapping_excel,
    mapping_store,
    operations,
    policy_diff,
    requirements,
    team,
    workbench,
)
from .test_notice_pages import digest, notice

OLD = """第一条 账户编号不能为空。
第二条 贷款余额以人民币元为单位，保留两位小数。
第三条 各机构按月报送贷款明细。
第四条 按机构汇总核验。
第五条 既往批次另附确认函。"""
NEW = """第一条 账户编号不能为空。
第二条 贷款余额以人民币万元为单位，保留四位小数。
第三条 各机构按季报送贷款明细。
第五条 按机构汇总核验。
第六条 合同号必须跨表唯一。"""


class Revisions(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.s = workbench.Workbench(home.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("修订演练")["id"]
        self.q = self.s.new_project("实施乙组")["id"]
        self.a = self.add(OLD)
        self.b = self.add(NEW)

    def add(self, text, p=None):
        p = p or self.p
        job = dict(
            kind="policy",
            payload=dict(document=text, mapping="", dictionary=""),
            pdfSource=(
                notice(text.split("\n", 1)) if "\n" in text else notice([text])
            )
            | dict(sha=digest("synthetic-pdf-" + text)),
        )
        self.s.submit(dict(project=p, title="演练说明", jobs=[job]), seed_time=int(time.time()))
        return requirements.handle(self.s, dict(project=p, op="index"))["items"][0]["id"]

    def call(self, op="delta", who=None, **extra):
        data = (
            dict(op=op, actor="外来署名", project=self.p, baseline=self.a, asset=self.b, confirmed=True)
            | extra
        )
        access.guard(self.s, who, "/api/requirements", data)
        return requirements.handle(self.s, data, who)

    def edit(self, board, action, *entries, **kw):
        return self.call(
            "deltaSave",
            **(
                dict(
                    token=board["token"],
                    ids=[r["key"] for r in entries],
                    action=action,
                    owner="业务甲",
                    priority="高",
                    category="产品问题",
                    due="2027-01-02",
                    note="按项目口径复核后跟进",
                )
                | kw
            ),
        )

    def sheet(self, board):
        raw = self.call("deltaExport", token=board["token"]).stream.read()
        return mapping_excel.read_workbook("delta.xlsx", base64.b64encode(raw).decode())["sheets"]

    def test_scoped_comparison_exact_changes_renumbered_missing_and_excel(self):
        board = self.call()
        self.assertEqual(board["stats"]["total"], 6)
        self.assertEqual(
            [r["kind"] for r in board["items"]],
            ["未改文", "修订", "修订", "条号变化", "仅当前版", "仅对照版"],
        )
        first, second = board["items"][1:3]
        self.assertEqual({s["label"] for s in first["signals"]}, {"金额与单位", "数值与精度"})
        self.assertIn("频率与期限", [s["label"] for s in second["signals"]])
        self.assertEqual(board["rows"][first["after"][0]]["pdf"]["number"], 4)
        self.assertEqual("".join(v for v, change in first["spans"][0]), OLD.splitlines()[1])
        self.assertIn("万", "".join(v for v, change in first["spans"][1] if change))
        tabs = self.sheet(board)
        self.assertEqual(len(tabs), 7)
        self.assertEqual(len(tabs[2]["rows"]), 11)
        self.assertEqual(len(tabs[3]["rows"]), 5)
        for params in (
            dict(asset=self.a),
            dict(baseline=self.b, asset=self.a),
            dict(asset=self.add(NEW, self.q)),
        ):
            with self.assertRaises(ValueError):
                self.call(**params)
        with self.assertRaises(ValueError):
            self.call("deltaExport", token=board["token"], confirmed=False)

    def test_ai_only_receives_counts_and_returns_curated_advice(self):
        board = self.call()
        with (
            patch.object(local_model, "_generate", return_value={"priority": "频率与期限"}) as generate,
            patch.object(local_model, "status", return_value={"model": "本地演练"}),
        ):
            result = self.call("deltaAdvice", token=board["token"], model=True)
            self.assertEqual(result["actions"][0]["label"], "频率与期限")
            self.assertNotIn("贷款余额", str(generate.call_args))
            self.assertNotIn(self.p, str(generate.call_args))
            self.assertIn("本地演练", result["mode"])

    def test_roles_and_optimistic_write_with_live_ticket_and_closed_reopen(self):
        before = self.call()
        item = before["items"][1]
        user = team.Principal("u", "实施甲", False, {self.p: "engineer"})
        reader = team.Principal("r", "查看者", False, {self.p: "reader"})
        with self.assertRaises(team.Denied):
            self.edit(before, "登记问题", item, who=reader)
        with self.assertRaises(team.Denied):
            self.call("deltaExport", token=before["token"], who=reader)
        result = self.edit(before, "登记问题", item, who=user)
        self.assertEqual(len(result["tickets"]), 1)
        self.assertFalse(operations.cases(self.s, self.q))
        ticket = operations.cases(self.s, self.p)[0]
        ref = operations.case_list(self.s, dict(project=self.p, channel="policy"))["items"][0]["policyRef"]
        self.assertEqual((ref["baseline"], ref["current"], ref["group"]), (self.a, self.b, item["key"]))
        self.assertEqual(ticket["actor"], user.name)
        self.assertIn("第 4 页", ticket["evidence"])
        self.assertIn("四位", ticket["evidence"])
        current = self.call()
        self.assertEqual(current["items"][1]["status"], "问题跟进")
        with self.assertRaisesRegex(ValueError, "重新比对"):
            self.edit(before, "登记问题", item)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.edit(current, "登记问题", current["items"][2], item)
        self.assertEqual(len(operations.cases(self.s, self.p)), 1)
        self.assertEqual(self.call()["version"], 1)
        for status, expected in (("已关闭", "问题已关"), ("修复中", "问题跟进")):
            with self.s.db() as db:
                operations.write_ticket(db, ticket["id"], ticket | dict(status=status), int(time.time()))
            self.assertEqual(self.call()["items"][1]["status"], expected)
        self.assertEqual(self.call("matrix", asset=self.b)["summary"]["pending"], 5)

    def test_align_split_and_unpair_without_losing_items_or_history(self):
        board = self.call()
        self.edit(board, "合并配对", *board["items"][-2:])
        paired = self.call()
        self.assertEqual(paired["stats"]["total"], 5)
        r = paired["items"][-1]
        self.assertEqual(r["method"], "人工核对")
        self.edit(paired, "拆开配对", r)
        second = self.call()
        self.assertEqual(second["stats"]["total"], 6)
        self.edit(second, "合并配对", second["items"][2], second["items"][-2])
        split = self.call()
        self.assertEqual(split["items"][2]["kind"], "拆分")
        self.assertEqual(len(split["items"][2]["after"]), 2)
        self.assertEqual(len({k for r in split["items"] for k in r["before"] + r["after"]}), 10)
        self.assertEqual(len(split["history"]), 5)
        self.edit(split, "无需调整", split["items"][2])
        current = self.call()
        with self.assertRaisesRegex(ValueError, "配对"):
            self.edit(current, "拆开配对", split["items"][2])
        self.edit(current, "撤回说明", current["items"][2])
        self.assertEqual(self.call()["items"][2]["status"], "待研判")

    def test_bound_fields_and_evidence_change_requires_reassessment(self):
        book = dict(name="测试.xlsx", sheets=blueprint.sample())
        mapping_store.save(self.s, self.p, book, 0, "初版")
        suggested = self.call()["items"][1]["candidates"]
        self.assertTrue(
            any(x["target"].lower() == "rpt_g01.balance" and x["term"] == "余额" for x in suggested)
        )
        r = self.call("matrix", asset=self.a)["items"][1]
        form = self.call("detail", id=r["id"])
        chosen = self.call("mappings", id=r["id"], q="balance")["items"][0]
        details = form["details"] | dict(fields=[chosen])
        self.call("save", id=r["id"], version=form["version"], details=details)
        board = self.call()
        self.assertEqual(board["stats"]["fields"], 1)
        self.assertEqual(len(self.sheet(board)[4]["rows"]), 2)
        self.edit(board, "无需调整", board["items"][1])
        before = self.call()
        self.assertEqual(before["items"][1]["status"], "已说明")
        form = self.call("detail", id=r["id"])
        self.call("save", id=r["id"], version=form["version"], details=details | dict(owner="新责任人"))
        updated = self.call()
        self.assertEqual(updated["items"][1]["status"], "需重核")
        self.edit(updated, "重新确认", updated["items"][1])
        self.assertEqual(self.call()["items"][1]["status"], "已说明")

    def test_very_similar_sentences_need_text_and_unique_article_numbers(self):
        def make(unit):
            return [
                dict(
                    id=f"{unit}{i}",
                    ordinal=i,
                    article=f"第{i}条",
                    text=f"第{i}条 核算口径为人民币{unit}，分支机构应按月上报本项贷款明细，并核验记录。",
                )
                for i in range(100)
            ]

        result = policy_diff.align(make("元"), make("万元"))
        self.assertEqual(len(result), 100)
        self.assertTrue(
            all(x["method"] == "同条号与正文" and x["before"][0] == x["after"][0][1:] for x in result)
        )
        a, b = make("元")[0], make("万元")[0]
        b["text"] = "第0条 其他事项另行明确。"
        self.assertEqual(len(policy_diff.align([a], [b])), 2)

    def test_duplicate_clauses_never_silently_map_and_long_highlight_is_lossless(self):
        def rows(prefix):
            return [
                dict(id=f"{prefix}{i}", ordinal=i, article="第三条", text="如账务不符应予核对。")
                for i in [1, 2]
            ]

        res = policy_diff.align(rows("a"), rows("b"))
        self.assertEqual(len(res), 4)
        self.assertTrue(all(r["method"] == "未配对" and len(r["options"]) == 2 for r in res))
        for a, b in (("A" * 5000, "A" * 4999 + "b"), ("a" * 10000, "a" * 9999)):
            x, y = policy_diff.highlights(a, b)
            self.assertEqual("".join(z[0] for z in x), a)
            self.assertEqual("".join(z[0] for z in y), b)
