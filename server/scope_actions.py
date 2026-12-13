"""Optimistic per-row editing and independent attestation; recompute all facts before writing."""

from __future__ import annotations
from collections import defaultdict
from . import scope_evidence as proof, scope_plan as plan, scope_store as store, scope_board
from .reconciliation import required
from .workbench import checked

LIMIT = 200


def selection(board, body):
    values = body.get("selection")
    if not isinstance(values, list) or not 1 <= len(values) <= LIMIT:
        raise ValueError(f"请勾选 1 至 {LIMIT} 张报表")
    selected = {}
    for v in values:
        if not isinstance(v, dict):
            raise ValueError("请选择有效报表")
        row = board.require(v.get("id"))
        k = row["id"]
        if k in selected:
            raise ValueError("不要重复选择同一报表")
        if type(v.get("revision")) is not int or board.data[k]["revision"] != v["revision"]:
            raise ValueError("报表证据或核验状态已变化，请刷新后重试")
        selected[k] = row
    return selected


def reference(board, row, stage, refs, note, who):
    if stage not in row["stages"]:
        raise ValueError("该环节不在本表核验范围")
    if not isinstance(refs, list) or len(refs) > 20:
        raise ValueError("每个环节至多关联 20 份依据")
    items = {}
    for ref in refs:
        if not isinstance(ref, dict):
            raise ValueError("请重新选择证据")
        k = checked(ref.get("key"), 230)
        item = board.items.get(k)
        if not item or item["stage"] != stage or item["seal"] != ref.get("seal"):
            raise ValueError("依据版本或测试状态已变化，请重新关联")
        if not proof.matches(item, board.period) or not proof.applicable(row, item):
            raise ValueError("报告日、表号或机构号与当前范围不符")
        if item["sample"]:
            raise ValueError("演练材料不能作为交付证据")
        if k in items:
            raise ValueError("依据重复")
        if scope_board.warnings(row, item) and len(note) < 8:
            raise ValueError("存在口径提示或名称不完全匹配，请补充至少 8 字的适用依据")
        items[k] = item
    return dict(
        refs=[proof.snapshot(item) for item in items.values()], actor=who[0], member=who[1], note=note
    )


def stage_name(row, body):
    stage = checked(body.get("stage", ""), 16)
    if stage not in row["stages"]:
        raise ValueError("请选择适用环节")
    return stage


def bind(db, board, who, selected, body):
    note = checked(body.get("note", ""), 600)
    values = body.get("refs")
    adopting = body.get("op") == "scopeAdopt"
    if not adopting and len(selected) > 1 and (not values or len(note) < 8):
        raise ValueError("批量关联请填写至少 8 字的共同适用依据，解除需逐项执行")
    grouped = defaultdict(dict)
    if adopting:
        chosen = body.get("proposals")
        if not isinstance(chosen, list) or not 1 <= len(chosen) <= 500:
            raise ValueError("一次最多采纳 500 个建议")
        existing = proof.recommend(list(board.data.values()), board.period, board.items, selected, False)[
            "proposals"
        ]
        eligible = {(p["id"], p["stage"]): p["ref"] for p in existing}
        for p in chosen:
            if not isinstance(p, dict):
                raise ValueError("请检查待采纳项")
            k = checked(p.get("id"), 40)
            stage = checked(p.get("stage"), 16)
            if (
                k not in selected
                or stage in grouped[k]
                or (k, stage) not in eligible
                or eligible[k, stage] != p.get("ref")
            ):
                raise ValueError("建议已变化、无效或重复，请重新研判")
            grouped[k][stage] = [p["ref"]]
        if set(grouped) != set(selected):
            raise ValueError("建议与选中范围不一致")
    else:
        for k, row in selected.items():
            grouped[k][stage_name(row, body)] = values
    for k, row in selected.items():
        previous = board.previous(row)
        if board.data[k]["state"] in ("待复核", "已核验"):
            raise ValueError("已提交或已核验，需先退回或重开")
        links = previous["links"].copy()
        for stage, refs in grouped[k].items():
            link = reference(board, row, stage, refs, note, who)
            if not refs:
                if not note or stage not in links:
                    raise ValueError("解除关联请核实原记录并说明原因")
                del links[stage]
            else:
                if links.get(stage) == link:
                    raise ValueError("关联内容未变化")
                links[stage] = link
        action = (
            "采纳研判建议"
            if adopting
            else ("关联" if values else "解除") + plan.STAGES[stage_name(row, body)]
        )
        store.event(db, board.project, board.current, row, previous, who, action, "编制中", note, links)
    return dict(rows=len(selected), cells=sum(len(v) for v in grouped.values()))


TRANSITIONS = {
    "scopeSubmit": ("提交核验", "待复核"),
    "scopeSign": ("复核通过", "已核验"),
    "scopeReturn": ("退回补正", "已退回"),
    "scopeReopen": ("重开核验", "编制中"),
}


def validate_action(db, board, who, selected, body):
    op = body["op"]
    note = required(body.get("note", ""), 600, "请填写核验意见或依据")
    if len(note) < 6:
        raise ValueError("请填写至少 6 字的意见或依据")
    if op not in TRANSITIONS:
        raise ValueError("未知核验操作")
    for k, row in selected.items():
        view = board.data[k]
        prior = board.previous(row)
        if op == "scopeSubmit" and (not view["ready"] or view["state"] in ("待复核", "已核验")):
            raise ValueError(row["code"] + " 证据不齐、待重核或已提交")
        if op in ("scopeSign", "scopeReturn"):
            if view["state"] != "待复核":
                raise ValueError(row["code"] + " 并非有效的待复核状态")
            store.independent(db, board.project, board.current, row, prior, who)
        if op == "scopeReopen" and view["state"] != "已核验":
            raise ValueError("请仅选择已核验的报表")
    return note


def stamp(board, selected):
    from .dossier_sources import signature

    return signature(
        [
            board.current["digest"],
            [[k, board.data[k]["seal"], board.data[k]["cells"], board.data[k]["state"]] for k in selected],
        ]
    )


def transition(db, board, who, selected, body, verified):
    action, state = TRANSITIONS[body["op"]]
    note = validate_action(db, board, who, selected, body)
    if stamp(board, selected) != (
        verified if body["op"] in ("scopeSubmit", "scopeSign") else body.get("stamp")
    ):
        raise ValueError("核验期间证据状态已变化，请重新核验")
    for row in selected.values():
        store.event(db, board.project, board.current, row, board.previous(row), who, action, state, note)
    return dict(rows=len(selected), state=state)
