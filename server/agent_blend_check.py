"""Project-scoped, immutable evidence for an expert's joint Mapping selection."""

from __future__ import annotations

import re
import time
from uuid import uuid4

from . import (
    access,
    agent_probe,
    blend_check_compute,
    blend_check_plan,
    materials,
    probe_design,
    standards,
    standard_spec as spec,
)
from .reconciliation import required


SCHEMA = """
CREATE TABLE IF NOT EXISTS assembly_checks(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),proposal TEXT NOT NULL REFERENCES mapping_proposals(id),
 scene TEXT NOT NULL,created INTEGER NOT NULL,status TEXT NOT NULL,stamp TEXT NOT NULL,payload BLOB NOT NULL,digest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_by_proposal ON assembly_checks(project,proposal,scene,created);
CREATE UNIQUE INDEX IF NOT EXISTS checks_unique ON assembly_checks(project,proposal,stamp);
"""
RIGHTS = {k: v[0] for k, v in access.INTERVIEWS.items() if k.startswith("agentBlendCheck")}


def inputs(db, project, data, body):
    plan, design, proposal = blend_check_plan.prepare(db, project, data, body)
    if plan["token"] != body.get("token"):
        raise ValueError("待核验的组合选择有变化，请重新核实")
    role = body.get("role")
    if (
        body.get("confirmed") is not True
        or role not in probe_design.BASIS
        or type(body.get("full")) is not bool
    ):
        raise ValueError("请确认来源授权、对照性质和分路范围")
    basis = required(body.get("basis"), 160, "请说明组合核验的凭据和样本范围")
    currency = ""
    if not plan["currency"]:
        currency = required(body.get("currency"), 3, "目标业务键未区分币种，请核实单一币种")
        if not re.fullmatch("[A-Z]{3}", currency):
            raise ValueError("请填写三位大写币种代码")
    choices = body.get("bindings")
    if not isinstance(choices, dict) or set(choices) != {s["alias"] for s in plan["sources"]}:
        raise ValueError("请为所有引用的来源选择样本")
    docs = []
    bindings = {}
    day = plan["day"]
    for s in plan["sources"]:
        alias = s["alias"]
        tag, doc = probe_design.material(db, project, choices[alias], day)
        bindings[alias] = tag
        docs.append(doc)
    base, control = probe_design.control(db, project, body, day, docs)
    docs.append(control)
    cfg = dict(
        day=day,
        full=body["full"],
        role=role,
        currency=currency,
        basis=basis,
        bindings=bindings,
        baseline=base,
    )
    demo = any(materials.is_exercise(db, project, d["sha"]) for d in docs)
    return dict(plan=plan, selection=proposal, config=cfg, demo=demo), design, {d["id"]: d for d in docs}


def record(db, project, data, scene, ident):
    row = db.execute(
        """SELECT * FROM assembly_checks WHERE project=? AND proposal=? AND scene=? AND id=?""",
        (project, data["id"], scene, required(ident, 40, "请选择组合核验记录")),
    ).fetchone()
    if not row:
        raise ValueError("找不到该初稿场景下的核验记录")
    v = standards.unpack(row["payload"])
    if (
        any(row[key] != v[key] for key in ("id", "project", "proposal", "scene", "created", "stamp"))
        or v["draft"] != data["digest"]
        or row["status"] != v["result"]["state"]
        or spec.digest(v) != row["digest"]
    ):
        raise ValueError("组合核验记录已损坏，请核对备份")
    return v | dict(digest=row["digest"])


def retrieve(db, project, data, scene, ident):
    value = record(db, project, data, scene, ident)
    scope = data["review"]["scopes"].get(scene)
    current = bool(
        data["current"] and not data["review"]["applied"] and scope and scope["decision"] == "纳入"
    )
    if current:
        fields = {
            k: v for k, v in scope["fields"].items() if v["decision"] == "采纳" and not v.get("assembly")
        }
        for k, part in value["selection"]["fields"].items():
            fields[k] = dict(decision="采纳", assembly=part)
        provisional = scope | dict(fields=fields, layout=value["selection"]["layout"])
        current = blend_check_plan.fingerprint(data, scene, provisional) == value["plan"]["token"] and all(
            k in value["selection"]["fields"] for k, v in scope["fields"].items() if v.get("assembly")
        )
    return value | dict(current=current)


def check_ref(service, db, project, data, scene, scope, ref):
    if not isinstance(ref, dict):
        raise ValueError("请选择本场景的组合核验记录")
    v = record(db, project, data, scene, ref.get("id"))
    if (
        v["digest"] != ref.get("digest")
        or not v["result"]["citable"]
        or blend_check_plan.fingerprint(data, scene, scope) != v["plan"]["token"]
    ):
        raise ValueError("仅可引用取法、来源和主键与本场一致且合计与分路均通过的独立核验")
    agent_probe.verify(service, db, project, v)
    return v


def bind(service, db, project, data, scene, edits, body):
    if "assemblyCheck" not in body:
        return
    if body.get("decision") != "组合采纳" or not edits or "layout" not in edits[0]:
        raise ValueError("组合核验只可用于本次组合评审")
    scope = blend_check_plan.material_scope(data, scene, edits)
    ref = body["assemblyCheck"]
    v = check_ref(service, db, project, data, scene, scope, ref)
    for action in edits:
        action["assemblyCheck"] = dict(id=v["id"], digest=v["digest"])
        action["evidence"] += (
            f" · {'演练' if v['demo'] else ''}组合核验 {v['id'][:12]} · 独立凭据 {v['result']['paired']} 组"
        )


def recheck(service, db, project, data):
    for scene, scope in data["review"]["scopes"].items():
        done = set()
        for v in scope["fields"].values():
            ref = v.get("assemblyCheck")
            if ref and ref["id"] not in done:
                check_ref(service, db, project, data, scene, scope, ref)
                done.add(ref["id"])


def handle(service, project, op, body, person):
    if person:
        person.require(project, RIGHTS[op])
    if op == "agentBlendCheckAsk":
        with service.db() as db:
            db.execute("BEGIN")
            data = agent_probe.load(db, project, body)
            scene = blend_check_plan.scene_for(data, body.get("scene"))["id"]
            v = record(db, project, data, scene, body.get("check"))
        return advice(v, body.get("model") is True)
    with service.db() as db:
        db.execute("BEGIN")
        data = agent_probe.load(db, project, body)
        scene = blend_check_plan.scene_for(data, body.get("scene"))["id"]
        if op == "agentBlendCheckList":
            rows = db.execute(
                """SELECT id,created,status FROM assembly_checks WHERE project=? AND proposal=? AND scene=?
                ORDER BY created DESC,rowid DESC LIMIT 100""",
                (project, data["id"], scene),
            )
            return dict(items=[dict(x) for x in rows])
        if op in ("agentBlendCheckRead", "agentBlendCheckFile"):
            selection = retrieve(db, project, data, scene, body.get("check"))
            if op == "agentBlendCheckFile":
                from . import blend_check_sheets

                return blend_check_sheets.export(selection)
            return selection
        if op in ("agentBlendCheckPlan", "agentBlendCheckForm"):
            plan, _, _ = blend_check_plan.prepare(db, project, data, body)
            if op == "agentBlendCheckForm":
                from . import blend_check_sheets

                return blend_check_sheets.template(plan, body.get("full") is True)
            return plan
        if op != "agentBlendCheck":
            raise ValueError("不支持的组合核验操作")
        expected, design, docs = inputs(db, project, data, body)
        actor = person.name if person else standards.actor(body)
    result = blend_check_compute.run(service, project, expected["plan"], design, expected["config"], docs)
    envelope = expected | dict(
        draft=data["digest"], proposal=data["id"], scene=scene, project=project, actor=actor, result=result
    )
    stamp = spec.digest(envelope)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if person:
            person.require(project, "batch")
        current = agent_probe.load(db, project, body)
        latest, _, _ = inputs(db, project, current, body)
        if expected != latest:
            raise ValueError("核验期间初稿或材料变化，请重试")
        for doc in docs.values():
            materials.verify(service, project, doc)
        old = db.execute(
            "SELECT id FROM assembly_checks WHERE project=? AND proposal=? AND stamp=?",
            (project, data["id"], stamp),
        ).fetchone()
        if old:
            return retrieve(db, project, current, scene, old["id"])
        ident = uuid4().hex
        created = int(time.time())
        value = envelope | dict(id=ident, created=created, stamp=stamp)
        db.execute(
            "INSERT INTO assembly_checks VALUES(?,?,?,?,?,?,?,?,?)",
            (
                ident,
                project,
                data["id"],
                scene,
                created,
                result["state"],
                stamp,
                standards.pack(value),
                spec.digest(value),
            ),
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [(d, ident, "组合核验 " + str(n)) for n, d in enumerate(docs, 1)],
        )
        return retrieve(db, project, current, scene, ident)


QUESTIONS = {
    "分路抵消": "先回看同一业务键下方向相反的分路差额，分别索取上游原始明细。核实渠道归属、重复出数、冲销记账及人工调整。",
    "部分抵消": "同一目标的不同分路存在正负偏差。分别核实每路的漏取和多取，保留毛差和剩余净差。",
    "分路不符": "按来源首行及业务键追到完整明细组。核实字段是否含息、各路换算单位和加减方向。",
    "合计差异": "核对合并范围和明细去重依据。缺行按零须有明确业务授权，不能以零替代缺失金额。",
    "凭据异常": "请独立核实凭据的唯一键、填列单位和各路小计自身是否平衡，再取同一时点的新凭据。",
    "覆盖差异": "按主表和凭据单侧行核对客户、报告日和币种，并核对曾被筛掉的业务。",
    "跨源重复": "请分别确认上游的流水编号范围和归属。同号业务是否为系统间镜像，需要统一主键还是另有独立编号依据。",
    "加工异常": "先按异常的来源别名和原行核对日期、关联粒度、空值政策和源字段精度。修正后重新核样。",
    "历史依赖": "请另取独立业务凭据。核实历史报送是否经过调整，并保留审批和调前记录。",
    "分路缺证": "请提供逐路独立凭据，尤其是本轮缺少非零贡献的来源。逐项确认取值单位、加减方向和来源边界。",
    "缺行策略": "请向相应业务岗核实未命中的实际原因，明确该业务应当留空、填零还是由台账补录。",
    "口径确认": "本次抽样合计和分路相符。请另外选取跨期、冲销、重号和空值样本，保留全量联调及独立签批。",
}


def advice(v, use_model):
    e = v["result"]
    blank = sum(not p["nonzero"] for m in e["metrics"] for p in m["parts"])
    duplicates = sum(r["count"] for r in e["problems"] if r["reason"] == "跨源流水重复")
    counts = {
        "分路抵消": e["offset"],
        "部分抵消": sum(m["mixed"] - m["offset"] for m in e["metrics"]),
        "分路不符": e["partErrors"],
        "合计差异": e["different"],
        "凭据异常": e["duplicate"] + e["invalid"],
        "覆盖差异": e["onlyMain"] + e["onlyControl"],
        "跨源重复": duplicates,
        "加工异常": e["issues"] - duplicates,
        "历史依赖": int(v["config"]["role"] == "历史报送"),
        "分路缺证": blank if v["config"]["full"] else len(e["metrics"]),
        "缺行策略": sum(s["missing"] or 0 for s in e["sources"]),
    }
    return agent_probe.prioritize(counts, QUESTIONS, use_model)
