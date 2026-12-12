"""Synthetic round trips of restricted interviews and confirmed customer-catalogue suggestions."""

import base64
import io
import tempfile
import unittest

from . import (
    access,
    blueprint,
    customer,
    interviews,
    mapping_excel,
    mapping_store,
    materials,
    workbench,
    worklist,
)
from .test_customer import BASE, BIND, NEW


def fixture():
    data = blueprint.empty()
    data["目标表目录"].append(["T1", "", "借据", "信贷"])
    data["目标字段"].extend(
        [
            ["T1", "F1", "acct_no", "账户标识", "VARCHAR(60)", "Y", "Y"],
            ["T1", "F2", "balance_fen", "余额分", "NUMBER(18)", "N", "Y"],
        ]
    )
    data["取数场景"].append(["S1", "T1", "信贷业务"])
    data["字段映射"].extend([["S1", "F1"], ["S1", "F2"]])
    data["访谈问题"].append(["Q1", "", "", "内部待办，不应外发"])
    data["原始访谈留档"] = [["证明材料"], ["不在回填范围"]]
    return dict(name="信贷访谈.xlsx", sheets=blueprint.sheets(data))


def encoded(data):
    return base64.b64encode(data).decode()


def assign(sheets, i, line, **values):
    rows = sheets[i]["rows"]
    rows[line] += [""] * (len(rows[0]) - len(rows[line]))
    for k, v in values.items():
        rows[line][rows[0].index(k)] = v


class InterviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = workbench.Workbench(tmp.name)
        self.addCleanup(self.s.workers.shutdown)
        self.p = self.s.new_project("合成信贷")["id"]
        self.q = self.s.new_project("其他项目")["id"]
        self.raw = fixture()
        self.save(self.raw, 0)
        self.scope = dict(version=1, scenes=["S1"])
        self.args = self.scope | dict(title="信贷明细", owner="信贷组", due="2026-12-30")

    def save(self, raw, base):
        return mapping_store.save(self.s, self.p, raw, base, "保存原稿")

    def op(self, op, **body):
        return interviews.handle(self.s, dict(project=self.p, actor="实施", confirmed=True, op=op) | body)

    def asset(self, data=BASE):
        raw = data.encode()
        source = materials.store(self.s, self.p, "系统.csv", len(raw), io.BytesIO(raw))
        opts = dict(
            project=self.p,
            system="核心",
            source=dict(id=source["id"]),
            columns=BIND,
            actor="数据组",
            confirmed=True,
            acceptRemoved=True,
        )
        r = customer.handle(self.s, opts | dict(op="preview"))
        return customer.handle(self.s, opts | dict(op="save", token=r["token"], parent=r["parent"]))["id"]

    def form(self):
        self.id = self.op("create", **self.args)["id"]
        x = self.op("download", id=self.id)
        with x.stream:
            self.sheet = mapping_excel.read_workbook(x.filename, encoded(x.stream.read()))["sheets"]
        return self.sheet

    def answer(self):
        return dict(method="answer", id=self.id, encoded=encoded(mapping_excel.write_workbook(self.sheet)))

    def verify(self, inputs, selected=None):
        view = self.op("preview", **inputs)
        inputs = inputs | dict(
            token=view["token"],
            selected=selected or [r["id"] for r in view["items"] if r["status"] == "可回填"],
        )
        return inputs | dict(stamp=self.op("impact", **inputs)["stamp"], note="业务授权确认")

    def test_scoped_roundtrip_and_history(self):
        s = self.form()
        self.assertEqual(
            [v["name"] for v in s], ["访谈范围", "表名确认", "字段确认", "场景确认", "取数回填", "填写指引"]
        )
        self.assertNotIn("不应外发", str(s))
        self.assertNotIn("不在回填范围", str(s))
        self.assertFalse(self.op("preview", **self.answer())["items"])
        assign(s, 1, 1, 目标表="R_LOAN")
        assign(s, 3, 1, 负责人="业务一组")
        assign(
            s, 4, 1, 源系统="核心", 源表="T_LEDGER", 源字段="acct_no", 源类型="VARCHAR(60)", 加工逻辑="直取"
        )
        assign(
            s,
            4,
            2,
            源系统="核心",
            源表="T_LEDGER",
            源字段="balance_fen",
            源类型="NUMBER(18)",
            加工逻辑="直取",
        )
        s[4]["rows"][1:] = reversed(s[4]["rows"][1:])
        answer = self.answer()
        plan = self.verify(answer)
        r = self.op("apply", **plan)
        self.assertEqual(
            (r["version"], r["summary"]["sources"], r["summary"]["rows"], r["summary"]["after"]), (2, 2, 4, 1)
        )
        self.assertEqual(mapping_store.load(self.s, self.p, 1)["book"], self.raw)
        result = mapping_store.load(self.s, self.p)["book"]["sheets"]
        self.assertEqual(result[3]["rows"][1][4], "acct_no")
        self.assertEqual(result[-1], self.raw["sheets"][-1])
        self.assertEqual([x["status"] for x in self.op("preview", **answer)["items"]], ["已一致"] * 4)
        self.assertEqual(self.op("index")["rounds"][0]["replies"], 1)
        detail = self.op("change", id=r["id"])
        self.assertEqual((len(detail["items"]), detail["from"]), (4, 1))
        with self.assertRaisesRegex(ValueError, "找不到"):
            self.op("change", id=r["id"], project=self.q)
        inbox = dict(op="inbox", project=self.p)
        self.assertIn(self.id, [r["id"] for r in worklist.handle(self.s, inbox)["items"]])
        self.op("toggle", id=self.id, ended=True, note="答复完成")
        self.assertNotIn(self.id, [r["id"] for r in worklist.handle(self.s, inbox)["items"]])
        with self.assertRaisesRegex(ValueError, "结束"):
            self.op("preview", **answer)
        self.op("toggle", id=self.id, ended=False, note="补充")
        self.assertEqual(len(self.op("history", id=self.id)), 3)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("apply", **plan)

    def test_blank_keeps_value_and_explicit_clear_requires_impact(self):
        book = dict(name="完整账簿.xlsx", sheets=blueprint.sample())
        self.save(book, 1)
        self.args.update(version=2, scenes=["S03"])
        s = self.form()
        assign(s, 1, 1, 目标表="")
        self.assertFalse(self.op("preview", **self.answer())["eligible"])
        assign(s, 1, 1, 目标表="【清空】")
        plan = self.verify(self.answer())
        with self.assertRaisesRegex(ValueError, "单独确认"):
            self.op("apply", **plan)
        r = self.op("apply", **plan, acceptImpact=True)
        self.assertIn("S03", r["summary"]["regressions"])

    def test_renamed_table_propagates_to_other_scenarios(self):
        self.raw["sheets"][2]["rows"].append(["S2", "T1", "担保业务", "", ""])
        self.save(self.raw, 1)
        self.args.update(version=2)
        s = self.form()
        self.assertNotIn("担保业务", str(s))
        assign(s, 1, 1, 目标表="ACCOUNT")
        r = self.op("apply", **self.verify(self.answer()))
        self.assertEqual(r["summary"]["scenes"], 2)

    def test_concurrent_conflict_and_partial(self):
        s = self.form()
        assign(s, 1, 1, 目标表="T_LOAN")
        assign(s, 4, 1, 访谈纪要="可按账户汇总")
        s[4]["rows"].pop()
        plan = self.verify(self.answer())
        self.raw["sheets"][0]["rows"][1][1] = "T_OTHER"
        self.save(self.raw, 1)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.op("apply", **plan)
        after = self.op("preview", **self.answer())
        self.assertEqual([r["status"] for r in after["items"]], ["并发冲突", "可回填"])
        with self.assertRaisesRegex(ValueError, "回填行"):
            self.verify(self.answer(), [after["items"][0]["id"]])
        self.op("apply", **self.verify(self.answer()))
        result = mapping_store.load(self.s, self.p)["book"]["sheets"]
        self.assertEqual(result[0]["rows"][1][1], "T_OTHER")
        self.assertEqual(result[3]["rows"][1][12], "可按账户汇总")

    def test_confirmation_and_tamper(self):
        with self.assertRaisesRegex(ValueError, "授权"):
            self.op("create", **self.args, confirmed=False)
        s = self.form()
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("download", id=self.id, project=self.q)
        assign(s, 1, 1, 目标表="危险;DROP TABLE")
        self.assertEqual(self.op("preview", **self.answer())["items"][0]["status"], "待核实")
        s[4]["rows"].append(s[4]["rows"][1])
        with self.assertRaisesRegex(ValueError, "标识重复"):
            self.op("preview", **self.answer())
        s[4]["rows"].pop()
        s[4]["rows"][1][3] = "篡改"
        with self.assertRaisesRegex(ValueError, "只读"):
            self.op("preview", **self.answer())
        s[0]["rows"][1][0] = "其他编号"
        with self.assertRaisesRegex(ValueError, "编号"):
            self.op("preview", **self.answer())
        self.assertEqual(access.INTERVIEWS["download"][0], "internal")
        self.assertEqual(access.INTERVIEWS["apply"][0], "mapping")

    def test_shared_source_types_not_merged_if_inconsistent(self):
        s = self.form()
        for n, typ in enumerate(["VARCHAR(80)", "CHAR(24)"], 1):
            assign(s, 4, n, 源表="T_CREDIT", 源字段="contract_no", 源类型=typ)
        self.assertEqual(self.op("preview", **self.answer())["eligible"], 0)
        assign(s, 4, 2, 源类型="VARCHAR(80)")
        accepted = self.verify(self.answer())
        with self.assertRaisesRegex(ValueError, "确认"):
            self.op("apply", **accepted, confirmed=False)
        self.assertEqual(self.op("apply", **accepted)["summary"]["sources"], 1)

    def test_dictionary_pin_and_partial_adoption(self):
        request = self.scope | dict(method="match", asset=self.asset())
        preview = self.op("preview", **request)
        self.assertEqual((preview["eligible"], preview["cells"]), (2, 10))
        self.assertIn("中英文名", preview["items"][0]["hint"])
        mapping_store.save(self.s, self.q, self.raw, 0, "初始")
        with self.assertRaisesRegex(ValueError, "项目"):
            self.op("preview", **request, project=self.q)
        plan = self.verify(request, [preview["items"][0]["id"]])
        self.op("apply", **plan)
        stats = self.op("index")
        self.assertEqual(stats["scenes"][0]["gaps"], 1)
        self.assertEqual(stats["changes"][0]["asset"], request["asset"])
        request["version"] = 2
        another = self.verify(request)
        self.asset(NEW)
        with self.assertRaisesRegex(ValueError, "新版"):
            self.op("apply", **another)
        self.assertEqual(self.op("index")["version"], 2)

    def test_name_collision_and_business_disagreement(self):
        sample = BASE.replace("余额分", "应付利息") + "OTHER,acct_no,VARCHAR(60),账户标识,N,Y\n"
        p = self.op("preview", **self.scope, method="match", asset=self.asset(sample))
        self.assertEqual(p["eligible"], 0)
        self.assertEqual([r["row"] for r in p["items"]], [2, 3])
        self.assertEqual(dict(p["source"]["skipped"]), {"同名异义": 1, "同名多义": 1})
