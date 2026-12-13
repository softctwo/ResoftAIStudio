"""Project interview kits. Answers are revisioned separately from Mapping edits."""

from __future__ import annotations
from uuid import uuid4
import json
import re
import time
import zlib
from . import (
    brief_questions as agent,
    brief_alignment,
    brief_names,
    brief_forms as forms,
    meeting_context as context,
    meeting_notes as notes,
    standards,
    standard_spec as spec,
)
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_versions(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),brief TEXT NOT NULL,revision INTEGER NOT NULL,
 created INTEGER NOT NULL,actor TEXT NOT NULL,member TEXT NOT NULL,kind TEXT NOT NULL,title TEXT NOT NULL,
 tab TEXT NOT NULL,day TEXT NOT NULL,version INTEGER NOT NULL,total INTEGER NOT NULL,answered INTEGER NOT NULL,
 resolved INTEGER NOT NULL,meeting TEXT NOT NULL,parent TEXT NOT NULL,digest TEXT NOT NULL,payload BLOB NOT NULL,
 UNIQUE(project,brief,revision)
);
CREATE INDEX IF NOT EXISTS brief_by_project ON brief_versions(project,created);
"""
META = "id,brief,revision,created,actor,kind,title,tab,day,version,total,answered,resolved,meeting,digest"
WRITES = brief_names.WRITES | {
    "briefSave",
    "briefNote",
    "briefMerge",
    "briefLaunch",
    "briefDraftSave",
    "briefPlanSave",
    "briefCarrySave",
}
ALIGN_READS = {"briefSyncPreview", brief_names.PREVIEW}
READS = ALIGN_READS | {
    "briefCarryIndex",
    "briefCarryPlan",
    "briefList",
    "briefSurvey",
    "briefPeers",
    "briefReplyBoard",
    "briefReplyRows",
    "briefReplySheet",
    "briefSurveySheet",
    "briefPlan",
    "briefCompose",
    "briefDetail",
    "briefSchedule",
    "briefForm",
    "briefCheck",
    "briefPreview",
    "briefDraftPlan",
    "briefDraftRows",
    "briefDraftSheet",
}


def header(r):
    return {k: r[k] for k in META.split(",")}


def read(row):
    try:
        p = standards.unpack(row["payload"])
    except (ValueError, zlib.error, json.JSONDecodeError, UnicodeError):
        raise ValueError("会前提纲损坏，请核实原始资料") from None
    record = {k: v for k, v in dict(row).items() if k not in ("digest", "payload")}
    if row["digest"] != spec.digest([record, p]):
        raise ValueError("会前提纲与归档摘要不符")
    return p


def load(db, project, key):
    row = db.execute(
        "SELECT * FROM brief_versions WHERE project=? AND id=?", (project, required(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目找不到该会前提纲")
    return row


def revisions(db, project, key):
    return [
        header(x)
        for x in db.execute(
            f"SELECT {META} FROM brief_versions WHERE project=? AND brief=? ORDER BY revision DESC",
            (project, key),
        )
    ]


def overview(db, project, body):
    needle = checked(body.get("q", ""), 100)
    offset = body.get("offset", 0)
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise ValueError("请核实提纲列表位置")
    rows = list(
        db.execute(
            f"""SELECT {META} FROM brief_versions b
        WHERE project=? AND NOT EXISTS (SELECT 1 FROM brief_versions x WHERE x.project=b.project AND x.brief=b.brief AND x.revision>b.revision)
        AND instr(lower(title||' '||tab||' '||actor),lower(?))>0 ORDER BY b.rowid DESC LIMIT 41 OFFSET ?""",
            (project, needle, offset),
        )
    )
    return dict(items=[header(r) for r in rows[:40]], more=len(rows) > 40)


def save(db, project, person, body, p, kind, prior=None, meeting=""):
    data = p["source"]
    answers = p["answers"]
    r = dict(
        id=uuid4().hex,
        project=project,
        brief=prior["brief"] if prior else uuid4().hex,
        revision=prior["revision"] + 1 if prior else 1,
        created=int(time.time()),
        actor=person.name if person else standards.actor(body),
        member=person.id if person else "",
        kind=kind,
        title=data["title"],
        tab=p["table"],
        day=data["day"],
        version=data["version"],
        total=len(p["cards"]),
        answered=len(answers),
        resolved=sum(v["resolved"] for v in answers.values()),
        meeting=meeting,
        parent=prior["digest"] if prior else "",
    )
    record = r | dict(digest=spec.digest([r, p]), payload=standards.pack(p))
    db.execute(
        """INSERT INTO brief_versions VALUES(:id,:project,:brief,:revision,:created,:actor,:member,:kind,
     :title,:tab,:day,:version,:total,:answered,:resolved,:meeting,:parent,:digest,:payload)""",
        record,
    )
    return detail(db, record, p, person)


def detail(db, r, p, person):
    return dict(
        record=header(r),
        own=not person or r["member"] == person.id,
        team=bool(person),
        latest=brief_alignment.latest(db, r["project"], p["source"])[1],
        history=revisions(db, r["project"], r["brief"]),
        packet=p,
        agenda=agent.schedule(p, p["answers"], 30),
    )


def contribution(card, value):
    text = value["answer"]
    if card["kind"] == agent.TABLE or card["kind"] == agent.FILTER:
        return card["label"] + "：" + re.sub(r"^" + re.escape(card["label"]) + r"\s*[:：]\s*", "", text)
    if card["kind"] == agent.RELATION:
        return text
    # The author supplies the source and operation. No wording from the generated
    # prompt, prior Mapping or candidate columns should enter this line.
    name = card["field"]
    if re.match(r"^" + re.escape(name) + r"(?![A-Za-z0-9_])", text, re.I):
        return text
    return name + "：" + text


def assemble(db, project, row, p, *, preview_book=None, prepared=None, binding=None):
    if p.get("defects"):
        raise ValueError("目标物理名尚未核定，请按字段 ID 核实「目标字段」，更新映射工作簿后再整理访谈")
    source = p["source"]
    edition = dict(preview_book=preview_book, prepared=prepared)
    original = context.build(db, project, source, preparing=True, **edition)
    if original.stamp != p["stamp"]:
        raise ValueError("字典、来源或目标接口已变化，请重新核实")
    if binding:
        if original.origin or original.related:
            raise ValueError("已有来源请在原访谈逐项核实")
        # The original stamp is checked above, before the new table is applied.
        source = source | dict(source=dict(asset=binding["asset"], table=binding["table"]))
    lines = original.text[:]
    refs = []
    for c in p["cards"]:
        k = c["keyId"]
        v = p["answers"].get(k)
        if not v:
            continue
        lines.append(
            f"〔答复记录〕{k} · {c['label']} · {v['status']} · {v['author']} · {v['day']} · {v['basis']}"
        )
        if not v["resolved"]:
            continue
        statement = contribution(c, v)
        lines.append(statement)
        refs.append(dict(key=k, subject=c["label"], line=len(lines), text=statement))
    if not refs:
        raise ValueError("请先记录至少一项已答复内容。待补证记录不会作为字段取数依据。")
    notes.paragraphs("\n".join(lines))
    ctx = context.build(db, project, source | dict(text="\n".join(lines)), **edition)
    a = context.analyze(ctx)
    from . import meetings

    plan = meetings.opening(a)
    # All proposed fields and links remain unacknowledged. Pending answers cannot become ready through this path.
    counts = dict(
        statements=len(refs),
        topics=sum(bool(v) for v in plan["topics"].values()),
        fields=len(a["fields"]),
        candidates=sum(c["action"] != "待追问" for c in plan["picks"]),
        pending=row["total"] - row["resolved"],
    )
    preview = dict(refs=refs, counts=counts, token=spec.digest([row["digest"], ctx.stamp, plan]))
    return preview, dict(
        analysis=a, plan=plan, brief=dict(id=row["id"], revision=row["revision"], digest=row["digest"])
    )


def handle(db, project, person, body):
    op = body["op"]
    if op in ("briefDraftPlan", "briefDraftRows", "briefDraftSheet", "briefDraftSave"):
        from . import brief_drafts

        return brief_drafts.handle(db, project, body, person)
    if op in ("briefCarryIndex", "briefCarryPlan", "briefCarrySave"):
        from . import brief_carry

        return brief_carry.handle(db, project, body, person)
    if op in ("briefReplyBoard", "briefReplyRows", "briefReplySheet"):
        from . import brief_consistency

        return brief_consistency.handle(db, project, body)
    if op in ("briefSurvey", "briefPeers", "briefSurveySheet", "briefPlan", "briefPlanSave"):
        from . import brief_survey

        return brief_survey.handle(db, project, person, body)
    if op == "briefList":
        return overview(db, project, body)
    if op in ("briefCompose", "briefSave"):
        ctx = context.build(db, project, body.get("input"), preparing=True)
        p = agent.compose(ctx) | dict(answers={}, change={})
        if op == "briefCompose":
            return dict(packet=p, agenda=agent.schedule(p, {}, 30), history=[])
        if body.get("tag") != p["tag"]:
            raise ValueError("提纲预览已变化，请重新核对")
        return save(db, project, person, body, p, "建立提纲")
    row = load(db, project, body.get("id"))
    p = read(row)
    if op == "briefDetail":
        return detail(db, row, p, person)
    if op == "briefSchedule":
        db.rollback()
        return agent.schedule(
            p, p["answers"], body.get("minutes", 30), body.get("focus", ""), body.get("model") is True
        )
    if op == "briefForm":
        return forms.download(row, p, body.get("role", forms.ALL))
    if revisions(db, project, row["brief"])[0]["id"] != row["id"] or row["digest"] != body.get("digest"):
        raise ValueError("会前提纲已有其他版本，请查看最新版后重试")
    if row["meeting"]:
        raise ValueError("本版已转为访谈草稿，请从访谈继续追问")
    if op in ALIGN_READS or op in brief_names.WRITES:
        result = brief_names.handle(db, project, row, p, body, person)
        if op in ALIGN_READS:
            return result
        kind, updated = result
        return save(db, project, person, body, updated, kind, row)
    if row["kind"] == brief_names.PENDING:
        raise ValueError("提纲核名待复核，请先完成复核或撤回")
    if op == "briefNote":
        key = required(body.get("key"), 20)
        if not any(c["keyId"] == key for c in p["cards"]):
            raise ValueError("本次提纲没有该问题")
        new = forms.parse(body.get("answer"))
        if new == p["answers"].get(key):
            raise ValueError("该题的答复未变化")
        if key in p["answers"] and body.get("confirmed") is not True:
            raise ValueError("请核对历史答复并确认更正")
        p["answers"][key] = new
        p.get("holds", {}).pop(key, None)
        p["change"] = dict(keys=[key])
        return save(db, project, person, body, p, "现场记录", row)
    if op in ("briefCheck", "briefMerge"):
        if brief_alignment.latest(db, project, p["source"])[1]["stale"]:
            raise ValueError("提纲绑定的工作簿或来源字典已更新，请先核对版本")
        data, sha = forms.load(body)
        base = load(db, project, data[forms.INTRO][1][1])
        if base["brief"] != row["brief"] or base["revision"] > row["revision"]:
            raise ValueError("本表不属于当前提纲，请核对访谈记录")
        origin = read(base)
        if origin["tag"] != p["tag"]:
            raise ValueError("题目已变化，请核实版本")
        plan = forms.inspect(data, base, origin, p["answers"], sha)
        plan["token"] = spec.digest([row["digest"], plan])
        if op == "briefCheck":
            return plan
        standards.confirm(body, plan["token"])
        changes = forms.chosen(plan, body)
        p["answers"].update(changes)
        for key in changes:
            p.get("holds", {}).pop(key, None)
        p["change"] = dict(keys=list(changes), sha=sha, role=plan["role"], base=base["revision"])
        return save(db, project, person, body, p, "回收答复", row)
    if op in ("briefPreview", "briefLaunch"):
        preview, packet = assemble(db, project, row, p)
        if op == "briefPreview":
            return preview
        standards.confirm(body, preview["token"])
        from . import meetings

        m = meetings.save(
            db,
            project,
            person,
            uuid4().hex,
            1,
            body | dict(note=f"来自会前提纲 {row['brief'][:8]} R{row['revision']}，待逐项核实"),
            "草稿",
            packet,
        )
        p["change"] = dict(keys=[], meeting=m["id"])
        return save(db, project, person, body, p, "转访谈草稿", row, m["id"])
    raise ValueError("请选择会前访谈操作")
