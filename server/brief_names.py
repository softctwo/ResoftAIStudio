"""One scoped, independently reviewed repair of a shared target schema.

A correction can touch only column C of rows already identified as missing,
invalid or duplicated. Original field IDs, types and all mappings remain intact.
"""

from __future__ import annotations
from . import (
    brief_alignment as alignment,
    brief_questions as questions,
    interview_form as form,
    interview_merge,
    mapping_store,
    meeting_context as context,
    standards,
    standard_spec as spec,
    team,
)
from .reconciliation import required

PENDING = "核名待复核"
SUBMIT = "briefNameSubmit"
PREVIEW = "briefNamePreview"
APPROVE = "briefNameApprove"
RETURN = "briefNameReturn"
WITHDRAW = "briefNameWithdraw"
REVIEWS = {APPROVE, RETURN, WITHDRAW}
WRITES = {SUBMIT, *REVIEWS, "briefSync"}


def proposal(db, project, p, rows):
    ctx = context.build(db, project, p["source"], preparing=True)
    if ctx.new or ctx.stamp != p["stamp"]:
        raise ValueError("请先衔接当前工作簿与来源字典，仅支持已保存接口")
    defects = questions.target_defects(ctx.fields)
    if not defects or not isinstance(rows, list) or len(rows) != len(defects):
        raise ValueError("请逐行核定全部有问题的目标物理名")
    records = form.collect(ctx.design, [ctx.scene])
    tokens = {v.key[1]: token for token, v in records.items() if v.sheet == 1}
    edits = {}
    unique = {f["field"].casefold(): f["line"] for f in ctx.fields if f["id"] not in defects}
    for v in rows:
        if not isinstance(v, dict) or set(v) != {"id", "name", "basis"}:
            raise ValueError("每行限字段 ID、核定名称与依据")
        k = required(v["id"], 32767)
        if k not in defects or k in edits:
            raise ValueError("字段 ID 无效、重复或不属于待核名范围")
        name = required(v["name"], 64, "请填写本行独立的物理名称")
        basis = required(v["basis"], 120, "请填写每行的核名依据")
        line = records[tokens[k]].row
        if len(basis) < 2 or not basis.isprintable():
            raise ValueError(f"第 {line} 行核名依据至少 2 字，应为纯文本")
        form.validate_value("目标字段", name)
        if name.casefold() in unique:
            raise ValueError(f"第 {line} 行与第 {unique[name.casefold()]} 行重名，请逐行核实（忽略大小写）")
        unique[name.casefold()] = line
        edits[k] = dict(id=k, name=name, basis=basis)
    ordered = [edits[k] for k in defects]
    updates = {tokens[k]: {0: v["name"]} for k, v in edits.items()}
    plan = interview_merge.Plan(ctx.design, ctx.design, records, [ctx.scene], updates)
    if any(r["status"] != "可回填" for r in plan.rows):
        raise ValueError("当前工作簿有冲突，请重新核实目标行")
    old = alignment.fields(ctx.design, ctx.scene)
    impact = plan.merge(ctx.raw, list(plan.changes))
    if impact["regressions"]:
        raise ValueError("本次核名将影响已可联调的场景，请先逐一核对")
    upcoming = ctx.version + 1
    updated = context.build(
        db, project, ctx.source | dict(version=upcoming), preparing=True, preview_book=(upcoming, ctx.raw)
    )
    if questions.target_defects(updated.fields):
        raise ValueError("核名后仍有不合法或重复物理名称")
    new, diff = alignment.align(
        p, updated, old, dict(before=ctx.version, after=upcoming, sources=[], stale=False)
    )
    scopes = [
        dict(
            id=sid,
            label=s[2],
            before=ctx.design.scene(sid).info["ready"],
            after=updated.design.scene(sid).info["ready"],
        )
        for sid, (_, s) in ctx.design.scenes.items()
        if s[1] == ctx.target["id"]
    ]
    if len(scopes) != impact["scenes"]:
        raise ValueError("受影响的取数场景已变化，请重新核实")
    preview = dict(rows=ordered, scopes=scopes, impact=impact, alignment=diff)
    preview["token"] = spec.digest([project, p["tag"], p["answers"], preview, new])
    return preview, new, ctx.raw


def handle(db, project, row, p, body, person):
    op = body["op"]
    decision = op in REVIEWS
    pending = row["kind"] == PENDING
    if pending != decision:
        raise ValueError("请先完成本次核名复核" if pending else "当前提纲没有待复核的核名申请")
    if op in {"briefSyncPreview", "briefSync"}:
        value = alignment.synchronize(db, project, row, p, body)
        return value if op == "briefSyncPreview" else ("衔接新版", value)
    if op == PREVIEW:
        return proposal(db, project, p, body.get("rows"))[0]
    note = required(body.get("note"), 280, "请填写变更或复核依据")
    if len(note) < 2 or not note.isprintable():
        raise ValueError("请提供至少两个字的变更或复核依据")
    if op == SUBMIT:
        preview, _, _ = proposal(db, project, p, body.get("rows"))
        standards.confirm(body, preview["token"])
        preview.update(
            submittedBy=person.name if person else standards.actor(body), reason=note, version=row["revision"]
        )
        return PENDING, p | dict(change=dict(identity=preview))
    if person:
        own = row["member"] == person.id
        if op == WITHDRAW and not own:
            raise team.Denied("仅核名提交人可撤回")
        if op != WITHDRAW and own:
            raise team.Denied("请由另一位有权成员独立复核目标名称")
    identity = p["change"]["identity"]
    standards.confirm(body, identity["token"])
    if op in (RETURN, WITHDRAW):
        kind = "核名退回" if op == RETURN else "核名撤回"
        return kind, p | dict(change=dict(identity=identity, note=note))
    if op != APPROVE:
        raise ValueError("无效的核名操作")
    preview, new, raw = proposal(db, project, p, identity["rows"])
    if identity["token"] != preview["token"]:
        raise ValueError("核名影响范围已变化，请退回后重新核实")
    by = person.name if person else standards.actor(body)
    mapping_store.save_in(
        db,
        project,
        raw,
        row["version"],
        f"核名 {row['brief'][:8]} · {preview['impact']['cells']} 列 · {identity['submittedBy']} 提交 · {by} 复核"[
            :160
        ],
        author=identity["submittedBy"],
        reviewer=by,
    )
    return "核名入版", new | dict(change=dict(identity=identity, note=note))
