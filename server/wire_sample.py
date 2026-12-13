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
    if body.get("xml") is True:
        return xml_opening(service, project, body)
    if body.get("fixed") is True:
        return fixed_opening(service, project, body)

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


FIXED = ["机构号", "借据号", "客户类型", "本金分", "币种", "报告日"]
LENGTHS = (3, 8, 10, 8, 3, 8)


def fixed_sample(stage):
    # The same loan number occurs at two branches. The third row differs in type only.
    rows = []
    for i in range(6):
        values = [
            "001" if i < 3 else "002",
            f"N{i % 3 + 1:03d}",
            "小微" if i % 2 else "一般企业",
            str(12500 + i * 2500),
            "CNY",
            "20261130",
        ]
        if stage == 1 and i == 0:
            values[3] = "13500"
        if stage == 1 and i in (0, 2):
            values[2] = "小微"
        rows.append(values)
    if stage == 0:
        return ("\n".join(",".join(fields) for fields in [FIXED, *rows]) + "\n").encode("utf-8-sig")
    lines = [b"H20261130000006"]
    for fields in rows:
        lines.append(
            b"".join(
                v.encode("gb18030").rjust(width) if j == 3 else v.encode("gb18030").ljust(width)
                for j, (v, width) in enumerate(zip(fields, LENGTHS, strict=True))
            )
        )
    lines.append(b"T20261130000006")
    return b"\r\n".join(lines) + b"\r\n"


def fixed_opening(service, project, body):
    def doc(stage):
        raw = fixed_sample(stage)
        path = ["定长历史.csv", "定长本次.dat", "定长整改.dat"][stage]
        return materials.store(service, project, path, len(raw), io.BytesIO(raw))

    if body.get("repair") is True:
        return doc(2)
    left, right = doc(1), doc(0)
    fields = [
        dict(name=n, width=w, pad=pad)
        for n, w, pad in zip(FIXED, LENGTHS, ["keep", "right", "right", "left", "keep", "keep"], strict=True)
    ]
    controls = {k: dict(prefix=p, start=10, width=6, day=2) for k, p in (("head", "H"), ("tail", "T"))}
    fixed = dict(fields=fields, unit="bytes", encoding="gb18030", total=sum(LENGTHS), **controls)
    plan = dict(
        name="贷款定长报文核对 · 合成",
        scheme="历史报送",
        date="2026-11-30",
        columns=[
            dict(left=k, right=k, kind=v, required=True, note="")
            for k, v in zip(FIXED, ["key", "key", "text", "money", "currency", "day"], strict=True)
        ],
        left=dict(id=left["id"], method="fixed", header=2, names=FIXED, fixed=fixed),
        right=dict(id=right["id"], method="table", header=1, delimiter=","),
        units=dict(left="分", right="分"),
    )
    return dict(plan=plan, docs=dict(left=left, right=right))


def xml_sample(stage):
    """One file-level date and count, two keys, mixed element/attribute values and colliding leaf names."""
    rows = [
        ("101", "J0001", "1000.00", "A", "A", "正常"),
        ("101", "J0002", "750.00", "A", "B", "关注"),
        ("102", "J0001", "430.50", "B", "C", "正常"),
        ("102", "J0003", "80.00", "C", "C", "结清"),
    ]
    if stage == 0:
        header = "机构号,借据号,本金余额,客户等级,贷款等级,分类"
        return (header + "\n" + "\n".join(",".join(r) for r in rows) + "\n").encode("utf-8-sig")
    if stage == 1:
        rows[0] = ("101", "J0001", "1010.00", "A", "B", "正常")
        rows[2] = ("102", "J0001", "420.50", "B", "C", "关注")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<报送 xmlns="urn:sample:loan:v1" 报告日="20261130">',
        "  <明细>",
    ]
    for org, key, amt, customer, loan, status in rows:
        lines.extend(
            [
                f'    <贷款 机构号="{org}" 借据号="{key}">',
                f"      <客户><等级>{customer}</等级></客户><借贷><等级>{loan}</等级></借贷>",
                f"      <本金余额>{amt}</本金余额><分类>{status}</分类>",
                "    </贷款>",
            ]
        )
    lines.extend(["  </明细>", "  <笔数>4</笔数>", "</报送>"])
    return ("\n".join(lines) + "\n").encode()


def xml_opening(service, project, body):
    def doc(stage):
        raw = xml_sample(stage)
        name = ["借据历史.csv", "借据本次.xml", "借据复测.xml"][stage]
        return materials.store(service, project, name, len(raw), io.BytesIO(raw))

    if body.get("repair") is True:
        return doc(2)
    left, right = doc(1), doc(0)
    start = "/n1:报送"
    config = dict(record=start + "/n1:明细/n1:贷款", count=start + "/n1:笔数", day=start + "/@报告日")
    columns = [
        dict(left=field, right=other, kind=kind, required=True)
        for field, other, kind in [
            ("机构号", "机构号", "key"),
            ("借据号", "借据号", "key"),
            ("本金余额", "本金余额", "money"),
            ("n1:客户/n1:等级", "客户等级", "text"),
            ("n1:借贷/n1:等级", "贷款等级", "text"),
            ("分类", "分类", "text"),
        ]
    ]
    plan = dict(
        name="借据 XML 与历史明细 · 合成练习",
        date="2026-11-30",
        scheme="历史报送",
        units=dict(left="元", right="元"),
        columns=columns,
        left=dict(id=left["id"], method="xml", xml=config),
        right=dict(id=right["id"], method="table"),
    )
    return dict(docs=dict(left=left, right=right), plan=plan)
