"""Small fictional data with a repeated contract across branches, netting and text-only differences."""

from __future__ import annotations
import io
from . import materials

HEADER = "机构号,合同编号,报告日,币种,余额分,分类,起息日期,利率,状态,英文标志,用途,产品,还款方式,行业,客户类别,期限,行号".split(
    ","
)
BASE = "org,contract,report_date,ccy,balance,class,start_date,rate,status,tag,purpose,product,payment,industry,segment,term,seq".split(
    ","
)


def sample(stage):
    original = stage == 0
    first = stage == 1
    rows = []
    if original:
        rows.append(",".join(BASE))
    for i in range(1, 10):
        branch = "001" if i <= 5 else "002"
        key = f"K{(i - 1) % 5 + 1:03}"
        if first and i == 3:
            continue
        money = 100 * i
        if first and i == 1:
            money += 6
        if first and i == 2:
            money -= 6
        start = "2026-02-28" if original else "20260230" if first and i == 8 else "20260228"
        tag = "ok" if not original else "OK"
        state = "1" if first and i in (1, 4) else "01"
        data = [
            branch,
            key,
            "2026-11-30" if original else "20261130",
            "USD" if first and i == 5 else "CNY",
            str(money if original else 100 * money),
            "B" if first and i in (4, 6) else "A",
            start,
            "0.028" if original else "0.029" if first and i == 6 else "0.0280",
            state,
            tag,
            "周转",
            "L01",
            "月付",
            "K",
            "企业客户",
            "12",
            str(i + int(original) * 100),
        ]
        value = ",".join(data) if original else "|+|".join(data) + "|+|"
        rows.append(value)
        if first and i == 7:
            rows.append(value)
    return ("\n".join(rows) + "\n").encode("utf-8-sig" if original else "gb18030")


def opening(service, project, body):
    def doc(i):
        raw = sample(i)
        filename = ["历史报文.csv", "本次报文.dat", "整改报文.dat"][i]
        return materials.store(service, project, filename, len(raw), io.BytesIO(raw))

    if body.get("repair") is True:
        return doc(2)
    left, right = doc(1), doc(0)
    types = [
        "key",
        "key",
        "day",
        "currency",
        "money",
        "text",
        "calendar",
        "number",
        "text",
        "upper",
        "text",
        "text",
        "text",
        "text",
        "text",
        "number",
        "omit",
    ]
    rules = [
        dict(
            left=left,
            right=r,
            kind=v,
            required=v in ("key", "day", "currency", "money", "calendar"),
            note="文件内流水序号随导出时间变化，仅用于定位" if v == "omit" else "",
        )
        for left, r, v in zip(HEADER, BASE, types, strict=True)
    ]
    plan = dict(
        name="贷款报文逐字段核对 · 合成",
        scheme="历史报送",
        date="2026-11-30",
        columns=rules,
        left=dict(id=left["id"], method="plain", header=1, names=HEADER, sep="|+|", terminated=True),
        right=dict(id=right["id"], method="table", header=1, delimiter=","),
        units=dict(left="分", right="元"),
    )
    return dict(plan=plan, docs=dict(left=left, right=right))
