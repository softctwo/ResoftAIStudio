"""Governance orders: no closure on transfer, skipped keys, missing evidence or self-approval."""

from __future__ import annotations
from pathlib import Path
import unittest

from . import team, test_quality as testdata

SOURCE = "id,amt,机构号\n001,x,01\n002,bad,1\n003,0,2\n"
CLEAN = "id,机构号,amt\n003,2,0\n002,1,9\n001,01,1.2\n"
FEEDBACK = dict(
    cause="源数据问题",
    analysis="分行核实源系统金额单位不一致",
    measure="按核准口径补齐源值",
    reference="FIX-2026-01",
)
DUE = "2026-01-31"


class Governance(unittest.TestCase):
    setUp = testdata.Quality.setUp
    start = testdata.Quality.start
    prepare = testdata.Quality.prepare
    finish = testdata.Quality.finish
    call = testdata.Quality.call
    source = testdata.Quality.source
    close = testdata.Quality.close

    def sync(self, run, dim="机构号", member=None):
        p = self.call("govPreview", member, id=run["id"], dimension=dim)
        return self.call("govSync", member, id=run["id"], dimension=dim, confirmed=True, digest=p["digest"])

    def dispatch(self, r, items, **opts):
        data = dict(
            id=r["id"],
            versions={t["code"]: t["version"] for t in items},
            confirmed=True,
            owner="数据组甲",
            due=DUE,
        )
        return self.call("govAssign", **(data | opts))

    def task(self, run, item):
        return self.call("govDetail", id=run["id"], code=item["code"])

    def reply(self, run, item, member=None):
        return self.call(
            "govReply",
            member,
            id=run["id"],
            code=item["code"],
            version=item["version"],
            confirmed=True,
            **FEEDBACK,
        )

    def sign(self, r, item, member=None, **opts):
        result = self.task(r, item)
        data = dict(
            id=r["id"],
            code=item["code"],
            version=result["item"]["version"],
            confirmed=True,
            note="按原合同逐项复核",
            decision="核验",
            digest=result["proof"]["digest"],
        )
        return self.call("govReview", member, **(data | opts))

    def open(self, raw=SOURCE, plan=None):
        r = self.start(raw, plan)
        board = self.sync(r)
        self.dispatch(r, board["rows"])
        return r, [self.task(r, row)["item"] for row in board["rows"]]

    def test_exact_units_audit_permission_and_recurrence(self):
        first, tasks = self.open()
        self.assertEqual([t["unit"] for t in tasks], ["01", "1"])
        self.assertEqual(len({t["ticket"] for t in tasks}), 1)
        self.assertEqual(self.call("govList", id=first["id"])["counts"]["overdue"], 2)
        item = tasks[0]
        rows = self.call("govRows", id=first["id"], code=item["code"])
        self.assertEqual([v["line"] for v in rows["items"]], [2])
        for task in tasks:
            self.reply(first, task)
        with self.assertRaisesRegex(ValueError, "覆盖|先完成复测"):
            self.sign(first, item)
        clean = self.start(CLEAN, parent=first["id"])
        with self.assertRaisesRegex(ValueError, "同步"):
            self.close(clean)
        board = self.sync(clean)
        self.assertEqual(board["counts"]["待复测"], 2)
        self.assertEqual(board["counts"]["current"], 0)
        with self.assertRaisesRegex(ValueError, "未核验"):
            self.close(clean)
        self.assertEqual(self.task(clean, item)["proof"]["counts"]["passed"], 1)
        with self.assertRaisesRegex(ValueError, "依据已变化"):
            self.sign(clean, item, digest="bad")
        self.assertEqual(self.call("govRows", id=clean["id"], code=item["code"], original=True)["total"], 1)
        for task in tasks:
            self.assertEqual(self.sign(clean, task)["status"], "已核验")
        self.assertEqual(self.close(clean)["changed"], 1)
        reoccurs = self.start(SOURCE, parent=clean["id"])
        fresh = self.sync(reoccurs)
        self.assertEqual(fresh["counts"]["整改中"], 2)
        x = self.task(reoccurs, item)
        self.assertEqual(x["history"][0]["event"], "复发重开")
        self.assertEqual(x["item"]["reference"], "")
        self.assertEqual(x["item"]["owner"], item["owner"])
        self.assertEqual(x["item"]["sequence"], 3)
        self.assertEqual(x["item"]["reopened"], 1)

    def test_moved_failure_and_new_same_unit_stop_review(self):
        a, rows = self.open()
        for t in rows:
            self.reply(a, t)
        b = self.start("id,amt,机构号\n001,err,02\n002,0,1\n003,0,2\n004,err,1", parent=a["id"])
        c = self.sync(b)
        self.assertEqual(c["counts"]["待分派"], 1)
        self.assertEqual(c["counts"]["整改中"], 1)
        self.assertEqual(c["counts"]["待复测"], 1)
        task = self.task(b, rows[0])
        self.assertEqual(task["proof"]["live"], 0)
        self.assertEqual(task["proof"]["counts"]["moved"], 1)
        self.assertEqual(task["proof"]["counts"]["persisting"], 1)
        self.assertFalse(task["proof"]["eligible"])
        with self.assertRaisesRegex(ValueError, "原始键"):
            self.sign(b, rows[0])
        self.assertFalse(self.task(b, rows[1])["proof"]["eligible"])

    def test_unavailable_keys_or_skipped_failures_never_pass(self):
        for current, reason in [
            ("id,amt,机构号\n001,,01", "skipped"),
            ("id,amt,机构号\n002,1,01", "missing"),
            ("id,amt,机构号\n001,1,01\n001,2,01", "missing"),
        ]:
            a, rows = self.open("id,amt,机构号\n001,bad,01", testdata.config(testdata.rule(skipBlank=True)))
            self.reply(a, rows[0])
            b = self.start(current, parent=a["id"])
            self.sync(b)
            proof = self.task(b, rows[0])["proof"]
            self.assertEqual(proof["counts"][reason], 1)
            self.assertFalse(proof["eligible"])
        a, rows = self.open(SOURCE, testdata.config(keys=[]))
        c = self.start(CLEAN, parent=a["id"])
        self.sync(c)
        self.assertEqual(self.task(c, rows[0])["proof"]["counts"]["unknown"], 1)

    def test_run_lock_round_order_and_hash(self):
        first, tasks = self.open()
        r = self.start(CLEAN, parent=first["id"])
        later = self.start(SOURCE, parent=r["id"])
        self.assertEqual(self.call("govList", id=first["id"])["next"], 2)
        with self.assertRaisesRegex(ValueError, "最新一轮"):
            self.task(r, tasks[0])
        with self.assertRaisesRegex(ValueError, "更换"):
            self.sync(later, "")
        middle = self.sync(later)
        self.assertEqual(middle["next"], 3)
        with self.assertRaisesRegex(ValueError, "同步"):
            self.task(later, tasks[0])
        self.assertEqual(self.sync(later)["next"], 0)
        path = Path(self.root) / self.project / "quality" / (first["id"] + ".sqlite3")
        with path.open("ab") as stream:
            stream.write(b"bad")
        with self.assertRaisesRegex(ValueError, "校验值"):
            self.task(later, tasks[0])

    def test_versions_and_access_guards(self):
        r = self.start(SOURCE)
        view = team.Principal("view", "只读", False, {self.project: "reader"})
        editor = team.Principal("eng", "工程师", False, {self.project: "engineer"})
        review = team.Principal("rev", "复核甲", False, {self.project: "reviewer"})
        other = team.Principal("oth", "复核乙", False, {self.project: "reviewer"})
        with self.assertRaises(team.Denied):
            self.sync(r, member=view)
        with self.assertRaises(ValueError):
            self.call("govList", id=r["id"], project=self.other)
        p = self.call("govPreview", id=r["id"], dimension="机构号")
        with self.assertRaisesRegex(ValueError, "变化"):
            self.call("govSync", id=r["id"], dimension="", digest=p["digest"], confirmed=True)
        rows = self.sync(r)["rows"]
        self.dispatch(r, rows[1:])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.dispatch(r, rows)
        self.assertEqual(self.task(r, rows[0])["item"]["status"], "待分派")
        t = self.task(r, rows[1])["item"]
        self.reply(r, t, review)
        done = self.start(CLEAN, parent=r["id"])
        self.sync(done)
        with self.assertRaisesRegex(ValueError, "提交人以外"):
            self.sign(done, t, review)
        with self.assertRaises(team.Denied):
            self.sign(done, t, editor)
        self.assertEqual(self.sign(done, t, other)["reviewer"], other.name)

    def test_sensitive_dimension_and_blank_unit_are_explicit(self):
        r = self.start("id,amt,机构号,电话\n001,x,,13500000000\n002,bad,01,13600000000")
        with self.assertRaisesRegex(ValueError, "个人信息"):
            self.sync(r, "电话")
        with self.assertRaisesRegex(ValueError, "个人信息"):
            self.sync(r, "id")
        self.assertEqual({i["unit"] for i in self.sync(r)["rows"]}, {"", "01"})
        r = self.start("id,amt,机构号\n001,x,12345678901")
        with self.assertRaisesRegex(ValueError, "疑似个人"):
            self.sync(r)
        self.assertEqual(len(self.sync(r, "")["rows"]), 1)

    # A previous remedy is an investigation lead, never an automatically assigned cause.
    def test_related_remedies_and_minimal_model_prompt(self):
        from unittest.mock import patch
        from . import local_model

        a, rows = self.open()
        self.reply(a, rows[0])
        b = self.start(CLEAN, parent=a["id"])
        self.sync(b)
        self.sign(b, rows[0])
        c, items = self.open("id,amt,机构号\nsensitive,x,机构甲\n")
        item = items[0]
        detail = self.task(c, item)
        self.assertEqual(detail["item"]["cause"], "")
        self.assertEqual([x["reference"] for x in detail["advice"]["similar"]], [FEEDBACK["reference"]])
        data = dict(id=c["id"], code=item["code"], version=item["version"], model=True)
        with (
            patch.object(local_model, "_generate", return_value={"first": "2"}) as gen,
            patch.object(local_model, "status", return_value={"model": "local"}),
        ):
            result = self.call("govAdvise", **data)
            prompt = str(gen.call_args)
            for raw in [
                "机构甲",
                "sensitive",
                "amt",
                "FIX-2026",
                "信贷日终",
                "A01",
                "数据组甲",
                "源数据问题",
            ]:
                self.assertNotIn(raw, prompt)
            self.assertEqual(result["steps"][0]["title"], "沿映射反查取值")
        with patch.object(local_model, "_generate", return_value={"first": "任意文字"}):
            self.assertIn("未给出", self.call("govAdvise", **data)["mode"])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.call("govAdvise", **(data | dict(version=1)))
        self.start(SOURCE, parent=b["id"])
        self.assertFalse(self.task(c, item)["advice"]["similar"])

    # Closing a ticket manually cannot convert an unreviewed data set to accepted evidence.
    def test_delivery_trace_and_independent_retester(self):
        from . import dossier_sources, operations

        first, items = self.open("id,amt,机构号\n001,x,01")
        task = items[0]
        tester = team.Principal("exec", "执行人", False, {self.project: "owner"})
        author = team.Principal("u", "经办人", False, {self.project: "engineer"})
        reviewer = team.Principal("check", "签收人", False, {self.project: "reviewer"})
        self.reply(first, task, author)
        clean = self.start("id,amt,机构号\n001,9,01", parent=first["id"], member=tester)

        def card():
            key = "test:" + first["family"]
            with self.service.db() as db:
                return dossier_sources.inventory(db, self.project, [key])[key]

        self.assertIn("分组整改未与本轮测试同步", card()["blocks"])
        self.sync(clean)
        ticket = operations.cases(self.service, self.project)[0]
        operations.record(
            self.service, ticket | dict(project=self.project, status="已关闭", note="已按人工流程处置")
        )
        pending = card()
        self.assertIn("分组整改仍有 1 组未核验", pending["blocks"])
        self.assertEqual(self.call("detail", id=clean["id"])["govern"]["pending"], 1)
        with self.assertRaisesRegex(ValueError, "复测执行人以外"):
            self.sign(clean, task, tester)
        self.sign(clean, task, reviewer)
        done = card()
        self.assertIn("整改 1/1 组已核验", done["summary"])
        self.assertEqual(done["blocks"], [])
        self.assertNotEqual(done["digest"], pending["digest"])

    def test_invalid_projection_and_return_then_amend(self):
        a, rows = self.open()
        t = rows[0]
        self.reply(a, t)
        sent = self.task(a, t)["item"]
        with self.assertRaisesRegex(ValueError, "复核意见"):
            self.sign(a, t, decision="退回", note="")
        returned = self.sign(a, t, decision="退回", note="请提供单号")
        self.assertEqual(returned["status"], "整改中")
        self.assertFalse(returned["submitted"])
        with self.assertRaisesRegex(ValueError, "变化"):
            self.reply(a, sent)
        self.reply(a, returned)
        self.assertEqual(self.task(a, t)["history"][1]["note"], "请提供单号")
        p = self.start("id,amt,机构号\n101,x,1\n102,y,2")
        confirm = self.call("govPreview", id=p["id"], dimension="机构号")
        with self.assertRaisesRegex(ValueError, "确认"):
            self.call(
                "govSync", id=p["id"], dimension="机构号", confirmed=True, digest=confirm["digest"][:-1]
            )
        self.assertIsNone(self.call("govList", id=p["id"])["board"])
