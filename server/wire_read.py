"""Read-only access, field traces and offline comparison evidence."""

from __future__ import annotations
from decimal import localcontext
import json
from . import batch_queries, batches, wire_engine as calc, wire_plan
from .workbench import checked

LABELS = {"diff": "差异", "invalid": "无效", "format": "规范后一致", "hold": "暂不换算"}
DEFAULT = "category IN ('diff','invalid','hold')"
HEAD = [
    "业务键",
    "本次原行",
    "基准原行",
    "本次列",
    "基准列",
    "比较方式",
    "结论",
    "本次原值",
    "基准原值",
    "本次比较值",
    "基准比较值",
    "差额",
    "说明",
]


def rows(db, cfg, cond="", args=(), window="", sort=True):
    items = {n: (r, i) for n, r, i in calc.spec(cfg)}
    # Page the narrow mark index before reading large per-record JSON values.
    # Only SQL clauses defined by this module are used here. All filter values are bound.
    order = " ORDER BY m.line,m.col" if sort else ""
    marks = "wire_marks"
    if window:
        marks = "(SELECT * FROM wire_marks m" + cond + order + window + ")"
        cond = ""
    query = f"""SELECT l.k,l.line ll,r.line rl,m.col,m.category,m.reason,m.diff,l.raw xl,r.raw xr,
           l.g gl,r.g gr,l.fields fl,r.fields fr
           FROM {marks} m CROSS JOIN raw l ON l.side=0 AND l.line=m.line
           CROSS JOIN results t ON l.k=t.k CROSS JOIN raw r ON r.side=1 AND r.line=t.rl"""
    current = None
    for row in db.execute(query + cond + order, args):
        if row["ll"] != current:
            current = row["ll"]
            fields = [json.loads(row[s]) for s in ("fl", "fr")]
        r, i = items[row["col"]]
        if i == -1:
            a, b = row["xl"], row["xr"]
        elif i == -2:
            a, b = json.loads(row["gl"])[0], json.loads(row["gr"])[0]
        else:
            a, b = fields[0][i], fields[1][i]
        with localcontext() as precision:
            precision.prec = 64
            x = calc.normal(a, r["kind"], cfg["units"]["left"])
            y = calc.normal(b, r["kind"], cfg["units"]["right"])
        yield dict(
            k=row["k"],
            key=json.loads(row["k"]),
            index=row["col"],
            left=a,
            right=b,
            lv=x,
            rv=y,
            ll=row["ll"],
            rl=row["rl"],
            category=row["category"],
            reason=row["reason"],
            delta=row["diff"],
        )


def changes(db, cfg, row):
    if row["reason"] == "主键缺失":
        return []
    return [
        dict(
            field=cfg["wire"]["columns"][x["index"]]["left"],
            other=cfg["wire"]["columns"][x["index"]]["right"],
            left=x["left"][:180],
            right=x["right"][:180],
            reason=x["reason"],
        )
        for x in rows(db, cfg, " WHERE m.line=? AND " + DEFAULT, (row["ll"],))
    ]


def page(db, cfg, body, summary):
    index = body.get("index")
    category = body.get("category", "")
    if category != "" and category not in tuple(LABELS):
        raise ValueError("未知的字段核对类型")
    size, offset = batch_queries.paging(body)
    candidates = summary["columns"]
    names = ["diff", "invalid", "hold"] if not category else [category]
    where = ["m." + DEFAULT if not category else "m.category=?"]
    args = [category] if category else []
    if index is not None:
        if type(index) is not int or not any(v["index"] == index for v in candidates):
            raise ValueError("请选择实际参与比较的列")
        where.append("m.col=?")
        args.append(index)
        candidates = [v for v in candidates if v["index"] == index]
    k = checked(body.get("k", ""), 40000)
    query = " WHERE " + " AND ".join(where)
    if k:
        line = db.execute("SELECT ll FROM results WHERE k=?", (k,)).fetchone()
        if not line:
            raise ValueError("业务键不存在")
        query += " AND m.line=?"
        args.append(line[0])
        total = db.execute("SELECT COUNT(*) FROM wire_marks m" + query, args).fetchone()[0]
    else:
        total = sum(v[q] for q in names for v in candidates)
    result = list(rows(db, cfg, query, args + [size, offset], " LIMIT ? OFFSET ?"))
    return dict(items=result, total=total)


def handle(service, project, body, op):
    with service.db() as db:
        run = batches._run(db, project, body.get("id"), True)
    cfg = json.loads(run["config"])
    if not cfg.get("wire"):
        raise ValueError("请选择已完成的报文批次")
    summary = json.loads(run["summary"])["wire"]
    with batch_queries.reader(batches.result(service, project, run["id"])) as db:
        if op == "wireRecord":
            from . import wire_xml

            return wire_xml.inspect_line(service, project, db, cfg, body)
        if op == "wireSlice":
            from . import wire_fixed

            return wire_fixed.inspect_line(service, project, db, cfg, body)
        if op == "wireStats":
            return summary
        return page(db, cfg, body, summary)


def export(archive, db, item, sheets, service, project):
    from .handover import _sheet

    cfg = item["config"]
    w = cfg["wire"]
    s = item["summary"]["wire"]
    if "xml" in s:
        from . import wire_xml

        wire_xml.export(archive, db, item, sheets, service, project)
    if "fixed" in s:
        from . import wire_fixed

        wire_fixed.export(cfg, s["fixed"], archive, sheets)
        archive.csv(
            "底稿/定长原文定位.csv",
            [
                "来源",
                "行",
                "字段",
                "单位",
                "起始位",
                "结束位",
                "空格处理",
                "原文（JSON 字符串）",
                "比对输入（JSON 字符串）",
            ],
            (row for side in s["fixed"] for row in wire_fixed.originals(service, project, db, item, side)),
        )
    total = {r["index"]: r for r in s["columns"]}
    info = []
    for i, r in enumerate(w["columns"]):
        stats = total.get(i, {})
        info.append(
            [
                r["left"],
                r["right"],
                wire_plan.KINDS[r["kind"]],
                "是" if r["required"] else "",
                *[stats.get(key, "") for key in ("diff", "invalid", "format", "hold", "leftBad", "rightBad")],
                r["note"],
            ]
        )
    headers = [
        "本次列",
        "基准列",
        "比较方式",
        "必填",
        "差异",
        "无效",
        "规范后一致",
        "暂不换算",
        "本次无效",
        "基准无效",
        "不比较原因",
    ]
    sheets.append(_sheet("报文字段核对", headers, info, [23, 23, 16, 9, 10, 10, 16, 15, 15, 15, 42]))
    archive.csv("底稿/报文字段核对.csv", headers, info)

    def deltas():
        for v in rows(db, cfg, sort=False):
            field = w["columns"][v["index"]]
            yield [
                v["k"],
                v["ll"],
                v["rl"],
                field["left"],
                field["right"],
                wire_plan.KINDS[field["kind"]],
                LABELS[v["category"]],
                v["left"],
                v["right"],
                v["lv"],
                v["rv"],
                v["delta"],
                v["reason"],
            ]

    titles = HEAD[:]
    if "xml" in s:
        for side, i, tag in [("left", 1, "本次"), ("right", 2, "基准")]:
            if side in s["xml"]:
                titles[i] = tag + "记录序号"
                titles[i + 6] = tag + "解析值"
    if "fixed" in s:
        titles[7:9] = ["本次比对输入", "基准比对输入"]
    archive.csv("底稿/报文字段差异与格式.csv", titles, deltas())

    def invalid():
        for side, line, n in db.execute("SELECT * FROM wire_invalid ORDER BY side,line,col"):
            r = w["columns"][n]
            yield [
                "基准" if side else "本次",
                line,
                r["right" if side else "left"],
                wire_plan.KINDS[r["kind"]],
            ]

    archive.csv(
        "底稿/报文无效值定位.csv",
        ["来源", "XML 记录序号或表格行" if "xml" in s else "行号", "字段", "要求"],
        invalid(),
    )
