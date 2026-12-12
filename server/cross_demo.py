"""Fictional, deliberately mismatched indicator sets. No official rule or reference numbers."""

import csv
from decimal import Decimal
import hashlib
import io

from . import materials
from .cross_plan import normalize


def plan():
    def metric(key, label, field, op="单值", unit="元", where="", values=""):
        return dict(
            id=key, name=label, source=key[0], field=field, unit=unit, op=op, where=where, values=values
        )

    def rule(key, title, lhs, rhs, op="=", level="阻断"):
        return dict(
            id=key,
            message=title,
            level=level,
            left=lhs,
            right=rhs,
            operator=op,
            tolerance="0",
            ref="演练约定 " + key + "，仅供学习",
        )

    return normalize(
        dict(
            name="贷款余额三表核对",
            scope="合成口径。按同一报告日、机构和币种核对分项和贷款明细，均折算为元。",
            date="2026-09-30",
            sources=[
                dict(id="A", name="制度甲 · 贷款汇总", date="报告日", org="报送机构", currency="币种"),
                dict(id="B", name="制度乙 · 逐笔余额", date="业务日", org="机构号", currency="原币"),
                dict(id="C", name="制度丙 · 余额分项", date="账期", org="机构", currency="币别"),
            ],
            metrics=[
                metric("A1", "汇总余额", "贷款余额"),
                metric("A2", "对公汇总", "对公余额"),
                metric("A3", "汇总笔数", "业务笔数", unit="笔"),
                metric("B1", "逐笔余额合计", "余额分", "求和", "分"),
                metric("B2", "对公余额合计", "余额分", "求和", "分", "客群", "对公"),
                metric("B3", "明细条数", "", "计数", "笔"),
                metric("C1", "本金", "本金万元", unit="万元"),
                metric("C2", "应计利息", "利息万元", unit="万元"),
            ],
            rules=[
                rule("X01", "汇总余额与逐笔合计一致", "A1", "B1"),
                rule("X02", "汇总余额等于本金加利息", "A1", "C1 + C2"),
                rule("X03", "对公小计与筛选结果一致", "A2", "B2"),
                rule("X04", "汇总笔数与明细行数一致", "A3", "B3"),
                rule("X05", "本金不超过总余额", "C1", "B1", "<=", "提示"),
            ],
        )
    )


def files(stage):
    if type(stage) is not int or stage not in (1, 2, 3):
        raise ValueError("请选择演练阶段")
    a = [["报告日", "报送机构", "币种", "贷款余额", "对公余额", "业务笔数"]]
    b = [["业务日", "机构号", "原币", "借据号", "客群", "余额分"]]
    c = [["账期", "机构", "币别", "本金万元", "利息万元"]]
    for n in range(8):
        org = f"01{n // 2 + 1:02}"
        ccy = "USD" if n % 2 else "CNY"
        total = (n + 1) * 10_000
        a.append(["2026-09-30", org, ccy, total, total - 2000, 2])
        b.append(
            [
                "20260930",
                org,
                ccy,
                "LN" + str(2 * n),
                "对公",
                (total - 2000) * 100 + (10000 if n == 0 and stage < 3 else 0),
            ]
        )
        if not (n == 5 and stage == 1):
            b.append(["20260930", org, ccy, "LN" + str(2 * n + 1), "零售", 200000])
        c.append(
            [
                "2026-09-30",
                org,
                ccy,
                Decimal(total - 100) / 10000,
                "0.02" if stage == 1 and n == 2 else "0.01",
            ]
        )
        if n == 7 and stage == 1:
            c.append(c[-1])

    def encode(records):
        buf = io.StringIO(newline="")
        csv.writer(buf).writerows(records)
        return buf.getvalue().encode("utf-8-sig")

    return {k: encode(v) for k, v in zip("ABC", (a, b, c), strict=True)}


DIGESTS = {hashlib.sha256(b).hexdigest() for stage in (1, 2, 3) for b in files(stage).values()}


def materialize(service, project, stage):
    cfg = plan()
    docs = {}
    for source in cfg["sources"]:
        key = source["id"]
        raw = files(stage)[key]
        name = f"合成演练-{source['name']}-第{stage}轮.csv"
        docs[key] = materials.store(service, project, name, len(raw), io.BytesIO(raw))
    return dict(plan=cfg, docs=docs)
