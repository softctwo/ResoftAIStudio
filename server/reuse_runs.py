"""Executable regression recipes. Every invariant is evaluated against independent fixed expectations."""

from __future__ import annotations
from decimal import Decimal
import csv
import io
from uuid import uuid4
from . import data_enhanced, delta_lookup, delta_math, ledger_scan, ledgers, ledger_design
from .reuse_sandbox import DAY


def investigation(facts, causes, types, **inputs):
    return dict(
        title="合成调查",
        owner="测试岗",
        due="2099-01-01",
        finding="合成用例的核实记录",
        action="核对更正前后版本",
        retest="重跑同一组记录",
        causes=causes,
        references=[dict(kind=k, reference="合成凭证 " + k) for k in types],
        answers={r["ref"]: dict(receipt="合成凭证", **inputs) for r in facts["items"]},
    )


def transform(t):
    rows, _ = t.compare("原加工", "A,103", "A,100")
    data = delta_math.compare(rows, {rows[0]["ref"]: dict(base="100")})["items"][0]
    t.check(
        "定位加工偏离",
        "检出",
        "明细比对与独立复算",
        "本次 103 元，独立复算和历史提交为 100 元。",
        {"本次偏离（元）": "3", "基准偏离（元）": "0"},
        {"本次偏离（元）": data["current"], "基准偏离（元）": data["past"]},
    )
    missing, _ = t.compare("漏报", "B,100", "A,100")
    t.check(
        "仅替换业务键",
        "拦截",
        "按原键追查",
        "金额不变，把 A 换成 B，原对象必须仍有待核记录。",
        {"缺少原键": 1},
        {"缺少原键": sum(r["key"] == ["A"] and r["reason"] == "本次缺失" for r in missing)},
    )
    clean, _ = t.compare("修复", "A,100", "A,100")
    t.check(
        "恢复原对象并纠正金额",
        "复测",
        "同键明细比对",
        "恢复 A 的取数，核对同一基准。",
        {"未通过项": 0},
        {"未通过项": len(clean)},
    )


def history(t):
    rows, facts = t.compare("更正前", "A,100", "A,97")
    t.check(
        "重核原提交",
        "检出",
        "原基准比对",
        "保留原提交不变。",
        {"原差额（元）": "3"},
        {"原差额（元）": rows[0]["delta"]},
    )
    form = investigation(facts, ["历史报送差错"], ["独立复算"], base="100")
    form["route"] = "更正基准复测"
    blocked = t.inspect(facts, form)
    t.check(
        "缺少历史依据",
        "拦截",
        "调查凭据预检",
        "只提交复算底稿，不提交历史凭据。",
        {"缺少历史报送依据": True},
        {"缺少历史报送依据": "请补充依据 · 历史报送" in blocked["missing"]},
    )
    form["references"].append(dict(kind="历史报送", reference="合成回执"))
    ready = t.inspect(facts, form)
    clean, _ = t.compare("更正后", "A,100", "A,100")
    t.check(
        "保留原件后另比更正版本",
        "复测",
        "更正依据和同键比对",
        "另用经核实的更正基准 100 元复测，原始差额仍保留。",
        {"缺项": 0, "新差异": 0, "原差额（元）": "3"},
        {"缺项": len(ready["missing"]), "新差异": len(clean), "原差额（元）": rows[0]["delta"]},
    )


def adjustment(t):
    _, facts = t.compare("实际提交", "A,100", "A,98")
    form = investigation(facts, ["人工调整"], ["独立复算", "历史报送", "调整记录"], base="100", before="100")
    form.update(adjustment="合成报送岗调整 2 元", risk="审批可核对")
    before = t.inspect(facts, form)
    item = before["math"]["items"][0]
    t.check(
        "分离调前与提交值",
        "检出",
        "逐笔复算",
        "调前 100 元，提交 98 元。仅检验方向，不判断动机。",
        {"调整影响（元）": "2", "本次偏离（元）": "0"},
        {"调整影响（元）": item["manual"], "本次偏离（元）": item["current"]},
    )
    t.check(
        "缺少授权记录",
        "拦截",
        "调查依据预检",
        "填了核查状态但没有审批编号和原凭据。",
        {"审批缺项": 2},
        {"审批缺项": sum("审批" in v for v in before["missing"])},
    )
    form["references"].append(dict(kind="审批凭证", reference="合成审批单"))
    form["approval"] = "合成审批单"
    after = t.inspect(facts, form)
    t.check(
        "补全审批依据",
        "复测",
        "复核前预检",
        "仅检验已补齐待复核材料。通过预检仍不代表审批真实或已通过授权复核。",
        {"待补项": 0},
        {"待补项": len(after["missing"])},
    )


def ledger(t):
    def replay(title, base):
        ref = t.material(title + ".csv", "合同,金额\n" + base)
        form = ledgers.handle(t.s, dict(op="plan", source=ref, project=t.project))["form"]
        form.update(
            name="台账防重",
            code="TB_SUPP",
            date=DAY,
            expires="2099-01-01",
            owner="合成岗",
            scope="未入账部分",
            purpose="核实账外金额",
            exit="业务系统已入账后退出",
        )
        form["columns"][0]["key"] = True
        with t.s.db() as db:
            form, doc = ledger_design.design(db, t.project, form)
        rows = ledger_scan.checked_rows(
            [dict(id=uuid4().hex, values=["B", "6"], receipt="合成凭证")], form["columns"]
        )
        sink = io.BytesIO()
        p = ledger_scan.inspect(t.s, t.project, form, doc, rows, sink=sink)["proof"]
        values = list(csv.reader(io.StringIO(sink.getvalue().decode("utf-8-sig"))))[1:]
        return p, str(sum(Decimal(x[1]) for x in values))

    t.file("未入账清单.csv", "合同,金额\nB,6")
    a, total = replay("当前入账", "A,100")
    t.check(
        "核实确实未入账",
        "检出",
        "台账查重与合并",
        "系统仅含 A 100 元，外部另有 B 6 元。",
        {"新增笔数": 1, "合并金额（元）": "106"},
        {"新增笔数": a["add"], "合并金额（元）": total},
    )
    b, amount = replay("系统补齐", "A,100\nB,6")
    t.check(
        "源端后补同一笔",
        "复测",
        "同键同值防重",
        "源端已记 B 时，台账不得再次叠加。",
        {"已入账一致": 1, "新增笔数": 0, "合并金额（元）": "106"},
        {"已入账一致": b["counts"].get("已入账一致", 0), "新增笔数": b["add"], "合并金额（元）": amount},
    )
    bad, _ = replay("金额冲突", "A,100\nB,7")
    t.check(
        "同键金额不同",
        "拦截",
        "台账入账冲突",
        "系统记 B 为 7 元，台账为 6 元。",
        {"冲突笔数": 1},
        {"冲突笔数": bad["blocked"]},
    )


def quality(t):
    rule = dict(id="Q01", field="类别", check="required", arg="", message="类别必填")
    t.file("质量规则.csv", "id,field,check,arg,message\nQ01,类别,required,,类别必填")
    for i, (stage, label, data, bad, lost) in enumerate(
        [
            ("检出", "类别缺失", "A,甲\nB,\nC,乙", 1, 0),
            ("拦截", "复测遗漏原键", "A,甲\nC,乙", 0, 1),
            ("复测", "原键补齐", "A,甲\nB,甲\nC,乙", 0, 0),
        ]
    ):
        content = "account_id,类别\n" + data
        t.file(label + ".csv", content)
        records = list(csv.DictReader(io.StringIO(content)))
        result = data_enhanced.audit(records, [rule])
        missing = {"A", "B", "C"} - {r["account_id"] for r in records}
        t.check(
            label,
            stage,
            "必填校验与原键覆盖",
            "核对 A、B、C 三笔业务，分别检查类别与复测范围。",
            {"失败笔数": bad, "应到未到": lost, "可完成复测": i == 2},
            {"失败笔数": result[3], "应到未到": len(missing), "可完成复测": not missing and not result[3]},
        )


def scope(t):
    rows, facts = t.compare("两种口径", "A,100", "A,90")
    f = investigation(facts, ["统计口径差异"], ["独立复算", "制度口径"], base="90", scope="10")
    result = t.inspect(facts, f)
    n = result["math"]["items"][0]
    t.check(
        "还原可比范围",
        "检出",
        "调查口径分解",
        "独立底数 90 元，已核实的范围增加 10 元。",
        {"原差额（元）": "10", "还原值（元）": "100", "本次偏离（元）": "0"},
        {"原差额（元）": rows[0]["delta"], "还原值（元）": n["expected"], "本次偏离（元）": n["current"]},
    )
    f["references"].pop()
    invalid = t.inspect(facts, f)
    t.check(
        "撤去口径依据",
        "拦截",
        "凭据预检",
        "保留调整值但撤去范围增减的依据。",
        {"缺少制度依据": True},
        {"缺少制度依据": "请补充依据 · 制度口径" in invalid["missing"]},
    )
    t.check(
        "带依据重算",
        "复测",
        "凭据预检",
        "对照同一输入中保留制度口径的结果。",
        {"缺项": 0},
        {"缺项": len(result["missing"])},
    )


def lookup(t, facts, label, rows, rollup=False, only_day=False):
    src = t.material(label + ".csv", "合同,流水号,金额,日期\n" + rows)
    cfg = dict(
        source=src,
        kind="base",
        keys=["合同"],
        amount="金额",
        unit="元",
        day="日期",
        fixed="CNY",
        reportDay=DAY,
        onlyDay=only_day,
        basis="已核实合成用例时点和币种",
    )
    if rollup:
        cfg["aggregate"] = dict(method="sum", identity=["流水号"], note="已核实当日每笔入账与冲销")
    with t.s.db() as db:
        result = delta_lookup.compare(t.s, db, t.project, facts, cfg)
    return {ref["key"][0]: v for ref, v in zip(facts["items"], result["rows"], strict=True)}


def period(t):
    _, facts = t.compare("时点核查", "A,100\nB,20", "A,90\nB,19")
    data = "A,01,90,20261031\nA,02,100,20261130\nB,03,20,20260230"
    all_rows = lookup(t, facts, "多期源账", data)
    t.check(
        "同键跨期",
        "检出",
        "明细底稿核对",
        "同一业务键在两期出现，未指定只取本期。",
        {"同键状态": "重复键"},
        {"同键状态": all_rows["A"].get("error", "可带入")},
    )
    current = lookup(t, facts, "多期源账", data, only_day=True)
    t.check(
        "非法日期仍拦截",
        "拦截",
        "报告日校验",
        "启用仅报告日，不能无声排除非法日期。",
        {"异常日期": "日期无效"},
        {"异常日期": current["B"].get("error", "可带入")},
    )
    t.check(
        "只核对明确时点",
        "复测",
        "报告日核对",
        "明确排除上期 90 元，复算只取本期。",
        {"排除笔数": 1, "本期金额（元）": "100"},
        {"排除笔数": current["A"]["filtered"], "本期金额（元）": current["A"].get("value")},
    )


def identity(t):
    left = "01,X,60\n02,X,40"
    right = "01,X,40\n02,X,60"
    header = "机构,合同,金额"
    rows, _ = t.compare("错误配对", left, right, header)
    t.check(
        "单列配对",
        "拦截",
        "唯一性核验",
        "机构内编号相同。",
        {"主键状态": "主键重复"},
        {"主键状态": rows[0]["reason"] if rows else "未检出"},
    )
    paired, _ = t.compare("联合键核查", left, right, header, ("机构", "合同"))
    delta = {r["key"][0]: r["delta"] for r in paired}
    t.check(
        "汇总相同，机构错配",
        "检出",
        "联合键明细比对",
        "按机构和合同编号定位差异。",
        {"机构 01（元）": "20", "机构 02（元）": "-20"},
        {"机构 01（元）": delta.get("01"), "机构 02（元）": delta.get("02")},
    )
    clean, _ = t.compare("恢复配对", right, right, header, ("机构", "合同"))
    t.check(
        "同粒度复查",
        "复测",
        "联合键明细比对",
        "修正机构归属后，按相同联合键核查。",
        {"差异笔数": 0},
        {"差异笔数": len(clean)},
    )
