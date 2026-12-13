"""Use the public service, real workbook archives and independently revised scenes."""

import base64
from copy import deepcopy
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile
from . import (
    brief_dispatch as d,
    interviews,
    mapping_excel,
    team,
    test_brief_returns,
    test_briefings as kit,
)

BUS, DATA, TEST, LEDGER = d.questions.ROLES


def fill(book, code, reply):
    target = next(r for r in book[2]["rows"][1:] if r[0] == code)
    target[4:9] = [reply[k] for k in kit.forms.FIELDS]


def opened(data):
    result = mapping_excel.read_workbook("out.xlsx", base64.b64encode(data).decode())
    assert not set(result["warnings"]) - {mapping_excel._WARNING_VALUES}
    return result["sheets"]


class Dispatch(TestCase):
    setUp = kit.Kit.setUp
    op = kit.Kit.op
    build = kit.Kit.build
    note = kit.Kit.note
    workbook = kit.Kit.workbook
    filled = test_brief_returns.Return.filled
    check = test_brief_returns.Return.check
    accept = test_brief_returns.Return.accept

    def two(self):
        return self.build(), self.build(self.input | dict(title="同一表不同客群", text=""))

    def args(self, briefs, **kw):
        return (
            dict(
                ids=[x["record"]["id"] for x in briefs],
                title="一季度口径讨论",
                owner="项目统筹",
                due=interviews._today(),
                roles=list(d.questions.ROLES),
                mode="open",
            )
            | kw
        )

    def create(self, briefs, **kw):
        args = self.args(briefs, **kw)
        plan = self.op("briefDispatchPlan", self.eng, **args)
        return self.op("briefDispatchSave", self.eng, confirmed=True, token=plan["token"], **args)

    def export(self, r, role=BUS):
        with self.op("briefDispatchFile", self.eng, role=role, **kit.identity(r)).stream as f:
            return f.read()

    def test_two_identical_question_ids_stay_independent_after_sort_and_answer(self):
        x, y = self.two()
        overview = self.op("briefPool")
        self.assertEqual(len(overview["items"]), 2)
        self.assertEqual(len(self.op("briefPool", q="客群")["items"]), 1)
        p = self.create([x, y])
        row = p["record"]
        self.assertEqual((row["total"], row["scenes"], row["demo"]), (24, 2, 1))
        self.assertEqual(self.op("briefDispatches")["items"], [row | dict(stopped=0)])
        self.assertEqual(self.op("briefDispatch", id=row["id"]), p)
        with ZipFile(BytesIO(self.export(p, "全部岗位"))) as z:
            self.assertEqual(len(z.namelist()), 4)
            for role in d.questions.ROLES:
                name = next(n for n in z.namelist() if role in n)
                book = opened(z.read(name))
                self.assertEqual(book, opened(self.export(p, role)))
                self.assertEqual(len(book[2]["rows"]) - 1, p["roles"][role]["total"])
                self.assertEqual({r[2] for r in book[3]["rows"][1:]}, {role})
        book = opened(self.export(p))
        first = kit.reply("住宅类按业务编号核实")
        second = kit.reply("企业分行口径待核", status="需补证")
        fill(book, "S001-Q001", first)
        fill(book, "S002-Q001", second)
        book[2]["rows"][1:] = reversed(book[2]["rows"][1:])
        files = [kit.file(book)]
        preview = self.check(files)
        self.assertEqual(preview["stats"]["fresh"], 2)
        self.assertEqual(preview["stats"]["conflicts"], 0)
        self.assertEqual(preview["files"][0]["dispatch"], row["id"])
        receipt = self.accept(files, preview)
        self.assertEqual(receipt["record"]["records"], 2)
        for entry in receipt["detail"]["applied"]:
            reply = self.op("briefDetail", id=entry["id"])["packet"]["answers"]["Q001"]
            expected = first if entry["brief"] == x["record"]["brief"] else second
            self.assertEqual(reply, kit.forms.parse(expected))
        self.assertNotIn(first["answer"], str(receipt))
        self.assertEqual(self.check(files)["stats"]["same"], 2)
        view = self.op("briefDispatch", id=row["id"])
        self.assertEqual(view["roles"][BUS], dict(total=10, blank=8, resolved=1, need=1, scenes=2))
        self.assertEqual(view["members"][0]["version"], 2)

    def test_open_questions_exclude_confirmed_and_never_copy_prior_answers(self):
        a, b = self.two()
        x = self.note(a, "Q001", kit.reply("确认记录不能进入发放表"))
        y = self.note(b, "Q001", kit.reply("补充材料不能进入发放表", status="需补证"))
        p = self.create([x, y], roles=[BUS])
        self.assertEqual(p["record"]["total"], 9)
        book = opened(self.export(p))
        self.assertNotIn("S001-Q001", str(book))
        self.assertIn("S002-Q001", str(book))
        self.assertNotIn("不能进入发放表", str(book))
        self.assertTrue(all(not any(r[4:9]) for r in book[2]["rows"][1:]))
        self.assertEqual(self.create([x, y], mode="all")["record"]["total"], 24)
        with self.assertRaisesRegex(ValueError, "岗位"):
            self.export(p, TEST)
        z = self.note(y, "Q005", kit.reply())
        with self.assertRaisesRegex(ValueError, "没有问题"):
            self.create([z], roles=[TEST])

    def test_single_and_combined_same_slot_conflict_provenance(self):
        x, y = self.two()
        packet = self.create([x, y])
        workbook = opened(self.export(packet))
        fill(workbook, "S002-Q001", kit.reply("分行意见甲"))
        files = [self.filled(y, {"Q001": kit.reply("分行意见乙")}), kit.file(workbook)]
        v = self.check(files)
        self.assertEqual(v["stats"]["conflicts"], 1)
        row = next(r for r in v["items"] if r["sources"][0]["file"] == 2)
        self.assertEqual(row["sources"][0]["label"], "S002-Q001")
        with self.assertRaisesRegex(ValueError, "依据"):
            self.accept(files, v, [dict(id=row["id"])])
        receipt = self.accept(files, v, [dict(id=row["id"], reason="会后会签单 42")])
        self.assertIn("S002-Q001", str(receipt))
        self.assertNotIn("分行意见", str(receipt))
        self.assertEqual(self.check(files[1:])["stats"]["same"], 1)

    def test_stopping_before_adoption_invalidates_export_and_receipt_but_not_prior_answers(self):
        x, y = self.two()
        p = self.create([x, y])
        book = opened(self.export(p))
        fill(book, "S001-Q001", kit.reply())
        files = [kit.file(book)]
        before = self.check(files)
        stop = dict(id=p["record"]["id"], token=p["record"]["digest"], reason="重新确认场次", confirmed=True)
        result = self.op("briefDispatchStop", self.eng, **stop)
        self.assertEqual(result["stopped"]["actor"], self.eng.name)
        self.assertTrue(self.op("briefDispatches")["items"][0]["stopped"])
        with self.assertRaisesRegex(ValueError, "停发"):
            self.export(p)
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, before)
        self.assertIn("停发", self.check(files)["files"][0]["error"])
        self.assertEqual(self.op("briefReceipts")["items"], [])
        self.assertEqual(self.op("briefPool")["items"][0]["resolved"], 0)
        with self.s.db() as db:
            db.execute("UPDATE brief_dispatch_stops SET reason='changed'")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.op("briefDispatch", id=stop["id"])

    # Scope and authorization are rechecked at every transition.
    def test_stale_preflight_mixed_demo_and_role_permissions(self):
        x, y = self.two()
        real = deepcopy(self.input) | dict(title="现场访谈", text="")
        real["table"]["table"] = "T_LOAN_BAL"
        z = self.build(real)
        with self.assertRaisesRegex(ValueError, "演练"):
            self.create([x, z])
        with self.assertRaisesRegex(ValueError, "日期"):
            self.create([x], due="2000-01-01")
        with self.assertRaisesRegex(ValueError, "独立"):
            self.create([x, x])
        with self.assertRaisesRegex(ValueError, "岗位"):
            self.create([x], roles=[BUS, BUS])
        args = self.args([x])
        plan = self.op("briefDispatchPlan", **args)
        opt = dict(confirmed=True, token=plan["token"])
        with self.assertRaisesRegex(ValueError, "预检"):
            self.op("briefDispatchSave", **(args | opt | dict(owner="更改负责人")))
        self.note(x, "Q001", kit.reply())
        with self.assertRaisesRegex(ValueError, "新版"):
            self.op("briefDispatchSave", **args, **opt)
        self.assertFalse(self.op("briefDispatches")["items"])
        p = self.create([y])
        reader = team.Principal("r", "查阅人", False, {self.p: "reader"})
        self.op("briefDispatch", reader, id=p["record"]["id"])
        for op in ("briefDispatchPlan", "briefDispatchSave", "briefDispatchFile", "briefDispatchStop"):
            with self.assertRaises(team.Denied):
                self.op(op, reader, **kit.identity(p))
        self.assertFalse(self.op("briefDispatches", project=self.q)["items"])
        with self.assertRaisesRegex(ValueError, "本项目"):
            self.op("briefDispatch", project=self.q, id=p["record"]["id"])
        file = kit.file(opened(self.export(p)))
        wrong = self.op("briefReceive", project=self.q, files=[file])
        self.assertEqual(wrong["stats"]["failed"], 1)
        self.assertNotIn("客群", str(wrong))

    def test_moved_to_meeting_rejects_only_if_answers_were_sent_for_held_scope(self):
        x, y = self.two()
        p = self.create([x, y])
        book = opened(self.export(p))
        fill(book, "S002-Q001", kit.reply())
        current = self.note(x, "Q001", kit.reply())
        plan = self.op("briefPreview", self.eng, **kit.identity(current))
        self.op("briefLaunch", self.eng, **kit.identity(current), token=plan["token"], confirmed=True)
        with self.assertRaisesRegex(ValueError, "已转访谈"):
            self.export(p)
        self.assertEqual(self.check([kit.file(book)])["stats"]["fresh"], 1)
        fill(book, "S001-Q002", kit.reply("补充内容"))
        self.assertIn("S001", self.check([kit.file(book)])["files"][0]["error"])
        summary = self.op("briefDispatch", id=p["record"]["id"])
        self.assertTrue(summary["roles"][BUS]["held"])

    def test_invalidation_and_frozen_record_integrity(self):
        from . import mapping_store, test_brief_alignment as align

        a, b = self.two()
        packet = self.create([a, b])
        book = opened(self.export(packet))
        fill(book, "S002-Q001", kit.reply("已归档意见"))
        files = [kit.file(book)]
        v = self.check(files)
        mapping_store.save(self.s, self.p, align.fixture(), 0, "更新现场工作簿")
        self.assertIn("需衔接", self.check(files)["files"][0]["error"])
        with self.assertRaisesRegex(ValueError, "重新预检"):
            self.accept(files, v)
        self.assertEqual(self.op("briefDispatch", id=packet["record"]["id"])["roles"][BUS]["unlinked"], 10)
        with self.s.db() as db:
            db.execute("UPDATE brief_dispatches SET owner='项目更换'")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.export(packet)

    def test_edited_register_prompt_identity_or_missing_rows_isolates_whole_file(self):
        p = self.create(self.two())
        book = opened(self.export(p))
        fill(book, "S001-Q001", kit.reply())
        files = []
        for sheet, row, col in ((0, 4, 1), (0, 3, 1), (1, 1, 1), (2, 1, 2), (2, 1, 9), (2, 1, 3), (3, 1, 6)):
            edit = deepcopy(book)
            edit[sheet]["rows"][row][col] = "篡改"
            files.append(kit.file(edit))
        for item in ("row", "id", "partial"):
            edit = deepcopy(book)
            rows = edit[2]["rows"]
            if item == "row":
                rows.pop()
            elif item == "id":
                rows.append(rows[1])
            else:
                rows[1][7] = ""
            files.append(kit.file(edit))
        result = self.check(files + [kit.file(book)])
        self.assertEqual(result["stats"]["failed"], len(files))
        self.assertEqual(result["stats"]["valid"], 1)
        self.assertEqual(result["stats"]["fresh"], 1)

    def test_follow_up_preserves_role_subset_and_open_scope_even_if_other_topics_reopen(self):
        a, b = self.two()
        a = self.note(a, "Q001", kit.reply("原会签单"))
        r = self.create([a, b], roles=[BUS, DATA])["record"]
        a = self.note(a, "Q001", kit.reply("原批没发出的题改为补证", status="需补证"), confirmed=True)
        a = self.note(a, "Q002", kit.reply("待查金额", status="需补证"))
        b = self.note(b, "Q002", kit.reply("已答复金额"))
        args = dict(
            follow=r["id"], role=BUS, mode="need", owner="实施乙", due=interviews._today(), title="只催补证"
        )
        plan = self.op("briefDispatchPlan", self.eng, **args)
        self.assertEqual(plan["counts"], {BUS: 1})
        self.assertEqual(plan["members"][0]["entries"], {BUS: ["Q002"]})
        again = self.op("briefDispatchSave", self.eng, confirmed=True, token=plan["token"], **args)
        self.assertEqual(again["follow"]["id"], r["id"])
        book = opened(self.export(again))
        self.assertNotIn("S001-Q001", str(book))
        self.assertNotIn("待查金额", str(book))
        fill(book, "S001-Q002", kit.reply("业务补充确认金额"))
        v = self.check([kit.file(book)])
        self.assertEqual(v["stats"]["changes"], 1)
        self.assertEqual(self.op("briefDispatchPlan", **(args | dict(mode="blank")))["counts"], {BUS: 7})
        self.note(a, "Q002", kit.reply("会后已确认金额"), confirmed=True)
        with self.assertRaisesRegex(ValueError, "刷新进度"):
            self.op("briefDispatchSave", self.eng, confirmed=True, token=plan["token"], **args)
        with self.assertRaisesRegex(ValueError, "岗位"):
            self.op("briefDispatchPlan", **(args | dict(role=LEDGER)))
