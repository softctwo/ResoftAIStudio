"""Round-trip a scoped interview, not the private mapping archive or the entire customer dictionary."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json

from . import etl_runtime, handover, mapping_engine as engine, mapping_excel, mapping_rules


@dataclass(frozen=True)
class Layout:
    name: str
    sheet: str
    fixed: list[str]
    editable: list[str]
    columns: list[int]
    freeze: str

    @property
    def headings(self):
        return self.fixed + self.editable


LAYOUT = (
    Layout(
        "表名确认", "目标表目录", ["行标识", "表ID", "表中文名", "主题域"], ["目标表", "负责人"], [1, 4], "C2"
    ),
    Layout(
        "字段确认",
        "目标字段",
        ["行标识", "表ID", "字段ID", "中文名"],
        ["目标字段", "数据类型", "主键", "必填", "值域"],
        [2, 4, 5, 6, 7],
        "E2",
    ),
    Layout(
        "场景确认", "取数场景", ["行标识", "表ID", "场景ID", "场景名称"], ["过滤条件", "负责人"], [3, 4], "E2"
    ),
    Layout(
        "取数回填",
        "字段映射",
        ["行标识", "场景ID", "字段ID", "目标字段", "中文名", "目标类型", "待核实项"],
        [
            "源系统",
            "源表",
            "源字段",
            "源类型",
            "加工逻辑",
            "默认值",
            "字典ID",
            "关联表",
            "关联字段",
            "主表关联键",
            "关联表键",
            "访谈纪要",
        ],
        [2, 3, 4, -1, 5, 6, 7, 8, 9, 10, 11, 12],
        "F2",
    ),
)
COVER = "访谈范围"
HEAD = ["回填编号", "发出版本", "主题", "负责人", "计划日期", "场景数"]
CLEAR = "【清空】"
MASK = {
    "表名确认": ("目标表",),
    "字段确认": ("目标字段", "值域"),
    "场景确认": ("过滤条件",),
    "取数回填": (
        "目标字段",
        "源系统",
        "源表",
        "源字段",
        "源类型",
        "加工逻辑",
        "默认值",
        "字典ID",
        "关联表",
        "关联字段",
        "主表关联键",
        "关联表键",
        "访谈纪要",
    ),
}
MASK_NOTE = (
    "脱敏导出",
    "本表已隐去客户字段、过滤条件、来源和纪要。加工逻辑只保留标准操作名，含源表或字段的表达式一并隐去。空白表示已脱敏，不表示原值为空。回填请使用含原文的表格。",
)
NOTES = [
    (
        "使用范围",
        "仅在本项目授权范围内使用。前四张数据页为该次选择的表、字段、场景与取数行。不包含完整源字典、原始资料页或其他场景。",
    ),
    (
        "填写方法",
        "标识和说明列只读。可按整行排序或仅保留待回复行，须保留工作表与表头。所有值按文本填写。含公式时导入会列出单元格坐标；确认后可按已保存的显示缓存固化，原公式写入审计。",
    ),
    (
        "表名确认",
        "从目标表列开始填写。每个表 ID 仅一条，物理表名支持库名限定。若同一目标表还有其他场景，修改将影响所有场景。",
    ),
    (
        "字段确认",
        "从目标字段列开始填写。主键为 Y 或 N。必填为 Y、N 或 C。目标类型例如 VARCHAR(32)、DECIMAL(18,2)、DATE。",
    ),
    (
        "场景确认",
        "从过滤条件列开始填写。只支持主表精确比较、集合、空值以及 AND 连接。值用单引号，业务日期可用 :date 或 :day8。",
    ),
    (
        "取数回填",
        "从源系统列开始填写。直取时明确系统、物理表名和单一字段名。源类型是源字段目录的共享定义，不应照抄目标类型。",
    ),
    (
        "加工逻辑",
        "可选直取、去空格、转大写、转小写、日期转换、当期日期、分转元、常量、字典转换、优先级、置空。自然语言填写在访谈纪要。",
    ),
    (
        "空白处理",
        "留空表示不修改。确需删除某一原有值时在该格填写【清空】。删除整行不会删除映射。不能用本表增删取数行或新增码值表。",
    ),
    ("提交前", "分派给不同部门时只提供经授权的范围。答复合并后需在工作台重新预检 ETL 和业务规则。"),
]
OPS = (
    "直取",
    "去空格",
    "转大写",
    "转小写",
    "日期转换",
    "当期日期",
    "分转元",
    "常量",
    "字典转换",
    "优先级",
    "置空",
    "截取",
    "拼接",
)


def digest(data):
    return hashlib.sha256(etl_runtime.dump(data).encode()).hexdigest()


def source_key(row):
    return tuple(x.casefold() for x in row[2:5])


def independent(rule):
    return rule in ("常量", "置空", "NULL", "固定值", "常数") or mapping_rules.is_period(rule)


def gaps(workbook, link, field):
    missing = []
    if not field[2] or not field[4] or not field[6]:
        missing.append("目标定义")
    if not link[5]:
        missing.append("加工逻辑")
    if not independent(link[5]):
        if not (link[3] and link[4]):
            missing.append("来源")
        else:
            src = workbook.sources.get(source_key(link))
            if not src or not src[4]:
                missing.append("源类型")
    if link[5] in ("常量", "固定值") and not link[6]:
        missing.append("常量值")
    if link[5] == "字典转换" and not workbook.codes.get(link[7]):
        missing.append("码值表")
    return missing


def overview(w):
    items = []
    for key, (_, s) in w.scenes.items():
        t = w.tables.get(s[1], ["", "", "", ""])
        fields = w.fields.get(s[1], {})
        rows = w.links.get(key, [])
        problems = [gaps(w, v, fields[v[1]][1]) for _, v in rows if v[1] in fields]
        items.append(
            dict(
                id=key,
                table=s[1],
                target=t[1],
                label=t[2],
                theme=t[3],
                name=s[2],
                owner=s[4],
                fields=len(fields),
                links=len(rows),
                gaps=sum(bool(x) for x in problems),
                missing=sum("来源" in x for x in problems),
                types=sum("源类型" in x for x in problems),
                rules=sum("加工逻辑" in x for x in problems),
            )
        )
    return items


@dataclass
class Record:
    sheet: int
    key: tuple
    row: int
    fixed: list
    values: list
    src: tuple = ()

    @property
    def token(self):
        return digest([self.sheet, self.key])[:24]

    def line(self):
        return [self.token, *self.fixed, *self.values]

    @property
    def where(self):
        return " · ".join(x for x in self.fixed[:4] if x)


MAX_LINKS = 5000
MAX_ROWS = 15000


def counts(records):
    return len(records), sum(r.sheet == 3 for r in records.values())


def within_limit(rows, links):
    return rows <= MAX_ROWS and links <= MAX_LINKS


def collect(w, scenes, strict=True, bounded=True):
    """Map relational keys to actual current Excel positions. Never assume stable sort order."""
    active = set(scenes)
    if strict and active - set(w.scenes):
        raise ValueError("所选场景不存在，请刷新")
    output = {}
    table_ids = {r[1] for k, (_, r) in w.scenes.items() if k in active}
    visited = set()

    def put(i, key, n, fixed, row, src=()):
        token = digest([i, key])[:24]
        if not all(key) or token in visited:
            if strict:
                raise ValueError(LAYOUT[i].sheet + "的标识为空或重复，请先修正")
            output.pop(token, None)
            return
        visited.add(token)
        if (i, (key[-1],)) in w.invalid and i < 3:
            if strict:
                raise ValueError(LAYOUT[i].sheet + "存在重复标识，请先修正")
            return
        if src and (4, src) in w.invalid:
            if strict:
                raise ValueError("源字段目录有重复定义，请先合并同一来源")
            return
        typ = w.sources[src][4] if src in w.sources else ""
        values = [row[col] if col >= 0 else typ for col in LAYOUT[i].columns]
        output[token] = Record(i, key, n, fixed, values, src)

    for tid, t in w.tables.items():
        if tid not in table_ids:
            continue
        put(0, (tid,), w.table_lines[tid], [tid, t[2], t[3]], t)
        for fid, (line, f) in w.fields[tid].items():
            put(1, (tid, fid), line, [tid, fid, f[3]], f)
    for sid, (n, s) in w.scenes.items():
        if sid not in active:
            continue
        tid = s[1]
        if tid not in w.tables:
            if strict:
                raise ValueError("取数场景未关联有效的目标表")
            continue
        put(2, (tid, sid), n, [tid, sid, s[2]], s)
        for line, row in w.links.get(sid, []):
            fid = row[1]
            if fid not in w.fields[tid]:
                if strict:
                    raise ValueError("字段映射的字段 ID 未指向目标表，请先检查")
                continue
            field = w.fields[tid][fid][1]
            put(
                3,
                (tid, sid, fid),
                line,
                [sid, fid, field[2], field[3], field[4], "、".join(gaps(w, row, field))],
                row,
                source_key(row),
            )
    rows, links = counts(output)
    if strict and bounded and not within_limit(rows, links):
        raise ValueError("每批限 5,000 条取数映射和 15,000 行总记录，请按主题拆分")
    return output


def _scene_cost(w, sid, tables):
    tid = w.scenes[sid][1][1]
    links = len(w.links.get(sid, []))
    rows = 1 + links
    if tid not in tables:
        rows += 1 + len(w.fields.get(tid, {}))
    return rows, links, tid


def suggest_split(w, scenes):
    """超限时按所选场景顺序装箱，行标识仍由场景与字段键生成。"""
    records = collect(w, scenes, True, bounded=False)
    rows, links = counts(records)
    if within_limit(rows, links):
        return dict(
            over=False,
            blocked="",
            rows=rows,
            links=links,
            batches=[dict(scenes=list(scenes), rows=rows, links=links)],
        )
    batches = []
    current, cur_rows, cur_links, tables = [], 0, 0, set()
    for sid in scenes:
        add_rows, add_links, tid = _scene_cost(w, sid, tables)
        if current and not within_limit(cur_rows + add_rows, cur_links + add_links):
            batches.append(dict(scenes=current, rows=cur_rows, links=cur_links))
            current, cur_rows, cur_links, tables = [], 0, 0, set()
            add_rows, add_links, tid = _scene_cost(w, sid, tables)
        if not current and not within_limit(add_rows, add_links):
            return dict(
                over=True,
                blocked=(
                    f"场景 {sid} 本身有 {add_links} 条取数映射、{add_rows} 行记录，"
                    "超过每批 5,000 条取数映射或 15,000 行，无法只按场景拆分"
                ),
                rows=rows,
                links=links,
                batches=[],
            )
        current.append(sid)
        cur_rows += add_rows
        cur_links += add_links
        tables.add(tid)
    if current:
        batches.append(dict(scenes=current, rows=cur_rows, links=cur_links))
    for batch in batches:
        got_rows, got_links = counts(collect(w, batch["scenes"]))
        if (got_rows, got_links) != (batch["rows"], batch["links"]):
            raise ValueError("拆批计数与回填范围不一致，请刷新后重试")
    return dict(over=True, blocked="", rows=rows, links=links, batches=batches)


def cover(row):
    return [
        row["id"],
        str(row["base"]),
        row["title"],
        row["owner"],
        row["due"],
        str(len(json.loads(row["scenes"]))),
    ]


FOLLOWUP_HEAD = ["工作表", "行号", "对象", "未确认原因", "追问说明"]
FOLLOWUP_NOTE = (
    "追问清单",
    "本表只列出本批尚未确认的项。请按原表头在对应数据页填写答复，不要改行标识。导入后仍走同一预检和采纳审计。",
)


def _generic_rule(value):
    """脱敏导出只保留不含源表、字段或字面量的标准加工逻辑。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if text in OPS or mapping_rules.is_period(text):
        return text
    if text in engine._ALIASES or text.upper() in engine._ALIASES:
        return text
    return ""


def _mask(sheets):
    for sheet in sheets:
        labels = MASK.get(sheet["name"])
        if sheet["name"] == "追问清单":
            labels = ("未确认原因",)
        if not labels:
            continue
        head = sheet["rows"][0]
        indexes = [head.index(name) for name in labels if name in head]
        for row in sheet["rows"][1:]:
            row += [""] * (len(head) - len(row))
            for index in indexes:
                if sheet["name"] == "追问清单" and row[index]:
                    row[index] = "已脱敏"
                elif sheet["name"] == "取数回填" and head[index] == "加工逻辑":
                    row[index] = _generic_rule(row[index])
                else:
                    row[index] = ""


def workbook(row, records, followup=None, mask=False):
    sheets = [
        dict(name=COVER, headerRow=1, freeze="B2", rows=[HEAD, cover(row)], widths=[39, 16, 44, 20, 18, 12])
    ]
    for i, spec in enumerate(LAYOUT):
        values = [r.line() for r in records.values() if r.sheet == i]
        widths = [29] + [42 if k in ("访谈纪要", "过滤条件", "值域") else 22 for k in spec.headings[1:]]
        sheets.append(
            dict(
                name=spec.name, headerRow=1, freeze=spec.freeze, rows=[spec.headings, *values], widths=widths
            )
        )
    notes = list(NOTES)
    if mask:
        notes = [MASK_NOTE, *notes]
    if followup is not None:
        notes = [FOLLOWUP_NOTE, *notes]
        sheets.append(
            handover._sheet(
                "追问清单",
                FOLLOWUP_HEAD,
                [
                    [item["sheet"], item["row"], item["subject"], item["reason"], ""]
                    for item in followup
                ],
                [16, 10, 28, 42, 36],
            )
        )
    sheets.append(handover._sheet("填写指引", ["说明", "填写方法"], notes, [22, 105]))
    if mask:
        _mask(sheets)
    blob = mapping_excel.write_workbook(sheets)
    if len(blob) > 16 * 1024 * 1024:
        raise ValueError("回填工作簿超过 16 MiB，请缩小范围")
    kind = "Followup" if followup is not None else "Interview"
    if mask:
        kind += "-Masked"
    return handover.Download(
        io.BytesIO(blob),
        len(blob),
        f"RegPilot-{kind}-V{row['base']}-{row['id'][:8]}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _values(line, width):
    if len(line) > width and any(v.strip() for v in line[width:]):
        raise ValueError("回填表含额外列，请按原表头填写")
    return [v.strip() for v in line[:width]] + [""] * max(0, width - len(line))


def _formula_coords(formulas):
    shown = formulas[:20]
    text = "、".join(f"{item['sheet']}!{item['cell']}" for item in shown)
    if len(formulas) > 20:
        text += f" 等 {len(formulas)} 处"
    return text


def parse(row, records, encoded, solidify=False):
    book = mapping_excel.read_workbook(
        "interview.xlsx",
        encoded,
        formula_cache=bool(solidify),
        formula_display=bool(solidify),
        collect_formulas=True,
    )
    formulas = book.get("formulas") or []
    if formulas and not solidify:
        raise ValueError(
            "答复含公式，请改为文本值，或确认按显示值固化。公式单元格：" + _formula_coords(formulas)
        )
    missing = [item for item in formulas if not item["cached"]]
    if missing:
        raise ValueError("以下公式单元格没有显示缓存，不能按显示值固化：" + _formula_coords(missing))
    opaque = [item for item in formulas if item["cached"] and not item.get("display")]
    if opaque:
        raise ValueError("以下公式单元格的显示格式无法还原，不能按显示值固化：" + _formula_coords(opaque))
    tabs = {s["name"]: s["rows"] for s in book["sheets"] if not s.get("hidden")}
    meta = tabs.get(COVER)
    if not meta or len(meta) != 2 or meta[0] != HEAD or _values(meta[1], len(HEAD)) != cover(row):
        raise ValueError("访谈编号或范围不一致，请选择该批次发出的工作簿")
    seen = set()
    updates = {}
    for i, spec in enumerate(LAYOUT):
        rows = tabs.get(spec.name)
        if not rows or rows[0] != spec.headings:
            raise ValueError(f"请保留 {spec.name} 工作表和原始表头")
        for n, line in enumerate(rows[1:], 2):
            if not any(v.strip() for v in line):
                continue
            values = _values(line, len(spec.headings))
            token = values[0]
            r = records.get(token)
            if not r or r.sheet != i or token in seen or values[1 : len(spec.fixed)] != r.fixed:
                raise ValueError(f"{spec.name} 第 {n} 行标识重复、超出范围或只读列已变化")
            seen.add(token)
            changes = {}
            for k, (v, old) in enumerate(zip(values[len(spec.fixed) :], r.values, strict=True)):
                if not v or v == old:
                    continue
                after = "" if v == CLEAR else v
                if after != old:
                    changes[k] = after
            if changes:
                updates[token] = changes
    return updates, formulas


def validate_value(label, value, rule=""):
    if not value:
        return
    if label in ("目标表", "源表", "关联表"):
        tokens = value.split(".")
        if (
            len(tokens) > 3
            or not all(engine._IDENT.fullmatch(t) for t in tokens)
            or value.lower().startswith("sqlite_")
        ):
            raise ValueError(label + "须填写单个物理表名，不能含别名或 SQL")
    elif label in ("主表关联键", "关联表键"):
        engine.join_columns(value)
    elif label in ("源字段", "目标字段", "关联字段"):
        if not engine._IDENT.fullmatch(value):
            raise ValueError(label + "须为单个字段名")
    elif label in ("数据类型", "源类型"):
        if not engine._parse_type(value):
            raise ValueError(label + "格式无效，请填写如 VARCHAR(64) 或 DECIMAL(18,2)")
    elif label == "必填" and value not in ("Y", "N", "C"):
        raise ValueError("必填标记应为 Y、N 或 C")
    elif label == "主键" and value not in ("Y", "N"):
        raise ValueError("主键标记应为 Y 或 N")
    elif label == "加工逻辑" and value not in OPS:
        raise ValueError("请选择标准加工逻辑，自然语言请填入访谈纪要")
    elif label == "过滤条件":
        etl_runtime.predicate(value, "s", "2000-01-01")
    elif label in ("源系统", "负责人", "字典ID"):
        required_text = value.strip()
        if len(required_text) > 64 or not required_text.isprintable():
            raise ValueError(label + "限 64 个可打印字符")
    elif label == "默认值":
        allowed = engine._safe_suffix(value) if rule in ("拼接", "CONCAT") else engine._safe_literal(value)
        if not allowed:
            raise ValueError("默认值格式不支持，请核实")
    elif len(value) > 3000:
        raise ValueError(label + "限 3000 字")
