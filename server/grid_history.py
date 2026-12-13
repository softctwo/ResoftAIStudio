"""Keep per-project reconciliations and reuse only unchanged, explicitly assigned classes."""

from __future__ import annotations

from collections import Counter
import time
from uuid import uuid4
import zlib
from . import standards
from .standard_spec import digest
from .workbench import checked
from .reconciliation import required

SCHEMA = """
CREATE TABLE IF NOT EXISTS grid_calculations(
 id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),
 sheet TEXT NOT NULL REFERENCES batch_runs(id),detail TEXT NOT NULL REFERENCES batch_runs(id),
 scope TEXT NOT NULL,day TEXT NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL,title TEXT NOT NULL,
 token TEXT NOT NULL,selected INTEGER NOT NULL,matched INTEGER NOT NULL,
 digest TEXT NOT NULL,payload BLOB NOT NULL,
 UNIQUE(project,token)
);
CREATE INDEX IF NOT EXISTS grid_calculations_scope ON grid_calculations(project,scope,created);
"""
META = "id,sheet,detail,day,created,actor,title,selected,matched,digest"


def scope(cell):
    keys = cell["key"]
    return digest([cell["scheme"], cell["demo"], keys[0], keys[1], keys[3], keys[4]])


def header(record):
    return {k: record[k] for k in META.split(",")}


def records(service, project, cell, q="", offset=0):
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise ValueError("请核对历史记录页码")
    with service.db() as db:
        rows = list(
            db.execute(
                f"""SELECT {META} FROM grid_calculations WHERE project=? AND scope=? AND day<=?
            AND instr(lower(day||' '||title||' '||actor),lower(?))>0
            ORDER BY day DESC,rowid DESC LIMIT 31 OFFSET ?""",
                (project, scope(cell), cell["date"], checked(q, 100), offset),
            )
        )
    return dict(items=[dict(r) for r in rows[:30]], offset=offset, more=len(rows) > 30)


def read(db, project, ident):
    row = db.execute(
        "SELECT * FROM grid_calculations WHERE project=? AND id=?", (project, required(ident, 40))
    ).fetchone()
    if not row:
        raise ValueError("本项目无此复算记录")
    meta = dict(row)
    expected = meta.pop("digest")
    try:
        data = standards.unpack(meta.pop("payload"))
    except (ValueError, zlib.error, UnicodeError):
        raise ValueError("原复算记录无法读取，请核对备份") from None
    if digest([meta, data]) != expected:
        raise ValueError("复算记录的归档摘要不一致")
    return header(row), data


def wire_signature(cfg):
    """Ignore material IDs, data digests and dates. A changed record layout requires a fresh review."""
    wire = cfg.get("wire")
    if not wire:
        return ""
    parsing = [{k: v for k, v in cfg[side].items() if k != "id"} for side in ("left", "right")]
    return digest([wire["version"], wire["headers"], wire["columns"], parsing])


def signature(view):
    detail = view["detail"]
    fields = {c["id"]: (c["left"], c["right"]) for c in detail["columns"]}
    plan = view["plan"]
    return {
        "明细格式": detail["wire"],
        "报文结构与逐列规则": detail.get("wireSignature", ""),
        "业务键": sorted(v for k, v in fields.items() if k.startswith("k")),
        "分类字段": fields[view["column"]["id"]],
        "机构": fields.get(plan["org"]),
        "币种": fields.get(plan["currency"]),
        "金额字段": detail["value"],
        "金额单位": detail["units"],
        "报表单位": view["cell"]["units"],
        "日期字段": detail["dates"],
        "公共条件": sorted((fields[f["id"]], sorted(f["values"])) for f in plan["filters"]),
        "币种限制": sorted(fields[c["id"]] for c in detail["columns"] if c["currency"]),
    }


def compare(db, project, body, current):
    original, old = read(db, project, body.get("previous"))
    oldview = old["view"]
    if scope(oldview["cell"]) != scope(current["cell"]) or original["day"] > current["cell"]["date"]:
        raise ValueError("仅可选同项目、机构、币种、表列与核对场景的当期或更早记录")
    if body.get("previousDigest") != original["digest"]:
        raise ValueError("原归档摘要有变，请重新选择")
    before, after = signature(oldview), signature(current)
    changes = [key for key in before if before[key] != after[key]]
    rows = {m["code"]: m for m in current["targets"]}
    oldrows = {m["code"]: m for m in oldview["targets"]}
    mapping = old["outcome"]["mapping"]
    excluded = old["outcome"]["excluded"]
    former = set(mapping) | set(excluded)
    current_values = set()
    lines = []
    counts = Counter()
    for r in current["codes"]:
        v = r["value"]
        current_values.add(v)
        code = mapping.get(v, "")
        state = "可供核对"
        if changes:
            state = "公共口径有变"
        elif v not in former:
            state = "本期新增"
        elif v in excluded:
            state = "原已排除"
        elif code not in rows:
            state = "行码已移除"
        elif rows[code]["hold"]:
            state = "当前行另核"
        elif oldrows[code]["captions"] != rows[code]["captions"]:
            state = "行列名称有变"
        elif not all(rows[code]["titles"]):
            state = "行名不全"
        elif any(r["blocked"]):
            state = "本期明细待核"
        counts[state] += 1
        lines.append(
            dict(
                value=v,
                code=code,
                prior=oldrows[code]["titles"] if code else [],
                reason=excluded.get(v, ""),
                state=state,
                usable=state == "可供核对",
            )
        )
    return dict(
        source=original,
        changes=changes,
        items=lines,
        counts=dict(counts),
        missing=sorted(former - current_values),
        priorNote=oldview["plan"]["note"],
        priorStats=old["outcome"]["stats"],
    )


def save(service, project, body, view, out):
    standards.confirm(body, out["token"])
    title = required(body.get("title"), 96, "请填写口径名称")
    actor = standards.actor(body)
    cell = view["cell"]
    parent = None
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        found = db.execute(
            "SELECT id FROM grid_calculations WHERE project=? AND token=?", (project, out["token"])
        ).fetchone()
        if found:
            return dict(record=read(db, project, found["id"])[0], existing=True)
        if "previous" in body:
            prior = compare(db, project, body, view)
            if prior["changes"]:
                raise ValueError("公共口径变化，请先清除历史引用")
            parent = {k: prior[k] for k in ("source", "counts", "missing")}
            parent["same"] = sum(
                1 for x in prior["items"] if x["usable"] and out["mapping"].get(x["value"]) == x["code"]
            )
        record = dict(
            id=uuid4().hex,
            project=project,
            scope=scope(cell),
            day=cell["date"],
            sheet=cell["id"],
            detail=view["detail"]["id"],
            created=int(time.time()),
            actor=actor,
            title=title,
            selected=out["selected"],
            matched=out["stats"].get("两侧对平", 0),
            token=out["token"],
        )
        payload = dict(view=view, outcome=out, source=parent)
        edition = record | dict(digest=digest([record, payload]), payload=standards.pack(payload))
        db.execute(
            """INSERT INTO grid_calculations(id,project,scope,day,sheet,detail,created,actor,title,selected,matched,token,digest,payload)
            VALUES(:id,:project,:scope,:day,:sheet,:detail,:created,:actor,:title,:selected,:matched,:token,:digest,:payload)""",
            edition,
        )
        return dict(record=header(edition), existing=False)
