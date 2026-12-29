"""A single primary source per scenario. Suggestions can only fill blank workbook cells."""

from __future__ import annotations

from collections import Counter
import base64
import time
import zlib
from uuid import uuid4

from . import (
    customer,
    interview_form as form,
    interview_merge,
    mapping_excel,
    mapping_store,
    meta_lineage,
    source_rank as rank,
    volume_limits,
)
from .etl_runtime import dump
from .reconciliation import required
from .workbench import checked


def assets(db, project, ident=""):
    if ident:
        src = customer.version(db, project, ident)
        if not customer.current(db, project, src):
            raise ValueError("字典已更新，请重新载入对源工作区")
        return [src]
    return list(
        db.execute(
            """SELECT id,system,version FROM customer_versions v WHERE project=? AND
             version=(SELECT max(version) FROM customer_versions c WHERE c.project=v.project AND c.system_key=v.system_key)
             ORDER BY system""",
            (project,),
        )
    )


def context(db, project, body):
    from . import interviews

    book, raw = interviews._load(db, project)
    if type(body.get("version")) is not int or body["version"] != book.version:
        raise ValueError("工作簿已有更新，请重新载入对源工作区")
    scene = checked(body.get("scene"), 96)
    records = form.collect(book, [scene])
    return book, raw, scene, records, rank.targets(book, records)


def suggest(db, project, body):
    book, _, scene, _, rows = context(db, project, body)
    selected = assets(db, project, checked(body.get("asset", ""), 40))
    offset = body.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("请选择有效页码")
    return rank.table_candidates(
        db, selected, rows, checked(body.get("q", ""), 100), limit=60, offset=offset
    ) | dict(scene=scene, version=book.version)


def source_info(src):
    return {k: src[k] for k in ("id", "system", "version", "digest")}


def compare(db, project, body):
    book, raw, scene, records, rows = context(db, project, body)
    src = assets(db, project, required(body.get("asset"), 40, "请选择来源字典"))[0]
    table = required(body.get("table"), 196, "请选择物理源表")
    cols = rank.columns(db, src, table)
    primary = rank.compare(book, rows, src, table, cols)
    identity = form.digest([project, book.version, book.digest, scene, src["id"], src["digest"], table])
    match = dict(
        version=book.version,
        scene=scene,
        source=source_info(src),
        table=table,
        primary=primary,
        token=identity,
        rows=rows,
        columns=cols,
        safe=sum(r["safe"] for r in rows),
        locked=sum(bool(r["locked"]) for r in rows),
    )
    return match, book, raw, records, src


def selections(match, book, src, body, allow_empty=False):
    options = body.get("choices", [])
    limit = volume_limits.scene_fields()
    if not isinstance(options, list) or (not options and not allow_empty):
        raise ValueError("请选择本场景至少一项来源")
    if len(options) > limit:
        raise ValueError(f"一次最多选择 {limit} 项来源")
    rows = {t["id"]: t for t in match["rows"]}
    columns = {c["field"]: c for c in match["columns"]}
    selections = {}
    usage = Counter()
    for data in options:
        if not isinstance(data, dict):
            raise ValueError("请选择有效对源行")
        key = checked(data.get("id"), 30)
        field = checked(data.get("field"), 64)
        direct = data.get("direct", False)
        target, c = rows.get(key), columns.get(field)
        if not target or not c or key in selections or type(direct) is not bool or target["locked"]:
            raise ValueError("目标已锁定、来源不属于本表或存在重复选择，请刷新")
        option = rank.review(book, target, src, match["table"], c)
        if option["block"]:
            raise ValueError(option["block"])
        if direct and not option["direct"]:
            raise ValueError("此项不满足直取条件，请保留原值或单独补充加工逻辑")
        alerts = list(option["alerts"])
        if not match["primary"]:
            alerts.append("已有其他源表，请核实关联方式")
        if target["total"] > 1:
            alerts.append("存在多个来源候选")
        if not direct and not target["rule"]:
            alerts.append("待补加工逻辑")
        if target["rule"]:
            alerts.append("沿用 " + target["rule"][:60])
        usage[field] += 1
        selections[key] = dict(
            id=key,
            line=target["line"],
            field=field,
            sourceLine=c["line"],
            sourceName=c["name"],
            sourceType=c["type"],
            target=target["field"],
            direct=direct,
            reason=option["reason"],
            alerts=alerts,
            manual=not target["safe"] or field != target["recommended"],
        )
    for s in selections.values():
        if usage[s["field"]] > 1 or any(
            x["origin"] == s["field"]
            and x["id"] != s["id"]
            and x["table"].casefold() == match["table"].casefold()
            for x in rows.values()
        ):
            s["alerts"].append("一源多用")
            s["manual"] = True
    return selections


def report(match, selections):
    src = match["source"]
    scope = [
        ["项目内部核对", "内容"],
        ["工作簿版本", str(match["version"])],
        ["取数场景", match["scene"]],
        ["源系统", src["system"]],
        ["字典版本", str(src["version"])],
        ["物理源表", match["table"]],
        ["字典 SHA-256", src["digest"]],
        ["已选来源", str(len(selections))],
        ["适用范围", "仅供内部核对。未归档版本不改变项目工作簿。"],
    ]
    rows = [
        [
            "映射行",
            "目标字段",
            "中文名",
            "目标类型",
            "主键",
            "必填",
            "状态",
            "原系统",
            "原表",
            "原字段",
            "原加工",
            "选择字段",
            "来源中文名",
            "源类型",
            "字典行",
            "建议依据",
            "关注项",
            "拟补加工",
        ]
    ]
    candidates = [
        [
            "映射行",
            "目标字段",
            "序号",
            "源字段",
            "中文名",
            "源类型",
            "主键",
            "可空",
            "字典行",
            "候选依据",
            "关注项",
            "限制",
        ]
    ]
    cols = {c["field"]: c for c in match["columns"]}
    for r in match["rows"]:
        picked = selections.get(r["id"], {})
        status = r["locked"] or ("已勾选" if picked else "待选择" if r["ranked"] else "未匹配")
        text = (
            [r[k] for k in ("line", "field", "name", "type", "key", "required")]
            + [status]
            + [r[k] for k in ("system", "table", "origin", "rule")]
        )
        rows.append(
            text
            + [picked.get(k, "") for k in ("field", "sourceName", "sourceType", "sourceLine", "reason")]
            + ["；".join(picked.get("alerts", [])), "直取" if picked.get("direct") else ""]
        )
        for i, s in enumerate(r["ranked"], 1):
            c = cols[s["field"]]
            candidates.append(
                [r["line"], r["field"], i]
                + [c[k] for k in ("field", "name", "type", "key", "nullable", "line")]
                + [s["reason"], "；".join(s["alerts"]), s["block"]]
            )
    data = mapping_excel.write_workbook(
        [
            dict(name=name, headerRow=1, freeze=freeze, rows=[[str(x) for x in row] for row in items])
            for name, freeze, items in (
                ("核对范围", "B2", scope),
                ("逐字段选择", "D2", rows),
                ("来源候选", "C2", candidates),
            )
        ]
    )
    return dict(encoded=base64.b64encode(data).decode())


def merge(db, project, body, match, book, raw, records, src, picks, save):
    from . import interviews, etl_design

    updates = {}
    hints = {}
    columns = {c["field"]: c for c in match["columns"]}
    by_source = {}
    for ident, pick in picks.items():
        record = records[ident]
        field = pick["field"]
        col = columns[field]
        source = [src["system"], match["table"], field, col["type"]]
        updates[ident] = {i: v for i, v in enumerate(source) if not record.values[i] and v}
        if pick["direct"]:
            updates[ident][4] = "直取"
        if not updates[ident]:
            raise ValueError("映射已有来源定义，请勿重复选择")
        by_source[tuple(x.casefold() for x in source[:3])] = col
        hints[ident] = (
            f"{src['system']} V{src['version']} 第 {col['line']} 行 · {match['table']}.{field} · {pick['reason']}"
        )
    scene = match["scene"]
    plan = interview_merge.Plan(book, book, records, [scene], updates, hints)
    for row in plan.rows:
        if row["id"] not in plan.changes:
            raise ValueError(f"映射第 {row['row']} 行 · {row['reason']}")
    summary = plan.merge(raw, list(picks))
    # Only fill client-catalogue labels and nullability if the local cell is blank.
    # Existing labels, ODS aliases, extra tabs and annotations always take precedence.
    for row in raw["sheets"][4]["rows"][1:]:
        src_key = tuple(v.strip().casefold() for v in row[:3])
        if src_key not in by_source:
            continue
        col = by_source[src_key]
        for index, k in [(3, "name"), (5, "tableName"), (8, "nullable")]:
            if col[k] and (len(row) <= index or not row[index].strip()):
                interview_merge._put(row, index, col[k])
                summary["cells"] += 1
    verified = mapping_store._validate(raw)
    updated = etl_design.Workbook(verified, book.version + 1, book.date)
    meta_lineage.attach(db, project, book)
    meta_lineage.attach(db, project, updated)
    before = book.scene(scene)
    after = updated.scene(scene)
    review = list(picks.values())
    impact = dict(
        **summary,
        manual=sum(s["manual"] for s in review),
        direct=sum(s["direct"] for s in review),
        beforeInfo=before.info,
        afterInfo=after.info,
        next=[
            {k: act[k] for k in ("message", "suggestion", "rowNo", "sheet", "severity")}
            for act in after.issues[:40]
        ],
    )
    stamp = form.digest([match["token"], review, plan.rows, impact, updated.meta_tag])
    if not save:
        return dict(stamp=stamp, impact=impact, selections=review, changes=plan.rows)
    if body.get("confirmed") is not True or stamp != body.get("stamp"):
        raise ValueError("预检范围或勾选已有变化，请重新确认影响")
    if (impact["manual"] or summary["regressions"]) and body.get("confirmedRisk") is not True:
        raise ValueError("请单独确认人工选择和联调影响")
    actor = interviews._actor(body)
    note = required(body.get("note"), 500, "请填写来源选择与确认依据")
    entry = uuid4().hex
    title = f"智能对源 · {src['system']} V{src['version']} · {match['table']}"[:115]
    result = mapping_store.save_in(
        db, project, raw, book.version, f"{title} · {len(picks)} 行 · {actor}"[:160], author=actor
    )
    version = result["versions"][0]["version"]
    snapshot = dict(
        source=source_info(src),
        items=plan.rows,
        selection=review,
        scene=scene,
        table=match["table"],
        impact=impact,
    )
    snapshot["from"] = book.version
    db.execute(
        "INSERT INTO interview_changes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            entry,
            project,
            None,
            src["id"],
            title,
            version,
            int(time.time()),
            actor,
            note,
            zlib.compress(dump(snapshot).encode(), 4),
            dump(summary),
        ),
    )
    return dict(id=entry, version=version, impact=impact)


OPS = {
    "sourceDraft",
    "sourceResume",
    "sourceTables",
    "sourceFields",
    "sourceAdvice",
    "sourceImpact",
    "sourceReport",
    "sourceApply",
    "sourceCheck",
}


def handle(db, project, op, body):
    from . import source_drafts

    if op == "sourceTables":
        return suggest(db, project, body)
    match, book, raw, records, src = compare(db, project, body)
    if op == "sourceFields":
        return match | dict(drafts=source_drafts.recent(db, project, match, src))
    if body.get("token") != match["token"]:
        raise ValueError("工作簿或字典与当前候选不一致，请重新选择")
    if op == "sourceResume":
        return source_drafts.resume(db, project, match, src, book, records, body)
    if op == "sourceAdvice":
        from . import source_advice

        # Do not hold a database transaction while a local model is running.
        db.rollback()
        return source_advice.propose(book, match, src, body)
    if op == "sourceCheck":
        ident = checked(body.get("target"), 32)
        field = checked(body.get("field"), 64)
        target = next((t for t in match["rows"] if t["id"] == ident), None)
        col = next((c for c in match["columns"] if c["field"] == field), None)
        if not target or not col or target["locked"]:
            raise ValueError("请选择当前源表字段及未锁定的目标")
        return rank.review(book, target, src, match["table"], col)
    picks = selections(match, book, src, body, op == "sourceReport")
    if op == "sourceDraft":
        return source_drafts.save(db, project, match, src, book, records, picks, body)
    if op == "sourceReport":
        return report(match, picks)
    if op not in ("sourceApply", "sourceImpact"):
        raise ValueError("未知对源操作")
    return merge(db, project, body, match, book, raw, records, src, picks, op == "sourceApply")
