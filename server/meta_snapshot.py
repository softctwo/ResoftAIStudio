"""Normalize a customer dictionary as a version of one source system, never as a SQL command."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from . import mapping_engine as engine
from .etl_runtime import dump
from .workbench import checked

MAX_FIELDS = 100000
KEYS = {
    "table",
    "field",
    "type",
    "name",
    "tableName",
    "nullable",
    "key",
    "domain",
    "note",
    "length",
    "scale",
    "schema",
    "system",
    "precision",
}
HEADERS = {
    "table": "物理表名",
    "field": "物理字段",
    "type": "数据类型",
    "name": "字段中文名",
    "tableName": "表中文名",
    "nullable": "允许空值",
    "key": "主键",
    "domain": "值域",
    "note": "业务定义",
    "length": "长度",
    "scale": "小数位",
    "schema": "库名",
    "system": "源系统",
    "precision": "精度",
}
NAME = re.compile(r"[\w$#\u4e00-\u9fff]+(?:\.[\w$#\u4e00-\u9fff]+){0,2}")
# Mapping 编译标识符最长 64；字典仍允许 192，超限名称只告警，便于先建规范化视图。
MAPPING_NAME_LIMIT = 64
SIZE = re.compile(r"[0-9]{1,6}")
# These flags describe the source. A nullable value is not an instruction to relax a target constraint.
YES = {"Y", "YES", "是", "1", "TRUE"}
NO = {"N", "NO", "否", "0", "FALSE"}
UNKNOWN = {"", "未知", "待确认", "不详", "-", "?", "N/A"}


def flag(text, key):
    text = text.upper()
    if text in UNKNOWN:
        return ""
    if text in YES or text in ({"PK", "主键", "P"} if key else {"NULL", "可空", "可为空", "允许", "允许空"}):
        return "Y"
    if text in NO or text in ({"非主键"} if key else {"NOT NULL", "NOT_NULL", "不可空", "非空", "不允许"}):
        return "N"
    raise ValueError(("主键" if key else "可空") + "标志无法识别，请使用 Y 或 N")


def _type(values):
    raw = " ".join(values["type"].upper().split())
    length, precision, scale = values["length"], values["precision"], values["scale"]
    if not raw or raw in UNKNOWN:
        return ""
    if re.fullmatch(r"NUMBER\(\*,\s*-?[0-9]{1,3}\)", raw):
        return raw
    if len(raw) > 120 or not re.fullmatch(r"[\w \u4e00-\u9fff()（）,\[\].\-/]+", raw):
        raise ValueError("类型含非定义字符或超过 120 字")
    raw = re.sub(r"\s*([(),])\s*", r"\1", raw.replace("（", "(").replace("）", ")"))
    t = engine._parse_type(raw)
    if not t or t.family not in ("decimal", "text"):
        return raw
    # Database storage width is not decimal precision.
    width = precision if t.family == "decimal" else length
    if width and (not SIZE.fullmatch(width) or not 0 < int(width) <= 999999):
        raise ValueError("字段长度或精度无效")
    if t.family == "decimal" and scale:
        if not SIZE.fullmatch(scale) or int(scale) > int(width or t.size or 0) or not (width or t.size):
            raise ValueError("请核实数字精度和小数位")
    else:
        scale = ""
    if t.size:
        if width and int(width) != t.size or scale and int(scale) != t.scale:
            raise ValueError("类型声明与长度或精度列不一致")
        return raw
    if width:
        return raw + "(" + str(int(width)) + ("," + str(int(scale)) if scale else "") + ")"
    return raw


def _standard(value, label, limit):
    text = unicodedata.normalize("NFC", value.strip())
    if len(text) > limit or any(ord(c) < 32 and c not in "\n\t\r" for c in text):
        raise ValueError(label + "过长或含控制字符")
    return text


def address(table, field):
    return (table + "." + field).casefold()


@dataclass(slots=True)
class Column:
    line: int
    table: str
    field: str
    type: str
    name: str = ""
    tableName: str = ""
    nullable: str = ""
    key: str = ""
    domain: str = ""
    note: str = ""

    @property
    def address(self):
        return address(self.table, self.field)

    @property
    def value(self):
        return {k: getattr(self, k) for k in self.__slots__ if k != "line"}

    def public(self):
        return dict(line=self.line, **self.value)


def from_row(row):
    return Column(
        row["line"],
        row["table_name"],
        row["field"],
        row["datatype"],
        row["name"],
        row["table_label"],
        row["nullable"],
        row["is_key"],
        row["domain"],
        row["note"],
    )


def _identity(value, label, qualified=True):
    if len(value) > 192 or not NAME.fullmatch(value) or (not qualified and "." in value):
        raise ValueError(label + "为空或不符合物理名称格式，请核实表头和来源")
    return value


def _over_mapping_limit(value):
    return any(len(part) > MAPPING_NAME_LIMIT for part in value.split("."))


def resolve(headers, raw):
    if not isinstance(raw, dict) or set(raw) - KEYS:
        raise ValueError("请核实字典列对应")
    selected = {k: checked(v, 128) for k, v in raw.items() if v != ""}
    if any(x not in headers for x in selected.values()) or len(set(selected.values())) != len(selected):
        raise ValueError("每个定义项应使用一列不同的已知表头")
    if not {"field", "type"} <= set(selected):
        raise ValueError("请为物理字段和数据类型选择材料列")
    return {k: headers.index(v) for k, v in selected.items()}


def parse(headers, records, config):
    positions = resolve(headers, config["columns"])
    fixed = config["fixed"]
    if ("table" in positions) == bool(fixed):
        raise ValueError("请选择物理表名列或填写单表名称，二者只能使用一项")
    current = ""
    lines = empty = duplicates = 0
    columns = {}
    invalid = 0
    errors = []
    warnings = []
    warn_count = 0
    labels = {}
    for n, row in records:
        lines += 1
        if lines > MAX_FIELDS:
            raise ValueError("一份系统字典最多 10 万行，请按系统或业务域拆分")
        try:
            values = {k: row[positions[k]].strip() if k in positions else "" for k in KEYS}
            if not any(values.values()):
                empty += 1
                continue
            table = fixed or values["table"]
            if not table and config["fillDown"]:
                table = current
            if table and values["schema"]:
                if "." not in table:
                    table = values["schema"] + "." + table
                elif not table.casefold().startswith(values["schema"].casefold() + "."):
                    raise ValueError("库名与物理表前缀不一致")
            if table:
                current = table
            if values["system"] and values["system"].casefold() != config["system"].casefold():
                raise ValueError("源系统列与本次登记的系统不一致，请按系统分别导入")
            table = _identity(table, "物理表名")
            field = _identity(values["field"], "物理字段", False)
            dtype = _type(values)
            nullable, key = flag(values["nullable"], False), flag(values["key"], True)
            if nullable == "Y" and key == "Y":
                raise ValueError("主键字段被标为允许为空")
            item = Column(
                n,
                table,
                field,
                dtype,
                _standard(values["name"], "字段中文名", 200),
                _standard(values["tableName"], "表中文名", 200),
                nullable,
                key,
                _standard(values["domain"], "值域", 1000),
                _standard(values["note"], "业务定义", 2000),
            )
            if any("\n" in v or "\r" in v for v in (item.name, item.tableName)):
                raise ValueError("字段或表中文名中包含换行")
            old = columns.get(item.address)
            if old:
                if old.value != item.value:
                    raise ValueError("同名字段与第 " + str(old.line) + " 行定义冲突，需核实后再导入")
                duplicates += 1
                continue
            table_key = table.casefold()
            if item.tableName:
                if labels.get(table_key, item.tableName) != item.tableName:
                    raise ValueError("同表的中文名不一致")
                labels[table_key] = item.tableName
            columns[item.address] = item
            notes = []
            if _over_mapping_limit(table) or _over_mapping_limit(field):
                notes.append("物理名称超过 Mapping 编译上限 64，联调前需建立规范化只读视图")
            if not dtype:
                notes.append("未提供数据类型")
            elif not engine._parse_type(dtype):
                notes.append("保留原数据库类型，联调前需适配")
            if not item.name:
                notes.append("缺字段中文名")
            if not item.nullable:
                notes.append("未说明可空性")
            if notes:
                warn_count += 1
                if len(warnings) < 25:
                    warnings.append(dict(line=n, field=table + "." + field, message="、".join(notes)))
        except ValueError as exc:
            invalid += 1
            if len(errors) < 25:
                errors.append(dict(line=n, field="", message=str(exc)))
    if not columns and not invalid:
        raise ValueError("没有找到可登记的字段定义")
    signature = hashlib.sha256()
    for key in sorted(columns):
        c = columns[key]
        c.tableName = labels.get(c.table.casefold(), "")
        signature.update(dump(c.value).encode() + b"\n")
    info = dict(
        digest=signature.hexdigest(),
        rows=lines,
        duplicates=duplicates,
        blanks=empty,
        invalid=invalid,
        tables=len({v.table.casefold() for v in columns.values()}),
        fields=len(columns),
        errors=errors,
        warnCount=warn_count,
        warnings=warnings,
        keys=sum(c.key == "Y" for c in columns.values()),
    )
    return columns, info


def change(before, after):
    if before is None:
        return "新增", "常规", "新登记的字段"
    if after is None:
        return "移除", "高", "本版未找到该字段，请核实更名、范围或下线"
    if before.value == after.value:
        return "未变", "", ""
    level = "常规"
    reasons = []
    if before.type != after.type:
        a, b = engine._parse_type(before.type), engine._parse_type(after.type)
        if not a or not b or a.family != b.family or (a.size and not b.size):
            reasons.append("类型变化，需核实兼容性")
            level = "高"
        elif (
            a.size
            and b.size
            and (b.size - (b.scale or 0) < a.size - (a.scale or 0) or (b.scale or 0) < (a.scale or 0))
        ):
            reasons.append("长度或精度收窄")
            level = "高"
        else:
            reasons.append("类型规格变化")
            level = "关注"
    if before.key != after.key:
        reasons.append("主键标志变化")
        level = "高"
    if before.nullable != after.nullable:
        reasons.append("可空性变化")
        level = "高" if not after.nullable or before.nullable == "N" else level if level == "高" else "关注"
    for key in ("domain", "name", "note", "tableName", "table", "field"):
        if getattr(before, key) != getattr(after, key):
            reasons.append(HEADERS[key] + "变化")
            if key == "domain" and level == "常规":
                level = "关注"
    return "变更", level, "、".join(reasons)
