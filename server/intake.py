"""Resolve immutable project assets into small, reproducible agent inputs.

The server resolves references twice: once for preview and again in the transaction
that creates the tasks. Editing a field turns it into a manual input. No reference
to another project, or to a mutable 'latest' view, is accepted here.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from . import customer, etl_design, materials, meta_lineage, operations, volume_limits
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_inputs(
 task TEXT NOT NULL REFERENCES tasks(id), field TEXT NOT NULL, sha TEXT NOT NULL,
 label TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY(task,field)
);
"""
ASSET_KEYS = {"mapping", "data", "dictionary", "history", "east", "rules", "document"}
TABULAR = ASSET_KEYS - {"document"}
MAX_CHARS = 200000


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def outline(db, project, body):
    if body.get("op") == "books":
        return [
            dict(row)
            for row in db.execute(
                "SELECT version, name, created FROM mapping_books WHERE project=? ORDER BY version DESC",
                (project,),
            )
        ]
    book = _design(db, project, body)
    return [
        dict(
            id=key,
            name=s[2],
            table=book.tables.get(s[1], ["", "", ""])[1],
            total=len(book.fields.get(s[1], {})),
            count=len(book.links.get(key, [])),
            filter=s[3],
        )
        for key, (_, s) in book.scenes.items()
    ]


def _design(db, project, body):
    number = body.get("version")
    if type(number) is not int or number <= 0:
        raise ValueError("请选择已归档的工作簿版本")
    version, raw = meta_lineage.load(db, project, number)
    # No dates are substituted into the captured mapping. Date literals are
    # restored from the saved field rows immediately after structural validation.
    return etl_design.Workbook(raw, version, "2000-01-01")


def _editions(db, project, keys, selected):
    systems = sorted({key[0] for key in keys})
    if selected is not None and (not isinstance(selected, dict) or set(selected) != set(systems)):
        raise ValueError("请重新确认工作簿的源系统范围")
    if "" in systems:
        raise ValueError("存在未注明源系统的取数行，请补全归属，或使用工作簿源字段目录")
    result = {}
    for system in systems:
        asset = (
            customer.latest(db, project, system)
            if selected is None
            else customer.version(db, project, selected[system])
        )
        if not asset or asset["system_key"] != system:
            raise ValueError(f"未找到 {system} 的对应客户字典，请先归档，或选择工作簿源字段目录")
        result[system] = asset
    return result


def _workbook(db, project, spec):
    book = _design(db, project, spec)
    key = checked(spec.get("scene"), 200)
    mode = checked(spec.get("mode", "book"), 12)
    if mode not in ("book", "customer", "mapping"):
        raise ValueError("请选择字典来源")
    design = book.scene(key)
    rows = design.rows
    limit = volume_limits.scene_fields()
    if not 1 <= len(rows) <= limit or len(rows) != len(book.links[key]) or len(rows) != design.info["total"]:
        raise ValueError(f"请先在工作簿中核对目标字段与取数行，需完整对应且最多 {limit} 个字段")
    if not design.info["target"] or len(
        {r["targetField"].casefold() for r in rows if r["targetField"]}
    ) != len(rows):
        raise ValueError("请核实目标表和目标字段名称，不能为空或重复")
    links = dict(book.links[key])
    refs = {}
    for row in rows:
        source = links[row["rowNo"]]
        row["sourceSystem"] = source[2]
        row["defaultValue"] = source[6]
        if source[4]:
            refs[tuple(v.casefold() for v in source[2:5])] = source[2:5]
    name = f"工作簿 V{book.version} · {key} · {design.info['target']}"[:285]
    request = dict(kind="workbook", version=book.version, scene=key, mode=mode)
    snapshot = encode(dict(format="mapping-v1", scope=name, rows=rows))
    values = {"mapping": snapshot}
    labels = {"mapping": name}
    summary = dict(
        count=len(rows),
        referenced=len(refs),
        matched=0,
        missing=[],
        systems=[],
        filter=design.info["filter"],
        errors=design.info["errors"],
        warnings=design.info["warnings"],
    )
    if mode != "mapping":
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["table", "field", "type", "label", "nullable", "system", "sourceRow"])
        assets = _editions(db, project, refs, spec.get("editions")) if mode == "customer" else {}
        if mode == "customer":
            request["editions"] = {s: a["id"] for s, a in assets.items()}
            summary["systems"] = [f"{a['system']} V{a['version']}" for a in assets.values()]
        for source, original in refs.items():
            system, table, column = source
            if mode == "customer":
                d = db.execute(
                    """SELECT * FROM customer_fields WHERE asset=? AND address=? AND status!='移除'""",
                    (assets[system]["id"], f"{table}.{column}"),
                ).fetchone()
                definition = (
                    [d["datatype"], d["name"], {"Y": "是", "N": "否"}.get(d["nullable"], "待确认"), d["line"]]
                    if d
                    else None
                )
            else:
                v = book.sources.get(source)
                if v:
                    nullable = {"是": "是", "否": "否", "Y": "是", "N": "否"}.get(v[8].upper(), "待确认")
                    definition = [v[4], v[3], nullable, book.source_lines[source]]
                else:
                    definition = None
            if not definition:
                summary["missing"].append(" · ".join(original))
                continue
            writer.writerow([original[1], original[2], *definition[:3], original[0], definition[3]])
            summary["matched"] += 1
        if not summary["matched"]:
            raise ValueError("未匹配到可用的源字段，请检查系统、表和字段的物理名。发文也可仅按原文解读")
        values["dictionary"] = buffer.getvalue()
        labels["dictionary"] = (
            ("客户字典 · " + "、".join(summary["systems"]))
            if assets
            else f"工作簿 V{book.version} · 源字段目录"
        )
    return dict(request=request, values=values, labels=labels, summary=summary)


def _material(service, db, project, spec):
    field = checked(spec.get("field"), 16)
    if field not in TABULAR or not isinstance(spec.get("source"), dict):
        raise ValueError("请选择表格型参数和材料")
    item = materials.get(db, project, checked(spec["source"].get("id"), 50))
    selection = materials.select(item, spec["source"])
    limit = {"mapping": volume_limits.scene_fields(), "rules": 48}.get(field, 1500)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    count = 0
    with materials.table(service, project, item, selection) as (headers, records):
        writer.writerow(headers)
        for line, values in records:
            count += 1
            if count > limit:
                raise ValueError(
                    f"当前智能体此项最多 {limit} 行，已停止读取。请缩小范围或使用批量工具，不会截断执行"
                )
            if any(len(x) > 256 for x in values):
                raise ValueError(f"材料第 {line} 行包含超过 256 字的单元格")
            writer.writerow(values)
            if buffer.tell() > MAX_CHARS:
                raise ValueError("当前智能体单项最多 20 万字，请缩小范围或使用批量工具")
    label = (
        item["name"]
        + ((" · " + selection["sheet"]) if selection["sheet"] else "")
        + f" · 表头第 {selection['header']} 行"
    )
    return dict(
        request=dict(kind="material", source=selection, field=field),
        values={field: buffer.getvalue()},
        labels={field: label},
        summary=dict(count=count, columns=len(headers), sha=item["sha"]),
    )


def _task(db, project, spec):
    key = checked(spec.get("id"), 50)
    field = checked(spec.get("field"), 16)
    if field not in ASSET_KEYS:
        raise ValueError("请选择支持复用的材料")
    row = db.execute(
        "SELECT title,created,payload,result FROM tasks WHERE project=? AND id=? AND status IN ('waiting','done')",
        (project, key),
    ).fetchone()
    if not row:
        raise ValueError("当前项目没有这个可用成果")
    value = json.loads(row["result"]).get("generatedData") if field == "data" else None
    generated = bool(value)
    value = value or json.loads(row["payload"]).get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("该任务没有这项可复用的内容")
    return dict(
        request=dict(kind="task", id=key, field=field),
        values={field: value},
        labels={field: row["title"] + (" · 造数结果" if generated else " · 输入快照")},
        summary=dict(created=row["created"]),
    )


def resolve(service, db, project, spec):
    if not isinstance(spec, dict):
        raise ValueError("请重新绑定项目材料")
    kind = checked(spec.get("kind"), 14)
    if kind == "workbook":
        data = _workbook(db, project, spec)
    elif kind == "task":
        data = _task(db, project, spec)
    elif kind == "material":
        data = _material(service, db, project, spec)
    else:
        raise ValueError("不支持此材料类型")
    if any(len(v) > MAX_CHARS for v in data["values"].values()):
        raise ValueError("此范围超出单项 20 万字上限，请按主题拆分后重试")
    data["hashes"] = {k: digest(v) for k, v in data["values"].items()}
    return data


def attach(service, db, project, task, job, fields, cache, inherits):
    sources = job.get("assets", {})
    if not isinstance(sources, dict) or set(sources) - ASSET_KEYS or set(sources) - fields.keys():
        raise ValueError("材料与智能体输入不对应")
    if inherits and "data" in sources:
        raise ValueError("测试数据继承自前序造数，不能另行绑定")
    for field, request in sources.items():
        fingerprint = encode(request)
        if len(fingerprint) > 50000:
            raise ValueError("项目引用范围过大")
        if fingerprint not in cache:
            cache[fingerprint] = resolve(service, db, project, request)
        data = cache[fingerprint]
        if fields.get(field) != data["values"].get(field):
            raise ValueError("填写内容与原材料不一致，请移除引用或重新选择")
        ref = data["request"]
        if ref["kind"] == "material":
            db.execute(
                "INSERT INTO material_uses(material,run,role) VALUES(?,?,?)",
                (ref["source"]["id"], task, "input-" + field),
            )
        db.execute(
            "INSERT INTO task_inputs VALUES(?,?,?,?,?)",
            (task, field, data["hashes"][field], data["labels"][field], encode(ref)),
        )


def origins(db, task):
    return [
        dict(field=r["field"], label=r["label"], sha=r["sha"], request=json.loads(r["ref"]))
        for r in db.execute("SELECT * FROM task_inputs WHERE task=? ORDER BY field", (task,))
    ]


def handle(service, body):
    project = checked(body.get("project"), 50)
    with service.db() as db:
        db.execute("BEGIN")
        operations._require_project(db, project)
        op = body.get("op")
        if op in ("books", "scenes"):
            return outline(db, project, body)
        if op == "resolve":
            return resolve(service, db, project, body.get("request"))
    raise ValueError("未知项目材料操作")
