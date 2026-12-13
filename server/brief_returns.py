"""Review several returned workbooks together, scoped to the project's frozen questions."""

from __future__ import annotations
from collections import defaultdict
from hashlib import sha256
import time
from uuid import uuid4
import zlib

from . import (
    brief_forms as forms,
    brief_dispatch as dispatch,
    brief_deferred as deferred,
    brief_alignment,
    brief_names,
    briefings,
    mapping_excel,
    standard_spec as spec,
    standards,
)
from .reconciliation import required
from .workbench import checked

OPS = {"briefReceive", "briefAdopt", "briefReceipts", "briefReceipt", "briefDeferredFile"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_receipts(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),created INTEGER NOT NULL,member TEXT NOT NULL,
 actor TEXT NOT NULL,files INTEGER NOT NULL,failed INTEGER NOT NULL,applied INTEGER NOT NULL,
 changes INTEGER NOT NULL,disputed INTEGER NOT NULL,records INTEGER NOT NULL,digest TEXT NOT NULL,payload BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS brief_receipts_project ON brief_receipts(project,created);
CREATE TABLE IF NOT EXISTS brief_return_versions(
 receipt TEXT NOT NULL REFERENCES brief_receipts(id),version TEXT NOT NULL REFERENCES brief_versions(id),
 verified INTEGER NOT NULL,need INTEGER NOT NULL,corrections INTEGER NOT NULL,PRIMARY KEY(receipt,version)
);
"""
META = "id,created,member,actor,files,failed,applied,changes,disputed,records,digest"
MAX_FILES = 60
MAX_ROWS = 6000
CONFLICT = "多方冲突"
CHANGE = "与存档不同"
SAME = "相同"
ADD = "新增"


def unpack(body):
    """Parse bounded workbook contents before taking a database write lock."""
    sources = body.get("files")
    if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_FILES:
        raise ValueError(f"请选择 1 至 {MAX_FILES} 份答复表")
    result = []
    seen = {}
    total = 0
    remaining = 16 * 1024 * 1024
    for i, file in enumerate(sources, 1):
        if not isinstance(file, dict):
            raise ValueError("请核实文件列表")
        raw = mapping_excel._decode_file(file.get("encoded"), remaining)
        remaining -= len(raw)
        sha = sha256(raw).hexdigest()
        row = dict(index=i, sha=sha, size=len(raw))
        if sha in seen:
            result.append((row | dict(duplicate=seen[sha]), None))
            continue
        seen[sha] = i
        try:
            checked(file.get("name"), 240)
            data, _ = forms.opened(dict(file=file))
            if set(data) == dispatch.SHEETS:
                intro = data[dispatch.INTRO]
                if len(intro) < 4 or any(len(r) < 2 for r in intro[:4]):
                    raise ValueError("答复表缺少分发标识")
                cap = dispatch.LIMIT + 1
            else:
                forms.validate(data)
                cap = 530
            if any(len(rows) > cap for rows in data.values()):
                raise ValueError("超出单份访谈提纲题量，请使用原版答复表")
        except ValueError as e:
            result.append((row | dict(error=str(e)[:240]), None))
            continue
        total += sum(len(str(v)) for rows in data.values() for r in rows for v in r)
        if total > 20_000_000:
            raise ValueError("本批表内文字过多，请分批核对")
        result.append((row, data))
    return result


def active(db, project, base, cache):
    key = base["brief"]
    if key not in cache:
        row = db.execute(
            """SELECT * FROM brief_versions WHERE project=? AND brief=? ORDER BY revision DESC LIMIT 1""",
            (project, key),
        ).fetchone()
        packet = briefings.read(row)
        if row["meeting"]:
            raise ValueError("已转入访谈草稿，请在访谈记录中继续核实")
        if row["kind"] == brief_names.PENDING:
            raise ValueError("核名待复核，请先完成复核或撤回")
        if brief_alignment.latest(db, project, packet["source"])[1]["stale"]:
            raise ValueError("提纲绑定的工作簿或来源字典已更新，请先核对版本")
        cache[key] = (row, packet)
    return cache[key]


def inspect(db, project, data, file, cache):
    if dispatch.INTRO in data:
        return dispatch.inspect(db, project, data, file, cache)
    base = briefings.load(db, project, data[forms.INTRO][1][1])
    old = briefings.read(base)
    row, packet = active(db, project, base, cache)
    if old["tag"] != packet["tag"] or base["revision"] > row["revision"]:
        raise ValueError("本表的问题或范围已有变化，请用新版提纲核实")
    review = forms.inspect(data, base, old, packet["answers"], file["sha"])
    out = file | dict(
        brief=row["brief"],
        id=row["id"],
        title=row["title"],
        revision=row["revision"],
        issued=base["id"],
        role=review["role"],
        base=base["revision"],
        digest=row["digest"],
        answers=len(review["items"]),
        total=review["total"],
    )
    return out, [(out, i) for i in review["items"]]


def preview(db, project, files, body=None):
    requested = deferred.request(body or {}, files)
    held = surveyed = 0
    cache = {}
    groups = defaultdict(dict)
    registry = []
    replies = 0
    for msg, sheets in files:
        if sheets is None:
            registry.append(msg)
            continue
        try:
            file, items = inspect(db, project, sheets, msg, cache)
        except ValueError as e:
            registry.append(msg | dict(error=str(e)[:240]))
            continue
        surveyed += file["answers"]
        items = deferred.decide(file, items, requested)
        if file.get("separate"):
            held += file["answers"] - len(items)
        registry.append(file)
        replies += len(items)
        if surveyed > MAX_ROWS:
            raise ValueError(f"本批已填答复超过 {MAX_ROWS:,} 行，请分批核对")
        for ref, item in items:
            slot = ref["brief"], item["key"]
            cid = spec.digest([slot, item["incoming"]])
            by_value = groups[slot]
            option = by_value.setdefault(
                cid,
                dict(
                    id=cid,
                    brief=ref["brief"],
                    current=ref["id"],
                    title=ref["title"],
                    revision=ref["revision"],
                    key=item["key"],
                    subject=item["subject"],
                    prior=item["prior"],
                    incoming=item["incoming"],
                    sources=[],
                ),
            )
            source = dict(file=file["index"], line=item["line"])
            if file.get("dispatch"):
                source.update(label=item["label"], dispatch=file["dispatch"])
            option["sources"].append(source)
    items = []
    conflicts = identical = fresh = changes = 0
    for slot, choices in groups.items():
        many = len(choices) > 1
        conflicts += many
        for item in choices.values():
            same = item["prior"] == item["incoming"]
            if same:
                status = SAME
                identical += 1
            elif many:
                status = CONFLICT
            elif item["prior"]:
                status = CHANGE
                changes += 1
            else:
                status = ADD
                fresh += 1
            items.append(item | dict(status=status, conflict=many, slot=spec.digest(slot)))
    items.sort(
        key=lambda r: (
            not r["conflict"],
            r["status"] != CHANGE,
            r["status"] == SAME,
            r["title"],
            r["brief"],
            r["key"],
            r["sources"][0]["file"],
        )
    )
    failed = sum("error" in r for r in registry)
    copies = sum("duplicate" in r for r in registry)
    stats = dict(
        total=len(files),
        failed=failed,
        copies=copies,
        valid=len(files) - failed - copies,
        replies=replies,
        merged=replies - len(items),
        questions=len(groups),
        conflicts=conflicts,
        same=identical,
        fresh=fresh,
        changes=changes,
        options=len(items),
    )
    if requested:
        raise ValueError("分开回收的场次或文件状态已变化，请重新核对原件")
    if held:
        stats["deferred"] = held
    result = dict(files=registry, stats=stats, items=items)
    return result | dict(token=spec.digest([project, result])), cache


def chosen(body, review):
    choices = body.get("selection")
    if not isinstance(choices, list) or not choices or len(choices) > len(review["items"]):
        raise ValueError("请先选择要采纳的答复")
    if review["stats"]["failed"] and body.get("skipErrors") is not True:
        raise ValueError("请确认跳过校验未通过的文件")
    candidates = {r["id"]: r for r in review["items"]}
    picks = {}
    touched = set()
    for entry in choices:
        if not isinstance(entry, dict):
            raise ValueError("请检查采纳范围")
        key = required(entry.get("id"), 64)
        item = candidates.get(key)
        if not item or item["status"] == SAME:
            raise ValueError("不能采纳重复或不在本次预检中的答复")
        if item["slot"] in touched:
            raise ValueError("同一提纲的同一题最多采纳一个答复")
        reason = checked(entry.get("reason", ""), 220)
        if item["status"] in (CONFLICT, CHANGE) and len(reason) < 4:
            raise ValueError("请逐项填写冲突取舍或更正依据，至少 4 字")
        picks[key] = reason
        touched.add(item["slot"])
    return picks


def save(db, project, body, person, review, cache):
    standards.confirm(body, review["token"])
    note = deferred.validate(body, review)
    picks = chosen(body, review)
    rid = uuid4().hex
    grouped = defaultdict(list)
    log = []
    changed = overwritten = resolved = 0
    for item in review["items"]:
        key = item["id"]
        keep = key in picks
        if keep:
            grouped[item["brief"]].append(item)
            changed += 1
            overwritten += item["prior"] is not None
            resolved += item["incoming"]["resolved"]
        # Retain identifiers and acceptance decisions. Keep rejected text out
        # of project records and do not persist the imported Excel binaries.
        log.append(
            {k: v for k, v in item.items() if k not in ("prior", "incoming")}
            | dict(accepted=keep, reason=picks.get(key, ""))
        )
    applied = []
    stats_rows = []
    for series, items in grouped.items():
        row, p = cache[series]
        sources = []
        for r in items:
            key = r["key"]
            p["answers"][key] = r["incoming"]
            p.get("holds", {}).pop(key, None)
            sources.append(dict(key=key, choice=r["id"], reason=picks[r["id"]], refs=r["sources"]))
        p["change"] = dict(receipt=rid, keys=[r["key"] for r in items], sources=sources)
        record = briefings.save(db, project, person, body, p, "回收答复", row)["record"]
        verified = sum(r["incoming"]["resolved"] for r in items)
        stats_rows.append(
            (rid, record["id"], verified, len(items) - verified, sum(r["prior"] is not None for r in items))
        )
        applied.append(
            dict(
                brief=series,
                id=record["id"],
                title=record["title"],
                prior=row["id"],
                revision=record["revision"],
                count=len(items),
                digest=record["digest"],
            )
        )
    stats = review["stats"]
    payload = dict(
        files=review["files"],
        stats=stats,
        items=log,
        applied=applied,
        token=review["token"],
        resolved=resolved,
    )
    if note:
        payload["deferNote"] = note
    meta = dict(
        id=rid,
        project=project,
        actor=person.name if person else standards.actor(body),
        member=person.id if person else "",
        created=int(time.time()),
        files=stats["total"],
        failed=stats["failed"],
        applied=changed,
        changes=overwritten,
        disputed=stats["conflicts"],
        records=len(applied),
    )
    row = meta | dict(digest=spec.digest([meta, payload]), payload=standards.pack(payload))
    db.execute(
        """INSERT INTO brief_receipts VALUES(:id,:project,:created,:member,:actor,:files,:failed,
        :applied,:changes,:disputed,:records,:digest,:payload)""",
        row,
    )
    db.executemany("INSERT INTO brief_return_versions VALUES(?,?,?,?,?)", stats_rows)
    return dict(record={k: row[k] for k in META.split(",")}, detail=payload)


def history(db, project, body):
    if body["op"] == "briefReceipts":
        offset = body.get("offset", 0)
        if type(offset) is not int or not 0 <= offset <= 1_000_000:
            raise ValueError("请核实回收记录页码")
        items = list(
            db.execute(
                f"""SELECT {META} FROM brief_receipts WHERE project=? ORDER BY rowid DESC LIMIT 31 OFFSET ?""",
                (project, offset),
            )
        )
        return dict(items=[dict(r) for r in items[:30]], more=len(items) > 30, offset=offset)
    r = db.execute(
        "SELECT * FROM brief_receipts WHERE project=? AND id=?", (project, required(body.get("id"), 40))
    ).fetchone()
    if not r:
        raise ValueError("本项目找不到该回收记录")
    meta = {k: r[k] for k in r.keys() if k not in ("payload", "digest")}
    try:
        payload = standards.unpack(r["payload"])
    except (UnicodeError, ValueError, zlib.error):
        raise ValueError("回收记录损坏，请核实原始资料") from None
    if spec.digest([meta, payload]) != r["digest"]:
        raise ValueError("回收记录与归档摘要不符")
    return dict(record={k: r[k] for k in META.split(",")}, detail=payload)


def handle(db, project, body, person, files):
    if body["op"] in ("briefReceipts", "briefReceipt"):
        return history(db, project, body)
    if body["op"] == "briefDeferredFile":
        return deferred.download(history(db, project, body), body)
    review, cache = preview(db, project, files, body)
    if body["op"] == "briefReceive":
        return review
    return save(db, project, body, person, review, cache)
