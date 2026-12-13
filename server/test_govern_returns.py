"""Issued workbook boundaries, immutable facts, partial receipts and concurrent changes."""

from __future__ import annotations
import base64
import io
import unittest
from unittest.mock import patch
import zipfile

from . import mapping_excel as excel, team, test_govern, test_quality, govern_store
from .govern_packets import INPUT, HEADERS

ANSWER = ["源数据问题", "源端小数位错误", "按约定金额精度补齐并回归", "000233", "经办甲"]
INPUT_DATA = "id,amt,机构号\nA-PRIVATE-ID,PRIVATE-VALUE,001\nB,WRONG,002\nC,2,003\n"


def encode(data):
    return base64.b64encode(data).decode("ascii")


def edit(raw, op):
    tabs = excel.read_workbook("result.xlsx", encode(raw))["sheets"]
    op(tabs)
    return encode(excel.write_workbook(tabs))


def filled(raw, count=2, answer=ANSWER):
    def change(tabs):
        rows = tabs[0]["rows"]
        for row in rows[1 : 1 + count]:
            row[5:10] = answer
        rows[1:] = reversed(rows[1:])

    return edit(raw, change)


def xml(raw, old, new):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(out, "w") as dst:
        for page in src.namelist():
            text = src.read(page)
            if page == "xl/worksheets/sheet1.xml":
                assert old in text
                text = text.replace(old, new, 1)
            dst.writestr(page, text)
    return encode(out.getvalue())


class Receipts(unittest.TestCase):
    call = test_govern.Governance.call
    start = test_govern.Governance.start
    source = test_govern.Governance.source
    prepare = test_govern.Governance.prepare
    finish = test_govern.Governance.finish
    task = test_govern.Governance.task
    sync = test_govern.Governance.sync
    dispatch = test_govern.Governance.dispatch
    open = test_govern.Governance.open
    sign = test_govern.Governance.sign

    def setUp(self):
        test_quality.Quality.setUp(self)
        self.run1, self.items = self.open(
            INPUT_DATA, test_quality.config(test_quality.rule(), test_quality.rule("nonnegative", id="A02"))
        )
        self.key = self.run1["id"]
        self.first = [v for v in self.items if v["unit"] == "001"]
        self.assertEqual(len(self.first), 2)

    def plan(self, items=None, lines=False):
        return dict(
            versions={t["code"]: t["version"] for t in (items or self.first)}, id=self.key, locators=lines
        )

    def issue(self, items=None, lines=False, member=None):
        data = self.plan(items, lines)
        p = self.call("govPackPlan", member, **data)
        file = self.call("govPack", member, **data, digest=p["digest"], confirmed=True)
        with file.stream:
            raw = file.stream.read()
        if len(p["groups"]) == 1:
            self.assertTrue(file.filename.endswith(".xlsx"))
        else:
            self.assertTrue(file.filename.endswith(".zip"))
        return raw

    def collect(self, files):
        return self.call("govCollect", id=self.key, files=files)

    def apply(self, files, plan, keys=None, member=None):
        return self.call(
            "govApply",
            member,
            id=self.key,
            files=files,
            digest=plan["digest"],
            confirmed=True,
            codes=keys if keys is not None else [r["code"] for r in plan["rows"] if r["status"] == "可回收"],
        )

    def inbox(self):
        return self.call("govInbox", id=self.key)["rows"]

    def test_multiple_files_and_source_minimization(self):
        default = self.issue()
        with zipfile.ZipFile(io.BytesIO(default)) as book:
            page = book.read("xl/worksheets/sheet1.xml")
            self.assertIn(b"<dataValidation ", page)
            self.assertIn(b'<c r="F2" s="7"', page)
            self.assertIn((",".join(govern_store.CAUSES)).encode(), page)
        tabs = excel.read_workbook("form.xlsx", encode(default))["sheets"]
        self.assertEqual(tabs[0]["rows"][0], HEADERS)
        self.assertEqual(tabs[0]["rows"][0][5:10], INPUT)
        for val in ["A-PRIVATE-ID", "PRIVATE-VALUE", "WRONG", self.run1["config"]["sha"], "002分行"]:
            self.assertNotIn(val, str(tabs))
        with zipfile.ZipFile(io.BytesIO(self.issue(self.items, True))) as batch:
            self.assertEqual(len(batch.namelist()), 3)
            packs = [batch.read(k) for k in sorted(batch.namelist()) if "Response" in k]
            self.assertEqual(len(packs), 2)
            for i, raw in enumerate(packs, 1):
                pages = excel.read_workbook("form.xlsx", encode(raw))["sheets"]
                self.assertEqual(pages[2]["rows"][3][1], f"{i:03}")
                self.assertEqual(pages[1]["rows"][1][-1], str(i + 1))
                self.assertEqual(pages[1]["rows"][1][-2], self.run1["config"]["sha"])
                self.assertNotIn("A-PRIVATE-ID", str(pages))
            files = [filled(p) for p in packs]
            plan = self.collect(files)
            self.assertEqual(plan["counts"], {"可回收": 4})
            self.assertEqual(self.apply(files, plan)["updated"], 4)
            self.assertEqual(self.collect(files)["counts"], {"已回收": 4})
            self.assertEqual(sum(r["status"] == "已收齐" for r in self.inbox()), 2)

    def test_partial_replies_repeat_and_signoff(self):
        member = team.Principal("owner", "实施员", False, {self.project: "owner"})
        reviewer = team.Principal("r", "复核", False, {self.project: "reviewer"})
        file = self.issue()
        plan = self.collect([encode(file)])
        self.assertEqual(plan["counts"], {"未填写": 2})
        first = [filled(file, 1)]
        plan = self.collect(first)
        self.assertEqual(plan["counts"], {"可回收": 1, "未填写": 1})
        self.assertEqual(self.apply(first, plan, member=member)["updated"], 1)
        stored = self.task(self.run1, self.first[0])["item"]
        self.assertEqual(stored["sender"], "经办甲")
        self.assertEqual(stored["submitted"], "实施员")
        self.assertEqual(stored["reference"], "000233")
        self.assertNotIn("author", stored)
        self.assertEqual(self.inbox()[0]["status"], "部分回收")
        with self.assertRaisesRegex(ValueError, "变化"):
            self.apply(first, plan)
        second = [filled(file)]
        actual = self.collect(second)
        self.assertEqual(actual["counts"], {"已回收": 1, "可回收": 1})
        self.apply(second, actual)
        changed = filled(file, answer=ANSWER[:4] + ["另一位"])
        self.assertEqual(self.collect([changed])["counts"], {"有冲突": 2})
        clean = self.start("id,amt,机构号\nA-PRIVATE-ID,1,001\nB,1,002\nC,2,003", parent=self.key)
        self.sync(clean)
        with self.assertRaisesRegex(ValueError, "复测|提交人"):
            self.sign(clean, self.first[0], member)
        self.assertEqual(self.sign(clean, self.first[0], reviewer)["status"], "已核验")
        with self.assertRaisesRegex(ValueError, "旧轮次"):
            self.call("govCollect", id=clean["id"], files=second)

    def test_immutable_facts_scope_and_conflicts(self):
        raw = self.issue()
        for sheet, row, col in [(0, 1, 0), (0, 2, 10), (1, 1, 1), (2, 3, 1), (2, 1, 1), (0, 0, 6), (0, 1, 4)]:
            file = edit(raw, lambda t: t[sheet]["rows"][row].__setitem__(col, "篡改"))
            with self.assertRaisesRegex(ValueError, "文件 1"):
                self.collect([file])
        with self.assertRaisesRegex(ValueError, "缺少"):
            self.collect([edit(raw, lambda t: t[0]["rows"].pop())])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.collect([edit(raw, lambda t: t[0]["rows"].append(t[0]["rows"][1]))])
        with self.assertRaisesRegex(ValueError, "隐藏"):
            self.collect([xml(raw, b'<row r="2"', b'<row hidden="1" r="2"')])
        with self.assertRaisesRegex(ValueError, "公式"):
            self.collect([xml(raw, b'<c r="F2" s="7"/>', b'<c r="F2"><f>1+1</f><v>2</v></c>')])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.collect([filled(raw), filled(raw)])
        with self.assertRaisesRegex(ValueError, "文件 2"):
            self.collect([filled(raw), encode(b"not a workbook")])
        self.assertEqual(self.collect([filled(raw), filled(self.issue())])["counts"], {"有冲突": 4})
        self.assertEqual(self.collect([filled(raw, answer=ANSWER[:4] + [""])])["counts"], {"待补充": 2})
        other, _ = self.open()
        with self.assertRaisesRegex(ValueError, "本项目本计划"):
            self.call("govCollect", id=other["id"], files=[filled(raw)])
        self.assertEqual(self.inbox()[0]["received"], 0)

    def test_revocation_and_permissions(self):
        reader = team.Principal("read", "查阅", False, {self.project: "reader"})
        engineer = team.Principal("e", "经办", False, {self.project: "engineer"})
        second = team.Principal("e2", "其他", False, {self.project: "engineer"})
        with self.assertRaises(team.Denied):
            self.issue(member=reader)
        data = self.plan()
        p = self.call("govPackPlan", **data)
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.call("govPack", **(data | dict(locators=True, digest=p["digest"], confirmed=True)))
        file = self.issue(member=engineer)
        packet = self.inbox()[0]["id"]
        fields = dict(id=self.key, packet=packet, confirmed=True, received=0, reason="责任范围发生变化")
        with self.assertRaises(team.Denied):
            self.call("govCancel", second, **fields)
        partial = [filled(file, 1)]
        self.apply(partial, self.collect(partial))
        with self.assertRaisesRegex(ValueError, "回收进度"):
            self.call("govCancel", engineer, **fields)
        self.call("govCancel", engineer, **(fields | dict(received=1)))
        self.assertEqual(self.inbox()[0]["status"], "已撤回")
        self.assertEqual(self.inbox()[0]["received"], 1)
        with self.assertRaisesRegex(ValueError, "已撤回"):
            self.collect([filled(file)])

    def test_plan_rechecks_rollback_and_reassigned_group(self):
        files = [filled(self.issue())]
        plan = self.collect(files)
        with self.assertRaisesRegex(ValueError, "不能重复"):
            self.apply(files, plan, keys=[self.first[0]["code"]] * 2)
        original = govern_store.write
        calls = []

        def interrupt(*a):
            calls.append(1)
            if len(calls) == 2:
                raise ValueError("closed")
            original(*a)

        with (
            patch.object(govern_store, "write", side_effect=interrupt),
            self.assertRaisesRegex(ValueError, "closed"),
        ):
            self.apply(files, plan)
        self.assertEqual(self.inbox()[0]["received"], 0)
        self.assertEqual(self.collect(files), plan)
        self.dispatch(self.run1, self.first[:1], owner="另一人", note="调组")
        with self.assertRaisesRegex(ValueError, "预检"):
            self.apply(files, plan)
        changed = self.collect(files)
        self.assertEqual(changed["counts"], {"可回收": 1, "已失效": 1})
        self.assertEqual(self.apply(files, changed)["updated"], 1)
