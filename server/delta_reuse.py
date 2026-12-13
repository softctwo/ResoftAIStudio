"""Turn verified findings into selected, generic regression steps with project-private provenance."""

from __future__ import annotations
from collections import defaultdict
import json
import time

from . import delta_store as store, knowledge, reuse_patterns as library, standard_spec, collaboration
from .workbench import checked

KINDS = ("解决方案", "产品需求")
OPS = {"reusePlan", "reuseDraft", "reusePublish", "reuseLink"}


def verified(db, project, body):
    r = store.old_version(db, project, body)
    if not r or r["state"] != "已验证":
        raise ValueError("请先完成差异复核和处置验证，再整理复用内容")
    if r["demo"]:
        raise ValueError("演练批次不能作为公司经验或研发需求的依据")
    d = store.packet(db, r["id"], r["current"])
    if d["facts"]["run"]["demo"] or d["facts"]["run"]["id"] != r["run"]:
        raise ValueError("请核实调查来源")
    return r, d


def scopes(d):
    proof = d["proof"]
    facts = d["facts"]
    causes = proof["form"]["causes"]
    coverage = proof.get("coverage")
    if coverage and not coverage["complete"]:
        raise ValueError("逐笔原因尚未核实完整")
    by_ref = defaultdict(set)
    parts = defaultdict(set)
    if coverage:
        for row in coverage["items"]:
            for reason in row["causes"]:
                by_ref[row["ref"]].add(reason)
                parts[reason].add(row["id"])
    elif len(causes) == 1:
        for row in facts["items"]:
            by_ref[row["ref"]].add(causes[0])
    result = []
    for cause in causes:
        if cause not in library.PATTERNS:
            continue
        selected = sorted(ref for ref, values in by_ref.items() if cause in values)
        keys = set(selected)
        checks = set()
        if cause == "人工调整":
            checks.add("mandatory")
        if len(facts["run"]["fields"]) > 1:
            checks.add("key")
        if facts["run"].get("matrix"):
            checks.add("grid")
        if proof["form"]["route"] == "更正基准复测":
            checks.add("replacement")
        if any(len(by_ref[ref]) > 1 for ref in keys):
            checks.add("compound")
        for match in proof.get("matches", []):
            for row in match["rows"]:
                if row["ref"] not in keys:
                    continue
                checks.add("proof")
                if "aggregate" in match["config"]:
                    checks.add("rollup")
                    if row["offset"] != "0":
                        checks.add("offset")
        if coverage and any(e["offset"] and e["id"] in parts[cause] for e in coverage["items"]):
            checks.add("offset")
        result.append(
            dict(
                cause=cause,
                scope="逐笔分段" if coverage else "单因调查" if len(causes) == 1 else "调查整体",
                refs=selected,
                parts=len(parts[cause]),
                checks=[k for k in library.EXTRAS if k in checks],
            )
        )
    return result


def choose(options, body):
    topic = checked(body.get("cause", ""), 40)
    scope = next((s for s in options if s["cause"] == topic), None)
    if not scope:
        raise ValueError("请从已验证的原因选择一项")
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError("请选择解决方案或产品需求")
    included = body.get("checks", scope["checks"])
    if (
        not isinstance(included, list)
        or any(not isinstance(k, str) or k not in scope["checks"] for k in included)
        or len(set(included)) != len(included)
    ):
        raise ValueError("所选附加验收项与当前调查依据不对应")
    return topic, kind, [k for k in scope["checks"] if k in included]


def source(row, cause, kind, checks):
    return dict(
        id=row["id"],
        version=row["current"],
        digest=row["digest"],
        cause=cause,
        kind=kind,
        checks=checks,
        pattern=1,
    )


def proposals(db, project, row, options):
    related = defaultdict(list)
    for k in db.execute(
        """SELECT i.cause,i.kind,i.item,i.edition,i.revision,i.created,
        json_extract(k.content,'$.title') title,json_extract(k.content,'$.status') status,
        k.version FROM delta_publications i JOIN knowledge k ON i.item=k.id WHERE i.report=? AND i.revision=?""",
        (row["id"], row["current"]),
    ):
        related[k["cause"]].append(dict(k))
    for pending in db.execute(
        """SELECT id,content FROM knowledge_inbox WHERE project=? AND state='待复核'
        AND json_extract(content,'$.investigation.id')=?""",
        (project, row["id"]),
    ):
        data = json.loads(pending["content"])
        related[data["investigation"]["cause"]].append(
            dict(title=data["title"], status="待共享复核", kind=data["kind"], pending=pending["id"])
        )
    return [item | dict(links=related[item["cause"]]) for item in options]


def identical(db, data):
    for r in db.execute(
        "SELECT id,content FROM knowledge WHERE json_extract(content,'$.title')=?", (data["title"],)
    ):
        old = json.loads(r["content"])
        if all(old.get(k) == data[k] for k in ("kind", "area", "context", "solution", "acceptance")):
            return r["id"]
    return None


def candidates(db, data):
    items = collaboration.related(db, data)
    same = identical(db, data)
    if same and not any(v["id"] == same for v in items):
        r = db.execute("SELECT version,content FROM knowledge WHERE id=?", (same,)).fetchone()
        items.insert(
            0,
            dict(
                id=same,
                version=r["version"],
                title=data["title"],
                status=json.loads(r["content"])["status"],
                score=100,
            ),
        )
    return sorted(items, key=lambda it: it["id"] != same)


def prioritize(options, model):
    choices = {s["cause"]: [library.EXTRAS[k][0] for k in s["checks"]] for s in options}
    guide = dict(first=next(iter(choices), ""), mode="已验证原因", warning="")
    if not model or len(choices) < 2:
        return guide
    from . import local_model

    try:
        result = local_model._generate(
            "你负责监管项目复盘。仅依据已核实的原因类别与验收点，选择一个应优先防止复发的环节。优先考虑可验证的共性缺陷。不得判断个人意图或责任。",
            {"可复用核查场景": choices},
            {"first": {"type": "string", "enum": list(choices)}},
            60,
        )
        if result["first"] not in choices:
            raise ValueError("候选以外的建议")
        guide.update(first=result["first"], mode="本机模型建议")
    except (ValueError, RuntimeError, KeyError, OSError, TypeError):
        guide["warning"] = "模型未给出有效顺序，保留原核实顺序"
    return guide


def existing(db, src):
    if db.execute(
        """SELECT 1 FROM delta_publications
        WHERE report=? AND revision=? AND cause=? AND kind=?""",
        (src["id"], src["version"], src["cause"], src["kind"]),
    ).fetchone():
        raise ValueError("这项原因已有同类复用条目，请查看关联记录")


def validate(db, project, body, sources, data, old):
    src = body.get("investigation")
    if not isinstance(src, dict) or old or sources["ticket"] or sources["task"] or "diagnosisId" in body:
        raise ValueError("调查复用只支持独立的新增条目")
    row, d = verified(db, project, src)
    topic, kind, checks = choose(scopes(d), src)
    expected = source(row, topic, kind, checks)
    if standard_spec.digest(src) != standard_spec.digest(expected) or data != library.content(
        topic, kind, checks
    ):
        raise ValueError("调查复用稿必须与核实的模板和验收项一致，请重新生成")
    existing(db, src)
    if identical(db, data):
        raise ValueError("已有完全相同的内容，请核对并关联已有条目")
    sources["investigation"] = expected


def attach(db, project, sources, item, linked=False):
    src = sources["investigation"]
    old = db.execute("SELECT version FROM knowledge WHERE id=?", (item,)).fetchone()
    db.execute(
        """INSERT INTO delta_publications(report,revision,cause,kind,item,edition,created,method,preset)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            src["id"],
            src["version"],
            src["cause"],
            src["kind"],
            item,
            old["version"],
            int(time.time()),
            "关联" if linked else "发布",
            standard_spec.dump(src),
        ),
    )
    if (
        linked
        and src["kind"] == "产品需求"
        and not db.execute(
            "SELECT 1 FROM product_signals WHERE project=? AND item=?", (project, item)
        ).fetchone()
    ):
        db.execute("INSERT INTO product_signals VALUES(?,?,'',?)", (item, project, int(time.time())))


def project_links(db, project):
    refs = defaultdict(list)
    for row in db.execute(
        """SELECT p.item,p.report,p.revision,p.cause,p.method,p.edition
         FROM delta_publications p JOIN delta_reports r ON p.report=r.id
         WHERE r.project=? ORDER BY p.created DESC,p.rowid DESC""",
        (project,),
    ):
        refs[row["item"]].append(dict(row))
    return refs


def handle(db, service, project, body, person):
    op = body["op"]
    row, d = verified(db, project, body)
    options = scopes(d)
    if op == "reusePlan":
        topics = proposals(db, project, row, options)
        db.rollback()
        return dict(
            topics=topics,
            guide=prioritize(options, body.get("model") is True),
            extras={k: dict(label=v[0], test=v[1]) for k, v in library.EXTRAS.items()},
        )
    cause, kind, checks = choose(options, body)
    src = source(row, cause, kind, checks)
    data = library.content(cause, kind, checks)
    token = standard_spec.digest([src, data])
    matches = candidates(db, data)
    if op == "reuseDraft":
        for item in matches:
            old = knowledge.original(db, item)
            found = json.loads(old["content"])
            item.update(
                area=found["area"],
                context=found["context"],
                solution=found["solution"],
                acceptance=found["acceptance"],
                exact=all(
                    data[k] == found.get(k) for k in ("title", "area", "context", "solution", "acceptance")
                ),
            )
        return dict(token=token, content=data, candidates=matches)
    if body.get("confirmed") is not True or body.get("token") != token:
        raise ValueError("复用草稿有变化，请核对全文和来源后再确认")
    existing(db, src)
    if db.execute(
        """SELECT 1 FROM knowledge_inbox WHERE project=? AND state='待复核'
         AND json_extract(content,'$.investigation.id')=? AND json_extract(content,'$.investigation.cause')=?
         AND json_extract(content,'$.kind')=?""",
        (project, src["id"], cause, kind),
    ).fetchone():
        raise ValueError("当前草稿已进入共享复核，请先处理")
    if op == "reuseLink":
        target = knowledge.original(db, dict(id=body.get("item"), version=body.get("edition")))
        if not target or not any(v["id"] == target["id"] for v in matches):
            raise ValueError("请在同类相近条目中重新核对目标")
        attach(db, project, dict(investigation=src), target["id"], True)
        return dict(item=target["id"], mode="已关联")
    payload = data | dict(investigation=src, confirmed=True, actor=store.actor(body, person))
    if service.team_enabled or person or body.get("queue") is True:
        reply = collaboration._submit(db, project, payload, person)
        return dict(pending=reply["id"], mode="待共享复核")
    return dict(item=knowledge.publish(db, project, payload), mode="已发布")
