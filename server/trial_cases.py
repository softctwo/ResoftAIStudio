"""Bind each non-practice diagnostic family to the exact reviewed business examples.

Case cards show counts and example positions only. Inputs and expected values
remain in the original project-owned trial and are never copied into tickets.
"""

from __future__ import annotations
import json
import time
from uuid import uuid4

from . import issue_closure, operations, standard_spec as spec, standards, team
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_case_keys(
 ticket TEXT PRIMARY KEY REFERENCES cases(id),project TEXT NOT NULL REFERENCES projects(id),
 series TEXT NOT NULL,suite TEXT NOT NULL,topic TEXT NOT NULL,origin TEXT NOT NULL REFERENCES meeting_trials(id),
 UNIQUE(project,series,suite,topic)
);
CREATE TABLE IF NOT EXISTS trial_case_hits(
 trial TEXT NOT NULL REFERENCES meeting_trials(id),ticket TEXT NOT NULL REFERENCES trial_case_keys(ticket),
 amount INTEGER NOT NULL,positions TEXT NOT NULL,PRIMARY KEY(trial,ticket)
);
CREATE INDEX IF NOT EXISTS tc_hit ON trial_case_hits(ticket);
CREATE TABLE IF NOT EXISTS trial_case_reviews(
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL REFERENCES trial_case_keys(ticket),
 trial TEXT NOT NULL REFERENCES meeting_trials(id),created INTEGER NOT NULL,version INTEGER NOT NULL,
 record TEXT NOT NULL,digest TEXT NOT NULL, UNIQUE(ticket,version)
);
"""

TOPICS = {
    "取数范围": ("口径问题", "高", "逐笔核实报告日、纳入范围和排除条件。"),
    "来源关联": ("实施问题", "高", "先核实键值完整性、唯一性和关联粒度。"),
    "异常拦截": ("实施问题", "高", "逐项对照业务要求和实际拦截字段、原因与条数。"),
    "字段取值": ("实施问题", "中", "比对源格、目标预期、加工与备用值。"),
    "样例覆盖": ("口径问题", "中", "补充能证明筛选边界的业务反例。"),
}
SAME = "原样复测"
EXPECT = ("id", "expect", "field", "reason", "values")


def suite(packet):
    data = packet["data"]
    return spec.digest(
        [
            "business-suite-1",
            packet["schema"],
            data["date"],
            data["inputs"],
            [[v.get(k) for k in EXPECT] for v in data["cases"]],
        ]
    )


def groups(packet):
    result = packet["result"]
    out = {}

    def add(topic, position, count=1):
        entry = out.setdefault(topic, dict(amount=0, positions=[]))
        entry["amount"] += count
        if position and position not in entry["positions"]:
            entry["positions"].append(position)

    for err in result["problems"]:
        add("来源关联", err["id"] or "关联表")
    for actual, case in zip(result["items"], packet["data"]["cases"], strict=True):
        if not actual["issue"] or actual["actual"] == "未执行":
            continue
        if "排除" in (case["expect"], actual["actual"]):
            add("取数范围", actual["id"])
        elif "拦截" in (case["expect"], actual["actual"]):
            add("异常拦截", actual["id"])
        if actual["wrong"]:
            add("字段取值", actual["id"], len(actual["wrong"]))
    if result["gaps"]:
        add("样例覆盖", "排除样例", len(result["gaps"]))
    return out


def capture(db, row, packet):
    if row["demo"]:
        return
    now = row["created"]
    project, series = row["project"], row["series"]
    token = suite(packet)
    known = {
        r["topic"]: r
        for r in db.execute(
            """SELECT k.*,c.content FROM trial_case_keys k
      JOIN cases c ON k.ticket=c.id AND k.project=c.project WHERE k.project=? AND k.series=? AND k.suite=?""",
            (project, series, token),
        )
    }
    findings = groups(packet)
    for topic in TOPICS:
        previous = known.get(topic)
        current = findings.get(topic)
        if previous is None and not current:
            continue
        n = current["amount"] if current else 0
        positions = current["positions"] if current else []
        ids = "、".join(positions)
        number = row["number"]
        if previous is None:
            key = uuid4().hex
            category, priority, tip = TOPICS[topic]
            table = packet["schema"]["target"]["table"]
            evidence = (
                f"业务验算 · 第 {number} 轮 · {table} · {topic} {n} 项\n"
                f"定位 {ids}。{tip}\n"
                f"访谈 {series} · 验算 {row['id']}\n"
                f"样例定义 {token}\n底稿摘要 {row['digest']}"
            )
            d = dict(
                title=f"业务验算 · {topic} · {table} · 第 {number} 轮"[:140],
                actor="验算智能体",
                priority=priority,
                evidence=evidence,
                category=category,
                owner="待分派",
                task="",
                status="待处理",
                due="",
                note="分类待核实。" + tip,
                retest="",
                history=[],
            )
            operations.write_ticket(db, key, d, now, True, project)
            db.execute(
                "INSERT INTO trial_case_keys VALUES(?,?,?,?,?,?)",
                (key, project, series, token, topic, row["id"]),
            )
        else:
            key = previous["ticket"]
            d = json.loads(previous["content"])
            closed = d["status"] == "已关闭"
            if n:
                label = "再次触发" if closed or d["status"] == "待复测" else "仍有差异"
                d["status"] = "修复中" if d["owner"] != "待分派" else "待处理"
                note = f"{label} {n} 项 · {ids}"
            elif not closed:
                d["status"] = "待复测"
                note = "本项没有再触发，请在整组通过后核实验算依据"
            else:
                note = ""
            if note:
                d.update(actor="验算智能体", note=f"业务验算第 {number} 轮 · " + note, retest="")
                operations.write_ticket(db, key, d, now)
        db.execute("INSERT INTO trial_case_hits VALUES(?,?,?,?)", (row["id"], key, n, spec.dump(positions)))


def link(db, key):
    found = db.execute(
        """SELECT m.id,t.number,k.topic,t.id AS trial FROM trial_case_keys k
           JOIN cases c ON c.id=k.ticket AND c.project=k.project
           JOIN meeting_trials t ON k.origin=t.id AND t.project=k.project AND t.series=k.series
           JOIN meeting_revisions m ON m.project=t.project AND m.series=t.series AND m.revision=t.revision
           WHERE k.ticket=?""",
        (key,),
    ).fetchone()
    return dict(found) if found else None


def guard(db, key, review=None):
    if (
        review
        and db.execute(
            """SELECT 1 FROM trial_case_reviews r JOIN cases c ON r.ticket=c.id
          WHERE r.id=? AND r.ticket=? AND r.version=c.version""",
            (review, key),
        ).fetchone()
    ):
        return
    if db.execute(
        """SELECT 1 FROM trial_case_keys k JOIN cases c ON k.ticket=c.id
                     WHERE k.ticket=? AND json_extract(c.content,'$.status')!='已关闭'""",
        (key,),
    ).fetchone():
        raise ValueError("请从需求访谈的验算问题核对原样复测或样例变更后再关闭")


def _cards(db, latest):
    rows = db.execute(
        """SELECT k.*,
    json_extract(c.content,'$.status') status,json_extract(c.content,'$.owner') owner,
    json_extract(c.content,'$.category') category, c.version,
    t.number first_number,t.digest first_digest,h.amount,h.positions,
    l.number last_number,l.state last_state,l.id AS last_trial,l.fingerprint,l.digest last_digest,
    v.record,v.digest review_digest
    FROM trial_case_keys k JOIN cases c ON c.id=k.ticket AND c.project=k.project
    JOIN meeting_trials t ON t.id=k.origin AND t.project=k.project AND t.series=k.series
    JOIN trial_case_hits h ON h.ticket=k.ticket AND h.trial=(
        SELECT s.id FROM trial_case_hits a JOIN meeting_trials s ON s.id=a.trial
        WHERE a.ticket=k.ticket AND s.project=k.project AND s.series=k.series ORDER BY s.number DESC LIMIT 1)
    JOIN meeting_trials l ON l.id=h.trial AND l.project=k.project AND l.series=k.series
    LEFT JOIN trial_case_reviews v ON v.rowid=(
       SELECT x.rowid FROM trial_case_reviews x WHERE x.ticket=k.ticket ORDER BY x.version DESC LIMIT 1)
    WHERE k.project=? AND k.series=? ORDER BY status='已关闭',t.number,k.topic""",
        (latest["project"], latest["series"]),
    )
    cards = []
    for r in rows:
        v = json.loads(r["record"]) if r["record"] else None
        if v and (v["ticket"] != r["ticket"] or spec.digest(v) != r["review_digest"]):
            raise ValueError("验算问题核实记录摘要变化，请检查备份")
        if not v and r["status"] == "已关闭":
            raise ValueError("验算问题缺少核实记录，请核对项目备份")
        cards.append(
            dict(
                ticket=r["ticket"],
                topic=r["topic"],
                status=r["status"],
                owner=r["owner"],
                category=r["category"],
                version=r["version"],
                origin=r["origin"],
                first=r["first_number"],
                sourceDigest=r["first_digest"],
                last=r["last_number"],
                lastTrial=r["last_trial"],
                state=r["last_state"],
                lastDigest=r["last_digest"],
                amount=r["amount"],
                positions=json.loads(r["positions"]),
                review=v,
                token=r["suite"],
                canRepeat=r["last_state"] == "通过"
                and r["fingerprint"] == latest["fingerprint"]
                and not latest["demo"],
            )
        )
    return cards


def summarize(latest, cards):
    todo = sum(c["status"] != "已关闭" for c in cards)
    changed = sum(c["status"] == "已关闭" and c["review"]["decision"] != SAME for c in cards)
    return dict(
        total=len(cards),
        pending=todo,
        changed=changed,
        repeat=len(cards) - todo - changed,
        sets=len({c["token"] for c in cards}),
        latest=latest["id"],
        number=latest["number"],
        proof=spec.digest([latest["digest"], cards]),
    )


def view(db, row):
    from . import meeting_trials as trials

    latest = trials.last(db, row["project"], row["series"])
    cards = _cards(db, latest)
    return dict(items=cards, summary=summarize(latest, cards), latest=trials.header(latest))


def apply(db, latest, impact, submit):
    cards = _cards(db, latest)
    if not cards:
        return
    summary = summarize(latest, cards)
    if submit and impact["summary"]["ready"]:
        if summary["pending"]:
            raise ValueError("本组访谈仍有未核实的验算问题，请先逐项处理")
        if latest["demo"]:
            raise ValueError("合成演练不能替代项目验算问题的复测，请重新运行经确认的业务样例")
    if summary["pending"]:
        impact["risk"].append(f"本组仍有 {summary['pending']} 项验算问题未核实。")
    if summary["changed"]:
        impact["risk"].append(f"{summary['changed']} 项按样例变更结案，须核实变更依据及生效范围。")
    if summary["sets"] > 1:
        impact["risk"].append("本组包含多套样例，请核实各次复测与本版设计的关系。")
    impact["trialCases"] = summary
    archive = freeze(cards)
    if submit:
        verify(db, latest["project"], latest["series"], archive)
    impact["trialArchive"] = archive
    impact["proof"] = spec.digest([impact["proof"], summary, archive])


def change_summary(original, current):
    before, after = original["data"], current["data"]
    old = {r["id"]: r for r in before["cases"]}
    new = {r["id"]: r for r in after["cases"]}
    same_structure = original["schema"] == current["schema"]
    matched = same_structure and before["date"] == after["date"]
    edited = [key for key in old if key in new and any(old[key].get(f) != new[key].get(f) for f in EXPECT)]
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    inputs = []
    extra = []
    if same_structure:
        for i, (prev, now) in enumerate(zip(before["inputs"], after["inputs"], strict=True)):
            table = original["schema"]["sources"][i]["table"]
            old_rows = {r["id"]: r["values"] for r in prev}
            new_rows = {r["id"]: r["values"] for r in now}
            for key in sorted(set(new_rows) | set(old_rows)):
                name = table + " · " + key
                if key not in old_rows:
                    extra.append(name)
                elif new_rows.get(key) != old_rows[key]:
                    inputs.append(name)
    return dict(
        structure=same_structure,
        priorDay=before["date"],
        day=after["date"],
        added=added,
        removed=removed,
        edited=edited,
        inputs=inputs,
        extra=extra,
        supplemented=bool(matched and (added or extra) and not removed and not edited and not inputs),
    )


def _trace(db, ticket, project):
    return [
        dict(
            id=r["id"],
            number=r["number"],
            amount=r["amount"],
            state=r["state"],
            positions=json.loads(r["positions"]),
            actor=r["actor"],
            created=r["created"],
        )
        for r in db.execute(
            """SELECT t.id,t.number,h.amount,h.positions,t.state,t.actor,t.created
          FROM trial_case_hits h JOIN meeting_trials t ON t.id=h.trial WHERE h.ticket=? AND t.project=? ORDER BY t.number""",
            (ticket, project),
        )
    ]


def handle(db, project, person, body):
    from . import meeting_trials as trials

    row = trials.get(db, project, body.get("trialId"))
    board = view(db, row)
    if body["op"] == "trialCases":
        return board
    key = required(body.get("ticket"), 40)
    card = next((x for x in board["items"] if x["ticket"] == key), None)
    if not card:
        raise ValueError("本组未找到该验算问题，请核实所属访谈")
    latest = trials.get(db, project, board["latest"]["id"])
    first = trials.get(db, project, card["origin"])
    last = trials.get(db, project, card["lastTrial"])
    candidate = last if card["canRepeat"] else latest
    original = trials.read(first)
    packet = trials.read(candidate)
    if suite(original) != card["token"] or suite(trials.read(last)) != card["token"]:
        raise ValueError("样例与首轮不一致，请检查验算记录")
    changes = change_summary(original, packet)
    reasons = []
    choices = []
    if card["status"] == "已关闭":
        reasons.append("该问题已核实关闭。")
    elif latest["demo"]:
        reasons.append("请先按当前设计验算独立业务样例，内置演练不能作为复测结论。")
    elif latest["state"] != "通过":
        reasons.append(f"本组最新第 {latest['number']} 轮尚未通过。")
    elif card["canRepeat"]:
        choices = [SAME]
    elif not changes["structure"]:
        choices = ["接口换版"]
    elif changes["day"] != changes["priorDay"]:
        choices = ["适用期调整"]
    elif changes["supplemented"]:
        choices = ["补充样例"]
    else:
        choices = ["样例更正", "口径变更"]
    independent = not person or person.id not in {r["member"] for r in (first, last, latest, candidate)}
    if not independent and choices:
        reasons.append("请由未参与首轮、最近同批及当次验算的其他成员复核。")
    trail = _trace(db, key, project)
    history = []
    for item in db.execute("SELECT * FROM trial_case_reviews WHERE ticket=? ORDER BY version DESC", (key,)):
        review = json.loads(item["record"])
        if review["ticket"] != key or spec.digest(review) != item["digest"]:
            raise ValueError("验算复核历史记录发生变化")
        history.append(review)
    token = spec.digest(
        [
            project,
            board["summary"]["proof"],
            key,
            changes,
            trail,
            history,
            latest["digest"],
            candidate["digest"],
        ]
    )
    info = dict(
        card=card,
        latest=trials.header(latest),
        candidate=trials.header(candidate),
        trace=trail,
        changes=changes,
        history=history,
        choices=choices,
        reasons=reasons,
        token=token,
    )
    if body["op"] == "trialCheck":
        return info
    if body["op"] != "trialResolve":
        raise ValueError("请选择验算问题操作")
    issue_closure.require_team(db, project)
    if not independent:
        raise team.Denied("经办人不能独立复核验算问题")
    if body.get("token") != token or body.get("confirmed") is not True:
        raise ValueError("验算或问题已有变化，请重新核对并确认")
    if reasons:
        raise ValueError(reasons[0])
    decision = required(body.get("decision"), 30)
    if decision not in choices:
        raise ValueError("所选结论与本轮输入、结构或预期变化不符")
    owner = required(body.get("owner"), 40, "请记录实际处理人")
    category = required(body.get("category"), 15)
    if (
        owner == "待分派"
        or not owner.isprintable()
        or category not in {"实施问题", "数据问题", "口径问题", "产品问题"}
    ):
        raise ValueError("请核实实际处理人和问题分类")
    basis = required(body.get("basis"), 160)
    note = required(body.get("note"), 800)
    if len(basis) < 2 or len(note) < 8 or not basis.isprintable():
        raise ValueError("请填写依据编号和至少 8 字的核实结论")
    now = int(time.time())
    actor = person.name if person else standards.actor(body)
    ident = uuid4().hex
    review = dict(
        id=ident,
        ticket=key,
        origin=first["id"],
        source=first["digest"],
        trial=candidate["id"],
        number=candidate["number"],
        result=candidate["digest"],
        version=card["version"],
        created=now,
        actor=actor,
        owner=owner,
        category=category,
        decision=decision,
        basis=basis,
        note=note,
        changes=changes,
        token=token,
    )
    db.execute(
        "INSERT INTO trial_case_reviews VALUES(?,?,?,?,?,?,?)",
        (ident, key, candidate["id"], now, card["version"], spec.dump(review), spec.digest(review)),
    )
    d = json.loads(
        db.execute("SELECT content FROM cases WHERE project=? AND id=?", (project, key)).fetchone()[0]
    )
    d.update(
        status="已关闭",
        actor=actor,
        retest="",
        note=f"业务验算 · {decision} · 第 {candidate['number']} 轮 · 依据 {basis} · {note}",
        closure=dict(kind="验算复核", reason=basis, approver=actor),
    )
    d.update(owner=owner, category=category)
    operations.write_ticket(db, key, d, now, trial_review=ident)
    return view(db, latest)


def freeze(cards):
    result = []
    for card in cards:
        entry = {
            k: card[k]
            for k in (
                "ticket",
                "version",
                "topic",
                "first",
                "origin",
                "sourceDigest",
                "last",
                "lastTrial",
                "lastDigest",
                "category",
                "owner",
                "status",
            )
        }
        if card["status"] == "已关闭":
            v = card["review"]
            entry["reference"] = {
                k: v[k] for k in ("id", "decision", "actor", "basis", "number", "trial", "result")
            }
            entry["reference"]["digest"] = spec.digest(v)
        result.append(entry)
    return result


def verify(db, project, series, archive):
    from . import meeting_trials

    checked = {}

    def verify_trial(key, digest):
        if key not in checked:
            trial = meeting_trials.get(db, project, key)
            if trial["series"] != series:
                raise ValueError("验算问题引用的记录不属于本组访谈")
            meeting_trials.read(trial)
            checked[key] = trial["digest"]
        if checked[key] != digest:
            raise ValueError("验算问题引用的底稿与留档摘要不符")

    for entry in archive:
        verify_trial(entry["origin"], entry["sourceDigest"])
        verify_trial(entry["lastTrial"], entry["lastDigest"])
        r = entry.get("reference")
        if r:
            verify_trial(r["trial"], r["result"])
            row = db.execute(
                """SELECT a.record,a.digest FROM trial_case_reviews a JOIN trial_case_keys k ON k.ticket=a.ticket
                WHERE a.id=? AND a.ticket=? AND k.project=? AND k.series=? AND a.trial=?""",
                (r["id"], entry["ticket"], project, series, r["trial"]),
            ).fetchone()
            if (
                not row
                or r["digest"] != row["digest"]
                or spec.digest(json.loads(row["record"])) != r["digest"]
            ):
                raise ValueError("验算问题引用的结案依据缺失或已变更")


def sheets(archive):
    if not archive:
        return []
    rows = [
        [
            "问题编号",
            "工单版本",
            "验算类别",
            "问题分类",
            "状态",
            "处理责任人",
            "首次轮次",
            "同批最近轮次",
            "结案方式",
            "复核轮次",
            "依据",
            "复核人",
            "首次底稿 SHA-256",
            "最近底稿 SHA-256",
            "复核底稿 SHA-256",
            "结案记录 SHA-256",
        ]
    ]
    for c in archive:
        r = c.get("reference", {})
        rows.append(
            [
                c["ticket"],
                str(c["version"]),
                c["topic"],
                c["category"],
                c["status"],
                c["owner"],
                str(c["first"]),
                str(c["last"]),
                r.get("decision", ""),
                str(r.get("number", "")),
                r.get("basis", ""),
                r.get("actor", ""),
                c["sourceDigest"],
                c["lastDigest"],
                r.get("result", ""),
                r.get("digest", ""),
            ]
        )
    return [
        dict(
            name="验算问题快照",
            rows=rows,
            headerRow=1,
            freeze="D2",
            widths=[39, 12, 19, 18, 16, 20, 13, 17, 19, 14, 44, 18, 71, 71, 71, 71],
        )
    ]
