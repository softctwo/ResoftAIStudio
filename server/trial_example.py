"""Independent hand-calculated training controls, never inferred from projected results."""

from __future__ import annotations


def make(spec):
    target = spec["target"]["table"]
    multi = target == "RPT_LOAN_REL"
    if target not in ("RPT_LOAN_REL", "RPT_LOAN_TRACE"):
        return None
    day = "2026-11-30"
    rows = []
    decisions = []

    def add(
        note,
        key,
        org,
        raw,
        ccy,
        category,
        kind,
        focus,
        amount="",
        manual=None,
        when=day,
        phone=None,
        sector=None,
        contact=None,
    ):
        ident = f"A{len(rows) + 1:02d}"
        line = dict(
            NOTE_NO=key,
            BRANCH_ID=org,
            PRIN_FEN=raw,
            CURRENCY=ccy,
            MANUAL_AMT=manual,
            LEDGER_DAY=when,
            BUSINESS_TYPE=category,
            TEL=phone,
            CUST_ID="0002",
        )
        rows.append((ident, line))
        c = dict(id=ident, note=note, focus=focus, expect=kind, field="", reason="")
        if kind == "纳入":
            c["values"] = [
                key,
                org.strip(),
                amount,
                ccy.upper(),
                day,
                *([sector, contact] if multi else [manual]),
            ]
        elif kind == "拦截":
            c.update(field="CCY", reason="必填字段为空")
        decisions.append(c)

    add(
        "手算长分值，保留借据号首零",
        "0001",
        "01" if multi else " 01 ",
        "9007199254740993",
        "cny",
        "SELF",
        "纳入",
        "换算",
        "90071992547409.93",
        phone="0003",
        sector="A",
        contact="0003",
    )
    add(
        "跨机构同号，核实备用取值" if multi else "零本金与手工补录并存",
        "0001" if multi else "0002",
        "02",
        "0",
        "usd",
        "SELF",
        "纳入",
        "关联" if multi else "补录",
        "0.00",
        manual="48.21",
        sector="B",
        contact="0007",
    )
    add(
        "负一分，关联未命中也保留主记录" if multi else "负一分，线下调整额为空",
        "0003",
        "03",
        "-1",
        "cny",
        "SELF",
        "纳入",
        "边界",
        "-0.01",
    )
    add("委托贷款在报送范围外", "0004", "02", "49400", "cny", "AGENT", "排除", "例外")
    add("上个报告日的自营贷款不纳入", "0005", "01", "200", "cny", "SELF", "排除", "跨期", when="2026-10-31")
    add("币种必填，不可缺失", "0006", "01", "1", None, "SELF", "拦截", "空值")
    sources = [rows]
    if multi:
        sources.append(
            [
                ("B01", dict(ORG="02", CLIENT_NO="0002", SECTOR=" B ", TEL="0007")),
                ("B02", dict(ORG="01", CLIENT_NO="0002", SECTOR=" A ", TEL="0006")),
            ]
        )
    expected = [
        "LOAN_ID",
        "ORG_NO",
        "BALANCE",
        "CCY",
        "AS_OF",
        *(["INDUSTRY", "CONTACT"] if multi else ["OFFBOOK"]),
    ]
    if [f[0] for f in spec["target"]["fields"]] != expected or len(spec["sources"]) != len(sources):
        return None
    inputs = []
    for item, samples in zip(spec["sources"], sources):
        fields = [f[0] for f in item["fields"]]
        if not all(f in samples[0][1] for f in fields):
            return None
        inputs.append([dict(id=k, values=[payload[f] for f in fields]) for k, payload in samples])
    return dict(
        date=day,
        owner="合成练习",
        basis="内置演练底稿，仅供练习，不代表项目业务确认",
        inputs=inputs,
        cases=decisions,
    )


def is_demo(data, example):
    return (
        "合成练习" in data["owner"]
        or "内置演练底稿" in data["basis"]
        or bool(example and example["inputs"] == data["inputs"])
    )
