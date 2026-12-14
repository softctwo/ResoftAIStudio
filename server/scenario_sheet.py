"""Text-only interview forms and value-only Mapping review workbooks."""

from __future__ import annotations

import re

from . import blueprint, mapping_excel as excel
from .meeting_export import sheet

INSTRUCTIONS = [
    [
        "用途",
        "先讨论出数范围，再讨论关联和字段例外。仅供本项目内部访谈。所有回填列请使用文本格式。",
    ],
    [
        "回收",
        "只在答复页、分路、关联、例外中填写。导入后需复核签认，上传文件本身不会签字或修改已存 Mapping。",
    ],
    [
        "分路",
        "每路填纳入或排除。复制整行并另编 R 编号可同源拆分。新增主表选「新增」。排除须写原因。",
    ],
    [
        "来源边界",
        "填「仅范围」保留未核关联建议，或「限定」只用主表及所列的关联表。条件填业务说明，不执行 SQL。",
    ],
    [
        "关联",
        "限定时按 R 编号列出可用来源。角色可填补充属性、明细汇总或关联待核。未填写时只用主表。",
    ],
    [
        "例外",
        "填限定来源、置空、常量、当期日期或暂缓。参数分别填 S 编号、留空、常量值、留空或暂缓原因。",
    ],
    [
        "签认",
        "业务专家填写姓名、依据及「确认」。独立评测用此声明记录依据。工作台仍须在页面另行确认。",
    ],
]


def reference_tables(interview, plan):
    directory = interview.directory
    wanted = {r["source"] for r in plan["routes"]} | set(plan["alternatives"])
    for r in plan["routes"]:
        wanted.update(v["source"] for v in r["helpers"])
    return sorted(directory.tables, key=lambda k: (k not in wanted, k))[:5000]


def form(interview, plan, stamp):
    routes = [
        [f"R{r['base']:02d}", f"B{r['base']:02d}", r["source"], r["title"], "", "", ""]
        for r in plan["routes"]
    ]
    cols = interview.fields
    tables = reference_tables(interview, plan)
    directory = interview.directory
    info = [
        *INSTRUCTIONS,
        [
            "范围",
            f"来源表列出 {len(tables)} / {len(directory.tables)} 张。未列出的表请在工作台中检索。",
        ],
    ]
    return [
        sheet(
            "答复",
            ["核对事项", "内容"],
            [
                ["目标表", plan["title"]],
                ["问题指纹", stamp],
                ["粒度与业务键", ""],
                ["重复与迁移处理", ""],
                ["访谈依据", ""],
                ["业务专家", ""],
                ["专家意见", ""],
                *info,
            ],
            [22, 90],
        ),
        sheet(
            "分路",
            "分路号 初稿分支 来源号 场景名 结论 来源边界 出数条件或排除原因".split(),
            routes,
            [12, 14, 13, 39, 12, 14, 60],
            "C2",
        ),
        sheet(
            "关联",
            "分路号 来源号 角色 关联依据或汇总口径".split(),
            [],
            [12, 15, 19, 65],
        ),
        sheet("例外", "分路号 字段号 口径 参数".split(), [], [12, 26, 19, 52]),
        sheet(
            "问题清单",
            "问题号 适用分支 主题 建议访谈人 线索 待核实问题 涉及字段".split(),
            [
                [
                    q["id"],
                    f"B{q['base']:02d}" if q["base"] else "全表",
                    q["topic"],
                    q["owner"],
                    q["evidence"],
                    q["ask"],
                    "、".join(cols[f]["field"] for f in q["fields"])[:10000],
                ]
                for q in plan["questions"]
            ],
            [12, 14, 18, 22, 48, 68, 55],
            "D2",
        ),
        sheet(
            "来源表",
            "来源号 系统 表名 表说明 标识列 字段数".split(),
            [
                [
                    sid,
                    *key,
                    directory.catalog.labels[key],
                    entry["keys"],
                    str(entry["columns"]),
                ]
                for sid in tables
                for key in [directory.lookup(sid)]
                for entry in [directory.item(key)]
            ],
            [13, 20, 31, 32, 38, 12],
        ),
        sheet(
            "目标字段",
            "字段号 字段名 业务名称 类型 主键 必填".split(),
            [
                [k, *[f[x] for x in ("field", "name", "type", "key", "required")]]
                for k, f in cols.items()
            ],
            [25, 30, 32, 22, 10, 10],
        ),
    ]


def parse(interview, plan, stamp, encoded):
    expected = form(interview, plan, stamp)
    actual = excel.read_workbook(
        "答复.xlsx", encoded, visible_only=True, text_only=True
    )["sheets"]
    if len(actual) != len(expected) or any(
        s["hidden"] or s.get("merges") for s in actual
    ):
        raise ValueError("请使用本轮完整、可见且未合并单元格的访谈模板")
    collected = {}
    for i, (spec, source) in enumerate(zip(expected, actual, strict=True)):
        name = spec["name"]
        width = len(spec["rows"][0])
        if name != source["name"] or any(
            len(r) > width and any(r[width:]) for r in source["rows"]
        ):
            raise ValueError("访谈模板页签顺序或列数发生变化")
        rows = [(r + [""] * width)[:width] for r in source["rows"] if any(r)]
        if not rows or rows[0] != spec["rows"][0]:
            raise ValueError(f"请保留「{name}」原始表头")
        if i == 0:
            fixed = [list(r) for r in rows]
            for r in fixed[3:8]:
                r[1] = ""
            if fixed != spec["rows"]:
                raise ValueError("访谈问题指纹或说明不匹配")
        elif i >= 4 and rows != spec["rows"]:
            raise ValueError(f"请保留「{name}」中的原始内容")
        collected[name] = rows[1:]
    grain, overlap, basis, expert, opinion = (
        r[1].strip() for r in collected["答复"][2:7]
    )
    routes, omitted, ids = {}, [], set()
    for number, base, sid, title, decision, boundary, scope in collected["分路"]:
        if not re.fullmatch("R[0-9]{1,3}", number) or number in ids:
            raise ValueError("请填写不重复的分路号，如 R01")
        ids.add(number)
        if not (base == "新增" or re.fullmatch("B[0-9]{2}", base)):
            raise ValueError("请按模板填写 B 分支编号或新增")
        i = 0 if base == "新增" else int(base[1:])
        if base != "新增" and (
            not 1 <= i <= len(plan["routes"]) or interview.template(i) != sid
        ):
            raise ValueError("初稿分支与来源编号不匹配")
        if decision == "排除" and i:
            omitted.append(dict(base=i, reason=scope))
            continue
        if decision != "纳入" or boundary not in ("限定", "仅范围"):
            raise ValueError(f"请核对 {number} 的纳入或排除结论及来源边界")
        routes[number] = dict(
            base=i,
            source=sid,
            title=title,
            closed=boundary == "限定",
            scope=scope,
            links=[],
            rules=[],
        )
    for name in ("关联", "例外"):
        for number, a, b, c in collected[name]:
            if number not in routes:
                raise ValueError(f"「{name}」须指向已纳入的分路")
            if name == "关联":
                routes[number]["links"].append(dict(source=a, role=b, condition=c))
            else:
                routes[number]["rules"].append(dict(fid=a, kind=b, value=c))
    reply = interview.validate(
        dict(
            grain=grain, overlap=overlap, routes=list(routes.values()), omitted=omitted
        )
    )
    return dict(reply=reply, basis=basis, expert=expert, confirmed=opinion == "确认")


def string(p):
    if not p:
        return "未覆盖"
    parts = [" / ".join(ref) for ref in p.get("refs", [])]
    parts.append(p.get("rule") or p.get("kind") or "待核实")
    if p["value"]:
        parts.append(p["value"])
    return " · ".join(parts)


def mapping(interview, record, prediction):
    """Generate a new one-target draft. Do not copy any saved scenario or expression."""
    book = blueprint.empty()
    t = interview.target
    tid = t["id"]
    book["目标表目录"].append([tid, t["table"], t["label"]])
    for f in interview.fields.values():
        book["目标字段"].append(
            [
                tid,
                *[
                    f[k]
                    for k in (
                        "id",
                        "field",
                        "name",
                        "type",
                        "key",
                        "required",
                        "domain",
                    )
                ],
            ]
        )
    used = set()
    for j, b in enumerate(prediction["branches"], 1):
        sid = f"SC{j:02d}"
        book["取数场景"].append([sid, tid, b["title"], b["scope"], record["expert"]])
        for fid, p in b["rows"].items():
            ref = p["refs"][0] if p["refs"] else ["", "", ""]
            if ref[0]:
                used.add(tuple(ref))
            note = " · ".join([p["why"], *p["risks"]])
            book["字段映射"].append(
                [sid, fid, *ref, p["kind"], p["value"], "", "", "", "", "", note]
            )
            if not p["kind"] or p.get("checks") or (ref[0] and ref[:2] != b["main"]):
                book["访谈问题"].append(
                    [
                        f"Q{len(book['访谈问题']):04d}",
                        t["table"],
                        interview.fields[fid]["field"],
                        f"{sid} · {note}",
                        "业务与数据负责人",
                        "待复核",
                    ]
                )
    for ref in sorted(used):
        col = interview.catalog.cols[ref]
        book["源字段目录"].append(
            [
                *ref,
                col["name"],
                col["type"],
                col["label"],
                "",
                "",
                {"Y": "N", "N": "Y"}.get(col["required"], ""),
            ]
        )
    book["填写说明"].extend(
        [
            [
                "使用限制",
                "此为单表访谈复拟稿，未批准执行。场景条件是业务说明。逐路核实关联键、汇总、防重和类型后再试算。",
            ],
            ["签认依据", record["basis"]],
            ["签认人", record["expert"]],
            ["复核意见", record["note"]],
            ["确认指纹", record["signature"]],
            ["生成指纹", record["revision"]],
        ]
    )
    return blueprint.sheets(book)


def audit(interview, record, diff):
    info = [
        ["输入", "元数据初稿与已确认业务范围。取法为复拟建议，尚未经试算和验收。"],
        ["确认人", record["expert"]],
        ["签认依据", record["basis"]],
        ["复核意见", record["note"]],
        ["一行的粒度", record["reply"]["grain"]],
        ["防重", record["reply"]["overlap"]],
        ["初稿指纹", record["stamp"]],
        ["答复指纹", record["digest"]],
        ["签认指纹", record["signature"]],
        ["生成指纹", record["revision"]],
    ]
    if diff["scored"]:
        left, right = diff["before"], diff["after"]
        info.append(
            [
                "参照",
                "已存版本，非独立验收。整组配对，不逐字段择优。漏路计分，未判定项单列。",
            ]
        )
        for name, k in (
            ("直取来源", "direct"),
            ("严格一致", "strict"),
            ("整组一致", "whole"),
        ):
            n = left.get(k, 0)
            x, y = left.get(k + "_hit", 0), right.get(k + "_hit", 0)
            info.append(
                [
                    name,
                    f"{x}/{n} → {y}/{n} · {(y - x) * 100 / n:+.1f} 个百分点"
                    if n
                    else "无可判定样本",
                ]
            )
        c = diff["counts"]
        info.append(
            [
                "去重直取关系",
                f"{c['distinctBefore']} → {c['distinctAfter']} / {c['distinct']} · 同目标字段和来源列至少命中一次只计一项",
            ]
        )
        for key, title in (
            ("新增命中", "新增命中"),
            ("退步", "退步"),
            ("fieldDecisions", "含字段指定"),
            ("rematched", "分支重新配对"),
            ("enteredWrong", "新增错答"),
        ):
            info.append([title, str(diff["counts"].get(key, 0))])
    else:
        info.append(["参照", "未打开已存答案，仅按对初稿分支的继承关系展示变化。"])
    scope = []
    for i, r in enumerate(record["reply"]["routes"], 1):
        scope.append(
            [
                str(i),
                str(r["base"] or "新增"),
                r["title"],
                " / ".join(interview.directory.lookup(r["source"])),
                r["scope"],
                "限定" if r["closed"] else "仅范围",
                "\n".join(
                    " · ".join(
                        [
                            " / ".join(interview.directory.lookup(h["source"])),
                            h["role"],
                            h["condition"],
                        ]
                    )
                    for h in r["links"]
                ),
            ]
        )
    for v in record["reply"]["omitted"]:
        scope.append(["排除", str(v["base"]), "", "", v["reason"], "", ""])
    details = []
    for group in diff["groups"]:
        for r in group["rows"]:
            f = interview.fields[r["fid"]]
            p = r["after"] or {}
            ref = r.get("ref", {})
            details.append(
                [
                    str(group.get("index", "额外" if group.get("extra") else "")),
                    group.get("title", ""),
                    str((group["before"] or {}).get("index", "")),
                    str((group["after"] or {}).get("index", "")),
                    f["field"],
                    f["name"],
                    r["state"],
                    string(r["before"]),
                    string(r["after"]),
                    string(ref) if ref else "",
                    str(ref.get("line", "")),
                    p.get("decision", ""),
                    r.get("errorBefore", ""),
                    r.get("errorAfter", ""),
                    "是" if group.get("rematch") else "",
                    p.get("why", ""),
                    " · ".join(p.get("risks", [])),
                ]
            )
    return [
        sheet("本轮范围", ["核对事项", "内容"], info, [22, 90]),
        sheet(
            "分路结论",
            "复拟 初稿 场景名 主表 业务范围 边界 关联依据".split(),
            scope,
            [10, 10, 25, 35, 48, 13, 60],
        ),
        sheet(
            "逐字段变化",
            "参照组 场景 初稿 复拟 目标字段 中文名称 变化 初稿取法 复拟取法 参照取法 参照行 字段指定 原诊断 新诊断 重新配对 取法依据 待核实".split(),
            details,
            [11, 20, 10, 10, 22, 25, 16, 40, 40, 40, 11, 15, 18, 18, 12, 36, 42],
            "G2",
        ),
    ]
