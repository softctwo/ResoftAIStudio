"""Append-only expert decisions. Changing the population invalidates prior field decisions."""

from __future__ import annotations

import json
import time
import unicodedata

from . import agent_fields, etl_design, standard_spec as spec
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS mapping_opinions(
 proposal TEXT NOT NULL REFERENCES mapping_proposals(id),revision INTEGER NOT NULL,created INTEGER NOT NULL,
 reviewer TEXT NOT NULL,actor TEXT NOT NULL,scene TEXT NOT NULL,actions TEXT NOT NULL,
 PRIMARY KEY(proposal,revision)
);
CREATE TABLE IF NOT EXISTS mapping_adoptions(
 proposal TEXT PRIMARY KEY REFERENCES mapping_proposals(id),project TEXT NOT NULL,version INTEGER NOT NULL,
 revision INTEGER NOT NULL,created INTEGER NOT NULL,author TEXT NOT NULL,actor TEXT NOT NULL,
 summary TEXT NOT NULL, UNIQUE(project,version),
 FOREIGN KEY(project,version) REFERENCES mapping_books(project,version)
);
"""
OPS = {"agentReview", "agentPreview", "agentApply", "agentHistory"}


def ident(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def identity(person, body, review=False):
    if person:
        return person.id, person.name
    actor = required(body.get("expert" if review else "actor", ""), 40, "请填写实际操作人")
    if not ident(actor):
        raise ValueError("请填写实际操作人")
    return actor, actor


def log(db, pid, after=0, limit=None):
    query = """SELECT revision,created,actor,scene,actions FROM mapping_opinions
        WHERE proposal=? AND revision>? ORDER BY revision"""
    for r in db.execute(query + " LIMIT ?", (pid, after, limit or -1)):
        yield {k: r[k] for k in ("revision", "created", "actor", "scene")} | dict(
            actions=json.loads(r["actions"])
        )


def status(db, data):
    pid = data["id"]
    adopted = db.execute("SELECT * FROM mapping_adoptions WHERE proposal=?", (pid,)).fetchone()
    scopes = {}
    revision = 0
    for event in log(db, pid):
        revision = event["revision"]
        stamp = {k: event[k] for k in ("revision", "created", "actor")}
        sid = event["scene"]
        for v in event["actions"]:
            if not v["field"]:
                # New boundary, even if textually similar, needs a fresh field pass.
                scopes[sid] = dict(**v, **stamp, fields={})
            else:
                if v.get("layout"):
                    scopes[sid]["layout"] = v["layout"] | stamp | dict(evidence=v["evidence"], note=v["note"])
                    v = {k: a for k, a in v.items() if k != "layout"}
                scopes[sid]["fields"][v["field"]] = v | stamp
    admitted = excluded = adopted_fields = follow = unread = blocked = 0
    for b in data["branches"]:
        scope = scopes.get(b["id"])
        if not scope:
            unread += 1
        elif scope["decision"] == "排除":
            excluded += 1
        elif scope["decision"] == "退回":
            blocked += 1
        else:
            admitted += 1
            for r in b["rows"]:
                v = scope["fields"].get(r["id"])
                if not v:
                    unread += 1
                elif v["decision"] == "采纳":
                    adopted_fields += 1
                elif v["decision"] == "补访":
                    follow += 1
                else:
                    blocked += 1
    result = (
        None
        if not adopted
        else json.loads(adopted["summary"])
        | dict(actor=adopted["actor"], version=adopted["version"], created=adopted["created"])
    )
    ready = bool(admitted and not (unread or blocked))
    phase = (
        f"已转 V{adopted['version']}"
        if adopted
        else (
            "退回核实"
            if blocked
            else "待专家评审"
            if unread
            else "全部排除"
            if not admitted
            else "待转补访"
            if follow
            else "已评审"
        )
    )
    return dict(
        revision=revision,
        scopes=scopes,
        included=admitted,
        excluded=excluded,
        accepted=adopted_fields,
        follow=follow,
        unread=unread,
        blocked=blocked,
        ready=ready,
        applied=result,
        phase=phase,
    )


def option(item, selected):
    c = next((c for c in item["options"] if c["id"] == selected), None)
    if not c or not c["rule"]:
        raise ValueError("请从该字段的可执行候选中选择，其他取数请转补访")
    if c["route"] == "汇总" or c["route"] == "关联" and not c["join"]:
        raise ValueError("明细汇总或关联缺键不能按单列采用，请转补访")
    if c["route"] not in ("主表", "关联") or c["rule"] not in ("直取", "日期转换", "分转元"):
        raise ValueError("此规则需要先补充加工设计")
    return c


def actions(db, branch, scope, body, targets):
    note = required(body.get("note", ""), 400, "请写明业务口径和评审依据")
    proof = required(body.get("evidence", ""), 200, "请填写可追溯的凭据位置或访谈编号")
    stamp = dict(note=note, evidence=proof)
    decision = checked(body.get("decision", ""), 20)
    if decision in ("纳入", "排除", "退回") and not body.get("field"):
        predicate = checked(body.get("where", ""), 1200)
        if decision != "纳入":
            predicate = ""
        elif predicate:
            _, keys = etl_design.predicate(predicate, branch["main"]["table"], "2000-01-01")
            fields = {c["field"].casefold() for c in agent_fields.metadata(db, branch["main"])}
            if any(k.casefold() not in fields for k in keys):
                raise ValueError("条件列未在本场景主表字典登记")
        elif body.get("allRows") is not True:
            raise ValueError("请核实过滤条件或明确确认整份主表均属该场景")
        if scope and scope["fields"] and body.get("reset") is not True:
            raise ValueError("范围变更将重置本场字段评审，请明确确认")
        return [stamp | dict(field="", decision=decision, where=predicate, option="")]
    if not scope or scope["decision"] != "纳入":
        raise ValueError("请先确认场景边界并纳入")
    if decision == "组合采纳":
        from . import agent_blend

        return agent_blend.actions(db, branch, scope, body, stamp)
    rows = {r["id"]: r for r in branch["rows"]}
    if decision == "核对主键":
        bindings = body.get("bindings")
        keys = [t["id"] for t in targets if t["key"].upper() in ("Y", "是", "1")]
        if (
            not 2 <= len(keys) <= 8
            or not isinstance(bindings, dict)
            or set(bindings) != set(keys)
            or set(scope["fields"]) & set(keys)
        ):
            raise ValueError("请逐列核实尚未评审的完整复合主键")
        chosen = set()
        output = []
        for fid in keys:
            r = rows[fid]
            v = option(r, bindings[fid])
            if (
                v["route"] != "主表"
                or v["rule"] not in ("直取", "日期转换")
                or v["column"]["key"] != "Y"
                or v["source"] != branch["main"]["id"]
                or r["status"] == "验收分歧"
            ):
                raise ValueError("复合键应逐列选择已声明的主表主键，其他情形请单独评审")
            chosen.add(v["column"]["field"])
            output.append(stamp | dict(field=fid, decision="采纳", option=v["id"], keySet=keys))
        if len(chosen) != len(keys) or chosen != set(branch["main"]["keys"]):
            raise ValueError("请逐列对应完整主表主键，不可重复、遗漏或引入其他字段")
        return output
    if decision in ("批量直取", "剩余补访"):
        result = []
        for fid, r in rows.items():
            if fid in scope["fields"]:
                continue
            if decision == "批量直取":
                if r["status"] != agent_fields.SIMPLE or r["total"] != 1 or not r["proposed"]:
                    continue
                c = option(r, r["proposed"])
                if c["risks"] or c["route"] != "主表" or c["rule"] != "直取":
                    continue
                result.append(stamp | dict(field=fid, decision="采纳", option=c["id"]))
            else:
                result.append(stamp | dict(field=fid, decision="补访", option=""))
        if not result or body.get("fields") != [r["field"] for r in result]:
            raise ValueError("待评字段范围不符，请重新核对清单")
        return result
    fid = required(body.get("field", ""), 200, "请选择要评审的目标字段")
    if fid not in rows or decision not in ("采纳", "补访", "退回"):
        raise ValueError("字段或评审选择无效")
    selected = option(rows[fid], body.get("option"))["id"] if decision == "采纳" else ""
    return [stamp | dict(field=fid, decision=decision, option=selected)]


def operate(db, row, data, body, person, op, service):
    from . import agent_probe, agent_blend_check

    pid = row["id"]
    state = data["review"]
    project = row["project"]
    if person:
        person.require(project, {"agentReview": "accept", "agentApply": "mapping"}.get(op, "read"))
    if op == "agentHistory":
        after = body.get("after", 0)
        if type(after) is not int or not 0 <= after <= state["revision"]:
            raise ValueError("评审起点无效")
        return dict(revision=state["revision"], events=list(log(db, pid, after, 40)))
    if state["applied"] or not data["current"]:
        raise ValueError("本稿已转版或依据已换版，只能回看。请重新分析")
    if type(body.get("revision")) is not int or body["revision"] != state["revision"]:
        raise ValueError("有新的评审意见，请刷新后重新核对")
    if op == "agentReview":
        reviewer, actor = identity(person, body, True)
        if reviewer == row["creator"] or not person and ident(actor) == ident(row["actor"]):
            raise ValueError("请由分析人之外的专家独立评审")
        b = next((b for b in data["branches"] if b["id"] == body.get("scene")), None)
        if not b:
            raise ValueError("找不到所选场景")
        edits = actions(db, b, state["scopes"].get(b["id"]), body, data["targets"])
        agent_probe.bind(service, db, project, data, b["id"], edits, body)
        agent_blend_check.bind(service, db, project, data, b["id"], edits, body)
        db.execute(
            "INSERT INTO mapping_opinions VALUES(?,?,?,?,?,?,?)",
            (pid, state["revision"] + 1, int(time.time()), reviewer, actor, b["id"], spec.dump(edits)),
        )
        return status(db, data)
    if not state["ready"]:
        raise ValueError("请先评审每个场景和纳入范围的字段，退回项需重新确认")
    from . import agent_adopt

    agent_probe.recheck(service, db, project, data)
    agent_blend_check.recheck(service, db, project, data)
    return agent_adopt.transfer(db, project, data, person, body, op == "agentApply")
