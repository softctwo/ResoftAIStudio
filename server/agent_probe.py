"""Evidence-only checks of proposed amounts, before IT-Mapping approval or customer ETL."""

from __future__ import annotations
import time
from uuid import uuid4
from . import access, probe_design, probe_compute, materials, operations, standards, standard_spec as spec
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposal_probes(
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), proposal TEXT NOT NULL REFERENCES mapping_proposals(id),
 created INTEGER NOT NULL, field TEXT NOT NULL, stamp TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS probe_by_proposal ON proposal_probes(project,proposal,field,created);
CREATE UNIQUE INDEX IF NOT EXISTS probe_unique ON proposal_probes(project,proposal,stamp);
"""
RIGHTS = {key: value[0] for key, value in access.INTERVIEWS.items() if key.startswith("agentProbe")}


def load(db, project, body):
    from . import mapping_agent

    operations._require_project(db, project)
    row = mapping_agent.get(db, project, body.get("id"))
    if body.get("digest") != row["digest"]:
        raise ValueError("初稿版本已变化")
    return mapping_agent.detail(db, row)


def record(db, project, data, ident):
    r = db.execute(
        "SELECT * FROM proposal_probes WHERE project=? AND proposal=? AND id=?",
        (project, data["id"], required(ident, 40, "请选择核样记录")),
    ).fetchone()
    if not r:
        raise ValueError("找不到此版初稿的核样记录")
    value = standards.unpack(r["payload"])
    if (
        any(r[k] != value[k] for k in ("id", "project", "proposal", "created", "field", "stamp"))
        or spec.digest(value) != r["digest"]
        or data["digest"] != value["draft"]
    ):
        raise ValueError("样本核验记录校验失败，请核对备份")
    return value | dict(digest=r["digest"])


def show(db, project, data, key):
    value = record(db, project, data, key)
    plan = probe_design.describe(data, value["field"])
    return value | dict(current=plan["available"] and probe_design.stamp(data, plan) == value["scope"])


def verify(service, db, project, value):
    cfg = value["config"]
    for x in [cfg["baseline"], *cfg["bindings"].values()]:
        doc = materials.get(db, project, x["id"])
        if x["sha"] != doc["sha"]:
            raise ValueError("核样原件登记已变化")
        materials.verify(service, project, doc)
        materials.require_current(db, project, x, cfg["day"])


def corroborate(service, db, project, data, scene, edit, request):
    if not isinstance(request, dict) or edit["decision"] != "采纳" or not edit["field"]:
        raise ValueError("核样证据只可引用到单列采纳")
    observed = show(db, project, data, request.get("id"))
    if (
        not observed["current"]
        or observed["digest"] != request.get("digest")
        or observed["field"] != edit["field"]
    ):
        raise ValueError("核样与本轮场景、目标或主键已不一致，须重新核实")
    part = next((p for p in observed["evidence"]["branches"] if p["scene"] == scene), None)
    item = next((c for c in (part or {}).get("columns", []) if c["option"] == edit["option"]), None)
    if not item:
        raise ValueError("该候选不在引用的核样范围内")
    verify(service, db, project, observed)
    source = observed["config"]["role"]
    summary = f"{source} {item['equal']} 笔相符 / {item['different']} 笔不符 / {item['invalid']} 笔金额无效"
    ref = dict(
        id=observed["id"],
        digest=observed["digest"],
        summary=summary,
        status=part["status"],
        demo=observed["demo"],
    )
    return ref


def bind(service, db, project, data, scene, edits, body):
    if "probe" not in body:
        return
    if body.get("decision") != "采纳" or len(edits) != 1:
        raise ValueError("逐列引用核样，不接受批量采纳")
    v = edits[0]
    ref = corroborate(service, db, project, data, scene, v, body["probe"])
    v["probe"] = ref
    v["evidence"] += (
        f" · {'演练' if ref['demo'] else ''}核样 {ref['id'][:12]} · {ref['summary']} · {ref['status']}"
    )


def recheck(service, db, project, data):
    for scene, scope in data["review"]["scopes"].items():
        for edit in scope["fields"].values():
            if (
                "probe" in edit
                and corroborate(service, db, project, data, scene, edit, edit["probe"]) != edit["probe"]
            ):
                raise ValueError("请先重新核实已引用的样本依据")


def handle(service, project, op, body, person):
    if person:
        person.require(project, RIGHTS[op])
    if op == "agentProbePractice":
        from . import probe_lab

        with service.db() as db:
            operations._require_project(db, project)
        return probe_lab.download()
    with service.db() as db:
        db.execute("BEGIN")
        data = load(db, project, body)
        if op == "agentProbePlan":
            plan = probe_design.describe(data, body.get("field", ""))
            rows = db.execute(
                """SELECT id,created FROM proposal_probes WHERE project=? AND proposal=? AND field=?
                ORDER BY created DESC,rowid DESC LIMIT 60""",
                (project, data["id"], plan["field"]),
            )
            return plan | dict(history=[dict(r) for r in rows])
        if op != "agentProbe":
            selected = show(db, project, data, body.get("probe"))
            if op == "agentProbeRead":
                return selected
            if op == "agentProbeFile":
                from . import probe_lab

                return probe_lab.export(selected)
        else:
            plan, cfg, docs, demo = probe_design.prepare(db, project, data, body)
            actor = person.name if person else standards.actor(body)
    if op == "agentProbeModel":
        return advise(selected["evidence"], selected["config"]["role"], body.get("model") is True)
    # Scans run in a private disposable database, without a lock on the project store.
    evidence = probe_compute.scan(service, project, plan, cfg, docs)
    pins = probe_design.stamp(data, plan)
    stamp = spec.digest(["amount-probe-v1", project, data["id"], cfg, demo, pins, actor, evidence])
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = load(db, project, body)
        if person:
            person.require(project, "batch")
        latest, options, _, now_demo = probe_design.prepare(db, project, current, body)
        if now_demo != demo or latest != plan or cfg != options:
            raise ValueError("扫描期间分析依据变更，请重新核实")
        for doc in docs:
            materials.verify(service, project, doc)
        old = db.execute(
            "SELECT id FROM proposal_probes WHERE project=? AND proposal=? AND stamp=?",
            (project, data["id"], stamp),
        ).fetchone()
        if old:
            return show(db, project, current, old["id"])
        ident = uuid4().hex
        created = int(time.time())
        value = dict(
            id=ident,
            project=project,
            proposal=data["id"],
            draft=data["digest"],
            stamp=stamp,
            actor=actor,
            scope=pins,
            created=created,
            field=plan["field"],
            plan=plan,
            config=cfg,
            demo=demo,
            evidence=evidence,
        )
        db.execute(
            "INSERT INTO proposal_probes VALUES(?,?,?,?,?,?,?,?)",
            (
                ident,
                project,
                data["id"],
                created,
                plan["field"],
                stamp,
                standards.pack(value),
                spec.digest(value),
            ),
        )
        db.executemany(
            "INSERT INTO material_uses VALUES(?,?,?)",
            [(x["id"], ident, "Mapping 样本 " + str(i + 1)) for i, x in enumerate(docs)],
        )
        return show(db, project, current, ident)


QUESTIONS = {
    "主键重号": "核对借据编号是否跨系统重复，提供一笔同号的业务实例，确认是否需要机构维度、来源标记或去重。",
    "覆盖差异": "请按相同范围提供两侧快照，说明缺行、报告日和币种，以及过滤条件未纳入的业务。",
    "金额无效": "请提供金额为空、精度超限或分值异常的原始记录，核实缺失值政策与换算精度。",
    "金额反例": "请用不符行的借据和业务凭据核实还本、利息、核销或冲销如何影响应计本金。",
    "列间同值": "请提供两列实际取值不同、且有独立凭据的业务，优先选择部分还本或状态变更日。",
    "历史依赖": "请另取独立业务凭据，核实历史报送是否经过人工调整，保留审批与调前记录。",
    "范围与单位": "请确认各场景的出数条件、币种、金额单位和时点，补一笔边界样本。",
    "口径确认": "请按原件行号回看凭据与候选取法，核实正常、跨期和冲销时点是否同样适用。",
}


def advise(evidence, role, use_model):
    data = evidence["branches"]
    stats = evidence["totals"]
    cols = [c for b in data for c in b["columns"]]
    counts = {
        "主键重号": sum(stats[k] for k in ("crossKeys", "repeatKeys", "repeatBaseline")),
        "覆盖差异": int(not evidence["covered"]),
        "金额无效": sum(c["invalid"] for c in cols) + evidence["baseline"]["invalidBaseline"],
        "金额反例": sum(c["different"] for c in cols),
        "列间同值": sum(b["status"] in ("样本无法区分", "缺有效反例") for b in data),
        "历史依赖": int(role == "历史报送"),
        "范围与单位": sum(b["status"] in ("范围待核", "单位待核", "无可核候选") for b in data),
    }
    return prioritize(counts, QUESTIONS, use_model)


def prioritize(counts, questions, use_model):
    from . import local_model

    topics = [k for k, n in counts.items() if n] or ["口径确认"]
    mode = "规则研判"
    if use_model and len(topics) > 1:
        try:
            response = local_model._generate(
                "你是报送实施复核员，根据核样风险类型及命中计数，选择最值得优先访谈的一类。不判断金额和字段正误。",
                {k: counts[k] for k in topics},
                {"focus": {"type": "string", "enum": topics}},
                64,
            )
            name = response["focus"]
            if name not in topics:
                raise ValueError
            topics = [name] + [k for k in topics if k != name]
            mode = "本机模型排序"
        except (ValueError, KeyError, TypeError, OSError):
            mode = "模型不可用，保留规则排序"
    return dict(mode=mode, items=[dict(topic=t, n=counts.get(t, 0), ask=questions[t]) for t in topics])
