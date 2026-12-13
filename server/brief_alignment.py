"""Bring a saved interview forward without relying on row offsets or on question numbers.

Only stable business identifiers can carry a reply. A changed expectation is evidence to
review, and removed questions remain accessible on the archived revision.
"""

from __future__ import annotations
from collections import Counter
from . import (
    brief_questions as questions,
    customer,
    etl_design,
    meeting_context as context,
    meta_lineage,
    standards,
    standard_spec as spec,
)
from .reconciliation import required


def latest(db, project, source):
    version = db.execute(
        "SELECT coalesce(max(version),0) FROM mapping_books WHERE project=?", (project,)
    ).fetchone()[0]
    changes = []

    def update(tab):
        if not tab.get("asset"):
            return tab
        old = customer.version(db, project, tab["asset"])
        now = customer.latest(db, project, old["system"])
        if not now:
            raise ValueError("来源系统已变化，无法沿用原访谈")
        if now["id"] != old["id"]:
            changes.append(
                dict(system=old["system"], table=tab["table"], before=old["version"], after=now["version"])
            )
        return tab | dict(asset=now["id"])

    updated = source | dict(version=version, source=update(source["source"]))
    if "related" in source:
        updated["related"] = [update(v) for v in source["related"]]
    return updated, dict(
        before=source["version"],
        after=version,
        sources=changes,
        stale=version != source["version"] or bool(changes),
    )


def lookup(card):
    kind = card["kind"]
    if kind == questions.FIELD:
        if not card.get("fieldId"):
            raise ValueError("旧提纲缺少字段 ID，请保留原记录并重新生成")
        return kind, card["fieldId"]
    if kind == questions.RELATION:
        return kind, card["field"].casefold()
    return kind, card["label"]


def fields(book, scene):
    row = book.scenes[scene][1]
    tid = row[1]
    table = book.tables[tid]
    mapping = {v[1]: v[2:] for _, v in book.links.get(scene, [])}
    dependencies = {}
    references = {}
    for _, v in book.links.get(scene, []):
        source = tuple(x.casefold() for x in v[2:5])
        code = v[7]
        if code and code not in references:
            references[code] = spec.digest([book.codes.get(code), bool(book.invalid.get((5, (code,))))])
        dependencies[v[1]] = (book.sources.get(source) if all(source) else None, references.get(code))
    return dict(
        dependencies=dependencies,
        tableId=tid,
        table=table[1],
        label=table[2:4],
        scene=row[2:4],
        keys=sorted(k for k, (_, r) in book.fields[tid].items() if r[5] == "Y"),
        targets={k: (r[2:], mapping.get(k)) for k, (_, r) in book.fields[tid].items()},
    )


def previous(db, project, source):
    version, raw = meta_lineage.load(db, project, source["version"])
    book = etl_design.Workbook(raw, version, source["day"])
    sid = source["scene"]
    if not sid:
        sid = context.add_target(raw, book, source["table"], source["owner"])
        book = etl_design.Workbook(raw, version, source["day"])
    return fields(book, sid)


def meaning(card):
    text = card["question"]
    if card.get("defect"):
        # The evidence locator changes when an Excel user sorts the target tab.
        return text.removeprefix(f"「目标字段」第 {card['row']} 行")
    return text


def delta(label, x, y):
    def render(text):
        return (text[:95] + "…" if len(text) > 96 else text) or "空"

    return f"{label}从「{render(x)}」改为「{render(y)}」"


def differences(before, after, old, new, dictionaries, scope):
    reasons = []
    kind = new["kind"]
    if kind == questions.FIELD:
        k = new["fieldId"]
        a = before["targets"].get(k)
        b = after["targets"].get(k)
        if not a or not b:
            raise ValueError("未找到原字段标识，请保留提纲并重新核实")
        if a[0] != b[0]:
            reasons.extend(
                delta(label, x, y)
                for label, x, y in zip(
                    ["目标物理名", "中文名", "数据类型", "主键", "必填", "值域", "使用位置"],
                    a[0],
                    b[0],
                    strict=True,
                )
                if x != y
            )
        if a[1] != b[1] or old.get("prior") != new.get("prior"):
            reasons.append("原有映射变化")
        prior_deps = before["dependencies"].get(k, (None, None))
        now_deps = after["dependencies"].get(k, (None, None))
        if prior_deps[0] != now_deps[0]:
            reasons.append("引用源字段定义变化")
        if prior_deps[1] != now_deps[1]:
            reasons.append("引用码值转换变化")
        if old.get("defect") != new.get("defect"):
            reasons.append("核名状态变化")
        if old["candidates"] != new["candidates"] or old["count"] != new["count"]:
            reasons.append("候选来源变化")
    if scope:
        reasons.append("目标、业务键、场景或过滤变化")
    if dictionaries and kind in (questions.FIELD, questions.FILTER, questions.RELATION):
        reasons.append("来源字典更新")
    if meaning(old) != meaning(new) and not reasons:
        reasons.append("问题内容变化")
    return reasons


def align(old, ctx, before, delta):
    new = questions.compose(ctx)
    after = fields(ctx.design, ctx.scene)
    if not ctx.new and (
        before["tableId"] != after["tableId"] or before["table"].casefold() != after["table"].casefold()
    ):
        raise ValueError("原取数场景已换目标表，不能沿用原答复。请按新接口另建提纲。")
    scope = any(before[k] != after[k] for k in ("label", "scene", "keys"))
    originals = {lookup(c): c for c in old["cards"]}
    if len(originals) != len(old["cards"]) or len(set(map(lookup, new["cards"]))) != len(new["cards"]):
        raise ValueError("题目标识不唯一，请先核实原项目")
    holds = {}
    answers = {}
    rows = []

    def append(a, b, action, why):
        c = b or a
        k = a["keyId"] if a else ""
        prior = old["answers"].get(k)
        rows.append(
            dict(
                before=k,
                after=b["keyId"] if b else "",
                name=c["label"],
                fieldId=c.get("fieldId", ""),
                oldField=a["field"] if a else "",
                newField=b["field"] if b else "",
                prior=prior["status"] if prior else "",
                action=action,
                reasons=why,
            )
        )

    for c in new["cards"]:
        k = c["keyId"]
        a = originals.pop(lookup(c), None)
        if not a:
            append(None, c, "新增", ["需要补问"])
            continue
        prior = old["answers"].get(a["keyId"])
        why = differences(before, after, a, c, delta["sources"], scope)
        already = old.get("holds", {}).get(a["keyId"])
        if prior:
            if why or already:
                holds[k] = list(dict.fromkeys((already or []) + why))
                answers[k] = prior | dict(status="需补证", resolved=False)
                append(a, c, "需复核", why or ["沿用原有补证要求"])
            else:
                answers[k] = prior
                append(a, c, "保留", [])
        elif why or k != a["keyId"]:
            append(a, c, "未答", why or ["题号变化"])
    for a in originals.values():
        append(a, None, "仅旧版", ["本版已无对应问题，答复及证据保留在旧版"])
    counts = Counter(v["action"] for v in rows)
    info = dict(
        **delta,
        items=rows,
        counts=dict(counts),
        total=len(new["cards"]),
        defects=new["defects"],
        priorText=len(ctx.text),
        scope=scope,
        renumbered=sum(bool(v["before"] and v["after"] and v["before"] != v["after"]) for v in rows),
    )
    return new | dict(answers=answers, holds=holds), info


def synchronize(db, project, row, packet, body):
    updated, delta = latest(db, project, packet["source"])
    if not delta["stale"]:
        raise ValueError("工作簿和来源字典已经是当前版本")
    original = previous(db, project, packet["source"])
    ctx = context.build(db, project, updated, preparing=True)
    new, info = align(packet, ctx, original, delta)
    token = spec.digest([row["digest"], new, info])
    if body["op"] == "briefSyncPreview":
        return info | dict(token=token)
    standards.confirm(body, token)
    note = required(body.get("note"), 280, "请填写衔接依据")
    new["change"] = dict(alignment=info, note=note)
    return new
