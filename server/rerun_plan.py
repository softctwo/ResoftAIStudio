"""Plan same-period reruns from frozen project evidence. Never accept a rule or a path from the queue."""

from __future__ import annotations
import hashlib
import json

from . import materials, operations, etl_design, extracts
from .workbench import checked

LABELS = {
    "extract": "源表联调",
    "test": "数据测试",
    "compliance": "合规校验",
    "cross": "跨表勾稽",
    "batch": "报送比对",
}
LIMIT = 48


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def results(kind, row):
    s = json.loads(row["summary"])
    if kind == "batch":
        risks = s["diff"] + s["groupDiff"] + s["failures"]
        return dict(
            rows=s["total"],
            risks=risks,
            gap=bool(s["changes"].get("已移除")),
            measure=f"明细或分组差异 {s['diff']} · 汇总差异 {s['groupDiff']} · 规则违规 {s['failures']}",
            caution=json.loads(row["config"])["sameSource"],
        )
    coverage = s.get("comparison" if kind == "extract" else "coverage", {})
    return dict(
        rows=s["rows"],
        risks=s["issues"],
        gap=bool(coverage.get("priorRows") and not coverage["covered"])
        or bool(coverage and kind == "extract" and not coverage["covered"]),
        measure=f"异常 {s['issues']} 项" + (f" · 未完整覆盖 {s['unchecked']}" if s.get("unchecked") else ""),
        caution=bool(s.get("unchecked")),
    )


def _item(kind, r):
    c = json.loads(r["config"])

    def source(role, spec, locked=False):
        return dict(role=role, source=spec, locked=locked)

    if kind == "extract":
        inputs = [source(a["key"], a["source"]) for a in c["bindings"]]
        title = c["scene"] + " · " + c["name"]
        date = c["date"]
        scope = f"{c['target']} · 工作簿 V{c['version']}"
        family, revision, demo = c["family"], c["round"], c["demo"]
    elif kind == "batch":
        inputs = [source("本次", c["left"]), source("基准", c["right"], True)]
        title, date = c["name"], c["date"]
        scope = (
            c["scheme"]
            + " · "
            + ("逐笔" if c["mode"] == "detail" else "汇总")
            + " · 容差 "
            + c["tolerance" if c["mode"] == "detail" else "groupTolerance"]
            + " 元"
        )
        family, revision, demo = r["family"], r["revision"], bool(r["demo"])
    else:
        p = c["plan"]
        kind = p["kind"]
        title, date = (
            p["name"],
            p.get("date", "") or c.get("book", {}).get("day", "") or p.get("population", {}).get("asOf", ""),
        )
        scope = f"{len(p['rules'])} 条规则" + (" · " + p["scope"] if p["scope"] else "")
        if p.get("population"):
            scope += " · " + ("整份范围锁定" if p["population"]["mode"] == "strict" else "锁定范围取数")
        inputs = (
            [source(a, x["source"]) for a, x in c["inputs"].items()]
            if kind == "cross"
            else [source("待测", c["source"])]
        )
        family, revision, demo = r["family"], r["revision"], c["demo"]
    return dict(
        id=r["id"],
        family=family,
        revision=revision,
        kind=kind,
        created=r["created"],
        name=title,
        scope=scope,
        date=date,
        inputs=inputs,
        previous=results(kind, r),
        demo=bool(demo),
        fingerprint=digest([c, r["sha"]]),
    )


def _rows(db, project, selection=None):
    # A failed attempt is not a new baseline. A newer attempt still running hides the old one.
    for table, kind, family in (
        ("extract_runs", "extract", "json_extract(config,'$.family')"),
        ("quality_runs", "quality", "family"),
        ("batch_runs", "batch", "family"),
    ):
        extra = " AND id IN (" + ",".join("?" for _ in selection) + ")" if selection else ""
        for r in db.execute(
            f"""SELECT * FROM {table} WHERE rowid IN (
            SELECT MAX(rowid) FROM {table} WHERE project=? AND state NOT IN ('cancelled','failed')
            GROUP BY {family}) AND state IN ('ready','blocked') {extra} ORDER BY rowid DESC""",
            (project, *(selection or ())),
        ):
            if kind == "batch" and {"grid", "wire"}.intersection(json.loads(r["config"])):
                # Matrix scope, labels and header declarations require an explicit side-by-side review.
                continue
            yield kind, r


def docs(db, project):
    return [
        dict(r)
        for r in db.execute(
            """SELECT m.id,m.name,m.sha,m.size,m.created,
         json_extract(m.meta,'$.format') format,
         COALESCE(json_extract(e.config,'$.family'),'') upstream FROM materials m LEFT JOIN extract_runs e
         ON e.project=m.project AND e.output=m.id AND e.id=json_extract(m.meta,'$.extractId')
         WHERE m.project=? ORDER BY m.created DESC,m.rowid DESC""",
            (project,),
        )
    ]


def catalog(db, project):
    operations._require_project(db, project)
    items = [_item(k, r) for k, r in _rows(db, project)]
    return dict(items=items, materials=docs(db, project), limit=LIMIT)


def _order(steps):
    pending = {s["id"]: s for s in steps}
    ordered = []
    while pending:
        for key, step in list(pending.items()):
            if not any(a["producer"] in pending for a in step["inputs"]):
                ordered.append(pending.pop(key))
                break
        else:
            raise ValueError("所选联调存在循环依赖，请分轮处理")
    return ordered


def plan(db, project, body):
    operations._require_project(db, project)
    ids = body.get("parents")
    if not isinstance(ids, list) or not 1 <= len(ids) <= LIMIT:
        raise ValueError(f"每组请选择 1 至 {LIMIT} 项检查")
    selected = {checked(s, 40) for s in ids}
    if len(selected) != len(ids):
        raise ValueError("请勿重复加入相同的检查")
    raw = body.get("changes")
    if not isinstance(raw, dict):
        raise ValueError("请绑定本轮更换的材料")
    changes = {checked(k, 40): checked(v, 40) for k, v in raw.items()}
    if not changes:
        raise ValueError("请至少更换一份修正材料")
    rows = {r["id"]: (kind, r) for kind, r in _rows(db, project, selected)}
    if set(rows) != selected:
        raise ValueError("有检查已出现新一轮、正在执行或不属于本项目，请刷新范围后重选")
    steps = [_item(*rows[key]) for key in ids]
    if len({s["demo"] for s in steps}) != 1:
        raise ValueError("合成演练与项目检查须分别复测")
    if len({s["date"] for s in steps if s["date"]}) > 1:
        raise ValueError("报告日期不同，请分日期组织复测")
    local = {x["id"]: x for x in docs(db, project)}
    producers = {s["family"]: s["id"] for s in steps if s["kind"] == "extract"}
    referenced = {}
    used = set()
    demo = steps[0]["demo"]
    for step in steps:
        impacted = False
        for a in step["inputs"]:
            ref = a["source"]["id"]
            if ref not in local:
                raise ValueError("项目缺少上轮引用的材料")
            old = referenced[ref] = local[ref]
            a.update(producer="", replacement="")
            if materials.is_exercise(db, project, old["sha"]) != demo:
                raise ValueError("原检查混用了演练与其他材料，请单独复核")
            if a["locked"]:
                continue
            if old["upstream"] in producers:
                a["producer"] = producers[old["upstream"]]
                impacted = True
            elif ref in changes:
                dest = changes[ref]
                if dest not in local:
                    raise ValueError("修正材料不在当前项目")
                new = referenced[dest] = local[dest]
                if old["sha"] == new["sha"]:
                    raise ValueError("修正前后文件内容一致，请重新选择")
                if new["format"] != old["format"]:
                    raise ValueError("修正材料须沿用上轮文件格式")
                if materials.is_exercise(db, project, new["sha"]) != demo:
                    raise ValueError("不可混用合成演练与项目材料")
                a["replacement"] = dest
                used.add(ref)
                impacted = True
        if not impacted:
            raise ValueError(f"「{step['name']}」没有输入变化，请绑定修正材料或移除此项")
        if step["kind"] == "batch":
            left, right = step["inputs"]
            if (
                left["replacement"]
                and referenced[left["replacement"]]["sha"] == referenced[right["source"]["id"]]["sha"]
                and left["source"]["sheet"] == right["source"]["sheet"]
            ):
                raise ValueError("复测不能以基准文件本身作为修正结果，请提供独立来源")
    if set(changes) != used:
        raise ValueError("请勿更换基准、自动传递的联调结果或不在范围内的材料")
    content = dict(steps=_order(steps), materials=referenced, project=project, demo=demo)
    return content | dict(digest=digest(content))


def check(service, project, body):
    with service.db() as db:
        db.execute("BEGIN")
        view = plan(db, project, body)
        files = {i: materials.get(db, project, i) for i in view["materials"]}
        configs = {
            s["id"]: json.loads(extracts._get(db, project, s["id"])["config"])
            for s in view["steps"]
            if s["kind"] == "extract"
        }
    inspected = {}

    def headers(spec):
        key = digest(spec)
        if key not in inspected:
            with materials.table(service, project, files[spec["id"]], spec) as (cols, rows):
                next(rows)
                inspected[key] = set(cols)
        return inspected[key]

    for step in view["steps"]:
        if step["kind"] == "extract":
            cfg = configs[step["id"]]
            book = etl_design.Workbook.load(service, project, cfg)
            if book.digest != cfg["digest"] or book.metadata != cfg.get("metadata", []):
                raise ValueError("工作簿或客户字典已变化，请在源表联调中重新确认后再组织复测")
            if extracts._sql(book.scene(cfg["scene"]).require()) != cfg["sql"]:
                raise ValueError("编译结果有变化，请重新确认取数口径")
        for a in step["inputs"]:
            original = a["source"]
            before = headers(original)
            if a["replacement"]:
                after = headers(original | dict(id=a["replacement"]))
                if before != after:
                    raise ValueError(
                        f"「{step['name']}」修正材料列定义发生变化，缺少 {len(before - after)} 列，新增 {len(after - before)} 列。请检查表头与分隔符"
                    )
    return view
