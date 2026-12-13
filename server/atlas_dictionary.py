"""Physical and logical views of the same declared metadata, with explicit relationship keys."""

from __future__ import annotations
from collections import defaultdict
import json
import re

from .atlas_catalog import dump, norm
from .meta_snapshot import NAME
from .workbench import checked

ALIASES = {
    "schema": ("库名", "模式名", "schema", "tableschema", "owner"),
    "table": ("物理表名", "表名", "表英文名", "表物理名", "tablename", "table", "tablecode", "physicaltable"),
    "logical": (
        "表中文名",
        "中文表名",
        "表名称",
        "表逻辑名",
        "tablelabel",
        "tablecn",
        "tablecomment",
        "logicaltable",
    ),
    "body": ("表定义", "表说明", "表业务说明", "表描述", "tabledefinition", "tabledescription"),
    "code": (
        "字段名",
        "物理字段",
        "字段英文名",
        "物理字段名",
        "列名",
        "字段代码",
        "column",
        "columnname",
        "field",
        "fieldname",
    ),
    "label": (
        "字段中文名",
        "字段名称",
        "字段逻辑名",
        "中文字段名",
        "中文名",
        "列中文名",
        "label",
        "fieldlabel",
        "logicalname",
        "columncn",
    ),
    "datatype": ("类型", "数据类型", "字段类型", "datatype", "fieldtype", "type", "columntype"),
    "comment": ("字段注释", "注释", "字段备注", "备注", "列注释", "columncomment", "comments", "comment"),
    "definition": (
        "业务定义",
        "业务说明",
        "字段定义",
        "字段说明",
        "口径说明",
        "业务描述",
        "说明",
        "definition",
        "description",
        "note",
    ),
    "domain": ("值域", "取值范围", "枚举值", "代码集", "取值说明", "domain", "enum"),
    "nullable": ("允许空值", "可空", "是否可空", "允许为空", "nullable", "isnullable"),
    "pk": ("主键", "是否主键", "主键标识", "key", "pk", "primarykey"),
    "src": ("源表", "来源表", "主表", "起点表", "fromtable", "sourcetable"),
    "dst": ("关联表", "目标表", "从表", "终点表", "totable", "targettable"),
    "srcfield": ("源字段", "来源字段", "主表字段", "起点字段", "fromfield", "sourcefield"),
    "dstfield": ("目标字段", "关联字段", "从表字段", "终点字段", "tofield", "targetfield"),
    "shape": ("基数", "关系类型", "关系基数", "cardinality"),
    "meaning": ("业务关系", "关系说明", "表间关系", "关联说明", "relationship"),
}
LOOKUP = {v: k for k, values in ALIASES.items() for v in values}
SHAPES = {
    "1:1": "1:1",
    "1:n": "1:N",
    "n:1": "N:1",
    "n:m": "N:M",
    "m:n": "N:M",
    "一对一": "1:1",
    "一对多": "1:N",
    "多对一": "N:1",
    "多对多": "N:M",
    "": "待核实",
}


def headings(row):
    cols = defaultdict(list)
    for i, v in enumerate(row):
        k = LOOKUP.get(norm(v).replace("_", "").replace("-", ""))
        if k:
            cols[k].append(i)
    relation = "src" in cols and "dst" in cols
    if not relation and "table" not in cols:
        return None
    if relation and not {"srcfield", "dstfield"} <= cols.keys():
        raise ValueError("表间关系须列出两侧关联字段")
    if not relation and not {"logical", "body", "code"} & cols.keys():
        return None
    duplicates = [row[v[0]] for v in cols.values() if len(v) > 1]
    if duplicates:
        raise ValueError("字典同义列重复，请统一表头 " + "、".join(duplicates[:5]))
    return {k: v[0] for k, v in cols.items()}


def physical(v, position, field=False):
    if not NAME.fullmatch(v) or len(v) > 192 or (field and "." in v):
        raise ValueError(position + " · 物理名称无效，字段请使用单列名称，表可带库名")
    return v


def model(sheets, anchors):
    tables = {}
    fields = {}
    refs = []
    tables_seen = set()
    skipped = []
    for tab in sheets:
        rows = tab["rows"]
        title = tab["name"]
        first = next(((i, keys) for i, row in enumerate(rows[:30]) if (keys := headings(row))), None)
        if not first:
            skipped.append(title)
            continue
        index, positions = first
        for line, row in enumerate(rows[index + 1 :], index + 2):
            values = {k: row[p].strip() if p < len(row) else "" for k, p in positions.items()}
            if not any(values.values()):
                continue
            a = anchors[title, line]
            pos = title + " · 第 " + str(line) + " 行"
            if any(len(v) > 2000 for v in values.values()):
                raise ValueError(pos + " · 单元格超过 2000 字，请拆分长说明")
            if "src" in values:
                refs.append((values, a, pos))
                continue
            code = values["table"]
            if values.get("schema") and "." not in code and code:
                code = values["schema"] + "." + code
            physical(code, pos)
            key = norm(code)
            if key not in tables:
                tables[key] = dict(code=code, label="", body="", anchor=a)
            t = tables[key]
            if t["code"] != code:
                raise ValueError(pos + " · 表名大小写或全角半角不一致 " + code)
            for col, k in (("logical", "label"), ("body", "body")):
                value = values.get(col)
                if value:
                    if t[k] and t[k] != value:
                        raise ValueError(pos + " · 同一物理表的说明存在冲突 " + code)
                    t[k] = value
            if "code" not in values:
                if key in tables_seen:
                    raise ValueError(pos + " · 表定义重复 " + code)
                tables_seen.add(key)
                t["anchor"] = a
                continue
            field = physical(values["code"], pos, True)
            fkey = (key, norm(field))
            if fkey in fields:
                raise ValueError(pos + " · 物理字段重复 " + code + "." + field)
            fields[fkey] = dict(
                tbl=code,
                code=field,
                anchor=a,
                seq=len(fields) + 1,
                **{
                    k: values.get(k, "")
                    for k in ("label", "datatype", "comment", "definition", "domain", "pk", "nullable")
                },
            )
    if not fields:
        raise ValueError(
            "未识别到字段明细。请提供物理表名、物理字段两列，或下载字典模板。非表格说明请选择其他文档类型"
        )
    if len(fields) > 50000 or len(refs) > 10000 or len(tables) > 3000:
        raise ValueError("单份字典最多 3000 个表、5 万个字段和 1 万项关系，请按系统分册")
    relations = []
    seen = set()
    for r, a, pos in refs:
        shape = SHAPES.get(norm(r.get("shape", "")))
        if not shape:
            raise ValueError(pos + " · 基数请填写 1:1、1:N、N:1 或 N:M")
        src, dst = map(norm, (r["src"], r["dst"]))
        if src not in tables or dst not in tables:
            raise ValueError(pos + " · 关系两侧的表须在本字典中定义")
        sides = []
        for table, k in ((src, "srcfield"), (dst, "dstfield")):
            keys = [norm(f) for f in re.split(r"[,，|、]", r[k])]
            if len(keys) != len(set(keys)) or len(keys) > 16:
                raise ValueError(pos + " · 关联字段重复或超过 16 列")
            if any((table, f) not in fields for f in keys):
                raise ValueError(pos + " · 未找到关联字段，请核实两侧表和字段名称")
            sides.append([fields[table, f]["code"] for f in keys])
        if len(sides[0]) != len(sides[1]):
            raise ValueError(pos + " · 联合键两侧列数不同")
        pairs = list(zip(*sides, strict=True))
        identity = src, dst, tuple(sorted(pairs))
        if identity in seen:
            raise ValueError(pos + " · 同一关联条件已存在")
        seen.add(identity)
        relations.append(
            dict(
                src=tables[src]["code"],
                dst=tables[dst]["code"],
                pairs=pairs,
                shape=shape,
                meaning=r.get("meaning", "") or r.get("definition", ""),
                seq=len(relations) + 1,
                anchor=a,
            )
        )
    notes = []
    if skipped:
        notes.append("未作为字段或关系结构解析的工作表仍保留页文 · " + "、".join(skipped[:8]))
    n = sum(not c["datatype"] for c in fields.values())
    if n:
        notes.append(f"{n} 个字段未标数据类型")
    n = sum(not c["label"] and not c["definition"] and not c["comment"] for c in fields.values())
    if n:
        notes.append(f"{n} 个字段缺少中文名、注释和业务定义")
    if not relations:
        notes.append("未提供明确的表间关联条件，逻辑视图不自动推定业务关系")
    return dict(tables=list(tables.values()), fields=list(fields.values()), relations=relations), notes


def store(db, doc, data):
    if not data:
        return
    db.executemany(
        "INSERT INTO atlas_tables VALUES(?,?,?,?,?)",
        ((doc, t["code"], t["label"], t["body"], dump(t["anchor"])) for t in data["tables"]),
    )
    db.executemany(
        "INSERT INTO atlas_fields VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            (
                doc,
                f["tbl"],
                f["code"],
                f["label"],
                f["datatype"],
                f["comment"],
                f["definition"],
                f["domain"],
                f["pk"],
                f["nullable"],
                dump(f["anchor"]),
                f["seq"],
            )
            for f in data["fields"]
        ),
    )
    db.executemany(
        "INSERT INTO atlas_relations VALUES(?,?,?,?,?,?,?,?)",
        (
            (doc, r["seq"], r["src"], r["dst"], r["shape"], dump(r["pairs"]), r["meaning"], dump(r["anchor"]))
            for r in data["relations"]
        ),
    )


def read(row):
    value = dict(row)
    value["anchor"] = json.loads(row["anchor"])
    if "pairs" in value:
        value["pairs"] = json.loads(row["pairs"])
    return value


def browse(db, doc, body):
    key = doc["id"]
    q = norm(checked(body.get("query", ""), 128))
    tbl = checked(body.get("table", ""), 192)
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 10000:
        raise ValueError("无效的字典页码")
    tables = {
        t["code"]: read(t) | dict(count=0, hits=0)
        for t in db.execute("SELECT * FROM atlas_tables WHERE doc=? ORDER BY code", (key,))
    }
    if tbl and tbl not in tables or not tables:
        raise ValueError("字典中找不到该表")
    matches = {k for k, t in tables.items() if not q or q in norm(" ".join((k, t["label"], t["body"])))}
    items = []
    seq = db.execute("SELECT * FROM atlas_fields WHERE doc=? ORDER BY tbl,seq", (key,))
    for r in seq:
        code = r["tbl"]
        t = tables[code]
        t["count"] += 1
        if code in matches or q in norm(
            " ".join(r[k] for k in ("code", "label", "datatype", "comment", "definition", "domain"))
        ):
            t["hits"] += 1
            if not tbl or tbl == code:
                items.append(r)
    rows = [t for t in tables.values() if t["hits"] or t["code"] in matches]
    active = tbl or (rows[0]["code"] if rows else "")
    if not tbl:
        items = [r for r in items if r["tbl"] == active]
    relations = [
        read(r)
        for r in db.execute(
            "SELECT * FROM atlas_relations WHERE doc=? AND (src=? OR dst=?) ORDER BY seq",
            (key, active, active),
        )
    ]
    labels = {c: tables[c]["label"] for r in relations for c in (r["src"], r["dst"])}
    return dict(
        tables=rows,
        table=tables.get(active),
        fields=[read(r) for r in items[(page - 1) * 60 : page * 60]],
        total=len(items),
        hits=sum(t["hits"] for t in rows),
        relations=relations,
        labels=labels,
    )


# Keep the standard customer-import sheet first for offline review before use in a specific project.
def extract(db, doc):
    from .atlas_examples import EDGE, TABLE
    from .meeting_export import sheet
    from .mapping_excel import write_workbook
    from .standards import download

    if doc["state"] != "已发布" or doc["demo"] or not json.loads(doc["summary"])["fields"]:
        raise ValueError("请选择已核阅的现场结构化字典")
    key = doc["id"]
    meta = json.loads(doc["metadata"])
    tables = {
        r["code"]: r for r in db.execute("SELECT * FROM atlas_tables WHERE doc=? ORDER BY code", (key,))
    }
    columns = [
        "源系统",
        "物理表名",
        "表中文名",
        "物理字段",
        "字段中文名",
        "数据类型",
        "允许空值",
        "主键",
        "值域",
        "业务定义",
        "原字段注释",
        "原文定位",
    ]
    fields = []
    for r in db.execute("SELECT * FROM atlas_fields WHERE doc=? ORDER BY seq", (key,)):
        loc = json.loads(r["anchor"])
        fields.append(
            [
                meta["system"],
                r["tbl"],
                tables[r["tbl"]]["label"],
                r["code"],
                r["label"],
                r["datatype"],
                r["nullable"],
                r["pk"],
                r["domain"],
                r["definition"],
                r["comment"],
                f"{loc['sheet']} · 第 {loc['source']} 行",
            ]
        )
    if len(fields) > 24999:
        raise ValueError("字典超过单表 24999 个字段导出上限，请按系统分册")
    relation = []
    for r in db.execute("SELECT * FROM atlas_relations WHERE doc=? ORDER BY seq", (key,)):
        pairs = json.loads(r["pairs"])
        relation.append(
            [
                r["src"],
                ",".join(v[0] for v in pairs),
                r["shape"],
                r["dst"],
                ",".join(v[1] for v in pairs),
                r["meaning"],
            ]
        )
    tabs = [
        sheet("客户元数据", columns, fields, [22, 24, 24, 28, 26, 21, 14, 12, 27, 52, 42, 23]),
        sheet("表定义", TABLE, [[t["code"], t["label"], t["body"]] for t in tables.values()], [28, 30, 65]),
        sheet("表间关系", EDGE, relation, [28, 28, 15, 28, 28, 60]),
        sheet(
            "字典来源",
            ["项目", "内容"],
            [
                ["原件", doc["title"]],
                ["厂商", meta["vendor"]],
                ["版次", meta["release"]],
                ["核阅人", doc["reviewer"]],
                ["原件 SHA-256", doc["sha"]],
                ["知识版本", doc["id"]],
                ["使用说明", "请在项目资产中按现场系统和版本核对后再登记。关联条件须按现场访谈确认。"],
            ],
            [26, 84],
        ),
    ]
    return download(write_workbook(tabs), "RegPilot-Dictionary-" + doc["sha"][:12])
