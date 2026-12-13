"""Project-local clause revisions, review evidence and linked issue history."""

from __future__ import annotations

from collections import Counter
import json
import time
from uuid import uuid4

from . import local_model, operations, policy_diff as diff, requirements
from .intake import digest, encode
from .policy_candidates import Index
from .reconciliation import required
from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS policy_comparisons(
 project TEXT NOT NULL REFERENCES projects(id),baseline TEXT NOT NULL REFERENCES catalog_assets(id),
 current TEXT NOT NULL REFERENCES catalog_assets(id),version INTEGER NOT NULL,alignment TEXT NOT NULL,
 PRIMARY KEY(project,baseline,current)
);
CREATE TABLE IF NOT EXISTS policy_comparison_events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT,project TEXT NOT NULL,baseline TEXT NOT NULL,current TEXT NOT NULL,
 version INTEGER NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,
 note TEXT NOT NULL,item TEXT NOT NULL,refs TEXT NOT NULL,signature TEXT NOT NULL,
 ticket TEXT REFERENCES cases(id),FOREIGN KEY(project,baseline,current) REFERENCES policy_comparisons(project,baseline,current)
);
CREATE INDEX IF NOT EXISTS policy_comparison_tickets ON policy_comparison_events(ticket) WHERE ticket IS NOT NULL;
CREATE INDEX IF NOT EXISTS policy_comparison_history ON policy_comparison_events(project,baseline,current,version);
"""
LOCK = {"登记问题", "无需调整", "重新确认"}
ACTIONS = LOCK | {"合并配对", "拆开配对", "撤回说明"}


def _rows(db, project, asset, proof):
    data = requirements.matrix(db, project, asset, proof, True)
    rows = {}
    for r in data["items"]:
        d = r["details"]
        row = {
            k: r[k]
            for k in (
                "id",
                "ordinal",
                "version",
                "number",
                "updated",
                "article",
                "text",
                "line",
                "pdf",
                "state",
                "owner",
                "category",
                "title",
            )
        }
        row["fields"] = [
            {
                k: f.get(k)
                for k in (
                    "row",
                    "scene",
                    "version",
                    "target",
                    "label",
                    "system",
                    "source",
                    "rule",
                    "stale",
                    "signature",
                )
            }
            for f in d["fields"]
        ]
        row["evidence"] = [
            {k: e.get(k) for k in ("kind", "id", "title", "detail", "issues", "caseVersion", "sample")}
            for e in d["evidence"]
        ]
        rows[row["id"]] = row
    if not rows:
        raise ValueError("该发文没有可比对的原文片段")
    return rows


def _document(db, project, key):
    doc = requirements.by_asset(db, project, key)
    return {k: doc[k] for k in ("id", "version", "title", "digest", "created", "task")}


def _history(db, keys, all_events=False):
    newest = {}
    events = []
    sql = """SELECT p.*,c.version case_version,json_extract(c.content,'$.status') status,
    json_extract(c.content,'$.title') title,json_extract(c.content,'$.owner') owner
    FROM policy_comparison_events p LEFT JOIN cases c ON p.ticket=c.id AND c.project=p.project
    WHERE p.project=? AND p.baseline=? AND p.current=? ORDER BY p.seq DESC"""
    for row in db.execute(sql, keys):
        if row["item"] in newest and not all_events and len(events) >= 120:
            continue
        record = {k: row[k] for k in ("version", "item", "created", "actor", "action", "note", "signature")}
        record["refs"] = json.loads(row["refs"])
        if row["ticket"]:
            record["ticket"] = dict(
                id=row["ticket"],
                status=row["status"],
                version=row["case_version"],
                title=row["title"],
                owner=row["owner"],
            )
        if row["action"] in LOCK | {"撤回说明"}:
            newest.setdefault(row["item"], record)
        if all_events or len(events) < 120:
            events.append(record)
    return newest, events


def _status(r):
    if r["stale"]:
        return "需重核"
    decision = r["decision"]
    if decision:
        if decision.get("ticket"):
            return "问题已关" if decision["ticket"]["status"] == "已关闭" else "问题跟进"
        return "已说明"
    if r["kind"] == "未改文":
        return "原文一致"
    return "待研判"


def _review(db, keys, proof, full=False):
    project, baseline, current = keys
    source, target = _document(db, project, baseline), _document(db, project, current)
    if source["version"] >= target["version"]:
        raise ValueError("请选择本项目较早归档的发文，核实两版确属同一制度")
    a, b = [_rows(db, project, key, proof) for key in (baseline, current)]
    rows = a | b
    stored = db.execute(
        "SELECT version,alignment FROM policy_comparisons WHERE project=? AND baseline=? AND current=?", keys
    ).fetchone()
    revision = stored["version"] if stored else 0
    previous = json.loads(stored["alignment"]) if stored else []
    items = diff.align(list(a.values()), list(b.values()), previous)
    last, history = _history(db, keys, full)
    seen = {i for r in items if r["kind"] in (diff.ONLY_OLD, diff.ONLY_NEW) for i in r["before"] + r["after"]}
    suggestions = Index(proof)
    signatures = {k: digest(encode(v)) for k, v in rows.items()}
    for r in items:
        r["options"] = [x for x in r["options"] if x["id"] in seen]
        ids = r["before"] + r["after"]
        hints = suggestions.hints([rows[k] for k in ids]) if r["kind"] != "未改文" else (0, [], "")
        r["suggested"], r["candidates"], evidence_key = hints
        r["signature"] = digest(encode([[signatures[k] for k in ids], evidence_key]))
        r["fields"] = len({(f["scene"], f["target"]) for key in ids for f in rows[key]["fields"]})
        r["evidence"] = len({(e["kind"], e["id"]) for key in ids for e in rows[key]["evidence"]})
        record = last.get(r["key"])
        r["decision"] = record if record and record["action"] != "撤回说明" else None
        r["stale"] = bool(r["decision"] and record["signature"] != r["signature"])
        r["status"] = _status(r)
        if len(r["before"]) == len(r["after"]) == 1 and r["kind"] != "未改文":
            r["spans"] = diff.highlights(rows[ids[0]]["text"], rows[ids[1]]["text"])
    changes = [r for r in items if r["kind"] != "未改文"]
    stats = dict(
        total=len(items),
        changed=len(changes),
        important=sum(r["important"] for r in changes),
        todo=sum(r["status"] in ("待研判", "需重核") for r in items),
        fields=len(
            {
                (f["scene"], f["target"])
                for r in changes
                for k in r["before"] + r["after"]
                for f in rows[k]["fields"]
            }
        ),
        linked=sum(bool(r["decision"] and r["decision"].get("ticket")) for r in items),
    )
    token = digest(
        encode([keys, revision, proof.version, [(r["key"], r["signature"], r["decision"]) for r in items]])
    )
    return dict(
        baseline=source,
        current=target,
        version=revision,
        rows=rows,
        items=items,
        history=history,
        stats=stats,
        token=token,
    )


def _shape(r):
    return {k: r[k] for k in ("before", "after", "method", "score", "options")}


def _manual(rows, items, chosen, action):
    if any(r["decision"] for r in chosen):
        raise ValueError("已有研判或工单的分组不能改动配对")
    keys = {r["key"] for r in chosen}
    keep = [_shape(r) for r in items if r["key"] not in keys]
    group = {
        side: sorted((k for r in chosen for k in r[side]), key=lambda k: rows[k]["ordinal"])
        for side in ("before", "after")
    }
    if action == "合并配对":
        if len(chosen) < 2 or not group["before"] or not group["after"] or max(map(len, group.values())) > 10:
            raise ValueError("请选至少两组，对照版和当前版需各有 1 至 10 个片段")
        keep.append(group)
    else:
        if len(chosen) != 1 or sum(map(len, group.values())) < 2:
            raise ValueError("请选择一条已有配对")
        for side, keys in group.items():
            for key in keys:
                keep.append(dict(before=[], after=[]) | {side: [key]})
    return keep


def _ticket(db, project, board, item, body, actor, note, now):
    owner = required(body.get("owner"), 40, "请填写责任人")
    due = requirements.due(body.get("due"))
    if not due:
        raise ValueError("请填写计划日期")
    category = checked(body.get("category"), 15)
    if category not in ("产品问题", "口径问题", "实施问题", "数据问题"):
        raise ValueError("请选择问题类型")
    priority = checked(body.get("priority"), 8)
    if priority not in ("高", "中", "低"):
        raise ValueError("请选择优先级")
    rows = board["rows"]

    def cite(side):
        result = []
        for key in item[side]:
            r = rows[key]
            pos = f"第 {r['pdf']['number']} 页 L{r['pdf']['line']}" if r["pdf"] else f"L{r['line']}"
            result.append(f"{r['number']} {pos}　{r['text']}")
        s = "\n".join(result) or "未配对"
        return s if len(s) <= 1200 else s[:1180] + "…（详见发文比对）"

    a, b = board["baseline"]["version"], board["current"]["version"]
    anchor = rows[(item["after"] or item["before"])[0]]
    title = f"发文 V{a} → V{b} · {item['kind']} · {anchor['number']}　" + anchor["title"]
    fields = list(
        dict.fromkeys(f["target"] for k in item["before"] + item["after"] for f in rows[k]["fields"])
    )
    evidence = "\n".join(
        [
            f"发文核对 V{a} → V{b} · {item['kind']} · {item['key']}",
            "对照版　" + cite("before"),
            "当前版　" + cite("after"),
            "复核项　" + ("、".join(r["label"] for r in item["signals"]) or "正文与范围"),
            "已关联字段　" + ("、".join(fields)[:700] or "未登记"),
        ]
    )
    key = uuid4().hex
    detail = dict(
        task="",
        retest="",
        history=[],
        actor=actor,
        status="待处理",
        due=due,
        owner=owner,
        title=title[:140],
        category=category,
        priority=priority,
        note=note,
        evidence=evidence[:4000],
    )
    operations.write_ticket(db, key, detail, now, create=True, project=project)
    return key


def _write(db, keys, board, body, person):
    actor = person.name if person else required(body.get("actor"), 40, "请填写经办人")
    note = checked(body.get("note", ""), 1000)
    if not note:
        raise ValueError("请填写研判依据或配对理由")
    action = checked(body.get("action"), 10)
    if action not in ACTIONS:
        raise ValueError("请选择操作")
    if person and action == "登记问题":
        person.require(keys[0], "issue")
    ids = body.get("ids")
    lookup = {r["key"]: r for r in board["items"]}
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 30
        or any(not isinstance(k, str) or k not in lookup for k in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("请选择本次比对的 1 至 30 个分组")
    chosen = [lookup[k] for k in ids]
    pair = action in ("合并配对", "拆开配对")
    plan = (
        _manual(board["rows"], board["items"], chosen, action)
        if pair
        else [_shape(r) for r in board["items"]]
    )
    rev = board["version"] + 1
    db.execute(
        """INSERT INTO policy_comparisons VALUES(?,?,?,?,?) ON CONFLICT(project,baseline,current)
      DO UPDATE SET version=excluded.version,alignment=excluded.alignment""",
        (*keys, rev, encode(plan)),
    )
    now = int(time.time())
    created = []
    for item in chosen:
        decision = item["decision"]
        if not pair:
            if action == "重新确认":
                if not item["stale"]:
                    raise ValueError("仅依据有变化时可以重新确认")
            elif action == "撤回说明":
                if not decision or decision.get("ticket"):
                    raise ValueError("只能撤回未关联工单的说明")
            elif decision:
                raise ValueError("已研判的分组不能重复登记，请先核实已有记录")
        ticket = decision.get("ticket", {}).get("id") if decision else None
        if action == "登记问题":
            ticket = _ticket(db, keys[0], board, item, body, actor, note, now)
            created.append(ticket)
        refs = {k: item[k] for k in ("before", "after", "kind")}
        refs["versions"] = {k: board["rows"][k]["version"] for k in item["before"] + item["after"]}
        refs["method"] = item["method"]
        db.execute(
            """INSERT INTO policy_comparison_events(project,baseline,current,version,created,actor,
        action,note,item,refs,signature,ticket) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*keys, rev, now, actor, action, note, item["key"], encode(refs), item["signature"], ticket),
        )
    return dict(version=rev, tickets=created)


def _advice(board, model):
    counts = Counter(
        x["label"] for r in board["items"] if r["status"] in ("待研判", "需重核") for x in r["signals"]
    )
    actions = [dict(label=k, count=v, hint=diff.HINTS[k]) for k, v in counts.most_common()]
    mode = "依据待研判片段统计"
    if model and len(actions) > 1:
        try:
            ranking = local_model._generate(
                "从监管项目新旧口径的复核项中选一项最优先处理的类别。关注取数范围与单位，不推断法律结论。",
                {"线索": [{"类别": a["label"], "组数": a["count"]} for a in actions]},
                {"priority": {"type": "string", "enum": list(counts)}},
                64,
            )["priority"]
            first = next(i for i, x in enumerate(actions) if x["label"] == ranking)
            actions.insert(0, actions.pop(first))
            mode = local_model.status()["model"] + " · 本地优先级建议"
        except (ValueError, KeyError, StopIteration):
            mode = "按线索数量排序，本地模型未返回有效结果"
    return dict(mode=mode, actions=actions, token=board["token"])


def handle(service, body, person=None):
    project = checked(body.get("project"), 50)
    op = checked(body.get("op"), 20)
    keys = project, checked(body.get("baseline"), 40), checked(body.get("asset"), 40)
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE" if op == "deltaSave" else "BEGIN")
        operations._require_project(db, project)
        board = _review(db, keys, requirements.Proof(db, project), op == "deltaExport")
        if op == "delta":
            return board
        if body.get("token") != board["token"]:
            raise ValueError("配对、方案或依据已更新，请重新比对")
        if op == "deltaAdvice":
            pass
        elif body.get("confirmed") is not True:
            raise ValueError("请确认两份材料与本次核对范围")
        elif op == "deltaSave":
            return _write(db, keys, board, body, person)
        elif op == "deltaExport":
            from .policy_changes_export import export

            return export(board)
        else:
            raise ValueError("未知发文比对操作")
    return _advice(board, body.get("model") is True)
