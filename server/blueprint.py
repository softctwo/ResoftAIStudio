"""Normalize wide interview sheets into an editable, relational Excel workbook.

The first eight sheets are working data. Imported interview evidence is retained
after them, unmodified. No SQL is evaluated or inferred from interview notes.
"""

from __future__ import annotations

import os
import re

LAYOUT = {
    "目标表目录": "表ID 目标表 表中文名 主题域 负责人",
    "目标字段": "表ID 字段ID 目标字段 中文名 数据类型 主键 必填 值域 使用位置",
    "取数场景": "场景ID 表ID 场景名称 过滤条件 负责人",
    "字段映射": "场景ID 字段ID 源系统 源表 源字段 加工逻辑 默认值 字典ID 关联表 关联字段 主表关联键 关联表键 访谈纪要 原表 原行",
    "源字段目录": "源系统 源表 源字段 中文名 数据类型 表中文名 ODS表 ODS字段 是否可空",
    "码值转换": "字典ID 源码 目标码 说明",
    "访谈问题": "问题ID 表名 字段 问题描述 负责人 状态 处理结论",
    "填写说明": "工作表 维护方法",
}
NOTES = [
    ["目标表目录", "一个物理目标表一行。表ID 为工作簿内唯一、稳定的编号。"],
    ["目标字段", "每行一个字段，字段ID 全簿唯一。必填使用 Y / N / C（条件必填），主键使用 Y / N。"],
    ["取数场景", "同一张表可按客户类型或业务系统拆成多个场景。场景ID 唯一，过滤条件留待联调核对。"],
    [
        "字段映射",
        "场景ID + 字段ID 唯一。一个场景一组投影，不能把不同场景列当作主备字段。原表和原行为访谈依据。",
    ],
    [
        "加工逻辑",
        "直取、去空格、转大写、转小写、日期转换、当期日期、分转元、常量、字典转换、优先级、置空、截取、拼接。截取在默认值填写起点和长度，例如 1,4。拼接在默认值填写后缀，或在关联字段填写同一源表的第二段字段。条件必填须登记触发条件，例如访谈纪要写 条件必填：status=01；确需先联调时写 条件必填豁免：理由。自然语言保留供复核。",
    ],
    [
        "空值默认",
        "直取、字符转换、日期转换、分转元只给源 NULL 补目标默认值。字典默认还包括未知码。非法数值和日期不能用默认值替代。",
    ],
    ["关联取值", "在主表行声明关联表和两侧键。优先级用关联字段作非空备用值，关联表单独取值请另建映射行。"],
    [
        "组合关联",
        "例如主表关联键 ORG_ID,LOAN_ID 对应关联表键 BRANCH,CONTRACT_NO。按序逐列相等，最多 8 列。关联表键须完整且组合唯一。",
    ],
    ["源字段目录", "源系统 + 源表 + 源字段 对应源端定义。未确认类型留空，演练按转换规则推断。"],
    ["码值转换", "每行一对代码。映射行填字典ID，未匹配码使用配置的默认值。请按文本维护前导零。"],
    ["访谈问题", "以问题ID追踪待确认事项，补充负责人、业务结论。附加工作表保留原始资料。"],
]


def empty():
    data = {n: [cols.split()] for n, cols in LAYOUT.items()}
    data["填写说明"].extend(NOTES)
    return data


def sheets(data):
    return [
        dict(name=n, rows=[r + [""] * (len(rows[0]) - len(r)) for r in rows], headerRow=1, freeze="C2")
        for n, rows in data.items()
    ]


def sample():
    data = empty()
    data["目标表目录"] += [
        ["T01", "RPT_CORP_CUST", "对公客户信息表", "客户", "业务组"],
        ["T02", "RPT_G01", "G01 账户余额明细", "财务", "数据组"],
    ]
    data["取数场景"] += [
        ["S01", "T01", "对公客户", "", "数据组"],
        ["S02", "T01", "担保客户", "", "数据组"],
        ["S03", "T02", "本币及外币", "", "财务组"],
    ]
    fields = [
        ("cust_id", "客户编号", "VARCHAR2(32)", "CUST_ID", "直取"),
        ("cust_name", "客户名称", "VARCHAR2(120)", "CUST_NAME", "去空格"),
        ("id_type", "证件类型", "CHAR(2)", "ID_TYPE", "字典转换"),
        ("id_no", "证件号码", "VARCHAR2(32)", "ID_NO", "直取"),
        ("org_code", "所属机构号", "VARCHAR2(12)", "ORG_ID", "直取"),
        ("cust_type", "客户类别", "CHAR(2)", "", "常量"),
        ("open_date", "开户日期", "DATE", "OPEN_DATE", "日期转换"),
        ("phone", "联系电话", "VARCHAR2(30)", "PHONE", "优先级"),
        ("reg_capital", "注册资本（元）", "NUMBER(18,2)", "CAP_FEN", "分转元"),
        ("currency", "注册币种", "CHAR(3)", "CCY", "转大写"),
        ("industry", "行业分类", "VARCHAR2(10)", "IND_CODE", "直取"),
        ("reg_address", "注册地址", "VARCHAR2(180)", "ADDRESS", "去空格"),
        ("rating", "内部评级", "VARCHAR2(8)", "RISK_LEVEL", "直取"),
        ("as_of", "数据日期", "INT", "", "当期日期"),
    ]
    accounts = [
        ("account_id", "账号", "VARCHAR(32)", "acct_no", "去空格"),
        ("org_code", "机构号", "VARCHAR(20)", "branch_no", "直取"),
        ("item_code", "项目代码", "VARCHAR(20)", "gl_item", "转大写"),
        ("currency", "币种", "CHAR(3)", "ccy", "转大写"),
        ("balance", "余额（元）", "NUMBER(18,2)", "balance_fen", "分转元"),
        ("as_of", "报告日", "DATE", "biz_date", "日期转换"),
    ]
    for tbl, items, scene, source in [("T01", fields, "S01", "T_CUST"), ("T02", accounts, "S03", "T_LEDGER")]:
        for j, (f, name, t, col, rule) in enumerate(items):
            fid = f"{tbl}-F{j + 1:02}"
            data["目标字段"].append(
                [
                    tbl,
                    fid,
                    f,
                    name,
                    t,
                    "Y" if not j or f == "as_of" else "N",
                    "Y" if j < 6 or f == "as_of" else "N",
                    "D_ID" if f == "id_type" else "",
                    "客户基础信息" if tbl == "T01" else "G01",
                ]
            )
            if col:
                data["源字段目录"].append(
                    [
                        "核心",
                        source,
                        col,
                        name.replace("（元）", "（分）") if rule == "分转元" else name,
                        {"日期转换": "CHAR(8)", "分转元": "INTEGER"}.get(rule, t),
                        "客户资料" if tbl == "T01" else "总账明细",
                    ]
                )
            data["字段映射"].append(
                [
                    scene,
                    fid,
                    "核心" if col else "",
                    source if col else "",
                    col,
                    rule,
                    "01" if f == "cust_type" else "",
                    "D_ID" if f == "id_type" else "",
                    *(["T_ADDR", "MOBILE", "CUST_ID", "CUST_ID"] if f == "phone" else [""] * 4),
                    "先取核心客户电话，缺失时从联系方式表补齐。" if f == "phone" else "",
                ]
            )
            if scene == "S01":
                data["字段映射"].append(
                    [
                        "S02",
                        fid,
                        "信贷" if j < 2 else "",
                        "T_GUARANTOR" if j < 2 else "",
                        col if j < 2 else "",
                        rule if j < 2 else "",
                    ]
                )
    data["源字段目录"].extend(
        [
            ["核心", "T_ADDR", "MOBILE", "移动电话", "VARCHAR(30)"],
            ["核心", "T_ADDR", "CUST_ID", "客户编号", "VARCHAR(32)"],
        ]
    )
    data["码值转换"] += [["D_ID", "A", "01", "统一社会信用代码"], ["D_ID", "B", "02", "其他证件"]]
    data["访谈问题"].append(
        ["Q01", "对公客户信息表", "rating", "担保客户评级是否按授信日取值", "业务组", "待确认", ""]
    )
    for field in data["源字段目录"][1:]:
        field.extend([""] * (8 - len(field)))
        field.append("是" if field[2] in ("MOBILE", "PHONE") else "否")
    return sheets(data)


def _get(row, idx):
    return row[idx].strip() if idx is not None and idx < len(row) else ""


def header_scan(value=None):
    """表头扫描深度，默认 200 行，可用 REGPILOT_MAPPING_HEADER_SCAN 或参数覆盖。"""
    if value is None:
        raw = os.environ.get("REGPILOT_MAPPING_HEADER_SCAN", "").strip()
        value = int(raw) if raw.isdigit() else 200
    if type(value) is not int or not 1 <= value <= 25000:
        raise ValueError("表头扫描深度须为 1 至 25000 的整数")
    return value


def _is_field_header(names):
    return (
        ("字段名称" in names and "中文名称" in names)
        or ("目标字段" in names or "目标字段代码" in names)
        or {"source", "target"} <= set(names)
    )


def _group_row(row, leaf):
    names = [v.strip() for v in row]
    if _is_field_header(names):
        return False
    filled = [name for name in names if name]
    leaf_filled = [name for name in leaf if name]
    if not filled or not leaf_filled:
        return False
    repeats = len(filled) > len(set(filled))
    sparse = len(filled) < len(leaf_filled) and len(filled) >= 2
    return repeats or sparse


def _combine_headers(block):
    width = max((len(row) for row in block), default=0)
    names = []
    for index in range(width):
        parts = []
        for row in block:
            text = row[index].strip() if index < len(row) else ""
            if text and (not parts or parts[-1] != text):
                parts.append(text)
        names.append("/".join(parts))
    return names


def _head(sheet, scan=None):
    depth = header_scan(scan)
    rows = sheet.get("rows") or []
    for i, row in enumerate(rows[:depth]):
        names = [v.strip() for v in row]
        if not _is_field_header(names):
            continue
        return i, names
    return None


def combined_headers(sheet, index, scan=None):
    """把多行表头合并成列名，不改写入参工作表。"""
    rows = sheet.get("rows") or []
    if not 0 <= index < len(rows):
        return []
    names = [v.strip() for v in rows[index]]
    start = index
    while start > 0 and index - start < 4 and _group_row(rows[start - 1], names):
        start -= 1
    return _combine_headers(rows[start : index + 1])


def convert(raw, header_scan=None):
    original = raw["sheets"]
    byname = {s["name"]: s["rows"] for s in original}
    if set(LAYOUT) - {"填写说明"} <= byname.keys():
        source = byname["源字段目录"]
        if source and source[0] == LAYOUT["源字段目录"].split()[:-1]:
            for i, row in enumerate(source):
                row.append("是否可空" if i == 0 else "")
        for name, headers in LAYOUT.items():
            if name != "填写说明" and (not byname[name] or byname[name][0] != headers.split()):
                raise ValueError(f"请按标准模板核对「{name}」列名与顺序")
        raw["sheets"] = [
            dict(next(s for s in original if s["name"] == n), headerRow=1) for n in LAYOUT if n in byname
        ]
        if "填写说明" not in byname:
            raw["sheets"].append(sheets(empty())[-1])
        raw["sheets"] += [s for s in original if s["name"] not in LAYOUT]
        return raw
    data = empty()
    catalog = {
        r[3].strip(): (r[2].strip(), r[0].strip()) for r in byname.get("接口目录", [])[2:] if len(r) > 3
    }
    sources = set()
    for sheet in sorted(
        original, key=lambda s: list(catalog).index(s["name"]) if s["name"] in catalog else len(catalog)
    ):
        head = _head(sheet, header_scan)
        if head is None:
            continue
        i, names = head
        sheet["headerRow"] = i + 1
        sheet["headerNames"] = combined_headers(sheet, i, header_scan)
        title = sheet["name"]
        tid = "T%03d" % len(data["目标表目录"])
        target, theme = catalog.get(title, ("", ""))
        if not target and "目标表" in names:
            target = next(
                (
                    _get(row, names.index("目标表"))
                    for row in sheet["rows"][i + 1 :]
                    if _get(row, names.index("目标表"))
                ),
                "",
            )
        if not target and re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", title):
            target = title
        data["目标表目录"].append([tid, target, title, theme])
        starts = [j for j, x in enumerate(names) if x.startswith("过滤条件")]
        if not starts:
            starts = [0]
        for g, start in enumerate(starts):
            stop = starts[g + 1] if g + 1 < len(starts) else len(names)
            indices = {
                re.sub(r"\.\d+$", "", x): j for j, x in enumerate(names) if j < starts[0] or start <= j < stop
            }

            def get(*cols):
                return next((_get(row, indices[col]) for col in cols if col in indices), "")

            sid = f"{tid}-S{g + 1:02}"
            label = (
                re.sub(r"^过滤条件[\d.：:\-\s]*", "", names[start])
                if names[start].startswith("过滤条件")
                else ""
            )
            filters = []
            for number, row in enumerate(sheet["rows"][i + 1 :], i + 2):
                if (
                    names[start].startswith("过滤条件")
                    and _get(row, start)
                    and _get(row, start) not in filters
                ):
                    filters.append(_get(row, start))
                field = get("字段名称", "目标字段", "目标字段代码", "target")
                if not field and not get("中文名称", "目标字段名称"):
                    continue
                fid = f"{tid}-F{number:04}"
                if g == 0:
                    null = get("是否可空").lower()
                    data["目标字段"].append(
                        [
                            tid,
                            fid,
                            field,
                            get("中文名称", "目标字段名称", "字段中文名"),
                            get("类型", "目标类型", "type"),
                            "Y" if get("主键").lower() in ("y", "是", "pk", "1") else "N",
                            {"f": "Y", "t": "N", "c": "C", "否": "Y", "是": "N"}.get(null, get("必填")),
                            get("值域"),
                            get("使用位置"),
                        ]
                    )
                system = get("源系统")
                src = get("表英文名称", "主源表", "源表") or ("source_data" if "source" in names else "")
                col = get("字段英文名称", "主源字段", "源字段", "source")
                rule = get("加工逻辑", "映射类型", "transform")
                data["字段映射"].append(
                    [
                        sid,
                        fid,
                        system,
                        src,
                        col,
                        rule,
                        get("默认值/常量", "默认值"),
                        get("字典映射表名", "字典ID"),
                        get("关联源表", "关联表"),
                        get("关联源字段", "关联字段"),
                        get("主表关联键"),
                        get("关联表键"),
                        get("访谈纪要", "复杂逻辑说明"),
                        title,
                        str(number),
                    ]
                )
                source_id = (
                    system.casefold(),
                    src.casefold(),
                    col.casefold(),
                    get("源类型", "type").casefold(),
                )
                if src and col and source_id not in sources:
                    sources.add(source_id)
                    data["源字段目录"].append(
                        [
                            system,
                            src,
                            col,
                            get("字段中文名称"),
                            get("源类型", "type"),
                            get("表中文名称"),
                            get("ODS表"),
                            get("ODS字段", "ODS层字段"),
                        ]
                    )
            data["取数场景"].append([sid, tid, label[:64] or f"取数组 {g + 1}", "\n".join(filters)[:32767]])
    for j, r in enumerate(byname.get("访谈遗留问题清单", [])[1:], 1):
        if len(r) >= 11 and r[5].strip():
            data["访谈问题"].append([f"Q{j:03}", r[3], r[4], r[5], r[7], r[9], r[10]])
    if len(data["目标表目录"]) == 1:
        raw["warnings"].append("未识别目标字段，已打开原始数据。请按标准模板整理后再进行规则分析。")
        return raw
    if set(byname).intersection(LAYOUT):
        raise ValueError("原始表名与标准表重复，请先重命名并重新导入")
    raw["sheets"] = sheets(data) + original
    raw["warnings"].append("已按原表取数组生成场景，保留原始页签。请核对目标表名、字段约束、取数条件与字典。")
    return raw
