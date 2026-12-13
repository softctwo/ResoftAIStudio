"""Continue an issued questionnaire only when its two versioned scopes still agree.

The original recipient sees the same questions. The new revision binds analysis to
the latest workbook. A normal single-outline realignment still rotates its tag.
"""

from __future__ import annotations
from collections import defaultdict
from copy import copy
from uuid import uuid4

from . import (
    blueprint,
    brief_alignment,
    brief_examples,
    brief_inventory,
    brief_names,
    brief_progress,
    brief_questions,
    brief_survey,
    briefings,
    etl_design,
    mapping_store,
    meeting_context,
    meta_lineage,
    standard_spec as spec,
    standards,
)
from .reconciliation import required

PAGE = 100
ACTIVE = """
    FROM brief_versions b WHERE project=:project AND version>0 AND version<:current AND meeting=''
    AND NOT EXISTS (SELECT 1 FROM brief_versions n WHERE n.project=b.project
        AND n.brief=b.brief AND n.revision>b.revision)
"""


def index(db, project, version):
    rows = db.execute(
        f"""SELECT version, {brief_progress.DEMO} demo, count(*) AS total,
        sum(answered) AS answered {ACTIVE} GROUP BY version,demo ORDER BY demo,version DESC""",
        dict(project=project, current=version),
    )
    return dict(current=version, groups=[dict(r) for r in rows])


def grouped(sheet, key):
    by = defaultdict(list)
    for _, r in etl_design._values(sheet):
        by[key(r)].append(r)
    return {k: spec.digest(rows) for k, rows in by.items()}


class Edition:
    def __init__(self, raw, book):
        self.raw, self.book = raw, book
        sheets = raw["sheets"]
        if [s["name"] for s in sheets[:8]] != list(blueprint.LAYOUT):
            raise ValueError("需要两版八页标准工作簿，请逐份核实")
        self.sources = grouped(sheets[4], lambda r: r[1].casefold())
        self.codes = grouped(sheets[5], lambda r: r[0])
        self.issues = grouped(sheets[6], lambda r: r[1].casefold())
        self.attachments = {s["name"]: spec.digest(s) for s in sheets[8:]}
        self.headers = spec.digest([s["rows"][:1] for s in sheets[:7]])
        self.bad_sources = {k[1] for i, k in book.invalid if i == 4}
        self.all_sources = spec.digest(self.sources)

    def scope(self, source):
        """Only compare row coordinates displayed on cards. Check full named source tables, not just selected columns."""
        sid = source["scene"]
        book = self.book
        if sid not in book.scenes or book.scenes[sid][1][1] not in book.tables:
            raise ValueError("找不到原取数场景或目标表")
        scene = book.scenes[sid][1]
        tid = scene[1]
        table = book.tables[tid]
        fields = book.fields.get(tid, {})
        links = [r for _, r in book.links.get(sid, [])]
        names = {v.casefold() for r in links for v in (r[3], r[8]) if v}
        names.update(
            x["table"].casefold() for x in [source["source"], *source.get("related", [])] if x.get("table")
        )
        codes = {r[7] for r in links if r[7]}
        codes.update(r[7] for _, r in fields.values() if r[7])
        files = {r[13] for r in links if r[13]}
        tasks = {"", table[1].casefold(), table[2].casefold(), tid.casefold(), sid.casefold()}
        ambiguous = bool(scene[3] and not names) or any(r[4] and not r[3] for r in links)
        data = {
            "工作表表头": self.headers,
            "目标表定义": table,
            "场景或筛选": scene,
            "目标字段或行号": list(fields.values()),
            "字段映射": links,
            "源表定义": self.all_sources if ambiguous else {n: self.sources.get(n) for n in names},
            "码值转换": {k: self.codes.get(k) for k in codes},
            "访谈问题": {n: self.issues.get(n) for n in tasks},
            "原始附表": {n: self.attachments.get(n) for n in files},
        }
        if self.bad_sources.intersection(names) or any((5, (k,)) in book.invalid for k in codes):
            raise ValueError("引用源表或码表有重复标识")
        return data

    def context(self, db, project, source):
        # Each interview retains its date. Only the date is specific to this call.
        prepared = copy(self.book)
        prepared.date = source["day"]
        return meeting_context.build(
            db, project, source, preparing=True, preview_book=(prepared.version, self.raw), prepared=prepared
        )


def inspect(db, project, row, packet, old, new, guide):
    src = packet["source"]
    if row["kind"] == brief_names.PENDING:
        raise ValueError("核名待复核")
    if not src.get("scene"):
        raise ValueError("提纲未绑定已归档场景")
    if packet.get("defects"):
        raise ValueError("目标字段尚未核名")
    if src["version"] != old.book.version:
        raise ValueError("原版号与提纲不一致")
    updated, delta = brief_alignment.latest(db, project, src)
    if delta["sources"]:
        raise ValueError("项目来源字典已更新")
    a, b = old.scope(src), new.scope(updated)
    changed = [k for k, v in a.items() if b.get(k) != v]
    if changed:
        raise ValueError("、".join(changed) + "变化")
    if old.context(db, project, src).stamp != packet["stamp"]:
        raise ValueError("原版依据需要重新研判")
    ctx = new.context(db, project, updated)
    fresh = brief_questions.compose(ctx)
    if any("分场核对" in c["tags"] for c in packet["cards"]):
        brief_survey.with_prompts(fresh, guide, src["scene"])
    if fresh["cards"] != packet["cards"]:
        raise ValueError("题号、问题、候选来源或核验提示变化")
    if fresh["source"] != updated:
        raise ValueError("访谈范围或来源变化")
    stamp = packet.get("issueStamp", packet["stamp"])
    if packet["tag"] != spec.digest([stamp, packet["cards"]]):
        raise ValueError("原题标识需要逐份核对")
    # Preserve the frozen tag only for this exact question set. A changed questionnaire
    # goes through ordinary realignment and cannot accept the obsolete workbook.
    return packet | dict(source=updated, stamp=ctx.stamp, issueStamp=stamp), spec.digest(a)


def selected(body, ready):
    ids = body.get("ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= PAGE
        or any(not isinstance(k, str) or k not in ready for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("请只勾选本页两版核对一致的提纲")
    return ids


def handle(db, project, body, person):
    current = db.execute(
        "SELECT coalesce(max(version),0) FROM mapping_books WHERE project=?", (project,)
    ).fetchone()[0]
    if body["op"] == "briefCarryIndex":
        return index(db, project, current)
    version = body.get("version")
    demo = body.get("demo")
    offset = body.get("offset", 0)
    if (
        type(version) is not int
        or not 0 < version < current
        or type(demo) is not bool
        or type(offset) is not int
        or not 0 <= offset <= 1_000_000
        or offset % PAGE
    ):
        raise ValueError("请重新选择工作簿版本和提纲性质")
    params = dict(project=project, current=current, version=version, demo=demo, offset=offset, limit=PAGE + 1)
    rows = db.execute(
        f"""SELECT b.* {ACTIVE} AND version=:version AND {brief_progress.DEMO}=:demo
        ORDER BY b.rowid DESC LIMIT :limit OFFSET :offset""",
        params,
    ).fetchall()
    if not rows:
        raise ValueError("可核对的提纲已变化，请重新查询")
    raw = meta_lineage.load(db, project, version)[1]
    before = Edition(raw, etl_design.Workbook(mapping_store._validate(raw), version, "2000-01-01"))
    inventory = brief_inventory.survey(db, project)
    after = Edition(inventory.raw, inventory.book)
    brief_examples.annotate(inventory)
    guide = brief_survey.prompts(inventory, inventory.scenes)
    items = []
    ready = {}
    for r in rows[:PAGE]:
        p = briefings.read(r)
        item = dict(
            id=r["id"],
            title=r["title"],
            table=r["tab"],
            scene=p["source"].get("scene", ""),
            revision=r["revision"],
            total=r["total"],
            answered=r["answered"],
            resolved=r["resolved"],
            hold="",
            scope="",
        )
        try:
            candidate, item["scope"] = inspect(db, project, r, p, before, after, guide)
        except ValueError as e:
            item["hold"] = str(e)
        else:
            ready[r["id"]] = (r, candidate, item["scope"])
        items.append(item)
    result = dict(
        before=version, after=current, demo=demo, items=items, offset=offset, page=PAGE, more=len(rows) > PAGE
    )
    token = spec.digest(
        [project, before.book.digest, after.book.digest, result, [r["digest"] for r in rows[:PAGE]]]
    )
    if body["op"] == "briefCarryPlan":
        return result | dict(token=token)
    standards.confirm(body, token)
    ids = selected(body, ready)
    note = required(body.get("note"), 280, "请填写两版核对依据")
    batch = uuid4().hex
    out = []
    for k in ids:
        prior, candidate, digest = ready[k]
        candidate["change"] = dict(
            note=note,
            carry=dict(
                before=version, after=current, scope=digest, batch=batch, total=len(ids), snapshot=token
            ),
        )
        rec = briefings.save(db, project, person, body, candidate, "批量衔接", prior)["record"]
        out.append(dict(id=rec["id"], title=rec["title"], revision=rec["revision"], answered=rec["answered"]))
    return dict(
        batch=batch, items=out, answered=sum(i["answered"] for i in out), before=version, after=current
    )
