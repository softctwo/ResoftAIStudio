"""Strict target-only interface contracts. Never copy mapping logic or customer source metadata."""

from __future__ import annotations
from collections import Counter

import hashlib
import json
import re
import unicodedata

from . import blueprint, knowledge, mapping_engine, mapping_excel, meta_lineage, volume_limits
from .reconciliation import required
from .workbench import checked

HEAD = ["目标表", "表中文名", "主题域", "目标字段", "中文名", "数据类型", "主键", "必填"]
SCHEMA = "标准接口"
MAX_FIELDS = 10000
MAX_TABLES = 500
MAX_COLUMNS = volume_limits.DEFAULT_TABLE_FIELDS
ID = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}")
CODE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,39}")
TITLE = re.compile(r"[\w\u3400-\u9fff][\w\u3400-\u9fff \-·、.（）()/%+%，,《》]+|[\w\u3400-\u9fff]")
HAN = re.compile(r"[\u3400-\u9fff]")
PENDING = "待定"


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def title(value, limit=80):
    value = required(value, limit, "请补齐目标表、字段名称和标准名称")
    if not TITLE.fullmatch(unicodedata.normalize("NFKC", value)):
        raise ValueError("名称只可包含中文、英文、数字和常用名称标点")
    return value


def code(value):
    raw = checked(value, 40)
    if not CODE.fullmatch(raw):
        raise ValueError("标准编号用字母开头，可用 2 至 40 个字母、数字、下划线或短横线")
    return raw.upper()


def cell(row, n):
    return row[n].strip() if len(row) > n else ""


def physical(value, kind):
    if value == PENDING:
        return PENDING
    if ID.fullmatch(value):
        return value
    if HAN.search(value):
        raise ValueError(
            kind
            + "当前为中文物理名。标准库只登记英文物理标识；若目前只有中文名，请把中文写入表中文名或中文名，物理名填写「待定」"
        )
    raise ValueError("使用 1 至 63 位英文物理标识，首位为字母或下划线，不含模式名和别名")


def table_slot(table, label):
    return ("pending", label.casefold()) if table == PENDING else ("id", table.upper())


def field_slot(field, meaning):
    return ("pending", meaning.casefold()) if field == PENDING else ("id", field.upper())


def is_pending(tables):
    return any(
        item.get("table") == PENDING or any(field[0] == PENDING for field in item.get("fields", []))
        for item in tables
    )


def contract(db, rows):
    tables = {}
    seen = set()
    names = set()
    for line, row in rows:
        if not any(row):
            continue
        try:
            extras = [str(v).strip() for v in row[len(HEAD) :]]
            if any(knowledge.SENSITIVE.search(v) for v in extras if v):
                raise ValueError("额外列含客户样值或敏感内容，不能写入标准")
            raw_table, raw_label, domain, raw_field, raw_meaning, datatype, pk, required_flag = (
                cell(row, n) for n in range(len(HEAD))
            )
            table = physical(raw_table, "目标表")
            field = physical(raw_field, "目标字段")
            label = title(raw_label)
            meaning = title(raw_meaning)
            column = table_slot(table, label), field_slot(field, meaning)
            if column in seen:
                raise ValueError("同一目标表包含重复字段")
            seen.add(column)
            if len(seen) > MAX_FIELDS:
                raise ValueError(f"字段超过 {MAX_FIELDS} 个，请按主题拆分标准")
            info = {"table": table, "label": label, "domain": title(domain, 40) if domain else ""}
            entry = tables.setdefault(table_slot(table, label), info | {"fields": []})
            if any(entry[k] != v for k, v in info.items()):
                raise ValueError("同一表的物理名、中文名或主题不一致")
            col_limit = volume_limits.table_fields()
            if len(tables) > MAX_TABLES or len(entry["fields"]) >= col_limit:
                raise ValueError(f"最多 {MAX_TABLES} 张表，每表最多 {col_limit} 个字段")
            datatype = checked(datatype, 60).upper()
            if not mapping_engine._parse_type(datatype) or not re.fullmatch(r"[A-Z0-9 (),_]+", datatype):
                raise ValueError("数据类型不受支持，请核实长度和精度")
            pk, required_flag = pk.upper(), required_flag.upper()
            if pk not in ("Y", "N") or required_flag not in ("Y", "N", "C"):
                raise ValueError("主键填写 Y 或 N，必填填写 Y、N 或 C")
            if pk == "Y" and required_flag != "Y":
                raise ValueError("主键字段的必填标志应为 Y")
            entry["fields"].append([field, meaning, datatype, pk, required_flag])
            names.update([table, label, domain, field, meaning])
        except ValueError as e:
            raise ValueError(f"第 {line} 行 · {e}") from None
    if not tables:
        raise ValueError("至少提供一张有字段定义的接口表")
    for entry in tables.values():
        if not any(r[3] == "Y" for r in entry["fields"]):
            shown = entry["label"] if entry["table"] == PENDING else entry["table"]
            raise ValueError("请给 " + shown + " 指明主键，组合主键各列都填写 Y")
    if knowledge.SENSITIVE.search("\n".join(sorted(names))):
        raise ValueError("标准定义含长号码或敏感内容，请只保留产品接口字段")
    return list(tables.values())


def flat(tables):
    for t in tables:
        for f in t["fields"]:
            yield [t["table"], t["label"], t["domain"], *f]


def ignored_columns(header, rows):
    width = max([len(header), *(len(row) for row in rows)], default=len(HEAD))
    names = []
    for index in range(len(HEAD), width):
        names.append(cell(header, index) or f"第{index + 1}列")
    return names


def read_file(db, source):
    if not isinstance(source, dict):
        raise ValueError("请选择模板文件")
    name = checked(source.get("name"), 200)
    raw = (
        mapping_excel.read_csv_sheets([source])
        if name.lower().endswith(".csv")
        else mapping_excel.read_workbook(name, source.get("encoded"))
    )
    if mapping_excel._WARNING_FORMULAS in raw["warnings"] or mapping_excel._WARNING_LINKS in raw["warnings"]:
        raise ValueError("请转成纯值并移除公式和外部链接")
    sheets = [s for s in raw["sheets"] if not s.get("hidden")]
    sheet = next((s for s in sheets if s["name"] == SCHEMA), sheets[0] if len(sheets) == 1 else None)
    if not sheet:
        raise ValueError("多工作表时请指定名称为「标准接口」的工作表")
    rows = sheet["rows"]
    first = next(
        (i for i, row in enumerate(rows[:6]) if [v.strip() for v in row[:8]] == HEAD),
        None,
    )
    if first is None:
        raise ValueError("未找到标准接口表头，请使用下载的八列模板")
    body = rows[first + 1 :]
    ignored = ignored_columns(rows[first], body)
    if any(knowledge.SENSITIVE.search(name) for name in ignored):
        raise ValueError("额外列含客户样值或敏感内容，不能写入标准")
    return contract(db, enumerate(body, first + 2)), ignored


def from_file(db, source):
    tables, _ignored = read_file(db, source)
    return tables


def workbook(tables):
    return mapping_excel.write_workbook(
        [
            dict(
                name=SCHEMA,
                rows=[["报送产品 · 目标接口定义"], HEAD, *flat(tables)],
                headerRow=2,
                freeze="D3",
                widths=[26, 28, 18, 26, 30, 21, 11, 11],
                merges=["A1:H1"],
            ),
            dict(
                name="填写说明",
                headerRow=1,
                freeze="B2",
                widths=[21, 87],
                rows=[
                    ["范围", "说明"],
                    [
                        "使用方法",
                        "每字段一行。更换示例后保留表头。一个版本提供一份完整接口，修订时请保留仍需使用的表和字段。",
                    ],
                    [
                        "目标表和目标字段",
                        "使用产品物理标识，首位是字母或下划线。请移除环境前缀、数据库和模式名。若目前只有中文名，请把中文写入表中文名或中文名，物理名填写「待定」。待定标准可保存和修订，补齐英文物理标识前不能采纳到项目。",
                    ],
                    ["表中文名和主题域", "相同表的中文名、主题域和物理名保持一致。主题域可空。"],
                    [
                        "数据类型",
                        "示例 VARCHAR(40)、DATE、DECIMAL(18,2)、INTEGER。按交付接口给出实际精度与长度。",
                    ],
                    [
                        "主键和必填",
                        "主键标志 Y 或 N，主键必须为必填。每表至少一个主键。必填用 Y、N 或 C 表示是、否或条件必填。",
                    ],
                    [
                        "共享范围",
                        "仅限公司授权产品定义。禁止使用客户名称、源字段、交易样例、连接信息、映射规则和个人信息。",
                    ],
                ],
            ),
        ]
    )


SAMPLE = [
    dict(
        table="RPT_ACCOUNT",
        label="账户余额明细",
        domain="财务",
        fields=[
            ["account_id", "账户编号", "VARCHAR(32)", "Y", "Y"],
            ["as_of", "报送日期", "DATE", "Y", "Y"],
            ["currency", "币种", "VARCHAR(3)", "N", "Y"],
            ["balance", "账面余额", "DECIMAL(18,2)", "N", "Y"],
        ],
    ),
    dict(
        table="RPT_BRANCH",
        label="机构信息",
        domain="机构",
        fields=[
            ["org_code", "机构代码", "VARCHAR(20)", "Y", "Y"],
            ["org_name", "机构名称", "VARCHAR(80)", "N", "Y"],
        ],
    ),
]
SAMPLE_TABLES = frozenset(item["table"].upper() for item in SAMPLE)


def is_sample(tables):
    """内置样例表编号仍在定义中时，视为样例标准。"""
    return any(str(item.get("table", "")).upper() in SAMPLE_TABLES for item in tables)


def layout(book):
    tabs = book["sheets"]
    for i, (name, cols) in enumerate(list(blueprint.LAYOUT.items())[:4]):
        width = len(cols.split())
        if (
            i >= len(tabs)
            or tabs[i]["name"] != name
            or not tabs[i]["rows"]
            or tabs[i]["rows"][0][:width] != cols.split()
            or tabs[i].get("merges")
        ):
            raise ValueError(f"请使用未合并单元格的标准工作簿，检查「{name}」表头")
    return [sheet["rows"] for sheet in tabs[:4]]


def selection(items, options):
    if (
        not isinstance(items, list)
        or not 1 <= len(items) <= MAX_TABLES
        or any(not isinstance(k, str) or not k or k not in options for k in items)
        or len(set(items)) != len(items)
    ):
        raise ValueError("请选择 1 至 500 个有效且不重复的目标表")
    return set(items)


def book_info(db, project):
    v, raw = meta_lineage.load(db, project)
    try:
        tables, fields, _, _ = layout(raw)
    except ValueError as e:
        return dict(version=v, tables=[], warning=str(e))
    count = Counter(cell(row, 0) for row in fields[1:] if cell(row, 1))
    items = [
        dict(id=cell(row, 0), table=cell(row, 1), label=cell(row, 2), fields=count[cell(row, 0)])
        for row in tables[1:]
        if cell(row, 0)
    ]
    if len(items) != len(set(r["id"] for r in items)):
        return dict(version=v, tables=[], warning="表 ID 重复，请先修正项目工作簿")
    return dict(version=v, tables=items, warning="")


def from_book(db, project, source):
    version, book = meta_lineage.load(db, project)
    if not version or type(source.get("version")) is not int or version != source["version"]:
        raise ValueError("工作簿已变化，请重新选择来源表")
    table_rows, fields, _, _ = layout(book)
    tables = {cell(r, 0): [cell(r, i) for i in range(1, 4)] for r in table_rows[1:] if cell(r, 0)}
    if len(tables) != sum(1 for r in table_rows[1:] if cell(r, 0)):
        raise ValueError("目标表 ID 重复")
    ids = selection(source.get("ids"), tables)
    rows = [
        (line, [*tables[cell(r, 0)], *[cell(r, i) for i in range(2, 7)]])
        for line, r in enumerate(fields[1:], 2)
        if cell(r, 0) in ids
    ]
    if len({tables[k][0].upper() for k in ids}) != len(ids):
        raise ValueError("所选目标表物理名有重复，请先核对工作簿")
    data = contract(db, rows)
    if len(data) != len(ids):
        raise ValueError("存在未定义字段的目标表")
    return data


def diff(old, new):
    def index(tables):
        result = {}
        position = Counter()
        for row in flat(tables):
            table = table_slot(row[0], row[1])
            position[table] += 1
            result[table, field_slot(row[3], row[4])] = [*row, str(position[table])]
        return result

    left, right = index(old), index(new)
    changes = []
    counts = {"新增": 0, "调整": 0, "移除": 0, "保留": 0}
    for k in dict.fromkeys([*right, *left]):
        before, after = left.get(k), right.get(k)
        state = "新增" if not before else "移除" if not after else "保留" if before == after else "调整"
        counts[state] += 1
        if state != "保留":
            row = after or before
            changes.append(dict(table=row[0], field=row[3], action=state, before=before, after=after))
    return dict(counts=counts, items=changes)
