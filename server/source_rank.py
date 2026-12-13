"""Explainable table and column matching against one project's approved dictionaries."""

from __future__ import annotations

from collections import defaultdict, Counter
from functools import lru_cache
import re
import unicodedata

from . import mapping_engine as engine, interview_form as form

# Aliases are suggestions, never authority to turn a missing rule into a projection.
WORDS = {
    "acct": "account",
    "acc": "account",
    "cust": "customer",
    "clt": "customer",
    "cli": "customer",
    "bal": "balance",
    "amt": "amount",
    "ccy": "currency",
    "curr": "currency",
    "org": "organization",
    "brch": "branch",
    "dept": "department",
    "ctrt": "contract",
    "contr": "contract",
    "dt": "date",
    "cd": "code",
    "nm": "name",
    "nbr": "number",
    "num": "number",
    "no": "number",
    "txn": "transaction",
    "trans": "transaction",
    "prdt": "product",
    "prod": "product",
    "cert": "certificate",
    "ln": "loan",
    "typ": "type",
    "sts": "status",
    "reg": "register",
    "biz": "business",
    "seq": "sequence",
}
TERMS = (
    ("帐号", "账号"),
    ("帐户", "账户"),
    ("客户号", "客户编号"),
    ("客户编码", "客户编号"),
    ("账号", "账户编号"),
    ("机构号", "机构编码"),
    ("机构代码", "机构编码"),
    ("币种代码", "币种"),
    ("业务日", "业务日期"),
    ("借据号", "借据编号"),
    ("合同号", "合同编号"),
    ("产品代码", "产品编码"),
    ("证件号码", "证件号"),
)
SEPARATOR = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
UNIT = re.compile(
    r"(?:^|[（(【\[、/：:])\s*(亿元|万元|元|角|分|厘|百分比|%|‰|基点|bp|美元|人民币)\s*(?:$|[）)】\]])"
)


def label(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def aliases(field, meaning):
    raw = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", field).casefold()
    normalized = "".join(WORDS.get(s, s) for s in SEPARATOR.split(raw))
    business = label(meaning)
    for old, new in TERMS:
        if business.endswith(old):
            business = business[: -len(old)] + new
            break
    return normalized, SEPARATOR.sub("", business)


def tokens(field, meaning):
    english, chinese = aliases(field, meaning)
    return [(k, v) for k, v in enumerate((field.casefold(), label(meaning), english, chinese)) if v]


def name_match(dest, src):
    keys = dict(tokens(src["field"], src["name"]))
    other = dict(tokens(dest["field"], dest["name"]))
    hits = {k for k, v in other.items() if keys.get(k) == v}
    if 0 in hits and 1 in hits:
        return 4, "中英文名一致"
    if 1 in hits:
        return 3, "中文名一致"
    if 0 in hits:
        return 2, "物理名一致"
    if hits:
        return 1, "缩写或近义词"
    return 0, "人工指定"


@lru_cache(maxsize=512)
def dtype(value):
    return engine._parse_type(value)


def type_check(target, source):
    a, b = dtype(target), dtype(source)
    if not a or not b:
        return "类型待确认"
    if a.family != b.family:
        return "类型不同"
    if a.family == "int":
        if target.upper() != source.upper():
            return "整数位宽待核"
    if a.size is not None:
        if b.size is None:
            return "来源长度或精度未指定"
        if a.family == "decimal":
            if (a.scale or 0) < (b.scale or 0):
                return "小数位收窄"
            if a.size - (a.scale or 0) < b.size - (b.scale or 0):
                return "整数位收窄"
        elif b.size > a.size:
            return "长度或时间精度收窄"
    if a.family == "decimal" and (not a.size or not b.size) and source.upper() != target.upper():
        return "数值精度待核"
    return ""


def table_candidates(db, assets, targets, query="", limit=100, offset=0):
    """Scan each active dictionary once. Aggregate over matched targets, not the Cartesian product."""
    # One bit per target, at most 512. Repeated names must not multiply the work
    # for every table in a large dictionary.
    keys = defaultdict(int)
    constraints = {name: defaultdict(int) for name in ("system", "table", "origin", "type")}
    need = required = 0
    for i, t in enumerate(targets):
        bit = 1 << i
        for name, values in constraints.items():
            values[t[name].casefold() if name != "type" else t[name]] |= bit
        if t["locked"]:
            continue
        need |= bit
        if t["required"] == "Y" or t["key"] == "Y":
            required |= bit
        for k in tokens(t["field"], t["name"]):
            keys[k] |= bit
    allowed = {}

    def permits(name, value):
        masks = constraints[name]
        return masks[""] | masks.get(value.casefold(), 0)

    result = []
    q = label(query)
    for asset in assets:
        by_table = {}
        system = permits("system", asset["system"])
        for row in db.execute(
            """SELECT table_name,table_label,field,name,datatype
            FROM customer_fields WHERE asset=? AND status!='移除' ORDER BY table_name,field""",
            (asset["id"],),
        ):
            table = row["table_name"]
            group = by_table.get(table)
            if group is None:
                group = by_table[table] = dict(
                    fields=0,
                    label=row["table_label"],
                    hits=0,
                    multi=0,
                    valid=0,
                    both=0,
                    permitted=system & permits("table", table),
                )
            group["fields"] += 1
            if not group["label"]:
                group["label"] = row["table_label"]
            field = row["field"].casefold()
            eligible = group["permitted"] & permits("origin", field) & need
            if not eligible:
                continue
            names = tokens(row["field"], row["name"])
            candidates = constraints["origin"].get(field, 0)
            for key in names:
                candidates |= keys.get(key, 0)
            hits = candidates & eligible
            if not hits:
                continue
            group["multi"] |= group["hits"] & hits
            group["hits"] |= hits
            dtype_value = row["datatype"]
            if dtype_value not in allowed:
                allowed[dtype_value] = sum(
                    mask
                    for type_name, mask in constraints["type"].items()
                    if not type_check(type_name, dtype_value)
                )
            group["valid"] |= hits & allowed[dtype_value]
            group["both"] |= hits & keys.get((0, field), 0) & keys.get((1, label(row["name"])), 0)
        for table, g in by_table.items():
            if q and q not in label(" ".join((asset["system"], table, g["label"]))):
                continue
            anchored = (system & constraints["table"].get(table.casefold(), 0)).bit_count()
            result.append(
                dict(
                    asset=asset["id"],
                    system=asset["system"],
                    version=asset["version"],
                    table=table,
                    label=g["label"],
                    fields=g["fields"],
                    matches=g["hits"].bit_count(),
                    ambiguous=g["multi"].bit_count(),
                    usable=g["valid"].bit_count(),
                    exact=g["both"].bit_count(),
                    essential=(g["hits"] & required).bit_count(),
                    anchor=anchored,
                )
            )
    result.sort(
        key=lambda t: (
            -t["anchor"],
            -t["essential"],
            -t["exact"],
            -t["usable"],
            -t["matches"],
            t["ambiguous"],
            t["system"],
            t["table"],
        )
    )
    return dict(
        tables=result[offset : offset + limit],
        total=len(result),
        required=required.bit_count(),
        gaps=need.bit_count(),
        offset=offset,
    )


def analyze(target, col):
    level, reason = name_match(target, col)
    alerts = []
    issue = type_check(target["type"], col["type"])
    if issue:
        alerts.append(issue)
    if target["domain"] or col["domain"]:
        if label(target["domain"]) != label(col["domain"]):
            alerts.append("值域待核")
    if target["name"] and col["name"] and label(target["name"]) != label(col["name"]):
        alerts.append("同名异义" if level == 2 else "业务含义待核")
    if target["key"] == "Y" and col["key"] != "Y":
        alerts.append("源主键未确认")
    if target["required"] == "C":
        alerts.append("条件必填")
    if (target["required"] == "Y" or target["key"] == "Y") and col["nullable"] != "N":
        alerts.append("源可空" if col["nullable"] == "Y" else "可空性待核")
    if UNIT.findall(label(target["name"])) != UNIT.findall(label(col["name"])):
        alerts.append("单位待核")
    if not level:
        alerts.append("无名称匹配")
    if level == 1:
        alerts.append("缩写语义待核")
    if not target["name"] or not col["name"]:
        alerts.append("中文含义缺失")
    if col.get("change") == "高":
        alerts.append("字典高影响变更")
    if target["rule"] and target["rule"] != "直取":
        alerts.append("保留已有加工")
    if target["aux"]:
        alerts.append("保留已有条件")
    direct = not alerts and level >= 3 and not target["rule"]
    return dict(field=col["field"], level=level, reason=reason, alerts=alerts, direct=direct)


def targets(book, records):
    rows = []
    for record in records.values():
        if record.sheet != 3:
            continue
        v = record.values
        f = book.fields[record.key[0]][record.key[2]][1]
        locked = ""
        if form.independent(v[4]):
            locked = "独立取值"
        elif all(v[:5]):
            locked = "已填映射"
        elif (v[1] and any(not engine._IDENT.fullmatch(p) for p in v[1].split("."))) or (
            v[2] and not engine._IDENT.fullmatch(v[2])
        ):
            locked = "复杂表达式"
        rows.append(
            dict(
                id=record.token,
                line=record.row,
                field=f[2],
                name=f[3],
                type=f[4],
                key=f[5],
                required=f[6],
                domain=f[7],
                system=v[0],
                table=v[1],
                origin=v[2],
                originType=v[3],
                rule=v[4],
                aux=any(v[5:11]),
                locked=locked,
            )
        )
    if not rows:
        raise ValueError("所选场景没有字段映射行，请先建立目标字段和取数映射")
    if len(rows) > 512:
        raise ValueError("单场景最多核对 512 条取数，请拆分场景")
    return rows


def columns(db, asset, table):
    cols = []
    for r in db.execute(
        """SELECT * FROM customer_fields WHERE asset=? AND table_name=? AND status!='移除'
                            ORDER BY line LIMIT 4097""",
        (asset["id"], table),
    ):
        cols.append(
            dict(
                field=r["field"],
                name=r["name"],
                type=r["datatype"],
                nullable=r["nullable"],
                key=r["is_key"],
                domain=r["domain"],
                tableName=r["table_label"],
                line=r["line"],
                change=r["level"],
            )
        )
    if not cols:
        raise ValueError("请选择本项目当前字典中的物理表")
    if len(cols) > 4096:
        raise ValueError("单表超过 4096 个字段，请按实施范围拆分字典")
    return cols


def permitted(t, asset, table):
    if t["locked"]:
        return t["locked"]
    if t["system"] and t["system"].casefold() != asset["system"].casefold():
        return "已有其他系统"
    if t["table"] and t["table"].casefold() != table.casefold():
        return "已有其他源表"
    return ""


def review(book, t, asset, table, c):
    s = analyze(t, c)
    if t["origin"] and t["origin"].casefold() != c["field"].casefold():
        return s | dict(block="保留已有源字段", direct=False)
    src = (asset["system"].casefold(), table.casefold(), c["field"].casefold())
    entry = book.sources.get(src)
    block = ""
    if not dtype(c["type"]):
        block = "来源类型不支持"
    if (4, src) in book.invalid:
        block = "源目录存在重复"
    if entry:
        if entry[4] and dtype(entry[4]) != dtype(c["type"]):
            block = "源目录类型不符"
        if entry[3] and c["name"] and label(entry[3]) != label(c["name"]):
            block = "源目录含义不符"
    if t["originType"] and dtype(t["originType"]) != dtype(c["type"]):
        block = "保留已有源类型"
    if t["origin"] and t["system"] and t["table"] and t["originType"] and not s["direct"]:
        block = "源定义齐全，请手工核实加工"
    return s | dict(block=block, direct=not block and s["direct"])


def compare(book, rows, asset, table, cols):
    index = defaultdict(set)
    for i, c in enumerate(cols):
        for key in tokens(c["field"], c["name"]):
            index[key].add(i)
    used = Counter()
    known = {t["table"].casefold() for t in rows if t["table"]}
    systems = {t["system"].casefold() for t in rows if t["system"] and t["table"]}
    primary = known.issubset({table.casefold()}) and systems.issubset({asset["system"].casefold()})
    for t in rows:
        t.update(locked=permitted(t, asset, table), ranked=[], recommended="", safe=False, total=0)
        if t["locked"]:
            if (
                t["origin"]
                and t["table"].casefold() == table.casefold()
                and t["system"].casefold() == asset["system"].casefold()
            ):
                used[t["origin"].casefold()] += 1
            continue
        if t["origin"]:
            ids = index[0, t["origin"].casefold()]
            if not ids:
                t["locked"] = "原字段不在字典"
                continue
        else:
            ids = set()
            for key in tokens(t["field"], t["name"]):
                ids.update(index.get(key, ()))
        # Always include the exact physical candidate, even for heavily reused labels.
        bounded = (
            (set(sorted(ids)[:64]) | index.get((0, t["field"].casefold()), set()) & ids)
            if len(ids) > 64
            else ids
        )
        shortlist = [review(book, t, asset, table, cols[i]) for i in bounded]
        shortlist.sort(key=lambda c: (bool(c["block"]), -c["level"], len(c["alerts"]), c["field"]))
        t["total"] = len(ids)
        t["ranked"] = shortlist[:12]
        if shortlist and not shortlist[0]["block"]:
            first = shortlist[0]
            if len(ids) > len(shortlist) and first["level"] < 4:
                continue
            if len(shortlist) > 1 and not shortlist[1]["block"] and first["level"] == shortlist[1]["level"]:
                continue
            t["recommended"] = first["field"]
            used[first["field"].casefold()] += 1
            t["safe"] = (
                primary
                and len(ids) == 1
                and first["level"] == 4
                and not first["alerts"]
                and (first["direct"] or t["rule"] == "直取")
            )
    for t in rows:
        if t["recommended"] and used[t["recommended"].casefold()] > 1:
            t["safe"] = False
            t["ranked"][0]["alerts"].append("一源多用")
    return primary
