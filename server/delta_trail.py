"""Re-open only selected movements of a signed, project-scoped revision. Never trust a supplied column map."""

from __future__ import annotations
from collections import Counter
from contextlib import closing
from decimal import localcontext
import hashlib
import tempfile
import zipfile

from . import delta_lookup, delta_rollup, delta_store, handover, materials, operations
from .reconciliation import required, numeric, text, UNITS
from .workbench import checked

LIMIT = 100


def resolve(service, project, body):
    role = delta_lookup.kind(body.get("kind"))
    with service.db() as db:
        db.execute("BEGIN")
        operations._require_project(db, project)
        row = delta_store.get(db, project, body.get("id"))
        revision = body.get("revision")
        if type(revision) is not int or not 1 <= revision <= row["current"]:
            raise ValueError("请指定已保存的调查版本")
        snapshot = delta_store.packet(db, row["id"], revision)
        proof = snapshot["proof"]
        if proof["digest"] != body.get("proof"):
            raise ValueError("调查底稿摘要不符，请重新打开当前版本")
        matches = proof.get("matches", [])
        plan = next((v for v in matches if v["config"]["kind"] == role and "aggregate" in v["config"]), None)
        if plan is None:
            raise ValueError("该版本没有关联此项汇总底稿")
        doc = materials.get(db, project, plan["material"])
        if doc["sha"] != plan["sha"]:
            raise ValueError("原始流水文件摘要变化")
        event = db.execute(
            "SELECT digest,state FROM delta_versions WHERE report=? AND revision=?", (row["id"], revision)
        ).fetchone()
        meta = dict(
            id=row["id"],
            revision=revision,
            state=event["state"],
            digest=event["digest"],
            proof=proof["digest"],
        )
        return meta, doc, plan, snapshot["facts"]


def entries(service, project, doc, plan, facts, selected):
    cfg = plan["config"]
    byref = {v["ref"]: v for v in selected}
    lines = {tuple(r["key"]): byref[r["ref"]] for r in facts["items"] if r["ref"] in byref}
    count = Counter()
    totals = Counter()
    stamps = {ref: hashlib.sha256() for ref in byref}
    with materials.table(service, project, doc, cfg["source"]) as (headers, data), localcontext() as ctx:
        ctx.prec = 80
        pos = delta_lookup.positions(cfg, headers)
        identity = delta_rollup.positions(cfg, pos)
        k = [pos[col] for col in cfg["keys"]]
        a = pos[cfg["amount"]]
        d = pos.get(cfg["day"])
        c = pos.get(cfg["currency"])
        unit = UNITS[cfg["unit"]]
        for n, v in data:
            key = tuple(v[i].strip() for i in k)
            row = lines.get(key)
            if not row:
                continue
            ref = row["ref"]
            day = delta_lookup.day_value(v[d].strip()) if d is not None else cfg["reportDay"]
            if cfg["onlyDay"] and day and day != cfg["reportDay"]:
                continue
            code = v[c].strip() if c is not None else cfg["fixed"]
            original = v[a].strip()
            num = numeric(original)
            if day != cfg["reportDay"] or code != row["currency"] or num is None:
                raise ValueError("原行时点、币种或金额与归档口径不符")
            ids = [v[i].strip() for i in identity]
            amount = num * unit
            count[ref] += 1
            totals[ref] += amount
            delta_rollup.feed(stamps[ref], n, delta_rollup.signature(ids), original)
            yield dict(
                ref=ref, line=n, key=key, ids=ids, day=day, currency=code, raw=original, value=text(amount)
            )
    for ref, row in byref.items():
        if (
            count[ref] != row["hits"]
            or text(totals[ref]) != row["value"]
            or stamps[ref].hexdigest() != row["fingerprint"]
        ):
            raise ValueError("底稿行数、合计或定位摘要与调查归档不符")


def page(service, project, doc, plan, facts, body):
    ref = required(body.get("ref"), 32, "请提供调查行编号")
    row = next((r for r in plan["rows"] if r["ref"] == ref), None)
    if not row:
        raise ValueError("该业务键未在本版引用")
    page = body.get("page", 1)
    if type(page) is not int or page < 1 or (page - 1) * LIMIT >= row["hits"]:
        raise ValueError("页码超出引用范围")
    search = checked(body.get("query", ""), 128).casefold()
    skip = (page - 1) * LIMIT
    values = []
    size = 0
    with closing(entries(service, project, doc, plan, facts, [row])) as stream:
        for v in stream:
            if search and not (search in str(v["line"]) or any(search in s.casefold() for s in v["ids"])):
                continue
            if skip <= size < skip + LIMIT:
                values.append(v)
            size += 1
            if not search and len(values) == LIMIT and size < row["hits"]:
                size = row["hits"]
                break
    if skip and not values:
        raise ValueError("该页没有匹配流水")
    return dict(ref=ref, page=page, size=LIMIT, total=size, items=values)


def archive(service, project, doc, plan, facts, meta):
    cfg = plan["config"]
    name = f"RegPilot-Movements-{meta['id'][:8]}-R{meta['revision']}-{cfg['kind']}.zip"
    handle = tempfile.TemporaryFile(dir=service.root)
    try:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as out:
            package = handover.Package(out)
            header = [
                "核查编号",
                "原行号",
                *("业务键·" + k for k in cfg["keys"]),
                *("流水标识·" + k for k in cfg["aggregate"]["identity"]),
                "报告日",
                "币种",
                "原值（" + cfg["unit"] + "）",
                "元值",
            ]
            package.csv(
                "引用流水.csv",
                header,
                (
                    [r["ref"], r["line"], *r["key"], *r["ids"], r["day"], r["currency"], r["raw"], r["value"]]
                    for r in entries(service, project, doc, plan, facts, plan["rows"])
                ),
            )
            package.csv(
                "分组核对.csv",
                [
                    "核查编号",
                    "币种",
                    "笔数",
                    "正向元",
                    "负向元",
                    "抵消元",
                    "绝对发生元",
                    "净额元",
                    "本组流水 SHA-256",
                ],
                (
                    [
                        r[k]
                        for k in (
                            "ref",
                            "currency",
                            "hits",
                            "positive",
                            "negative",
                            "offset",
                            "gross",
                            "value",
                            "fingerprint",
                        )
                    ]
                    for r in plan["rows"]
                ),
            )
            package.data(
                "使用说明.txt",
                (
                    "项目内部复核材料，含业务标识和金额，请按授权保管。仅列本调查版本已引用的流水。"
                    "CSV 使用 UTF-8，请按文本导入各列以保留前导零与小数。可能被识别为公式的文本已加单引号保护。"
                    "如需核实原值，使用归档材料摘要和原行号回查原始文件。首末行之间可能夹有其他业务的记录。"
                    "净额为正向及负向之和，抵消为两侧绝对值中的较小值。不跨币种合计。"
                ).encode("utf-8-sig"),
            )
            package.json(
                "manifest.json",
                dict(
                    format="regpilot.movement.v1",
                    scope="internal",
                    revision=meta,
                    source=plan["name"],
                    sha=plan["sha"],
                    config=cfg,
                    stamp=plan["stamp"],
                    stats=plan["stats"],
                    files=package.manifest,
                ),
            )
        size = handle.tell()
        handle.seek(0)
        return handover.Download(handle, size, name)
    except BaseException:
        handle.close()
        raise


def handle(service, body):
    project = required(body.get("project"), 50)
    meta, doc, plan, facts = resolve(service, project, body)
    if body["op"] == "proofLines":
        return page(service, project, doc, plan, facts, body)
    return archive(service, project, doc, plan, facts, meta)
