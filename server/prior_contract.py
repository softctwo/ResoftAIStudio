"""Fingerprints for approved field-level precedents. No source-project text in matches."""

from __future__ import annotations

import hashlib
import json
import re

from . import agent_discover as discovery, agent_fields, customer, knowledge
from . import source_rank, standard_spec as spec
from .reconciliation import required
from .workbench import checked


def tags(db, body):
    out = {}
    for key, name in (("product", "上游产品"), ("edition", "产品版本"), ("topic", "业务场景")):
        val = required(body.get(key, ""), 32, "请填写" + name + "代号").upper()
        if not re.fullmatch(r"[0-9A-Z][A-Z0-9_.-]{0,31}", val):
            raise ValueError(name + "代号请用英文字母、数字、短横线、下划线或点，首位须为字母或数字")
        out[key] = val
    knowledge.screen(db, "\n".join(out.values()))
    return out


def digest(t, target):
    keys = ("field", "name", "type", "key", "domain") + (
        ("required", "usage") if target else ("nullable", "definition")
    )
    return spec.digest([t[k] for k in keys])


def capture(table, cols, targets, name):
    # Local names of customer systems, workbook IDs, project owners and dictionary row numbers can differ.
    def grain(rows, target):
        return sorted(digest(c, target) for c in rows if c["key"] == "Y")

    return spec.digest([table, name, grain(cols, False), grain(targets, True)])


def compatible(t, c, rule):
    if not all((t["field"], t["name"], t["type"], c["name"], c["type"])) or t["domain"] != c["domain"]:
        return False
    if discovery.SUM.search(t["name"]):
        return False
    unit = discovery.unit(c["field"], c["name"])
    goal = discovery.unit(t["field"], t["name"])
    if "冲突" in (unit, goal):
        return False
    if rule == "分转元":
        return (
            goal == "元"
            and unit == "分"
            and discovery.family(t) == "decimal"
            and discovery.family(c) == "int"
        )
    if rule == "日期转换":
        return (
            discovery.family(t) == "date"
            and discovery.family(c) == "text"
            and source_rank.dtype(c["type"]).size == 8
        )
    return (
        rule == "直取"
        and not source_rank.type_check(t["type"], c["type"])
        and unit == goal
        and (not discovery.money(t) or bool(unit))
    )


def content(db, project, book, tid, scene, asset):
    if scene not in book.scenes or tid not in book.tables or book.scenes[scene][1][1] != tid:
        raise ValueError("请选取已归档目标表下的取数场景")
    design = book.scene(scene).require()
    if design.composition:
        raise ValueError("组合取数需保留全部来源及粒度，不能拆成单表验收取法")
    source = customer.version(db, project, asset)
    table = design.plan.base
    systems = {(r[2], r[3]) for _, r in book.links[scene] if r[3].casefold() == table.casefold()}
    if len(systems) != 1:
        raise ValueError("请在已验收 Mapping 中明确唯一主表及其来源系统")
    system, table = next(iter(systems))
    if system.casefold() != source["system_key"]:
        raise ValueError("字典所属系统与场景主表不符")
    all_cols = agent_fields.metadata(db, dict(asset=asset, table=table))
    if not 1 <= len(all_cols) <= 4096 or not any(c["key"] == "Y" for c in all_cols):
        raise ValueError("字典缺少同名主表、主键声明或列数超限")
    targets = discovery.inputs(book, tid)
    cols = {c["field"]: c for c in all_cols}
    by_target = {t["id"]: t for t in targets}
    if len(cols) != len(all_cols) or len({t["field"].casefold() for t in targets}) != len(targets):
        raise ValueError("同名字段不唯一，不能提取参考")
    safe = []
    private = []
    for n, r in book.links[scene]:
        t = by_target[r[1]]
        c = cols.get(r[4])
        declared = book.sources.get(tuple(v.casefold() for v in r[2:5]))
        if not c or r[2:4] != [system, table] or not declared or any(r[6:8]):
            continue
        if [declared[3], declared[4], declared[8]] != [c["name"], c["type"], c["nullable"]]:
            continue
        if not compatible(t, c, r[5]):
            continue
        token = dict(goal=digest(t, True), origin=digest(c, False), rule=r[5])
        safe.append(token)
        private.append(
            dict(row=n, field=t["field"], label=t["name"], source=c["field"], line=c["line"], rule=r[5])
        )
    if not safe:
        raise ValueError("没有符合条件的主表取法。请核实源字段目录、可空性、单位、类型及字典版本")
    return dict(shape=capture(table, all_cols, targets, book.tables[tid][1]), items=safe), dict(
        label=book.tables[tid][2],
        table=book.tables[tid][1],
        system=system,
        origin=table,
        version=source["version"],
        digest=source["digest"],
        fields=private,
        total=len(targets),
        excluded=len(targets) - len(safe),
        condition=bool(design.info["filter"]),
    )


def internal(db, project, record, version, asset, scene):
    # Scope planning reads dictionary and interview history before dossier sources are loaded.
    from . import dossier_sources, dossiers

    r = dossiers._row(db, project, record)
    receipt = dossiers.dossier_receipt.find(db, r)
    if not receipt or receipt["decision"] != "已签收" or dossiers._state(db, record) != "已复核":
        raise ValueError("交接单缺少有效复核或无条件签收")
    info = dossiers._decode(r)
    if (
        r["stage"] != "项目验收"
        or r["scope"] != "client"
        or r["sample"]
        or info["stage"] != "项目验收"
        or info["scope"] != "client"
        or info["sample"]
        or info["blocks"]
    ):
        raise ValueError("只可引用无阻断且不含演练的客户项目验收单")
    data = db.execute(
        "SELECT data FROM mapping_books WHERE project=? AND version=?", (project, version)
    ).fetchone()
    src = customer.version(db, project, asset)
    binds = {
        ("mapping", str(version)): hashlib.sha256(data[0]).hexdigest(),
        ("dictionary", asset): [asset, src["digest"], json.loads(src["summary"])],
    }
    signed = {(i["kind"], i["id"]): i["digest"] for i in info["items"] if not i["blocks"] and not i["sample"]}
    if any(signed.get(k) != dossier_sources.signature(v) for k, v in binds.items()):
        raise ValueError("验收清单未覆盖这版 Mapping 和字典")
    for (kind, key), value in signed.items():
        if kind != "extract":
            continue
        run = db.execute(
            "SELECT * FROM extract_runs WHERE project=? AND id=? AND state='ready'", (project, key)
        ).fetchone()
        if (
            not run
            or dossier_sources.signature([key, run["sha"], run["state"], run["config"], run["summary"], ""])
            != value
        ):
            continue
        cfg = json.loads(run["config"])
        if cfg["version"] == version and cfg["scene"] == scene and not cfg.get("demo"):
            return dict(
                record=record,
                reference=receipt["reference"],
                day=receipt["received"],
                sha=receipt["file_sha"],
                baseline=r["digest"],
                extract=key,
            )
    raise ValueError("验收清单中没有本场景与版本对应的联调通过记录")


def evidence(db, project, body, version, asset, scene):
    from . import interviews, requirements

    record = checked(body.get("record", ""), 40)
    if record:
        return internal(db, project, record, version, asset, scene)
    reference = required(body.get("reference", ""), 100, "请填写原验收文件的内部档案索引")
    day = requirements.due(body.get("day", ""))
    if not day or day > interviews._today():
        raise ValueError("请填写已发生的实际验收日期")
    sha = checked(body.get("sha", ""), 64).lower()
    if not re.fullmatch("[0-9a-f]{64}", sha) or len(set(sha)) < 2:
        raise ValueError("请在本机计算历史验收原件的 SHA-256 摘要")
    existing = db.execute(
        "SELECT 1 FROM dossier_receipts WHERE project=? AND (lower(reference)=lower(?) OR file_sha=?)",
        (project, reference, sha),
    ).fetchone()
    if existing:
        raise ValueError("本项目已登记该回执，请改选项目验收单核对覆盖范围")
    return dict(record="", reference=reference, day=day, sha=sha)
