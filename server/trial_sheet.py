"""Business-authored examples. One transposed input column per main row, never an ETL-generated oracle."""

from __future__ import annotations
from . import etl_design, mapping_excel as xls, standard_spec
from .reconciliation import required

NULL = "【空】"
EMPTY = "【空串】"
N = 20
CASES = [f"A{i + 1:02d}" for i in range(N)]
LOOKUP = [f"B{i + 1:02d}" for i in range(N)]
HEAD = ["样例", "业务预期", "测试侧重", "业务情形与独立依据", "预期异常字段", "预期异常原因"]
FOCUS = "正常 边界 跨期 例外 空值 重复 关联 换算 补录 码值 其他".split()
CONTROL = "填写与确认"
CASE = "验算场景"
EXPECTED = "目标预期"
MAIN = "主表输入"
FIELDS = ["字段名", "业务名称", "数据类型", "主键"]
LIMIT = 512


def schema(project, series, analysis, design):
    """Bind examples to business definitions, allowing logic-only fixes to be retested."""
    sources = []
    cols = {
        (f.get("table", analysis["origin"]["table"]).casefold(), f.get("physical", f["field"]).casefold()): f
        for f in analysis["columns"]
    }
    for i, src in enumerate(design.sources):
        fields = []
        for name in src["fields"]:
            col = cols.get((src["table"].casefold(), name.casefold()), {})
            fields.append(
                [
                    col.get("physical", col.get("field", name)),
                    col.get("name", ""),
                    col.get("type", ""),
                    col.get("key", ""),
                ]
            )
        sources.append(dict(name=MAIN if i == 0 else f"关联输入{i}", table=src["table"], fields=fields))
    by_id = {f["field"]: f for f in analysis["fields"]}
    targets = []
    for f in design.plan.fields:
        entry = by_id[f.target]
        targets.append([f.target, entry["name"], entry["type"], "Y" if f.key else "N"])
    if not sources or not sources[0]["fields"]:
        raise ValueError("本场景没有可用于主表样例的来源列")
    target = dict(name=EXPECTED, table=analysis["target"]["table"], fields=targets)
    spec = dict(sources=sources, target=target, scene=design.info["id"], title=design.info["name"])
    spec["stamp"] = standard_spec.digest(["business-trial-1", project, series, spec])
    return spec


def header(spec):
    return [
        ["核对事项", "填写内容", "说明"],
        ["样例报告日", "", "请在绿色区域填写 YYYY-MM-DD。该日期用于执行待审映射，可与访谈日不同。"],
        ["预期确认人", "", "由业务方独立复算并确认预期，记录确认人或岗位。"],
        ["确认依据", "", "记录纪要段号、独立复算底稿编号及适用范围，至少 6 字。仅填写合成或已脱敏样例。"],
        ["目标接口", spec["target"]["table"], spec["title"]],
        [
            "结构校验",
            spec["stamp"],
            "当前项目和访谈专用。来源、目标或结构变化后请重新下载，勿从其他项目复制模板标识。",
        ],
        [
            "第一步",
            "验算场景",
            "每个 A 列编号对应一条主表记录。填写纳入、排除或拦截。空置样例的整列与说明必须留空。",
        ],
        [
            "纳入",
            "逐个填写目标预期",
            "至少一条纳入样例。业务方需填写每个目标字段的独立预期。留空不等于空值。",
        ],
        [
            "排除",
            "不期望产生记录",
            "用跨期、范围外等反例检验过滤条件。存在过滤条件时，请至少填写一条排除记录。",
        ],
        [
            "拦截",
            "预期出现指定异常",
            "填写一个目标字段物理名或组合主键和一个明确原因，如必填字段为空、主键重复。其余异常仍算差异。",
        ],
        [
            "第二步",
            "主表输入与关联输入",
            "按物理字段逐格填写。主表 A 编号对应场景。每个关联表的 B 编号相互独立，程序按关联键匹配，未命中可不填关联行。",
        ],
        [
            "第三步",
            "目标预期",
            "只为纳入样例填写整列。预期请另行核实，不要从程序实算倒填。不在本文件写公式。",
        ],
        [
            "特殊标记",
            NULL + " 表示空值",
            f"原始空格、大小写和前导零保留。{EMPTY} 只用于预期空字符串。录入整数、日期和编号均用文本格式，避免自动舍入。",
        ],
        [
            "复核提示",
            "仅修改绿色区域",
            "请保留表名、列号与字段顺序。不要隐藏、合并、排序或删列。回传前核对范围及实际数据。",
        ],
    ]


def section(item, labels, expected=False):
    label = (
        "按 A 编号填写独立预期"
        if expected
        else ("一列一条主表记录" if labels == CASES else "一列一条独立关联记录，按键匹配")
    )
    return [
        [item["name"] + " · " + item["table"] + "　" + label + "　" + NULL + " 表示空值"],
        [*FIELDS, *labels],
        *[[*meta, *([""] * N)] for meta in item["fields"]],
    ]


def sheets(spec, data=None):
    meta = header(spec)
    cases = [HEAD[:], *[[ident, "", "", "", "", ""] for ident in CASES]]
    filled = {}
    if data:
        for i, value in enumerate([data["date"], data["owner"], data["basis"]], 1):
            meta[i][1] = value
        for c in data["cases"]:
            pos = CASES.index(c["id"]) + 1
            cases[pos] = [c[k] for k in ("id", "expect", "focus", "note", "field", "reason")]
            if c["expect"] == "纳入":
                filled.setdefault(EXPECTED, {})[c["id"]] = c["values"]
        for item, rows in zip(spec["sources"], data["inputs"], strict=True):
            filled[item["name"]] = {v["id"]: v["values"] for v in rows}
    forms = [
        dict(name=CONTROL, rows=meta, headerRow=1, widths=[21, 44, 86], freeze="B2", entry="meta"),
        dict(name=CASE, rows=cases, headerRow=1, widths=[13, 16, 15, 62, 28, 44], freeze="B2", entry="case"),
    ]
    for i, item in enumerate([*spec["sources"], spec["target"]]):
        name = item["name"]
        keys = CASES if i == 0 or name == EXPECTED else LOOKUP
        matrix = section(item, keys, name == EXPECTED)
        for ident, values in filled.get(name, {}).items():
            col = keys.index(ident) + 4
            for pos, value in enumerate(values, 2):
                matrix[pos][col] = NULL if value is None else (EMPTY if value == "" else value)
        forms.append(
            dict(
                name=name,
                headerRow=2,
                entry="sample",
                rows=matrix,
                merges=["A1:H1"],
                widths=[26, 28, 20, 12, *([18] * N)],
                freeze="E3",
            )
        )
    return forms


def _rows(form, actual):
    name = form["name"]
    if not actual or actual.get("hidden"):
        raise ValueError(f"缺少可见的「{name}」，请保留本次模板的工作表")
    expected = form["rows"]
    result = []
    grid = actual["rows"]
    if sorted(actual.get("merges", [])) != sorted(form.get("merges", [])):
        raise ValueError(name + " · 工作表合并区域已改变，请检查是否误合并了数据格")
    if any(any(row) for row in grid[len(expected) :]):
        raise ValueError(name + " · 表格下方有额外数据，请保留当前模板")
    for r, ref in enumerate(expected):
        row = grid[r] if r < len(grid) else []
        if any(row[len(ref) :]):
            raise ValueError(f"{name} 第 {r + 1} 行存在多余列")
        row = row[: len(ref)] + [""] * (len(ref) - len(row))
        for col, value in enumerate(row):
            editable = (
                (name == CONTROL and 1 <= r <= 3 and col == 1)
                or (name == CASE and r >= 1 and col > 0)
                or (name not in (CASE, CONTROL) and r >= 2 and col >= 4)
            )
            if not editable and ref[col] != value:
                raise ValueError(
                    f"{name} {xls._label(col + 1)}{r + 1} 与当前项目、访谈或字段定义不符，请重新下载模板"
                )
            if editable and (len(value) > LIMIT or any(ord(c) < 32 for c in value)):
                raise ValueError(f"{name} {xls._label(col + 1)}{r + 1} 仅支持 {LIMIT} 字以内的单行文本")
        result.append(row)
    return result


def _values(name, grid, keys, active=None):
    for j, key in enumerate(keys, 4):
        raw = [r[j] for r in grid[2:]]
        if active is not None and key not in active:
            if any(raw):
                raise ValueError(f"{name} {key} · 此列不应有值，请核实业务预期和样例号")
            continue
        if active is None and not any(raw):
            continue
        values = []
        for index, value in enumerate(raw, 3):
            if not value:
                raise ValueError(
                    f"{name} {xls._label(j + 1)}{index} · {key} 的 {grid[index - 1][0]} 未填，空值请明确写 {NULL}"
                )
            if value == EMPTY and name != EXPECTED:
                raise ValueError("源表空字符串按空值装载，请使用" + NULL)
            values.append(None if value == NULL else "" if value == EMPTY else value)
        yield dict(id=key, values=values)


def parse(source, spec):
    if not isinstance(source, dict):
        raise ValueError("请选择回填后的样例工作簿")
    raw = xls.read_workbook(source.get("name"), source.get("encoded"), visible_only=True, text_only=True)
    if xls._WARNING_LINKS in raw["warnings"] or xls._WARNING_FORMULAS in raw["warnings"]:
        raise ValueError("请移除公式和外部链接")
    uploaded = {s["name"]: s for s in raw["sheets"]}
    forms = sheets(spec)
    if set(uploaded) != {s["name"] for s in forms}:
        raise ValueError("样例工作表不完整或包含额外页，请按本次模板回填")
    rows = {s["name"]: _rows(s, uploaded[s["name"]]) for s in forms}
    meta = rows[CONTROL]
    day = etl_design.date_text(meta[1][1])
    owner = required(meta[2][1], 40, "请登记预期确认人")
    basis = required(meta[3][1], 320, "请填写独立确认依据")
    if len(basis) < 6:
        raise ValueError("确认依据至少 6 字")
    cases = []
    targets = {f[0] for f in spec["target"]["fields"]} | {"组合主键"}
    for rawcase in rows[CASE][1:]:
        if not any(rawcase[1:]):
            continue
        key, expect, focus, note, field, reason = (s.strip() for s in rawcase)
        if expect not in ("纳入", "排除", "拦截") or focus not in FOCUS or not note or len(note) > 240:
            raise ValueError(f"{key} · 请填写业务预期、测试侧重和 240 字以内的独立依据")
        if expect == "拦截":
            if field not in targets or not reason or len(reason) > 100:
                raise ValueError(f"{key} · 拦截样例请给出目标物理字段或组合主键，及明确的异常原因")
        elif field or reason:
            raise ValueError(f"{key} · 仅拦截样例可填写异常")
        cases.append(dict(id=key, expect=expect, focus=focus, note=note, field=field, reason=reason))
    include = {c["id"] for c in cases if c["expect"] == "纳入"}
    if not include:
        raise ValueError("请至少填写一条应纳入的业务样例")
    expect = {r["id"]: r["values"] for r in _values(EXPECTED, rows[EXPECTED], CASES, include)}
    for c in cases:
        if c["id"] in expect:
            c["values"] = expect[c["id"]]
    inputs = [list(_values(MAIN, rows[MAIN], CASES, {c["id"] for c in cases}))]
    for item in spec["sources"][1:]:
        inputs.append(list(_values(item["name"], rows[item["name"]], LOOKUP)))
    result = dict(owner=owner, basis=basis, date=day, inputs=inputs, cases=cases)
    if len(standard_spec.dump(result).encode()) > 1_500_000:
        raise ValueError("样例文字超过 1.5 MB，请减少列数或内容长度后再验算")
    return result
