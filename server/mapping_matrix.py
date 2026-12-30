"""Compare the sources of a single target across every branch of a working Excel Mapping."""

from __future__ import annotations

import base64
from collections import Counter, defaultdict
from copy import deepcopy
import re

from . import etl_design, mapping_engine, mapping_excel, mapping_store, scope_proof
from .reconciliation import required
from .workbench import checked
from .meeting_export import sheet

SUM_WORDS = re.compile(r"汇总|合计|累加|求和|\bSUM\s*[(（]", re.I)


def catalog(book):
    counts = Counter(v[1] for _, v in book.scenes.values())
    return [
        dict(
            id=k,
            table=t[1],
            name=t[2],
            line=book.table_lines[k],
            fields=len(book.fields[k]),
            scenes=counts[k],
            owner=t[4],
        )
        for k, t in book.tables.items()
    ]


def assess(book, n, fid, sid, links, problems):
    lines = links.get(fid, [])
    cell = dict(lines=[i for i, _ in lines])
    flags = []
    if not lines:
        return cell | dict(flags=["缺映射行"])
    if len(lines) > 1:
        flags.append("重复映射")
    index, r = lines[0]
    key = tuple(k.casefold() for k in r[2:5])
    if not r[5]:
        flags.append("加工待确认")
    op, _ = mapping_engine._rule(r[5], r[4], r[3], r[6], "")
    if r[5] != "组合取值" and op not in ("CONST", "NULL", "PERIOD"):
        if not all(key):
            flags.append("来源待补")
        elif key not in book.sources:
            flags.append("未登记字典")
        elif book.invalid.get((4, key)):
            flags.append("字典不唯一")
        elif not book.sources[key][4]:
            flags.append("源类型待确认")
    if etl_design.interview_question(sid, fid) in book.interview_blocks:
        flags.append("访谈未确认")
    if book.invalid.get((1, (fid,))):
        flags.append("字段ID不唯一")
    if not book.fields[book.scenes[sid][1][1]][fid][1][4]:
        flags.append("目标类型待补")
    if not flags and (index in problems["字段映射"] or n in problems["目标字段"]):
        flags.append("编译拦截")
    if SUM_WORDS.search(r[5] + "\n" + r[12]):
        cell["hint"] = True
    return cell | dict(flags=flags)


def branch(book, sid, line, values, fields):
    design = book.scene(sid)
    errors = defaultdict(set)
    for v in design.issues:
        if v["severity"] == "error":
            errors[v["sheet"]].add(v["rowNo"])
    links = defaultdict(list)
    sources = {}
    children = set()
    for index, row in book.links[sid]:
        links[row[1]].append((index, row))
        if row[3]:
            key = (row[2].casefold(), row[3].casefold())
            src = sources.setdefault(key, dict(system=row[2], table=row[3], columns=0))
            src["columns"] += 1
        if row[8]:
            children.add(row[8].casefold())
    for target in children:
        if not any(t == target for _, t in sources):
            systems = {s[0]: s[1] for (sys, name, c), s in book.sources.items() if name == target}
            system = next(iter(systems)) if len(systems) == 1 else ""
            sources[system.casefold(), target] = dict(
                system=system, table=systems.get(system, target), columns=0
            )
    for (_, tab), v in sources.items():
        v["role"] = "关联" if tab in children else "主表"
    cells = [assess(book, n, k, sid, links, errors) for k, (n, _) in fields.items()]
    if design.composition:
        sources = {
            (s["system"], s["physical"]): dict(
                system=s["system"], table=s["physical"], columns=len(s["fields"]), role=s["role"]
            )
            for s in design.sources
        }
        for cell, (fid, _) in zip(cells, fields.items(), strict=True):
            parts = []
            for term in design.composition["terms"]:
                if term["fid"] != fid:
                    continue
                s = design.sources[term["lane"]]
                parts.append(
                    dict(
                        row=term["row"],
                        source=s["system"],
                        table=s["physical"],
                        alias=s["table"],
                        field=term["column"],
                        op=term["op"],
                        join=s["join"],
                        dedup=s["identity"],
                        where=s["condition"],
                        sign=term["sign"],
                        unit=term["unit"],
                        to=term["targetUnit"],
                        missing=s["missing"],
                        group=s["group"],
                    )
                )
            if parts:
                cell["parts"] = parts
                cell["hint"] = False
    problems = []
    if book.invalid.get((2, (sid,))):
        problems.append("场景标识重复，先修正取数场景表")
    if not values[4]:
        problems.append("需指定访谈负责人")
    if any(not v["system"] for v in sources.values()):
        problems.append("部分源表尚未明确系统")
    if not design.composition and len([k for k in sources if k[1] not in children]) > 1:
        problems.append("有多张主表候选，明确分场出数还是同键关联")
    if not design.composition and len({k[1] for k in sources}) != len(sources):
        problems.append("跨系统同名表，需明确各自角色和来源")
    extra = set(links) - set(fields)
    if extra:
        problems.append(f"{len(extra)} 组字段映射不属于本目标表")
    systems = list(dict.fromkeys(v["system"] for v in sources.values() if v["system"]))
    return dict(
        id=sid,
        name=values[2],
        line=line,
        owner=values[4],
        where=values[3],
        sources=list(sources.values()),
        systems=systems,
        ready=design.info["ready"],
        reason=design.info["reason"],
        alerts=problems,
        gaps=sum(bool(c["flags"]) for c in cells),
        hints=sum(c.get("hint", False) for c in cells),
    ), cells


def scene_scope(branch):
    mains = [v for v in branch["sources"] if v["role"] == "主表" and v["system"]]
    if len(mains) != 1:
        return dict(id=branch["id"], where=branch["where"], system="", table="")
    main = mains[0]
    return dict(id=branch["id"], where=branch["where"], system=main["system"], table=main["table"])


def check_scope(branches, day):
    scopes = defaultdict(list)
    for s in branches:
        s["overlaps"] = []
        mains = [v for v in s["sources"] if v["role"] == "主表" and v["system"]]
        if len(mains) == 1:
            v = mains[0]
            scopes[v["system"].casefold(), v["table"].casefold()].append(s)
    for siblings in scopes.values():
        if len(siblings) < 2:
            continue
        clauses = Counter(s["where"] for s in siblings)
        for s in siblings:
            if "" in clauses:
                s["alerts"].append("同一主表有全量分支，核实重复覆盖")
            elif clauses[s["where"]] > 1:
                s["alerts"].append("同一主表有相同条件，核实重复覆盖")
            else:
                s["alerts"].append("共用主表，合并前验证互斥与漏取")
    proof = scope_proof.review([scene_scope(s) for s in branches], day)
    by_id = {s["id"]: s for s in branches}
    for item in proof["overlaps"]:
        text = scope_proof.describe(item)
        for key in dict.fromkeys((item["left"], item["right"])):
            branch = by_id.get(key)
            if not branch:
                continue
            branch["overlaps"].append(item)
            if text not in branch["alerts"]:
                branch["alerts"].append(text)
    return proof


def build(book, table):
    tables = catalog(book)
    selected = next((v for v in tables if v["id"] == table), None)
    if not selected or not table:
        raise ValueError("请选择有效目标表")
    if book.invalid.get((0, (table,))):
        raise ValueError("目标表编号重复，请先核对目标表目录")
    fields = book.fields[table]
    grid = [
        dict(
            id=fid,
            line=n,
            name=v[3],
            field=v[2],
            type=v[4],
            key=v[5].upper() in ("Y", "是", "1"),
            required=v[6],
            cells=[],
        )
        for fid, (n, v) in fields.items()
    ]
    scene = []
    variants = [set() for _ in fields]
    mapping_rows = {n: r for sid, (_, s) in book.scenes.items() if s[1] == table for n, r in book.links[sid]}
    for sid, (line, r) in book.scenes.items():
        if r[1] != table:
            continue
        summary, cells = branch(book, sid, line, r, fields)
        scene.append(summary)
        for i, (row, cell) in enumerate(zip(grid, cells, strict=True)):
            row["cells"].append(cell)
            candidates = cell["lines"]
            if len(candidates) == 1:
                link = mapping_rows[candidates[0]]
                parts = tuple(
                    (
                        v["source"],
                        v["table"],
                        v["field"],
                        v["op"],
                        v["sign"],
                        v["unit"],
                        v["to"],
                        v["where"],
                        tuple(v["join"]),
                        tuple(v["dedup"]),
                        v["group"],
                        v["missing"],
                    )
                    for v in cell.get("parts", [])
                )
                variants[i].add(tuple(link[2:12]) + parts)
            else:
                variants[i].add(None)
    proof = check_scope(scene, book.date)
    for row, values in zip(grid, variants, strict=True):
        row.update(
            variant=len(values) > 1,
            gaps=sum(bool(c["flags"]) for c in row["cells"]),
            hint=any(c.get("hint", False) for c in row["cells"]),
        )
    return dict(
        tables=tables,
        table=selected,
        date=book.date,
        digest=book.digest,
        branches=scene,
        fields=grid,
        systems=list(dict.fromkeys(t for s in scene for t in s["systems"])),
        stats=dict(
            gaps=sum(v["gaps"] for v in scene),
            ready=sum(v["ready"] for v in scene),
            variants=sum(v["variant"] for v in grid),
            hints=sum(v["hints"] for v in scene),
            coverage=sum(bool(s["alerts"]) for s in scene),
            exclusive=proof["exclusive"],
        ),
        overlaps=proof["overlaps"],
    )


def add(book, raw, tid, incoming):
    if tid not in book.tables or not tid or book.invalid.get((0, (tid,))):
        raise ValueError("目标表缺失或不唯一，不能批量创建")
    fields = book.fields[tid]
    if not fields or any(not fid or book.invalid.get((1, (fid,))) for fid in fields):
        raise ValueError("请先确认目标字段编号完整且唯一")
    if not isinstance(incoming, list) or not 1 <= len(incoming) <= 50:
        raise ValueError("一次可新建 1 至 50 个场景")
    keys = {k.casefold() for k in book.scenes}
    sheets = deepcopy(raw["sheets"])
    if any(t.get("merges") for t in sheets[2:4]):
        raise ValueError("请先拆分场景或映射中的合并单元格")
    if len(sheets[3]["rows"]) + len(fields) * len(incoming) > 25000:
        raise ValueError("新增后字段映射超过 25,000 行，请按主题拆分")
    for row in incoming:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("每行填写编号、场景名称、过滤条件和负责人")
        k = required(row[0], 120, "请填写场景编号")
        if k.casefold() in keys:
            raise ValueError(k + " 与已有或新建场景编号重复")
        if not re.fullmatch(r"[\w.-]+", k):
            raise ValueError("场景编号只使用文字、数字、下划线、点和短横线")
        keys.add(k.casefold())
        name = required(row[1], 200, "请填写场景名称")
        owner = required(row[3], 80, "请填写访谈负责人")
        sheets[2]["rows"].append([k, tid, name, checked(row[2], 2000), owner])
        sheets[3]["rows"].extend([[k, fid, *([""] * 13)] for fid in fields])
    result = mapping_store._validate(dict(name=raw["name"], sheets=sheets))
    etl_design.Workbook(result, 1, book.date)
    return result


def handle(operation, body):
    raw = mapping_store._validate(body.get("book"))
    book = etl_design.Workbook(raw, 1, body.get("date"))
    tid = checked(body.get("table"), 200)
    if operation == "matrixAdd":
        return add(book, raw, tid, body.get("rows"))
    result = build(book, tid)
    if operation == "matrixSheet":
        data = export(book, result, checked(body.get("revision", "当前工作稿"), 40))
        return dict(encoded=base64.b64encode(data).decode())
    return result


def cell_text(cell, rows):
    if not cell["lines"]:
        return "【缺映射行】"
    if len(cell["lines"]) > 1:
        return "【重复映射】" + ",".join(map(str, cell["lines"][:12]))
    line = cell["lines"][0]
    r = rows[line]
    value = " · ".join(s for s in (r[2], ".".join(x for x in r[3:5] if x)) if s)
    rule = r[5] or "待明确加工"
    if r[6]:
        rule += " [" + r[6] + "]"
    text = [value, rule + " · 行 " + str(line)]
    for p in cell.get("parts", []):
        text.append(
            f"{'加' if p['sign'] == 1 else '减'} {p['source']} / {p['table']}.{p['field']} {p['op']} {p['unit']}→{p['to']} · 组成行{p['row']}"
        )
    if cell["flags"]:
        text.append(" / ".join(cell["flags"]))
    if cell.get("hint"):
        text.append("汇总口径待核实")
    return "\n".join(x[:160] for x in text if x)


def prompts(c):
    if c.get("hint"):
        return "逐项确认参与系统、汇总键和明细唯一键，核实增减方向、币种、金额单位、冲销和无明细时的处理。"
    if len(c["lines"]) > 1:
        return "确认是否为并列业务场景、关联属性或共同计入一个字段。先拆清取数关系。"
    return "请明确业务含义、来源系统与物理表列、取数时点、转换规则、例外和一笔可复算样本。"


def export(book, result, revision):
    scenes = result["branches"]
    mapping_rows = {n: r for s in scenes for n, r in book.links[s["id"]]}
    fields = result["fields"]
    t = result["table"]
    label = t["table"] + " · " + t["name"]
    boundaries = []
    topics = []

    def topic(s, field, source, problem, question):
        topics.append([s["owner"], s["id"], field, source, problem, question, "", "", ""])

    for s in scenes:
        src = "\n".join(
            v["role"] + " · " + (v["system"] or "系统待核") + " / " + v["table"] for v in s["sources"]
        )
        boundaries.append(
            [
                s["id"],
                s["name"],
                s["owner"],
                str(s["line"]),
                src[:1500],
                s["where"],
                "通过" if s["ready"] else s["reason"],
                str(s["gaps"]),
                str(s["hints"]),
                "\n".join(s["alerts"]),
            ]
        )
        if s["alerts"] or s["reason"]:
            topic(
                s,
                "场景范围",
                "取数场景 " + str(s["line"]),
                " / ".join(s["alerts"] + [s["reason"]]).strip(" /"),
                "确认哪些合同由本场景负责，重叠或未匹配时如何处理。列出系统边界、主表、主键和穿行样本。",
            )
    tabs = []
    for start in range(0, max(1, len(scenes)), 12):
        span = scenes[start : start + 12]
        rows = []
        for f in fields:
            cols = []
            for s, c in zip(span, f["cells"][start : start + 12], strict=True):
                cols.append(cell_text(c, mapping_rows))
                if c["flags"] or c.get("hint"):
                    topic(
                        s,
                        f["field"] + " · " + f["name"],
                        "映射 " + ",".join(map(str, c["lines"][:10]))
                        if c["lines"]
                        else "目标字段 " + str(f["line"]),
                        " / ".join(c["flags"] + (["汇总线索"] if c.get("hint") else [])),
                        prompts(c),
                    )
            rows.append(
                [
                    f["field"],
                    f["name"],
                    f["type"],
                    "主键" if f["key"] else f["required"],
                    "有差别" if f["variant"] else "",
                    *cols,
                ]
            )
        tabs.append(
            sheet(
                "场景矩阵" + (str(1 + start // 12) if len(scenes) > 12 else ""),
                [
                    "目标物理列",
                    "中文名",
                    "目标类型",
                    "主键或必填",
                    "取数定义",
                    *[v["id"] + " · " + v["name"] for v in span],
                ],
                rows,
                [23, 24, 18, 13, 14] + [39] * len(span),
                "C2",
            )
        )
    tabs.append(
        sheet(
            "范围与边界",
            [
                "场景ID",
                "名称",
                "访谈负责人",
                "场景行",
                "来源清单",
                "过滤条件",
                "联调结构检查",
                "有缺口",
                "汇总提示",
                "范围提示",
            ],
            boundaries,
            [21, 26, 21, 12, 44, 46, 34, 12, 12, 40],
        )
    )
    for start in range(0, max(len(topics), 1), 20000):
        tabs.append(
            sheet(
                "待核实清单" + (str(1 + start // 20000) if len(topics) > 20000 else ""),
                [
                    "负责人",
                    "场景",
                    "字段或范围",
                    "工作簿位置",
                    "疑点",
                    "访谈要点",
                    "业务答复",
                    "证据位置",
                    "确认人",
                ],
                topics[start : start + 20000],
                [19, 22, 30, 19, 36, 64, 38, 35, 19],
                "C2",
            )
        )
    tabs.append(
        sheet(
            "工作簿依据",
            ["核对事项", "说明"],
            [
                ["材料", "内部核对使用，含客户源表和物理字段。不得直接作为变更或报送依据。"],
                ["目标", label],
                ["工作簿", book.name],
                ["页面状态", revision],
                ["工作簿 SHA-256", book.digest],
                ["模拟报告日", book.date],
                [
                    "口径",
                    "场景按业务行分流，列按目标字段定义比较。差别包括系统、表、列、加工、默认值、码表和关联声明。",
                ],
                [
                    "范围",
                    "汇总文字只提示补访。共用主表且互斥未证明时，禁止合并导出，并列出重叠样例。场景独立检查通过后，仍须合并核对业务键和覆盖范围。",
                ],
            ],
            [24, 90],
        )
    )
    return mapping_excel.write_workbook(tabs)
