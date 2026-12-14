"""Verify joint aggregate proposals by compiling the new workbook and running five source snapshots."""

import base64
import csv
from unittest import TestCase
from . import (
    agent_discover,
    blend_lab as lab,
    etl_design,
    mapping_excel,
    mapping_store,
    test_agent_review as review,
)
from . import test_interviews as interview, test_mapping_agent as ma, test_composition as composition


def populate(a, *, ambiguous=False):
    interview.InterviewTest.setUp(a)
    a.save(lab.interface(), 1)
    for i, (_, system, *_) in enumerate(lab.loan.SOURCE):
        ma.enroll(a, system, lab.dictionary(i, ambiguous and i == 2))
    a.params = dict(
        project=a.p,
        version=2,
        target="C01",
        purpose="按客户、机构、报送日与币种提供未偿贷款本金和借据笔数",
        actor="分析",
    )
    a.start()


def assemble(b):
    v = b["blend"]
    packet = dict(confirm=True, duplicates="全局唯一", fields={}, lanes={})
    for lane in v["lanes"]:
        group = lane["role"] == "明细"
        packet["lanes"][lane["id"]] = dict(
            where=lane["where"], missing="按零" if group else "拒绝", extra="拒绝" if group else "登记"
        )
    for t in v["topics"]:
        picks = {}
        for r in t["routes"]:
            c = r["choices"][0] if r["choices"] else {}
            picks[r["id"]] = dict(direction="加", unit=c.get("unit", "笔"), option=c.get("id", ""))
        packet["fields"][t["id"]] = dict(unit=t["unit"], picks=picks)
    return packet


class Blend(TestCase):
    call = review.Review.call
    save = review.Review.save
    start = review.Review.start
    edit = review.Review.edit
    preview = review.Review.preview
    adopt = review.Review.adopt

    def setUp(self):
        populate(self)
        self.plan = assemble(self.b)
        self.rows = self.b["rows"]
        self.blend = self.b["blend"]
        self.d0 = self.blend["lanes"][0]["id"]

    def scalars(self):
        self.edit("纳入", where=self.blend["where"])
        for r in self.rows[:6]:
            self.edit("采纳", field=r["id"], option=r["proposed"])

    def joint(self, p=None, **kw):
        return self.edit("组合采纳", assembly=self.plan if p is None else p, **kw)

    def test_independent_recalculation_from_blank_interface(self):
        self.assertEqual(self.d["report"]["choices"], [self.b["main"]["id"]])
        self.assertEqual((self.rows[-1]["status"], self.rows[-1]["blend"]), ("汇总待核", 3))
        self.assertEqual(
            {lane["where"] for lane in self.blend["lanes"]}, {"as_of = :date", "valid_day = :date"}
        )
        by_topic = self.plan["fields"]
        self.assertEqual({v["unit"] for v in by_topic["F07"]["picks"].values()}, {"元", "分", "万元"})
        self.scalars()
        state = self.joint()
        self.assertEqual((state["ready"], state["accepted"]), (True, 8))
        sheet = self.call("agentSheet", **self.k)
        with sheet.stream as s:
            receipt = mapping_excel.read_workbook("excel.xlsx", base64.b64encode(s.read()).decode())
        self.assertEqual(len(receipt["sheets"][-1]["rows"]), 7)
        self.assertEqual(
            receipt["sheets"][-1]["rows"][1][11],
            "、".join(
                f"{a} = {b}" for a, b in zip(lab.loan.JOIN.split(","), lab.loan.FK.split(","), strict=True)
            ),
        )
        preview = self.preview()
        self.assertEqual(
            preview["scenes"][0]["assembly"],
            dict(sources=5, fields=2, terms=6, excluded=0, duplicates="全局唯一"),
        )
        self.adopt(preview["token"])
        book = mapping_store.load(self.s, self.p)["book"]
        view = etl_design.Workbook(book, 3, lab.loan.DAY)
        design = view.scene("P1")
        self.assertTrue(design.info["ready"], design.issues)
        self.assertEqual(len(view.sources), 27)
        c = composition.CompositionTests()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.design = lambda: design
        by_name = {r[1]: i for i, r in enumerate(lab.loan.SOURCE)}
        c.bindings = [c.bindings[by_name[src["system"]]] for src in design.sources]
        c.execute()
        with c.output.open(encoding="utf-8-sig") as f:
            data = list(csv.reader(f))
        self.assertEqual(
            [row[-2:] for row in data[1:]],
            [["2002.00", "6"], ["1705.61", "2"], ["60.15", "1"], ["0.00", "0"]],
        )

    def test_input_is_not_trusted(self):
        self.edit("纳入", allRows=True)
        with self.assertRaisesRegex(ValueError, "主键"):
            self.joint()
        self.scalars()
        rev = self.k["revision"]
        attr = self.blend["lanes"][-1]["id"]
        for change in (
            lambda p: p.update(confirm=False),
            lambda p: p.update(duplicates=""),
            lambda p: p["fields"].update(F03={}),
            lambda p: p["fields"]["F07"].update(unit="万元"),
            lambda p: p["fields"]["F07"]["picks"].pop(self.d0),
            lambda p: p["fields"]["F07"]["picks"][self.d0].update(option="missing"),
            lambda p: p["fields"]["F07"]["picks"][self.d0].update(direction=""),
            lambda p: p["fields"]["F07"]["picks"][self.d0].update(unit="千元"),
            lambda p: p["fields"]["F08"]["picks"][self.d0].update(option="col"),
            lambda p: p["fields"]["F08"]["picks"][self.d0].update(exclude="跳过"),
            lambda p: p["lanes"].pop(attr),
            lambda p: p["lanes"][attr].update(missing="按零"),
            lambda p: p["lanes"][self.d0].update(extra="忽略"),
            lambda p: p["lanes"][self.d0].update(where=""),
            lambda p: p["lanes"][self.d0].update(where="wrong = :date"),
            lambda p: p["lanes"][self.d0].update(where="as_of = :date; select 1"),
        ):
            plan = assemble(self.b)
            change(plan)
            with self.assertRaises(ValueError):
                self.joint(plan)
        with self.assertRaisesRegex(ValueError, "独立"):
            self.joint(expert="分析")
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.joint(revision=rev - 1)
        self.assertEqual(self.call("agentDetail", **self.k)["review"]["revision"], rev)

    def test_explicit_exclusions_and_changed_keys(self):
        self.scalars()
        f = self.plan["fields"]["F07"]
        f["picks"][self.d0] = dict(exclude="仅统计其他渠道的未偿本金")
        self.joint()
        pre = self.preview()
        self.assertEqual(pre["scenes"][0]["assembly"]["excluded"], 1)
        with self.assertRaisesRegex(ValueError, "替换"):
            self.joint()
        with self.assertRaisesRegex(ValueError, "一同复核"):
            self.joint(dict(self.plan, replace=True, fields={"F07": f}))
        self.edit("补访", field="F06")
        with self.assertRaisesRegex(ValueError, "重新"):
            self.preview()
        self.plan["lanes"].pop(self.blend["lanes"][-1]["id"])
        self.joint(self.plan | dict(replace=True))
        self.assertEqual(self.preview()["follow"], 1)
        with self.assertRaisesRegex(ValueError, "预览"):
            self.adopt(pre["token"])
        self.edit("补访", field="F08")
        with self.assertRaisesRegex(ValueError, "重新"):
            self.preview()
        self.edit("纳入", allRows=True, reset=True)
        scope = self.call("agentDetail", **self.k)["review"]["scopes"][self.b["id"]]
        self.assertNotIn("layout", scope)

    def test_no_silent_scope_change_or_loose_loan_count(self):
        text = dict(type="INTEGER", key="N", field="loan_count", domain="")
        for name in ("逾期借据笔数", "交易笔数", "贷款本金", "借据利息总额", "调整后笔数"):
            self.assertFalse(agent_discover.count_topic(text | dict(name=name)))
        self.assertEqual(agent_discover.unit("amount_fen", "金额（万元）"), "冲突")
        self.scalars()
        ma.enroll(self, "信贷系统", lab.dictionary(2, True))
        with self.assertRaisesRegex(ValueError, "换版"):
            self.joint()

    # Group approval is only an ergonomic shortcut; each chosen candidate is checked again.
    def test_compound_group_never_auto_confirms(self):
        self.edit("纳入", where=self.blend["where"])
        items = {r["id"]: r["proposed"] for r in self.rows[:4]}
        for invalid in (
            None,
            [],
            {},
            dict(items, F05=self.rows[4]["proposed"]),
            dict(items, F02=items["F01"]),
            dict(items, F03=""),
        ):
            with self.assertRaises(ValueError):
                self.edit("核对主键", bindings=invalid)
        state = self.edit("核对主键", bindings=items)
        self.assertEqual((state["accepted"], state["revision"]), (4, 2))
        self.assertTrue(
            all(f["keySet"] == list(items) for f in state["scopes"][self.b["id"]]["fields"].values())
        )
        with self.assertRaisesRegex(ValueError, "尚未评审"):
            self.edit("核对主键", bindings=items)
        self.edit("纳入", where=self.blend["where"], reset=True)
        self.edit("采纳", field="F01", option=items["F01"])
        with self.assertRaisesRegex(ValueError, "完整复合"):
            self.edit("核对主键", bindings=items)

    def test_declared_count_without_any_amount_and_role_hints(self):
        book = lab.interface()
        for sheet in book["sheets"]:
            if sheet["name"] in ("目标字段", "字段映射"):
                del sheet["rows"][-2]
        self.save(book, 2)
        self.params["version"] = 3
        self.start()
        hints = self.b["blend"]
        self.assertEqual([t["op"] for t in hints["topics"]], ["计数"])
        self.assertEqual(len(hints["topics"][0]["routes"]), 3)
        self.scalars()
        self.joint(assemble(self.b))
        self.assertEqual(self.preview()["scenes"][0]["assembly"]["terms"], 3)

    def test_ambiguous_columns_and_unrelated_keys_never_silently_selected(self):
        rows = lab.dictionary(2, True)
        rows[4][1] = "seq_no"
        rows[4][3] = "会计分录号"
        ma.enroll(self, "信贷系统", rows)
        self.start()
        t, count = self.b["blend"]["topics"]
        self.assertEqual(sorted(len(r["choices"]) for r in t["routes"]), [1, 1, 2])
        self.assertEqual(len(count["routes"]), 2)
        self.scalars()
        with self.assertRaisesRegex(ValueError, "顺序"):
            self.joint(assemble(self.b))
        ok = assemble(self.b)
        ok["duplicates"] = "独立编号"
        self.joint(ok)
        self.assertEqual(self.preview()["scenes"][0]["assembly"]["terms"], 5)

    # No currency or day can be lost between the primary-key grain and detail aggregation.
    def test_currency_and_period_outside_the_join_need_constraints(self):
        from . import agent_blend as review

        lane = dict(dimensions=dict(currency=["currency"], period=["report_day"]))
        for clause in (
            "",
            "report_day = :date",
            "currency='CNY'",
            "currency IN ('CNY','USD') AND report_day=:day8",
            "report_day='2000-01-01' and currency='CNY'",
            "currency=:date and report_day=:date",
        ):
            with self.assertRaises(ValueError):
                review.verify_dimensions(lane, "TXN", clause)
        self.assertEqual(review.verify_dimensions(lane, "TXN", "currency='CNY' and report_day=:date"), "CNY")
        for col in ("daily_avg_balance", "日均贷款本金", "加权利率", "交易金额占比"):
            self.assertTrue(review.NON_ADDITIVE.search(col))

    def test_cross_currency_cannot_be_completed_by_asserting_all_rows(self):
        book = lab.interface()
        for sheet in book["sheets"]:
            if sheet["name"] in ("目标字段", "字段映射"):
                del sheet["rows"][4]
                del sheet["rows"][3]
        self.save(book, 2)
        for k in range(5):
            cols = lab.dictionary(k)
            if k != 1:
                cols[2][5] = cols[3][5] = "N"
                ma.enroll(self, lab.loan.SOURCE[k][1], cols)
        self.params["version"] = 3
        self.start()
        self.edit("纳入", where="report_day = :date")
        for r in self.b["rows"][:4]:
            self.edit("采纳", field=r["id"], option=r["proposed"])
        plan = assemble(self.b)
        with self.assertRaisesRegex(ValueError, "币种"):
            self.joint(plan)
        for lane in self.b["blend"]["lanes"]:
            if lane["role"] == "明细":
                plan["lanes"][lane["id"]]["where"] += " AND currency='CNY'"
                key = lane["id"]
        plan["lanes"][key]["where"] = "as_of = :date AND currency='USD'"
        with self.assertRaisesRegex(ValueError, "币种"):
            self.joint(plan)
        plan["lanes"][key]["where"] = "as_of = :date AND currency='CNY'"
        self.joint(plan)
        self.assertTrue(self.preview()["scenes"][0]["ready"])
