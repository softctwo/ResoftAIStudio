"""Version-pinned, project-private initial Mapping drafts, including ambiguous and absent sources."""

from __future__ import annotations

from collections import Counter
import json
import time
from uuid import uuid4
import zlib

from . import (
    agent_discover as discovery,
    agent_review,
    agent_blind,
    scenario_routes,
    agent_probe,
    agent_blend_check,
    agent_fields,
    agent_reason,
    operations,
    standard_spec as spec,
)
from .reconciliation import required
from . import prior_lookup, prior_store

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS mapping_proposals(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),
 target TEXT NOT NULL,base INTEGER NOT NULL,created INTEGER NOT NULL,creator TEXT NOT NULL,actor TEXT NOT NULL,
 digest TEXT NOT NULL,brief TEXT NOT NULL,data BLOB NOT NULL,
 FOREIGN KEY(project,base) REFERENCES mapping_books(project,version)
);
CREATE INDEX IF NOT EXISTS proposal_target ON mapping_proposals(project,target,created);
"""
    + scenario_routes.SCHEMA
    + agent_probe.SCHEMA
    + agent_blend_check.SCHEMA
    + agent_review.SCHEMA
    + prior_store.SCHEMA
)
OPS = (
    agent_review.OPS
    | set(agent_blind.RIGHTS)
    | set(scenario_routes.RIGHTS)
    | set(prior_store.RIGHTS)
    | set(agent_probe.RIGHTS)
    | set(agent_blend_check.RIGHTS)
    | {"priorMatch", "agentScan", "agentDraft", "agentList", "agentDetail", "agentSheet", "agentOpinion"}
)


def discovery_scope(db, targets, pins, chosen):
    report, index = discovery.discover(db, targets, pins, wanted=chosen)
    mains = [index[k] for k in chosen if k in index]
    if len(mains) != len(chosen):
        raise ValueError("部分候选已失效，请重新分析")
    helpers = [
        t
        for k, t in index.items()
        if t["role"] in ("补充属性", "明细汇总")
        and k not in chosen
        and t["columns"] <= 4096
        and t["hits"]
        and "历史或中间表" not in t["risks"]
    ]
    helpers.sort(key=discovery.order)
    return report, mains, helpers, index


def generate(db, project, body):
    book, _, targets, pins = discovery.context(db, project, body)
    if pins["token"] != body.get("token"):
        raise ValueError("目标定义、业务范围或字典已变更，重新分析后再生成")
    chosen = body.get("sources")
    if (
        not isinstance(chosen, list)
        or not 1 <= len(chosen) <= discovery.HARD_LIMIT
        or not all(isinstance(k, str) and len(k) == 24 for k in chosen)
        or len(set(chosen)) != len(chosen)
    ):
        raise ValueError("请选择 1 至 12 张不同主表，每张主表各拟一个取数场景")
    if len(chosen) * len(targets) > 3200:
        raise ValueError("单次草案最多分析 3,200 项字段取法，请分批选择主表")
    report, mains, helpers, index = discovery_scope(db, targets, pins, chosen)
    report.pop("candidates")
    profile = discovery.scene_profile(targets)
    cache = {}
    priors = prior_lookup.requested(body, chosen)
    hints = {}
    if "metadataStamp" in body:
        if priors:
            raise ValueError("盲测与历史参考须分开生成，避免混用")
        hints = agent_blind.carry(db, project, pins, targets, body["metadataStamp"], mains)
    branches = []
    for t in mains:
        candidates = helpers[:36]
        if priors.get(t["id"], {}).get("kind") == "assembly-v1":
            from . import prior_recipes

            candidates = prior_recipes.focus(db, project, pins, t, candidates, index, priors[t["id"]], chosen)
        branch = agent_fields.branch(db, targets, profile, t, candidates, cache)
        if hints:
            agent_blind.followup.attach(branch, hints[t["id"]])
        if t["id"] in priors:
            prior_lookup.bind(db, project, pins, targets, branch, priors[t["id"]], cache[t["id"]][0])
        branch["id"] = "SC_" + spec.digest([pins["target"], t["id"]])[:10].upper()
        branches.append(branch)
    if not any(any(row["options"] or row.get("hypotheses") for row in b["rows"]) for b in branches):
        raise ValueError("所选主表均没有可核对的来源列，请补充业务说明或改选字典")
    counts = dict(Counter(r["status"] for b in branches for r in b["rows"]))
    brief = dict(
        table=pins["table"],
        label=pins["label"],
        branches=len(mains),
        columns=len(targets),
        items=len(branches) * len(targets),
        stats=counts,
        systems=len({t["asset"] for t in mains}),
    )
    existing = [
        dict(
            id=k, name=s[2], line=n, owner=s[4], where=s[3], filled=sum(any(v[2:]) for _, v in book.links[k])
        )
        for k, (n, s) in book.scenes.items()
        if s[1] == pins["target"]
    ]
    return dict(
        pins=pins,
        brief=brief,
        targets=targets,
        report=report,
        branches=branches,
        existing=existing,
        helpers=len(helpers),
        usedHelpers=min(len(helpers), 36),
        **(dict(metadataStamp=body["metadataStamp"]) if hints else {}),
    )


def current(db, project, pins):
    try:
        _, _, _, now = discovery.context(db, project, pins)
        return pins["token"] == now["token"]
    except ValueError:
        return False


def get(db, project, ident):
    row = db.execute(
        "SELECT * FROM mapping_proposals WHERE project=? AND id=?",
        (project, required(ident, 40, "请选择初版 Mapping")),
    ).fetchone()
    if not row:
        raise ValueError("本项目找不到该版分析")
    return row


def public(row):
    return {k: row[k] for k in ("id", "base", "target", "created", "actor", "digest")} | dict(
        brief=json.loads(row["brief"])
    )


def packet(row):
    data = json.loads(zlib.decompress(row["data"]))
    if spec.digest(data) != row["digest"]:
        raise ValueError("分析快照校验不符，请恢复备份")
    return data


def detail(db, row):
    data = packet(row)
    packet_data = public(row) | data | dict(current=current(db, row["project"], data["pins"]))
    if not prior_lookup.alive(db, row["project"], data):
        packet_data.update(current=False, withdrawn=True)
    # Only the server needs the donor pointers to detect withdrawn approvals.
    for b in packet_data["branches"]:
        b.get("prior", {}).pop("refs", None)
    return packet_data | dict(review=agent_review.status(db, packet_data))


def draft(service, project, body, person):
    actor = person.name if person else required(body.get("actor"), 40, "请填写分析人")
    creator = person.id if person else actor
    with service.db() as db:
        db.execute("BEGIN")
        operations._require_project(db, project)
        data = generate(db, project, body)
    if body.get("model") is True:
        data["opinion"] = agent_reason.plan(data["pins"], data["targets"], data["branches"])
    payload = spec.dump(data).encode()
    if len(payload) > 18_000_000:
        raise ValueError("草案候选过多，请按来源系统拆分本轮分析")
    digest = spec.digest(data)
    pins = data["pins"]
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        operations._require_project(db, project)
        if not prior_lookup.alive(db, project, data):
            raise ValueError("历史参考已停用，请重新核对适用范围")
        if not current(db, project, pins):
            raise ValueError("分析期间工作簿或字典版本已变化，请重新分析")
        prev = db.execute(
            "SELECT id FROM mapping_proposals WHERE project=? AND target=? AND creator=? AND digest=?",
            (project, pins["target"], creator, digest),
        ).fetchone()
        if prev:
            return detail(db, get(db, project, prev["id"]))
        ident = uuid4().hex
        db.execute(
            "INSERT INTO mapping_proposals VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                project,
                pins["target"],
                pins["version"],
                int(time.time()),
                creator,
                actor,
                digest,
                spec.dump(data["brief"]),
                zlib.compress(payload, 4),
            ),
        )
        return detail(db, get(db, project, ident))


def handle(service, project, op, body, person):
    if op in agent_blend_check.RIGHTS:
        return agent_blend_check.handle(service, project, op, body, person)
    if op in agent_probe.RIGHTS:
        return agent_probe.handle(service, project, op, body, person)
    if op == "agentDraft":
        if "metadataStamp" in body and person:
            person.require(project, "analysis")
        return draft(service, project, body, person)
    with service.db() as db:
        writes = prior_store.WRITES | scenario_routes.WRITES | {"agentReview", "agentApply"}
        db.execute("BEGIN IMMEDIATE" if op in writes else "BEGIN")
        operations._require_project(db, project)
        if op in scenario_routes.RIGHTS:
            return scenario_routes.execute(db, project, op, body, person)
        if op in agent_blind.RIGHTS:
            if person and op == "agentBlindFile":
                person.require(project, "analysis")
            return agent_blind.execute(db, project, op, body)
        if op in prior_store.RIGHTS:
            return prior_store.operate(db, project, op, body, person)
        if op == "priorMatch":
            if person:
                person.require(project, "analysis")
            return prior_lookup.preview(db, project, body)
        if op == "agentScan":
            return discovery.scan(db, project, body)
        if op == "agentList":
            target = required(body.get("target"), 200, "请选择目标表")
            return dict(
                items=[
                    public(row)
                    for row in db.execute(
                        """SELECT id,base,target,created,actor,digest,brief
              FROM mapping_proposals WHERE project=? AND target=? ORDER BY created DESC,rowid DESC LIMIT 60""",
                        (project, target),
                    )
                ]
            )
        row = get(db, project, body.get("id"))
        data = detail(db, row)
        if op == "agentDetail":
            return data
        if data["digest"] != body.get("digest"):
            raise ValueError("分析依据已更改，请刷新")
        if op in agent_review.OPS:
            return agent_review.operate(db, row, data, body, person, op, service)
        if op == "agentSheet":
            from . import agent_sheet

            return agent_sheet.export(data)
    if op == "agentOpinion":
        branch = next((b for b in data["branches"] if b["id"] == body.get("scene")), None)
        if not branch:
            raise ValueError("请选择本次分析中的来源场景")
        for t, r in zip(data["targets"], branch["rows"], strict=True):
            if t["id"] == body.get("field"):
                return agent_reason.field(data["pins"], t, branch, r)
        raise ValueError("请选择本次分析的目标字段")
    raise ValueError("无效分析操作")
