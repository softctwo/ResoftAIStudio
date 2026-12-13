"""Review externally edited answers against exact issued rows before a single atomic import."""

from __future__ import annotations
from collections import Counter
import base64
import hashlib
import json
import time

from . import govern, govern_packets as packets, govern_evidence, govern_store as store, mapping_excel
from .interview_form import digest
from .workbench import checked

READY = "可回收"
LIMIT = 4 * 1024 * 1024


def get(db, r, key):
    row = db.execute(
        "SELECT * FROM govern_packets WHERE family=? AND id=?", (r["family"], checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("找不到本项目本计划发出的工作簿，请核对编号")
    return row


def receipts(db, uid):
    return {v["code"]: v for v in db.execute("SELECT * FROM govern_receipts WHERE packet=?", (uid,))}


def tabs(encoded):
    book = mapping_excel.read_workbook("整改.xlsx", encoded, visible_only=True)
    if set(book["warnings"]) - {mapping_excel._WARNING_VALUES}:
        raise ValueError("反馈含公式、链接或无法核实的数据格式，请使用原模板并填写实际值")
    pages = {t["name"]: t["rows"] for t in book["sheets"]}
    if set(pages) != {"整改反馈", "核查范围", "填写说明"} or any(
        t["hidden"] or t.get("merges") for t in book["sheets"]
    ):
        raise ValueError("请保留反馈、核查、说明三张原表，不要增删、合并或隐藏")
    info = pages["填写说明"]
    if len(info) < 2 or len(info[1]) != 2 or info[1][0] != "工作簿编号":
        raise ValueError("工作簿编号缺失，请核实模板来源")
    return info[1][1], pages


def records(db, r, encoded):
    key, pages = tabs(encoded)
    row = get(db, r, key)
    if row["revoked"]:
        raise ValueError("该反馈表已撤回，未收回的反馈请使用新表")
    if row["run"] != r["id"]:
        raise ValueError("反馈表对应旧轮次，请根据最新复测重新导出")
    data = json.loads(row["payload"])
    expected = packets.template(data)
    for tab in expected[1:]:
        if pages[tab["name"]] != tab["rows"]:
            raise ValueError(tab["name"] + "有改动，已停止读取，请使用原表")
    values = pages["整改反馈"]
    if not values or values[0] != packets.HEADERS:
        raise ValueError("整改反馈表头被修改，请保留原始列")
    lookup = {t["fixed"][0]: t for t in data["rows"]}
    seen = set()
    results = []
    for i, v in enumerate(values[1:], 2):
        if not any(v):
            continue
        if not v or v[0] not in lookup or v[0] in seen:
            raise ValueError(f"第 {i} 行序号重复或不在此表")
        seen.add(v[0])
        old = lookup[v[0]]
        if v[:5] != old["fixed"] or v[-1] != old["marker"]:
            raise ValueError(f"第 {i} 行原始列或任务标记已变化，请核对整行")
        results.append((i, old, v[5:10]))
    if len(seen) != len(lookup):
        raise ValueError("整改反馈缺少原始行，请全部保留，未处理行留空")
    return data, results


def feedback(fields):
    if any(v.lstrip().startswith("=") for v in fields):
        raise ValueError("请勿填入公式")
    answer = govern.response(dict(zip(("cause", "analysis", "measure", "reference"), fields)))
    return answer | dict(sender=store.text(fields[-1], 40, "反馈人"))


def parse(db, r, body):
    blobs = body.get("files")
    if not isinstance(blobs, list) or not 1 <= len(blobs) <= 32:
        raise ValueError("请一次选择 1 至 32 份反馈工作簿")
    if not all(isinstance(v, str) and len(v) <= 1_400_000 for v in blobs) or sum(map(len, blobs)) > 5_593_000:
        raise ValueError("反馈工作簿单份限 1 MiB，合计限 4 MiB")
    tasks = store.items(db, r)
    entries = []
    packets_seen = set()
    total_bytes = 0
    for file, blob in enumerate(blobs, 1):
        try:
            try:
                raw = base64.b64decode(blob, validate=True)
            except (ValueError, TypeError):
                raise ValueError("文件内容编码不正确") from None
            total_bytes += len(raw)
            if not 0 < len(raw) <= 1024 * 1024 or total_bytes > LIMIT:
                raise ValueError("工作簿单份限 1 MiB，合计限 4 MiB")
            sha = hashlib.sha256(raw).hexdigest()
            issued, rows = records(db, r, blob)
            uid = issued["id"]
            if uid in packets_seen:
                raise ValueError("请勿重复选择同一份工作簿")
            packets_seen.add(uid)
            imported = receipts(db, uid)
            for line, source, values in rows:
                code = source["code"]
                task = tasks.get(code)
                row = dict(
                    file=file,
                    line=line,
                    packet=uid,
                    sha=sha,
                    code=code,
                    version=source["version"],
                    owner=issued["owner"],
                    unit=issued["unit"],
                    rule=source["fixed"][1],
                    field=source["fixed"][2],
                    answer={},
                    note="",
                    status=READY,
                )
                if not any(v.strip() for v in values):
                    row.update(status="未填写", note="整行留空，不变更")
                else:
                    try:
                        answer = feedback(values)
                        row["answer"] = answer
                        if code in imported:
                            if imported[code]["answer"] == digest(answer):
                                row.update(status="已回收", note="已登记相同内容，不重复提交")
                            else:
                                row.update(status="有冲突", note="该任务已回收另一份答复，请核对原记录")
                        elif not task or task["version"] != source["version"] or task["status"] != "整改中":
                            row.update(status="已失效", note="任务已改派、已提交或版本变化，请重新导出")
                    except ValueError as exc:
                        row.update(status="待补充", note=str(exc))
                entries.append(row)
        except ValueError as exc:
            raise ValueError(f"文件 {file} · {exc}") from None
    duplicates = Counter(v["code"] for v in entries if v["status"] == READY)
    for e in entries:
        if e["status"] == READY and duplicates[e["code"]] > 1:
            e.update(status="有冲突", note="多份工作簿反馈同一任务，请核对后只选一份")
    return dict(
        files=len(blobs),
        rows=entries,
        counts=dict(Counter(v["status"] for v in entries)),
        digest=digest([r["project"], r["id"], entries]),
    )


def apply(db, r, plan, body, who):
    if body.get("digest") != plan["digest"] or body.get("confirmed") is not True:
        raise ValueError("预检结果已变化，请重新预检并确认")
    chosen = body.get("codes")
    ready = {e["code"]: e for e in plan["rows"] if e["status"] == READY}
    if (
        not isinstance(chosen, list)
        or not chosen
        or not all(isinstance(c, str) and c in ready for c in chosen)
        or len(chosen) != len(set(chosen))
    ):
        raise ValueError("请选择已通过预检的可回收项，不能重复选择")
    tasks = store.items(db, r)
    now = int(time.time())
    for code in chosen:
        e = ready[code]
        t = tasks[code]
        live = get(db, r, e["packet"])
        if (
            live["revoked"]
            or live["run"] != r["id"]
            or t["version"] != e["version"]
            or t["status"] != "整改中"
            or db.execute(
                "SELECT 1 FROM govern_receipts WHERE packet=? AND code=?", (e["packet"], code)
            ).fetchone()
        ):
            raise ValueError("原表或反馈已更新，请重新预检，整批未写入")
        a = e["answer"]
        t.update(**a, status="待复测", submitted=who[0], author=who[1], packet=e["packet"], fileSha=e["sha"])
        store.write(
            db,
            r,
            t,
            who,
            "回收整改",
            f"{a['reference']} · 反馈人 {a['sender']} · 反馈表 {e['packet'][:12]}",
            now,
        )
        db.execute(
            "INSERT INTO govern_receipts VALUES(?,?,?,?,?,?,?)",
            (e["packet"], code, now, *who, e["sha"], digest(a)),
        )
    return dict(updated=len(chosen))


def inbox(db, r, body, person):
    page = body.get("page", 1)
    if type(page) is not int or not 1 <= page <= 100000:
        raise ValueError("页码无效")
    size = 30
    total = db.execute("SELECT COUNT(*) FROM govern_packets WHERE family=?", (r["family"],)).fetchone()[0]
    tasks = store.items(db, r)
    rows = []
    for row in db.execute(
        """SELECT * FROM govern_packets WHERE family=? ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?""",
        (r["family"], size, (page - 1) * size),
    ):
        issued = json.loads(row["payload"])
        done = receipts(db, row["id"])
        waiting = sum(
            t["code"] not in done
            and tasks[t["code"]]["version"] == t["version"]
            and tasks[t["code"]]["status"] == "整改中"
            for t in issued["rows"]
        )
        if row["revoked"] or row["run"] != r["id"]:
            waiting = 0
        amount = len(issued["rows"])
        if row["revoked"]:
            status = "已撤回"
        elif len(done) == amount:
            status = "已收齐"
        elif row["run"] != r["id"]:
            status = "旧轮次"
        elif not waiting:
            status = "已失效"
        elif done:
            status = "部分回收"
        else:
            status = "待回收"
        allowed = not person or person.id == row["member"] or "accept" in person.rights(r["project"])
        rows.append(
            dict(
                id=row["id"],
                revision=issued["revision"],
                actor=row["actor"],
                created=row["created"],
                unit=issued["unit"],
                owner=issued["owner"],
                total=amount,
                received=len(done),
                waiting=waiting,
                status=status,
                revoked=row["revoked"],
                by=row["by_actor"],
                reason=row["reason"],
                canCancel=bool(waiting and allowed),
                locators=issued["locators"],
            )
        )
    return dict(rows=rows, page=page, total=total, size=size)


def cancel(db, r, body, who, person):
    row = get(db, r, body.get("packet"))
    if row["revoked"] or row["run"] != r["id"] or body.get("confirmed") is not True:
        raise ValueError("请选择并确认当前轮次的有效工作簿")
    if person and row["member"] != who[1]:
        person.require(r["project"], "accept")
    reason = store.text(body.get("reason"), 200, "撤回原因")
    done = receipts(db, row["id"])
    if type(body.get("received")) is not int or len(done) != body["received"]:
        raise ValueError("回收进度发生变化，请重新查看")
    if len(done) == len(json.loads(row["payload"])["rows"]):
        raise ValueError("该表已全部收回，不能撤回")
    db.execute(
        "UPDATE govern_packets SET revoked=?,by_actor=?,by_member=?,reason=? WHERE id=?",
        (int(time.time()), *who, reason, row["id"]),
    )
    return dict(cancelled=True, received=len(done))


OPS = {"govPackPlan", "govPack", "govCollect", "govApply", "govInbox", "govCancel"}


def handle(service, db, r, body, person):
    op = body["op"]
    store.require_active(db, r)
    if op == "govInbox":
        return inbox(db, r, body, person)
    who = store.actor(body, person)
    if op in ("govPackPlan", "govPack"):
        plan = packets.batch(db, r, body)
        if op == "govPackPlan":
            return packets.preview(plan)
        if body.get("digest") != plan["digest"] or body.get("confirmed") is not True:
            raise ValueError("分发范围已变化，请重新预览并确认")
        issued, file = packets.pack(service, db, r, plan)
    if op in ("govCollect", "govApply"):
        incoming = parse(db, r, body)
        if op == "govCollect":
            return incoming
    # No writer lock held during Excel/ZIP parsing or source file scans.
    db.rollback()
    db.execute("BEGIN IMMEDIATE")
    latest = govern_evidence.latest(db, r["project"], r["id"], current=True)
    store.require_active(db, latest)
    if op == "govCancel":
        return cancel(db, latest, body, who, person)
    if op == "govPack":
        if packets.batch(db, latest, body)["digest"] != plan["digest"]:
            raise ValueError("分发范围已变化，请重新预览并确认")
        packets.issue(db, latest, issued, who)
        return file
    if op == "govApply":
        return apply(db, latest, incoming, body, who)
    raise ValueError("未知反馈操作")
