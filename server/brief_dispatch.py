"""Freeze independent questions from selected interviews into one workbook per role."""

from __future__ import annotations
from collections import Counter
import io
import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_STORED
import zlib

from . import (
    brief_alignment,
    brief_names,
    brief_focus,
    brief_forms as forms,
    brief_questions as questions,
    brief_progress,
    brief_targeted,
    briefings,
    handover,
    interviews,
    mapping_excel as xls,
    meeting_context,
    standards,
    standard_spec as spec,
)
from .reconciliation import required
from .workbench import checked

WRITES = {"briefDispatchSave", "briefDispatchStop"}
OPS = WRITES | {"briefPool", "briefDispatchPlan", "briefDispatch", "briefDispatches", "briefDispatchFile"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_dispatches(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),created INTEGER NOT NULL,
 member TEXT NOT NULL,actor TEXT NOT NULL,title TEXT NOT NULL,owner TEXT NOT NULL,
 due TEXT NOT NULL,mode TEXT NOT NULL,scenes INTEGER NOT NULL,total INTEGER NOT NULL,
 demo INTEGER NOT NULL,digest TEXT NOT NULL,payload BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS brief_dispatch_project ON brief_dispatches(project,created);
CREATE TABLE IF NOT EXISTS brief_dispatch_stops(
 dispatch TEXT PRIMARY KEY REFERENCES brief_dispatches(id),created INTEGER NOT NULL,
 member TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,digest TEXT NOT NULL
);
"""
CAP = 200
LIMIT = 6000
META = "id,created,actor,title,owner,due,mode,scenes,total,demo,digest"
INTRO = "分岗说明"
REGISTER = "场次清单"
FORM = "岗位答复"
GUIDE = forms.GUIDE
SHEETS = {INTRO, REGISTER, FORM, GUIDE}
HEADER = ["场次题号", "场景 / 目标表", *forms.HEADER[2:]]


def offset(body):
    n = body.get("offset", 0)
    if type(n) is not int or not 0 <= n <= 1_000_000:
        raise ValueError("请核实页码")
    return n


def locked(db, row, packet, tag=None):
    if row["meeting"]:
        return "已转访谈"
    if row["kind"] == brief_names.PENDING:
        return "核名待复核"
    if brief_alignment.latest(db, row["project"], packet["source"])[1]["stale"]:
        return "需衔接新版"
    if tag is not None and packet["tag"] != tag:
        return "问题已变化"
    return ""


def pool(db, project, body):
    subject = body.get("subject", "open")
    if not isinstance(subject, str) or subject not in ("open", "all", *brief_focus.MODES):
        raise ValueError("请确认发放题目范围")
    indexed = brief_focus.index(db, project, subject)
    start = offset(body)
    q = checked(body.get("q", ""), 100)
    rows = db.execute(
        f"""SELECT *,{brief_progress.DEMO} AS demo FROM brief_versions b
        WHERE project=? AND NOT EXISTS (SELECT 1 FROM brief_versions x WHERE x.project=b.project
        AND x.brief=b.brief AND x.revision>b.revision)
        AND instr(lower(title||' '||tab||' '||actor),lower(?))>0
        ORDER BY b.rowid DESC LIMIT ? OFFSET ?""",
        (project, q, CAP + 1, start),
    )
    items = []
    more = False
    for row in rows:
        if len(items) >= CAP:
            more = True
            break
        data = dict(row)
        demo = bool(data.pop("demo"))
        packet = briefings.read(data)
        state = locked(db, data, packet)
        matched = Counter()
        if not state and subject in brief_focus.MODES:
            matched.update(x["role"] for x in brief_focus.select(packet, subject, indexed).values())
        pending = Counter()
        roles = Counter()
        for c in packet["cards"]:
            roles[c["role"]] += 1
            if not packet["answers"].get(c["keyId"], {}).get("resolved"):
                pending[c["role"]] += 1
        items.append(
            briefings.header(row)
            | dict(
                demo=demo,
                hold=state,
                pending=dict(pending),
                matched=dict(matched),
                roles=dict(roles),
                scene=packet["source"].get("scene", ""),
            )
        )
    return dict(
        items=items,
        offset=start,
        more=more,
        roles=questions.ROLES,
        gaps=brief_focus.GAPS,
        tags=brief_focus.TAGS,
    )


def selection(values, allowed, cap, message):
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= cap
        or any(not isinstance(x, str) or not x or (allowed and x not in allowed) for x in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError(message)
    return values


MODES = {
    "open": "未答复和需补证",
    "all": "全部问题",
    "need": "仅需补证",
    "blank": "仅未答复",
    "topic": "答复核查 · 选定原题",
    **brief_focus.MODES,
}


def batch_info(body):
    mode = body.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("请确认发放题目范围")
    title = required(body.get("title"), 80, "请填写分发批次名称")
    owner = required(body.get("owner"), 40, "请填写回收负责人")
    due = meeting_context.date(body.get("due"))
    if due < interviews._today():
        raise ValueError("回收截止日期不能早于今天")
    if not owner.isprintable() or not title.isprintable():
        raise ValueError("批次名称及负责人请使用单行纯文本")
    return dict(title=title, owner=owner, due=due, mode=mode)


def follow_plan(db, project, body, info):
    """Reissue only in-scope unanswered questions. Never extend a former recipient's scope."""
    row, data, stopped = load(db, project, body["follow"])
    if row["mode"] == "topic" or info["mode"] == "topic":
        raise ValueError("单项补访请重新进入答复核查选择原题")
    if stopped:
        raise ValueError("原批次已停发，请重新编排")
    role = body.get("role")
    if not isinstance(role, str) or (role != forms.ALL and role not in data["counts"]):
        raise ValueError("请选择原批次内的岗位")
    mode = info["mode"]
    if mode not in ("open", "need", "blank"):
        raise ValueError("补访请只选择未答或需补证")
    members = []
    skipped = []
    counts = Counter()
    for scope in data["members"]:
        if role != forms.ALL and role not in scope["entries"]:
            continue
        base, packet, hold = current(db, project, scope)
        if hold:
            skipped.append(dict(code=scope["code"], reason=hold))
            continue
        entries = {}
        for assigned, keys in scope["entries"].items():
            if role not in (assigned, forms.ALL):
                continue
            for key in keys:
                a = packet["answers"].get(key)
                if a and a["resolved"] or a and mode == "blank" or not a and mode == "need":
                    continue
                entries.setdefault(assigned, []).append(key)
                counts[assigned] += 1
        if not entries:
            continue
        members.append(
            scope
            | brief_focus.narrow(scope, entries)
            | dict(id=base["id"], digest=base["digest"], revision=base["revision"], entries=entries)
        )
    if not members:
        raise ValueError("所选范围没有可继续发放的待答问题，请刷新进度")
    previous = dict(id=row["id"], digest=row["digest"], role=role, skipped=skipped)
    return info | dict(
        demo=row["demo"],
        scenes=len(members),
        total=sum(counts.values()),
        members=members,
        counts=dict(counts),
        follow=previous,
    )


def plan(db, project, body):
    info = batch_info(body)
    if "review" in body and info["mode"] != "topic":
        raise ValueError("单项补访只能按选定原题生成")
    if "follow" in body:
        return follow_plan(db, project, body, info)
    mode = info["mode"]
    if mode not in ("all", "open", "topic", *brief_focus.MODES):
        raise ValueError("新发放请使用全部或未答复和需补证")
    ids = selection(body.get("ids"), None, CAP, "请选择 1 至 200 份独立提纲")
    indexed = brief_focus.index(db, project, mode)
    focus = {}
    if mode == "topic":
        if "roles" in body:
            raise ValueError("原题的岗位不能另行指定")
        focus, info["review"] = brief_targeted.scope(db, project, body, ids)
        roles = questions.ROLES
    else:
        roles = selection(body.get("roles"), questions.ROLES, 4, "请选择需要发放的岗位")
    members = []
    counts = Counter()
    demo = None
    seen = set()
    for ix, key in enumerate(ids, 1):
        base = briefings.load(db, project, key)
        if (
            base["brief"] in seen
            or db.execute(
                "SELECT 1 FROM brief_versions WHERE project=? AND brief=? AND revision>?",
                (project, base["brief"], base["revision"]),
            ).fetchone()
        ):
            raise ValueError("提纲已有新版或选择重复，请刷新后重选")
        seen.add(base["brief"])
        packet = briefings.read(base)
        msg = locked(db, base, packet)
        if msg:
            raise ValueError(f"第 {ix} 份提纲{msg}，请先处理")
        sample = int(
            db.execute(
                f"SELECT {brief_progress.DEMO} FROM brief_versions WHERE id=?", (base["id"],)
            ).fetchone()[0]
        )
        if demo is not None and sample != demo:
            raise ValueError("请将演练与项目提纲分开发放")
        demo = sample
        entries = {}
        projection = {}
        if mode in brief_focus.MODES:
            projection["selected"] = {
                k: v for k, v in brief_focus.select(packet, mode, indexed).items() if v["role"] in roles
            }
        for c in packet["cards"]:
            role = c["role"]
            k = c["keyId"]
            if projection and k not in projection["selected"]:
                continue
            if focus and k != focus[key]:
                continue
            if role not in roles or mode == "open" and packet["answers"].get(k, {}).get("resolved"):
                continue
            entries.setdefault(role, []).append(k)
            counts[role] += 1
        if not entries:
            raise ValueError(f"第 {ix} 份提纲在所选岗位和范围内没有问题，请移出")
        if sum(counts.values()) > LIMIT:
            raise ValueError(f"每批最多 {LIMIT:,} 题，请分批发放")
        members.append(
            dict(
                code=f"S{ix:03d}",
                id=base["id"],
                brief=base["brief"],
                revision=base["revision"],
                title=base["title"],
                table=base["tab"],
                day=base["day"],
                scene=packet["source"].get("scene", ""),
                tag=packet["tag"],
                digest=base["digest"],
                entries=entries,
                **projection,
            )
        )
    return info | dict(
        demo=demo, scenes=len(members), total=sum(counts.values()), members=members, counts=dict(counts)
    )


def actor(person, body):
    return dict(
        actor=person.name if person else standards.actor(body),
        member=person.id if person else "",
        created=int(time.time()),
    )


def save(db, project, body, person):
    data = plan(db, project, body)
    token = spec.digest([project, data])
    if body["op"] == "briefDispatchPlan":
        return data | dict(token=token, scopeName=MODES[data["mode"]])
    standards.confirm(body, token)
    payload = dict(
        members=data.pop("members"), counts=data.pop("counts"), token=token, follow=data.pop("follow", None)
    )
    if "review" in data:
        payload["review"] = data.pop("review")
    row = data | actor(person, body) | dict(id=uuid4().hex, project=project)
    entry = row | dict(digest=spec.digest([row, payload]), payload=standards.pack(payload))
    db.execute(
        """INSERT INTO brief_dispatches VALUES(:id,:project,:created,:member,:actor,:title,:owner,
        :due,:mode,:scenes,:total,:demo,:digest,:payload)""",
        entry,
    )
    return detail(db, project, entry["id"])


def load(db, project, key):
    row = db.execute(
        "SELECT * FROM brief_dispatches WHERE project=? AND id=?", (project, required(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目找不到该分岗记录")
    meta = {k: v for k, v in dict(row).items() if k not in ("digest", "payload")}
    try:
        data = standards.unpack(row["payload"])
    except (ValueError, zlib.error, UnicodeError):
        raise ValueError("分岗记录损坏，请核实原始资料") from None
    if row["digest"] != spec.digest([meta, data]):
        raise ValueError("分岗记录与归档摘要不符")
    stop = db.execute("SELECT * FROM brief_dispatch_stops WHERE dispatch=?", (row["id"],)).fetchone()
    if stop:
        stop = dict(stop)
        if stop.pop("digest") != spec.digest([row["digest"], stop]):
            raise ValueError("停发依据与归档摘要不符")
    return dict(row), data, stop


def history(db, project, body):
    start = offset(body)
    rows = list(
        db.execute(
            f"""SELECT {META},EXISTS(SELECT 1 FROM brief_dispatch_stops s WHERE s.dispatch=d.id) AS stopped
        FROM brief_dispatches d WHERE project=? ORDER BY rowid DESC LIMIT 31 OFFSET ?""",
            (project, start),
        )
    )
    return dict(
        items=[dict(r, scopeName=MODES[r["mode"]]) for r in rows[:30]], more=len(rows) > 30, offset=start
    )


def stop(db, project, body, person):
    row, _, prior = load(db, project, body.get("id"))
    if prior:
        raise ValueError("本批已经停止发放")
    standards.confirm(body, row["digest"])
    reason = required(body.get("reason"), 200, "请填写停发原因")
    if len(reason) < 4:
        raise ValueError("停发原因至少 4 字")
    data = actor(person, body) | dict(dispatch=row["id"], reason=reason)
    db.execute(
        "INSERT INTO brief_dispatch_stops VALUES(:dispatch,:created,:member,:actor,:reason,:digest)",
        data | dict(digest=spec.digest([row["digest"], data])),
    )
    return detail(db, project, row["id"])


def current(db, project, scope):
    row = db.execute(
        "SELECT * FROM brief_versions WHERE project=? AND brief=? ORDER BY revision DESC LIMIT 1",
        (project, scope["brief"]),
    ).fetchone()
    if not row:
        raise ValueError("找不到对应场次")
    packet = briefings.read(row)
    return row, packet, locked(db, row, packet, scope["tag"])


def detail(db, project, key):
    row, data, stopped = load(db, project, key)
    members = []
    totals = {k: Counter() for k in questions.ROLES if k in data["counts"]}
    for s in data["members"]:
        latest, p, hold = current(db, project, s)
        roles = {}
        for role, keys in s["entries"].items():
            v = Counter(total=len(keys), scenes=1)
            if hold and (hold != "已转访谈" or p["tag"] != s["tag"]):
                v["unlinked"] = len(keys)
            else:
                for k in keys:
                    a = p["answers"].get(k)
                    if (
                        a
                        and row["mode"] == "topic"
                        and not brief_targeted.received(db, project, row["id"], s, latest, k)
                    ):
                        a = None
                    v["blank" if not a else "resolved" if a["resolved"] else "need"] += 1
            if hold:
                v["held"] = len(keys)
            totals[role].update(v)
            roles[role] = dict(v)
        members.append(
            {k: s[k] for k in ("id", "code", "title", "table", "day", "revision", "scene")}
            | dict(
                roles=roles,
                selected=s.get("selected"),
                latest=latest["id"],
                version=latest["revision"],
                hold=hold,
                question=next(iter(s["entries"].values()))[0] if row["mode"] == "topic" else "",
            )
        )
    return dict(
        record={k: row[k] for k in META.split(",")} | dict(scopeName=MODES[row["mode"]]),
        members=members,
        roles={k: dict(v) for k, v in totals.items()},
        stopped=stopped,
        today=interviews._today(),
        follow=data.get("follow"),
        review=data.get("review"),
    )


def material(db, project, s):
    base = briefings.load(db, project, s["id"])
    packet = briefings.read(base)
    if base["digest"] != s["digest"] or packet["tag"] != s["tag"]:
        raise ValueError("发放时提纲与记录不符")
    return base, packet


def sheets(db, row, data, role, exporting=False):
    if role not in data["counts"]:
        raise ValueError("该岗位不在本次发放范围")
    intro = [
        ["项目内部 · 按岗位单独发放", "说明"],
        ["分发编号", row["id"]],
        ["批次摘要", row["digest"]],
        ["负责岗位", role],
        ["批次", row["title"]],
        ["回收负责人", row["owner"]],
        ["回收截止", row["due"]],
        ["问题范围", MODES[row["mode"]]],
        ["使用范围", "演练专用" if row["demo"] else "仅用于授权项目访谈，不含其他岗位的提纲或历史答复。"],
        [
            "填写",
            "「岗位答复」只填 E 至 I 列，已答复或需补证均须填满五格。未处理行留空。保留所有工作表和题号。",
        ],
        [
            "依据",
            "日期按 YYYY-MM-DD 填写。填写会议纪要或变更单编号，不填客户明细、凭据或未授权数据。禁止公式和外部链接。",
        ],
        [
            "核实",
            "每个场次独立答复。同名字段也要逐场核实来源、物理名、加工与例外。结合「核验提示」列出反例与业务预期。",
        ],
        [
            "回传",
            "交给本批次回收负责人。可分次回传，需补证的内容不会进入取数依据。核对标识不证明答复人身份。",
        ],
    ]
    if row["mode"] == "topic":
        intro.extend(
            [
                ["本次补访", data["review"]["prompt"]],
                [
                    "重新确认",
                    "请给出完整答复、本次确认日期和新依据编号。各场景独立核实，原样重复的存档不计为本批新答复。",
                ],
            ]
        )
    register = [["场次", "访谈主题", "目标表", "场景编号", "访谈日", "提纲版次", "岗位题数"]]
    form = [HEADER]
    guide = [["场次题号", "优先级", "负责岗位", "接口字段或关系", "目标类型", "要求", "建议核验样例"]]
    bindings = {}
    for m in data["members"]:
        if role not in m["entries"]:
            continue
        if exporting:
            hold = current(db, row["project"], m)[2]
            if hold:
                raise ValueError(f"{m['code']} {hold}，请重新编排该岗位")
        keys = m["entries"][role]
        base, packet = material(db, row["project"], m)
        book = forms.sheets(base, packet, role)
        by_key = {x[0]: x for x in book[1]["rows"][1:]}
        hints = {x[0]: x for x in book[2]["rows"][1:]}
        register.append(
            [m["code"], m["title"], m["table"], m["scene"], m["day"], f"R{m['revision']}", str(len(keys))]
        )
        for key in keys:
            label = m["code"] + "-" + key
            ident = spec.digest([row["digest"], role, m["digest"], key])
            form.append(
                [label, (m["scene"] + " / " if m["scene"] else "") + m["table"], *by_key[key][2:9], ident]
            )
            if row["mode"] == "topic":
                form[-1][3] += " 【本次补访】" + data["review"]["prompt"]
            guide.append([label, *hints[key][1:]])
            if extra := m.get("selected", {}).get(key, {}).get("extra"):
                guide[-1][-1] += "。" + extra
            bindings[label] = (m, key)
    return [
        dict(name=INTRO, rows=intro, widths=[30, 102], freeze="B2", headerRow=1),
        dict(name=REGISTER, rows=register, widths=[12, 49, 33, 23, 17, 15, 15], freeze="B2", headerRow=1),
        dict(
            name=FORM,
            rows=form,
            widths=[17, 28, 31, 62, 15, 56, 16, 17, 24, 42],
            freeze="C2",
            headerRow=1,
            entry="brief",
        ),
        dict(name=GUIDE, rows=guide, widths=[17, 14, 20, 35, 22, 21, 63], freeze="B2", headerRow=1),
    ], bindings


def download(db, project, body):
    row, data, stopped = load(db, project, body.get("id"))
    if stopped:
        raise ValueError("本批已停发，不能再次导出")
    if body.get("digest") != row["digest"]:
        raise ValueError("批次摘要不符，请重新打开分发批次")
    name = "RegPilot-Interviews-" + row["id"][:10]

    def role_file(role):
        if not isinstance(role, str) or role not in data["counts"]:
            raise ValueError("该岗位不在本次发放范围")
        book = sheets(db, row, data, role, True)[0]
        return xls.write_workbook(book), name + f"-{questions.ROLES.index(role) + 1:02d}"

    if body.get("role") != forms.ALL:
        return standards.download(*role_file(body.get("role")))
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as dest:
        for r in questions.ROLES:
            if r in data["counts"]:
                content, base = role_file(r)
                dest.writestr(base + "-" + r + ".xlsx", content)
    size = out.tell()
    out.seek(0)
    return handover.Download(out, size, name + ".zip")


def inspect(db, project, book, file, cache):
    row, data, stopped = load(db, project, book[INTRO][1][1])
    if stopped:
        raise ValueError("此批次已停发，请使用重新发放的文件")
    role = book[INTRO][3][1]
    expected, bindings = sheets(db, row, data, role)
    for sheet in expected:
        name = sheet["name"]
        if name != FORM and book[name] != sheet["rows"]:
            raise ValueError(f"{name}发生变化，请核实原始文件")
    filled = forms.entries(book[FORM], expected[2]["rows"], FORM)
    items = []
    checked_versions = {}
    paused = {}
    for f in filled:
        m, k = bindings[f["key"]]
        brief = m["brief"]
        if brief not in checked_versions and brief not in paused:
            if brief in cache:
                latest, p = cache[brief]
                hold = "问题已变化" if p["tag"] != m["tag"] else ""
            else:
                latest, p, hold = current(db, project, m)
            ref = dict(
                brief=brief,
                id=latest["id"],
                issued=m["id"],
                title=latest["title"],
                code=m["code"],
                base=m["revision"],
                revision=latest["revision"],
                digest=latest["digest"],
            )
            if hold:
                paused[brief] = ref | dict(reason=hold, lines=[])
            else:
                cache[brief] = latest, p
                checked_versions[brief] = ref
        if brief in paused:
            paused[brief]["lines"].append(dict(line=f["line"], label=f["key"]))
            continue
        current_row = checked_versions[brief]
        items.append((current_row, f | dict(key=k, prior=cache[brief][1]["answers"].get(k), label=f["key"])))
    record = file | dict(
        dispatch=row["id"],
        title=row["title"],
        role=role,
        answers=len(filled),
        total=len(bindings),
        versions=list(checked_versions.values()),
        digest=row["digest"],
    )
    if paused:
        record.update(pauses=list(paused.values()), ready=len(items))
    return record, items


def handle(db, project, body, person):
    op = body["op"]
    if op == "briefPool":
        return pool(db, project, body)
    if op in ("briefDispatchPlan", "briefDispatchSave"):
        return save(db, project, body, person)
    if op == "briefDispatches":
        return history(db, project, body)
    if op == "briefDispatchStop":
        return stop(db, project, body, person)
    if op == "briefDispatchFile":
        return download(db, project, body)
    return detail(db, project, body.get("id"))
