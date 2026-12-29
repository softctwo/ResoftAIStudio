"""Preparation inventory. Similar labels are discussion topics, not shared answers."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from . import (
    blueprint,
    brief_questions as questions,
    briefings,
    etl_design,
    interview_form as form,
    meeting_context,
    meta_lineage,
    mapping_store,
    standard_spec as spec,
    volume_limits,
)

DEFINITION = "目标定义不同"
SOURCE = "来源不同"
RULE = "加工配置不同"
LABEL = "物理名相同但含义待核"
FIELD = "先核定物理名"
GAP = "来源未明确"
SYSTEM = "源系统待核"
TYPE = "源类型待核"
LOGIC = "加工逻辑待核"
MANUAL = "台账与调整"
MONEY = "金额与精度"
KEY = "业务键"
MULTI = "可同场核对"
FLAGGED = (DEFINITION, SOURCE, RULE)
FIRST = {FIELD, GAP, MANUAL, KEY, SYSTEM, LABEL}
# These are reasons to ask separate questions, not production defect verdicts.
GUIDE = {
    DEFINITION: "同名字段的类型、主键、必填或值域有差别。逐场景核对产品定义和生效版本，记下允许不同的依据。",
    SOURCE: "来源并不相同。请说明按机构、产品或系统切换的条件，逐个核对业务键和取数时点。",
    RULE: "加工、默认值、码表或关联有差别。请用相同业务例子分别给出各场景的预期结果。",
    FIELD: "先按字段 ID 核对目标物理名和列序。未核定的目标不能沿用其他字段的口径。",
    LABEL: "物理名相同，中文名不一致。请先确认是否同一业务概念，分别核实取值范围。",
    MANUAL: "核对系统原值和线下依据。区分手工台账缺口与已有数据的调整，登记审批、维护与复核责任。",
    GAP: "尚未确定所需来源。请确认系统、物理表和字段，明确是否需要专用台账或补录。",
    SYSTEM: "核对源系统和客户字典版本，防止把同名表作为同一来源。",
    TYPE: "确认来源类型、长度、精度、单位及可空性，索取当前数据字典。",
    LOGIC: "分别确认加工步骤、空值和例外，给出业务预期。",
    KEY: "分别核查业务粒度、联合键顺序、前导零、重复及缺失处理。",
    MONEY: "核对单位、汇率、精度、舍入时点和正负号，提供独立复算样例。",
}
DEFAULT = "逐场景确认业务含义、来源和空值处理。请给出一个正常例子和一个边界例子。"


@dataclass
class Inventory:
    project: str
    version: int
    raw: dict
    book: etl_design.Workbook
    scenes: dict
    topics: dict
    fields: dict
    stamp: str
    stats: dict


def progress(db, project, packets=None):
    """Keep answers out of the survey. The internal review can collect the same verified revisions."""
    active = defaultdict(list)
    for row in db.execute(
        """SELECT * FROM brief_versions b WHERE project=? AND NOT EXISTS (
            SELECT 1 FROM brief_versions x WHERE x.project=b.project AND x.brief=b.brief AND x.revision>b.revision)
            ORDER BY rowid DESC""",
        (project,),
    ):
        p = briefings.read(row)
        scene = p["source"].get("scene")
        if not scene:
            continue  # A new, unsaved target has no stable identity in this workbook.
        if packets is not None:
            packets.append((row, p))
        active[scene].append(
            dict(
                id=row["id"],
                kind="brief",
                table=row["tab"],
                version=row["version"],
                date=row["day"],
                revision=row["revision"],
                state=("已转访谈" if row["meeting"] else row["kind"]),
                total=row["total"],
                resolved=row["resolved"],
                updated=row["created"],
            )
        )
    for row in db.execute(
        """SELECT id,scene,base,version,tab,revision,state,created,day FROM meeting_revisions m
            WHERE project=? AND NOT EXISTS (SELECT 1 FROM meeting_revisions n
            WHERE n.project=m.project AND n.series=m.series AND n.revision>m.revision)
            ORDER BY rowid DESC""",
        (project,),
    ):
        active[row["scene"]].append(
            dict(
                id=row["id"],
                kind="meeting",
                table=row["tab"],
                version=row["version"] or row["base"],
                date=row["day"],
                revision=row["revision"],
                state=row["state"],
                updated=row["created"],
            )
        )
    return active


def check_scene(book, sid, row):
    try:
        if len(sid) > 96:
            return "场景编号超过 96 字，请在工作簿中缩短"
        form.collect(book, [sid])
        limit = volume_limits.scene_fields()
        if not 2 <= len(book.fields.get(row[1], {})) <= limit:
            return f"访谈范围限 2 至 {limit} 个目标字段"
    except ValueError as e:
        return str(e)
    return ""


def scene_info(book, sid, n, s, prior):
    table = book.tables.get(s[1], [""] * 5)
    error = check_scene(book, sid, s)

    def current(r):
        return r["version"] == book.version and r["table"] == table[1]

    ordered = sorted(prior, key=lambda x: (current(x), x["updated"], x["kind"] == "meeting"), reverse=True)
    first = ordered[0] if ordered else None
    state = (
        "检查工作簿"
        if error
        else "未安排"
        if not first
        else "旧版待核"
        if not current(first)
        else "已有访谈"
        if first["kind"] == "meeting"
        else "已有提纲"
    )
    return dict(
        id=sid,
        line=n,
        target=s[1],
        table=table[1],
        name=table[2],
        theme=table[3],
        scene=s[2],
        owner=s[4] or table[4],
        state=state,
        error=error,
        total=len(book.fields.get(s[1], {})),
        prior=first,
        records=len(ordered),
        defects=0,
        gaps=0,
        unknown=0,
        manual=0,
        shared=0,
        contrasts=0,
        urgent=0,
    )


def entry(sid, field, defect, line, old, w):
    flags = []
    source = old[2:5]
    rule = old[5]
    independent = form.independent(rule)
    src = form.source_key(old)
    if defect:
        flags.append(FIELD)
    if field["key"] == "Y":
        flags.append(KEY)
    if questions.MANUAL.search(field["name"] + " " + rule):
        flags.append(MANUAL)
    if questions.MONEY.search(field["name"]):
        flags.append(MONEY)
    if not independent:
        if not all(source[1:]):
            flags.append(GAP)
        else:
            if not source[0]:
                flags.append(SYSTEM)
            if src not in w.sources or not w.sources[src][4]:
                flags.append(TYPE)
    if not rule:
        flags.append(LOGIC)
    if not field["type"] or not field["required"]:
        flags.append("目标定义待补")
    if field["required"] == "C":
        flags.append("条件必填")
    if field["domain"] or questions.CODE.search(field["name"]):
        flags.append("值域")
    if questions.DATE.search(field["name"]):
        flags.append("时点")
    # Preserve specific identifiers and raw signatures on the server. Neither
    # interview notes nor actual default values appear in the portfolio response.
    return dict(
        scene=sid,
        id=field["id"],
        line=field["line"],
        mapping=line,
        field=field["field"],
        name=field["name"],
        dtype=field["type"],
        required=field["required"],
        key=field["key"],
        domain=field["domain"],
        source=source,
        rule=rule,
        defaulted=bool(old[6]),
        flags=flags,
        defect=defect,
        domainRef=old[7],
        link=old[8:12],
        _config=tuple(old[5:12]),
        _src=src if not independent and all(src) else None,
    )


def group(records, identity, names):
    r = records[0]
    flags = []
    if len(records) > 1:
        if len({(v["dtype"], v["key"], v["required"], v["domain"]) for v in records}) > 1:
            flags.append(DEFINITION)
        if len({v["_src"] for v in records if v["_src"]}) > 1:
            flags.append(SOURCE)
        if len({v["_config"] for v in records}) > 1:
            flags.append(RULE)
    if r["field"] and len(names[r["field"].casefold()]) > 1:
        flags.append(LABEL)
    for v in records:
        for f in v["flags"]:
            if f not in flags:
                flags.append(f)
    if len(records) > 1:
        flags.append(MULTI)
    changes = any(f in FLAGGED for f in flags)
    role = (
        questions.OPERATIONS
        if MANUAL in flags
        else questions.SOURCE
        if FIELD in flags or SOURCE in flags or GAP in flags
        else questions.BUSINESS
        if any(f in flags for f in (MONEY, "时点", "值域", DEFINITION))
        else questions.SOURCE
    )
    return dict(
        id=spec.digest(identity)[:24],
        field=r["field"],
        name=r["name"] or r["id"],
        count=len(records),
        flags=flags,
        distinct=changes,
        role=role,
        first=bool(changes or FIRST.intersection(flags)),
        question=next((GUIDE[f] for f in GUIDE if f in flags), DEFAULT),
    )


def survey(db, project, day="2000-01-01", *, packets=None):
    version, raw = meta_lineage.load(db, project)
    if not version:
        raise ValueError("请先在 ETL 开发保存 IT-Mapping 工作簿")
    if [s["name"] for s in raw["sheets"][:8]] != list(blueprint.LAYOUT):
        raise ValueError("请先保存完整的八页标准映射工作簿")
    book = etl_design.Workbook(mapping_store._validate(raw), version, day)
    prior = progress(db, project, packets)
    names = defaultdict(set)
    members = defaultdict(list)
    scenes = {}
    for sid, (line, s) in book.scenes.items():
        scene = scene_info(book, sid, line, s, prior.get(sid, []))
        scenes[sid] = scene
        if scene["error"]:
            continue
        links = {r[1]: (n, r) for n, r in book.links.get(sid, [])}
        target = [meeting_context._field(i, n, f) for i, (n, f) in enumerate(book.fields[s[1]].values())]
        invalid = questions.target_defects(target)
        for f in target:
            n, old = links.get(f["id"], (0, [""] * 15))
            defect = invalid.get(f["id"], "")
            item = entry(sid, f, defect, n, old, book)
            physical = f["field"].casefold()
            label = f["name"]
            if physical and label and not defect:
                identity = ("同名", physical, label)
                names[physical].add(label)
            else:
                identity = ("逐项", sid, f["id"])
            members[identity].append(item)
    topics = {}
    fields = {}
    for identity, values in members.items():
        t = group(values, identity, names)
        tid = t["id"]
        topics[tid] = t
        fields[tid] = values
        for r in values:
            h = scenes[r["scene"]]
            flags = r["flags"]
            h["defects"] += bool(r["defect"])
            h["gaps"] += GAP in flags
            h["unknown"] += TYPE in flags or SYSTEM in flags
            h["manual"] += MANUAL in flags
            h["shared"] += t["count"] > 1
            h["contrasts"] += t["distinct"]
            h["urgent"] += t["distinct"] or LABEL in t["flags"] or bool(FIRST.intersection(flags))
    stats = dict(
        scenes=len(scenes),
        tables=len({r["target"] for r in scenes.values()}),
        fields=sum(len(v) for v in fields.values()),
        topics=len(topics),
        shared=sum(t["count"] > 1 for t in topics.values()),
        joint=sum(t["count"] for t in topics.values() if t["count"] > 1),
        contrasts=sum(t["distinct"] for t in topics.values()),
        different=dict(Counter(f for t in topics.values() for f in t["flags"] if f in FLAGGED)),
        available=sum(s["state"] == "未安排" for s in scenes.values()),
        skipped=sum(bool(s["error"]) for s in scenes.values()),
        invalid=len(book.issues),
        **{k: sum(r[k] for r in scenes.values()) for k in ("defects", "gaps", "manual", "urgent", "unknown")},
    )
    stamp = spec.digest([project, version, book.digest, prior, stats])
    return Inventory(project, version, raw, book, scenes, topics, fields, stamp, stats)
