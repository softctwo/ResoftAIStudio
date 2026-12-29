"""Project-bound targets, verified source catalogue and the meeting agenda."""

from __future__ import annotations
from dataclasses import dataclass
import datetime as dt
import re

from . import meeting_links as links
from . import etl_design, interview_form as form, meta_lineage, source_design, source_rank, volume_limits
from . import meeting_notes as notes, standard_plan, standard_spec, blueprint, mapping_store
from .workbench import checked
from .reconciliation import required

TOPICS = {
    "grain": (
        "记录粒度",
        "以什么为一条记录，哪些键能唯一标识，是否存在一对多或合并口径？",
        "业务粒度|记录粒度|数据粒度|粒度",
    ),
    "scope": (
        "统计范围",
        "包含和排除哪些产品、机构、交易状态或特殊业务？",
        "业务范围|统计范围|纳入范围|报送范围",
    ),
    "period": (
        "取数时点",
        "使用日终快照、发生额还是历史时点？报告日怎样确定？",
        "取数时点|数据时点|业务时点|日期口径",
    ),
    "exceptions": (
        "缺失与例外",
        "空值、异常码、线下补录或人工调整由谁负责，如何复核？",
        "缺失与例外|例外处理|缺失处理|空值处理",
    ),
    "acceptance": (
        "核验方法",
        "哪些样本应命中、哪些应排除，和谁的台账或汇总数交叉核验？",
        "核验方法|验收样例|核对依据|验收依据",
    ),
}


@dataclass
class Context:
    project: str
    version: int
    raw: dict
    design: etl_design.Workbook
    head: dict
    scene: str
    target: dict
    fields: list
    origin: dict
    columns: list
    text: list
    source: dict
    stamp: str
    new: bool
    risk: list
    related: list


def _field(i, n, f, previous=None):
    old = previous or [""] * 15
    return dict(
        id=f[1],
        line=n,
        field=f[2],
        name=f[3],
        type=f[4],
        key=f[5],
        required=f[6],
        domain=f[7],
        rule=old[5],
        aux=any(old[6:12]),
        prior=old[2:13],
        position=i,
    )


def date(value):
    raw = checked(value, 10)
    try:
        if dt.date.fromisoformat(raw).isoformat() == raw:
            return raw
    except ValueError:
        pass
    raise ValueError("请填写有效访谈日期")


def new_table(table):
    if not isinstance(table, dict):
        raise ValueError("请选择目标接口或填写接口字段")
    t = required(table.get("table"), 128, "请填写目标表物理名")
    form.validate_value("目标表", t)
    result = dict(
        table=t,
        label=required(table.get("label"), 120, "请填表中文名"),
        domain=checked(table.get("domain", ""), 50),
        sceneName=required(table.get("sceneName"), 100, "请填写取数场景名称"),
    )
    fields = table.get("fields")
    limit = volume_limits.scene_fields()
    if not isinstance(fields, list) or not 2 <= len(fields) <= limit:
        raise ValueError(f"一次访谈需定义 2 至 {limit} 个目标字段")
    names = set()
    clean = []
    for i, row in enumerate(fields, 1):
        if not isinstance(row, list) or len(row) not in (5, 6):
            raise ValueError(f"目标第 {i} 行需提供物理名、中文名、类型、主键和必填")
        field, label, dtype, key, flag, *domains = [
            required(c, 120, "目标字段各列请补齐") for c in row[:5]
        ] + [checked(v, 300) for v in row[5:]]
        form.validate_value("目标字段", field)
        form.validate_value("数据类型", dtype)
        form.validate_value("主键", key)
        form.validate_value("必填", flag)
        if key == "Y" and flag != "Y":
            raise ValueError(f"主键 {field} 必须设为必填")
        if field.casefold() in names:
            raise ValueError(f"目标字段重复 · {field}")
        names.add(field.casefold())
        clean.append([field, label, dtype.upper(), key, flag, domains[0] if domains else ""])
    if not any(r[3] == "Y" for r in clean):
        raise ValueError("至少选择一个业务主键，复合主键可选择多列")
    result["fields"] = clean
    return result


def add_target(raw, book, table, owner):
    if any(v[1].casefold() == table["table"].casefold() for v in book.tables.values()):
        raise ValueError("目标表已存在，请改用已有场景。需要新增口径时请先在当前工作簿增加场景")
    tid = standard_plan.fresh(set(book.tables), "T", table["table"].casefold())
    sid = standard_plan.fresh(set(book.scenes), "S", [tid, table["sceneName"]])
    tables, fields, scenes, links = [s["rows"] for s in raw["sheets"][:4]]
    tables.append([tid, table["table"], table["label"], table["domain"], owner])
    scenes.append([sid, tid, table["sceneName"], "", owner])
    used = {r[1] for r in fields[1:] if len(r) >= 2}
    for col in table["fields"]:
        ident = standard_plan.fresh(used, "F", [tid, col[0].casefold()])
        fields.append([tid, ident, *col, ""])
        links.append([sid, ident] + [""] * 13)
    return sid


def workspace(db, project):
    version, raw = meta_lineage.load(db, project)
    try:
        book = etl_design.Workbook(raw, version, "2000-01-01")
        scenes = [
            dict(
                id=k,
                name=v[2],
                target=book.tables.get(v[1], ["", ""])[1],
                count=len(book.fields.get(v[1], {})),
                predicate=v[3],
            )
            for k, (_, v) in book.scenes.items()
        ]
        hint = ""
    except ValueError:
        scenes = []
        hint = "请先在 ETL 开发将项目工作簿转换为标准格式并保存"
    return dict(
        version=version,
        scenes=scenes,
        assets=[dict(a) for a in source_design.assets(db, project)],
        topics=[dict(id=k, label=caption, question=q) for k, (caption, q, _) in TOPICS.items()],
        hint=hint,
        operations=[k for k in form.OPS if k != "优先级"],
    )


def source_tables(db, project, body):
    asset = source_design.assets(db, project, required(body.get("asset"), 40))[0]
    search = checked(body.get("q", ""), 80).casefold()
    rows = db.execute(
        """SELECT table_name, max(table_label) AS title,count(*) AS size FROM customer_fields
          WHERE asset=? AND status!='移除' GROUP BY table_name ORDER BY table_name""",
        (asset["id"],),
    )
    found = [dict(table=r[0], name=r[1], size=r[2]) for r in rows if search in (r[0] + " " + r[1]).casefold()]
    return dict(total=len(found), items=found[:150])


def _catalogue(db, project, source):
    if not isinstance(source, dict):
        raise ValueError("请选择来源字典或填写访谈提供的源字段")
    asset = checked(source.get("asset", ""), 40)
    if not asset and not any(source.get(k) for k in ("system", "table", "columns")):
        return {}, [], dict(asset="", system="", table="", columns=[])
    table = required(source.get("table"), 160, "请填写来源表")
    form.validate_value("源表", table)
    if asset:
        src = source_design.assets(db, project, asset)[0]
        cols = source_rank.columns(db, src, table)
        if len(cols) > 4096:
            raise ValueError("请缩小来源表范围")
        return source_design.source_info(src) | dict(table=table), cols, dict(asset=asset, table=table)
    system = required(source.get("system"), 64, "请填写来源系统")
    form.validate_value("源系统", system)
    data = source.get("columns")
    limit = volume_limits.material_cols()
    if not isinstance(data, list) or not 1 <= len(data) <= limit:
        raise ValueError(f"请提供 1 到 {limit} 行访谈源字段，或清空手工来源后仅整理追问")
    cols = []
    cache = set()
    for n, col in enumerate(data, 1):
        if not isinstance(col, list) or len(col) != 5:
            raise ValueError("请按物理名、含义、类型、可空、主键五列登记访谈来源")
        field, name, typ, nullable, pk = [checked(v, 120) for v in col]
        if not field or not typ or nullable not in ("Y", "N", "") or pk not in ("Y", "N", ""):
            raise ValueError(f"访谈来源第 {n} 行 · 请填写源字段和类型，标志用 Y、N 或留空")
        form.validate_value("源字段", field)
        form.validate_value("源类型", typ)
        if field.casefold() in cache:
            raise ValueError(f"访谈来源第 {n} 行 · 字段重复")
        cache.add(field.casefold())
        cols.append(
            dict(
                field=field,
                name=name,
                type=typ,
                nullable=nullable,
                key=pk,
                domain="",
                tableName="",
                line=n,
                change="",
            )
        )
    return (
        dict(id="", version=0, digest=form.digest(data), system=system, table=table),
        cols,
        dict(asset="", system=system, table=table, columns=data),
    )


def build(db, project, inputs, *, require_current=True, preparing=False, preview_book=None, prepared=None):
    if not isinstance(inputs, dict):
        raise ValueError("请填写访谈范围")
    # An internal preview can use the candidate version before the transaction commits it.
    version, raw = preview_book if preview_book is not None else meta_lineage.load(db, project)
    if require_current and (type(inputs.get("version")) is not int or version != inputs["version"]):
        raise ValueError("项目工作簿已有新版，请保留原话并重新研判")
    title = required(inputs.get("title"), 100, "请填写访谈主题")
    owner = required(inputs.get("owner"), 40, "请填写业务确认人")
    people = checked(inputs.get("participants", ""), 180)
    when = date(inputs.get("day"))
    text = inputs.get("text")
    lines = [] if preparing and isinstance(text, str) and not text.strip() else notes.paragraphs(text)
    head = dict(title=title, owner=owner, participants=people, day=when, version=version)
    scene = checked(inputs.get("scene", ""), 96)
    new = not scene
    # A project survey may prepare several existing scenes from the very same
    # validated in-transaction workbook. Never reuse it when adding a target.
    if prepared is not None and (
        not preview_book or new or prepared.version != version or prepared.date != when
    ):
        raise ValueError("请刷新访谈工作簿")
    original = prepared or etl_design.Workbook(raw, version, when)
    if new:
        table = new_table(inputs.get("table"))
        head.update(scene="", table=table)
        scene = add_target(raw, original, table, owner)
    else:
        if scene not in original.scenes:
            raise ValueError("请选择有效的取数场景")
        head.update(scene=scene)
    if len(raw["sheets"]) < 8 or [s["name"] for s in raw["sheets"][:8]] != list(blueprint.LAYOUT):
        raise ValueError("请先保存完整的八页标准映射工作簿")
    book = prepared or etl_design.Workbook(mapping_store._validate(raw), version, when)
    form.collect(book, [scene])
    _, s = book.scenes[scene]
    tid = s[1]
    target = book.tables[tid]
    rows = list(book.fields.get(tid, {}).items())
    limit = volume_limits.scene_fields()
    if not 2 <= len(rows) <= limit:
        raise ValueError(f"访谈范围限 2 至 {limit} 个目标字段")
    old = {v[1]: v for _, v in book.links.get(scene, [])}
    fields = [_field(i, n, f, old.get(ident)) for i, (ident, (n, f)) in enumerate(rows)]
    cols_names = [f["field"].casefold() for f in fields]
    # Questionnaires may be sent before target identities are settled. Real
    # Mapping analysis and draft creation still require one unambiguous column per ID.
    if not preparing and (len(set(cols_names)) != len(fields) or "" in cols_names):
        raise ValueError("请先补齐并去重目标物理字段名")
    origin, columns, source = _catalogue(db, project, inputs.get("source", {}))
    related = []
    aux = inputs.get("related", [])
    if not isinstance(aux, list) or len(aux) > 8 or (aux and not origin):
        raise ValueError("请先登记主表，单场访谈最多补充 8 张关联表")
    seen = {origin.get("table", "").casefold()}
    related_inputs = []
    for item in aux:
        other, fields_other, defs = _catalogue(db, project, item)
        if not other or not fields_other:
            raise ValueError("关联表需选择字典或登记表名与字段")
        if other["table"].casefold() in seen:
            raise ValueError("同一表名只能出现一次，请使用不同库名前缀")
        seen.add(other["table"].casefold())
        if len(fields_other) + sum(len(t["columns"]) for t in related) + len(columns) > 8192:
            raise ValueError("访谈总来源列超过 8192，请按议题拆分")
        related.append(dict(origin=other, columns=[v | dict(name=v["name"][:180]) for v in fields_other]))
        related_inputs.append(defs)
    risk = []
    if not origin:
        risk.append("未指定主来源，仅可确认独立取值或记录待追问字段")
    elif not origin["id"]:
        risk.append("手工来源未与项目客户字典核对，请保留数据负责人确认依据")
    if any(len(c["name"]) > 180 for c in columns):
        columns = [c | {"name": c["name"][:180]} for c in columns]
    result = dict(id=tid, table=target[1], label=target[2], scene=s[2], predicate=s[3])
    text = "\n".join(lines)
    data = head | dict(source=source, text=text)
    stamp = form.digest([project, version, book.digest, origin, source, lines, head])
    if related:
        data["related"] = related_inputs
        stamp = form.digest([stamp, related_inputs, [v["origin"] for v in related]])
    return Context(
        project,
        version,
        raw,
        book,
        head,
        scene,
        result,
        fields,
        origin,
        columns,
        lines,
        data,
        stamp,
        new,
        risk,
        related,
    )


def answer_topics(lines):
    hints = {}
    for key, (_, _, pattern) in TOPICS.items():
        for n, line in enumerate(lines, 1):
            m = re.fullmatch(r"\s*(?:" + pattern + r")\s*[:：]\s*(.{2,300})", line)
            if m:
                if key in hints or notes.UNCERTAIN.search(m[1]):
                    hints[key] = dict(line=0, value="")
                else:
                    hints[key] = dict(line=n, value=m[1])
    where = [
        re.sub(r"^(?:取数过滤|过滤条件|筛选条件)[:：]\s*", "", line)
        for line in lines
        if re.match(r"^(?:取数过滤|过滤条件|筛选条件)[:：]", line)
    ]
    condition = where[0].strip() if len(where) == 1 else ""
    try:
        form.validate_value("过滤条件", condition)
    except ValueError:
        condition = ""
    return hints, condition


def analyze(ctx):
    cols = links.columns(ctx)
    joins = links.analyze(ctx)
    refs = {n for j in joins for n in j["refs"]}
    # Grain alone cannot establish a field source, including on single-table meetings.
    refs.update(
        i
        for i, s in enumerate(ctx.text, 1)
        if re.match(r"^(?:记录粒度|业务粒度|数据粒度|粒度)[:：]", s)
        and not notes.operation(s)[0]
        and not notes.detail(s)
    )
    material = [s if i not in refs else "" for i, s in enumerate(ctx.text, 1)]
    rows, unmatched = notes.read_fields(material, ctx.fields, cols, ctx.origin.get("table", ""))
    hints, condition = answer_topics(ctx.text)
    return dict(
        stamp=ctx.stamp,
        source=ctx.source,
        scene=ctx.scene,
        target=ctx.target,
        origin=ctx.origin,
        columns=cols,
        lines=ctx.text,
        fields=[f | dict(suggestion=a) for f, a in zip(ctx.fields, rows)],
        risk=ctx.risk,
        topics=hints,
        predicate=condition,
        unmatched=[n for n in unmatched if n not in refs],
        **(dict(joins=joins) if joins else {}),
    )


def parse_target(db, body):
    data = standard_spec.from_file(db, body.get("file"))
    if standard_spec.is_pending(data):
        raise ValueError("物理名待定的接口不能作为会议目标，请先补齐英文物理标识")
    return [dict(t, sceneName=t["label"]) for t in data]
