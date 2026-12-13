"""Preserve mixed originals and leave ineligible answers outside the current meeting records."""

from unittest import TestCase
from unittest.mock import patch
from . import team, brief_returns, test_brief_dispatch as d, test_brief_carry as carry

kit = d.kit


class Deferred(TestCase):
    setUp = carry.Carry.setUp
    op = carry.Carry.op
    batch = carry.Carry.batch
    issue = carry.Carry.issue
    start = carry.Carry.start
    prepare = carry.Carry.prepare
    export = carry.Carry.export
    check = carry.Carry.check
    accept = carry.Carry.accept
    advance = carry.Carry.advance
    plan = carry.Carry.plan
    commit = carry.Carry.commit

    def materials(self, only_hold=False):
        ticket = self.issue(self.batch())
        book = d.opened(self.export(ticket))
        if not only_hold:
            d.fill(book, "S001-Q008", kit.reply("已独立确认的自营余额"))
        d.fill(book, "S002-Q007", kit.reply("暂缓内容禁止留存甲"))
        d.fill(book, "S002-Q008", kit.reply("暂缓内容禁止留存乙", status="需补证"))
        book[2]["rows"][1:] = reversed(book[2]["rows"][1:])
        self.raw["sheets"][2]["rows"][5][2] = "新范围要重新核对"
        self.advance()
        self.commit(self.plan())
        return ticket["record"], book

    def split(self, files, hashes):
        return self.op("briefReceive", self.eng, files=files, separate=hashes)

    def receive(self, files, review, **kw):
        return self.accept(
            files,
            review,
            **(
                dict(
                    separate=[review["files"][0]["sha"]], confirmDeferred=True, deferNote="代理贷款待分行反馈"
                )
                | kw
            ),
        )

    def test_default_quarantine_opt_in_receipt_export_and_repetition(self):
        record, book = self.materials()
        files = [kit.file(book)]
        first = self.check(files)
        row = first["files"][0]
        self.assertEqual(first["items"], [])
        self.assertIn("S002", row["error"])
        self.assertNotIn("暂缓内容", str(first))
        self.assertEqual((row["ready"], row["answers"], row["total"]), (1, 3, 4))
        self.assertEqual(
            row["pauses"][0]["lines"], [dict(line=2, label="S002-Q008"), dict(line=3, label="S002-Q007")]
        )
        view = self.split(files, [row["sha"]])
        self.assertNotIn("暂缓内容", str(view))
        self.assertEqual(view["stats"]["deferred"], 2)
        self.assertEqual(view["stats"]["fresh"], 1)
        self.assertEqual(view["stats"]["failed"], 0)
        self.assertEqual(view["items"][0]["sources"][0]["label"], "S001-Q008")
        for kw in (
            dict(confirmDeferred=False),
            dict(deferNote=""),
            dict(deferNote="原件"),
            dict(separate=[]),
        ):
            with self.assertRaises(ValueError):
                self.receive(files, view, **kw)
        result = self.receive(files, view)
        self.assertNotIn("暂缓内容", str(result))
        self.assertNotIn("已独立确认", str(result))
        self.assertEqual(self.op("briefReceipt", id=result["record"]["id"]), result)
        self.assertEqual(result["detail"]["files"][0]["sha"], row["sha"])
        self.assertEqual(self.split(files, [row["sha"]])["stats"]["fresh"], 0)
        params = kit.identity(result)
        with self.op("briefDeferredFile", self.eng, **params).stream as f:
            read = d.opened(f.read())
        self.assertEqual(
            [r[:3] for r in read[1]["rows"][1:]], [["1", "2", "S002-Q008"], ["1", "3", "S002-Q007"]]
        )
        self.assertIn(row["sha"], str(read))
        self.assertIn("代理贷款待分行反馈", str(read))
        self.assertNotIn("暂缓内容", str(read))
        self.assertNotIn("已独立确认", str(read))
        with self.assertRaises(team.Denied):
            self.op("briefDeferredFile", self.reader, **params)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("briefDeferredFile", self.eng, id=params["id"], digest="abc")
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("briefDeferredFile", project=self.q, **params)
        summary = self.op("briefDispatch", id=record["id"])
        self.assertEqual(summary["roles"][d.BUS]["resolved"], 1)
        self.assertEqual(summary["roles"][d.BUS]["unlinked"], 2)
        self.assertEqual(self.op("briefDetail", id=summary["members"][1]["latest"])["packet"]["answers"], {})

    def test_only_held_or_invalid_workbooks_cannot_be_partially_reviewed(self):
        _, book = self.materials(only_hold=True)
        files = [kit.file(book)]
        row = self.check(files)["files"][0]
        self.assertEqual(row["ready"], 0)
        with self.assertRaises(ValueError):
            self.split(files, [row["sha"]])
        d.fill(book, "S001-Q008", kit.reply("独立核对"))
        for cell in [3, 7, 9]:
            old = book[2]["rows"][1][cell]
            book[2]["rows"][1][cell] = ""
            files = [kit.file(book)]
            first = self.check(files)
            self.assertEqual(first["stats"]["failed"], 1)
            self.assertNotIn("ready", first["files"][0])
            with self.assertRaises(ValueError):
                self.split(files, [first["files"][0]["sha"]])
            book[2]["rows"][1][cell] = old
        book[2]["rows"].pop()
        self.assertNotIn("ready", self.check([kit.file(book)])["files"][0])

    def test_changed_original_stop_and_limit(self):
        record, b = self.materials()
        files = [kit.file(b)]
        sha = self.check(files)["files"][0]["sha"]
        for invalid in [["fake"], [sha, sha], [1], None, sha, {}]:
            with self.assertRaises(ValueError):
                self.split(files, invalid)
        preview = self.split(files, [sha])
        d.fill(b, "S002-Q008", kit.reply("暂缓区发生编辑"))
        with self.assertRaises(ValueError):
            self.receive([kit.file(b)], preview)
        with patch.object(brief_returns, "MAX_ROWS", 2):
            with self.assertRaisesRegex(ValueError, "超过"):
                self.split(files, [sha])
        self.op(
            "briefDispatchStop",
            self.eng,
            id=record["id"],
            confirmed=True,
            token=record["digest"],
            reason="变更单暂停回收",
        )
        with self.assertRaises(ValueError):
            self.receive(files, preview)
        self.assertIn("停发", self.check(files)["files"][0]["error"])
        self.assertFalse(self.op("briefReceipts")["items"])

    # Duplicates, corrupt files and alternative claims must remain independent decisions.
    def test_separation_does_not_bypass_conflict_or_file_validation(self):
        _, book = self.materials()
        one = kit.file(book)
        d.fill(book, "S001-Q008", kit.reply("本次结论和初次调查不同"))
        other = kit.file(book)
        book[3]["rows"][1][-1] = "改动核验提示"
        bad = kit.file(book)
        files = [one, one | dict(name="同一文件.xlsx"), other, bad]
        rows = self.check(files)["files"]
        keys = [rows[i]["sha"] for i in (0, 2)]
        review = self.split(files, keys)
        s = review["stats"]
        self.assertEqual(
            [s[k] for k in ("deferred", "copies", "failed", "valid", "conflicts")], [4, 1, 1, 2, 1]
        )
        self.assertEqual({r["status"] for r in review["items"]}, {"多方冲突"})
        self.assertNotIn("暂缓内容", str(review))
        args = dict(separate=keys, confirmDeferred=True, deferNote="两份原件同项核实")
        selected = [dict(id=review["items"][0]["id"])]
        with self.assertRaisesRegex(ValueError, "跳过"):
            self.accept(files, review, selection=selected, **args)
        with self.assertRaisesRegex(ValueError, "取舍"):
            self.accept(files, review, selection=selected, skipErrors=True, **args)
        selected[0]["reason"] = "按最近一次会签记录"
        receipt = self.accept(files, review, selection=selected, skipErrors=True, **args)
        self.assertEqual(receipt["record"]["applied"], 1)
        self.assertEqual(receipt["record"]["failed"], 1)
        self.assertEqual(receipt["record"]["disputed"], 1)
        self.assertEqual(len(receipt["detail"]["items"]), 2)
