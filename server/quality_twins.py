"""Explain aligned violations on the two sides of one original comparison. No issue state is changed."""

from __future__ import annotations
import json
from types import SimpleNamespace

from . import (
    quality,
    quality_wire,
    quality_pairing,
    quality_twin_rows as cells,
    rule_conditions,
    standard_spec as spec,
)


def basis(db, project, key):
    row = quality._get(db, project, key)
    cfg = json.loads(row["config"])
    if row["state"] != "ready" or not cfg.get("wire"):
        raise ValueError("请从已完成的原报文送测结果核对两侧")
    current, _, batch, _ = quality_wire.resolve(db, project, cfg["source"])
    if any(cfg[k] != v for k, v in current.items()):
        raise ValueError("测试与原件或解析参数不符")
    summary = json.loads(row["summary"])
    if rule_conditions.legacy(cfg["plan"], summary):
        raise ValueError("原轮次缺少触发条件记录，请按当前口径重新送测")
    return row, cfg, batch, summary


def peer_info(row, cfg, summary):
    return dict(
        id=row["id"],
        revision=row["revision"],
        name=cfg["plan"]["name"],
        created=row["created"],
        sha=row["sha"],
        file=cfg["name"],
        fileSha=cfg["sha"],
        wire=cfg["wire"],
        rows=summary["rows"],
        issues=summary["issues"],
        keys=cfg["plan"]["keys"],
    )


def options(db, project, body):
    row, cfg, batch, _ = basis(db, project, body.get("id"))
    from_left = cfg["wire"]["side"] == "left"
    side = "right" if from_left else "left"
    wire = json.loads(batch["config"])
    choices = []
    for peer in db.execute(
        """SELECT id,revision,created,config,summary FROM quality_runs
        WHERE project=? AND state='ready' AND json_extract(config,'$.wire.run')=?
        AND json_extract(config,'$.wire.side')=? ORDER BY completed DESC,rowid DESC""",
        (project, batch["id"], side),
    ):
        other = json.loads(peer["config"])
        summary = json.loads(peer["summary"])
        hold = ""
        count = 0
        try:
            if rule_conditions.legacy(other["plan"], summary):
                raise ValueError("缺少条件覆盖记录")
            a, b = (cfg, other) if from_left else (other, cfg)
            rules, skipped = quality_pairing.match(wire, a, b)
            count = len(rules)
            if not count:
                hold = "没有同口径的规则" + (" · " + skipped[0]["why"] if skipped else "")
        except ValueError as e:
            hold = str(e)
        choices.append(
            dict(
                id=peer["id"],
                revision=peer["revision"],
                created=peer["created"],
                name=other["plan"]["name"],
                issues=summary["issues"],
                rows=summary["rows"],
                matched=count,
                hold=hold,
            )
        )
    return dict(side=side, choices=choices, source=row["id"])


def pair_of(db, project, body):
    a = basis(db, project, body.get("id"))
    b = basis(db, project, body.get("peer"))
    if a[2]["id"] != b[2]["id"] or a[1]["wire"]["side"] == b[1]["wire"]["side"]:
        raise ValueError("需要同一报文核对批次、本次和基准各一份测试")
    if a[1]["wire"]["side"] == "right":
        a, b = b, a
    left, x, batch, ls = a
    right, y, _, rs = b
    wire = json.loads(batch["config"])
    rules, excluded = quality_pairing.match(wire, x, y)
    if not rules:
        raise ValueError("所选轮次没有可同口径比对的规则")
    allowed = {r["id"] for r in rules}
    stats = {
        s: {d["id"]: d for d in v["counts"] if d["id"] in allowed} for s, v in (("left", ls), ("right", rs))
    }
    if any(set(d) != allowed for d in stats.values()):
        raise ValueError("规则和覆盖情况不一致")
    token = spec.digest(
        [
            "quality-twins.v1",
            project,
            wire,
            batch["id"],
            batch["sha"],
            left["id"],
            left["sha"],
            right["id"],
            right["sha"],
            x,
            y,
            stats,
        ]
    )
    report = dict(
        token=token,
        run=batch["id"],
        sha=batch["sha"],
        keys=wire["keys"],
        left=peer_info(left, x, ls),
        right=peer_info(right, y, rs),
        demo=x["demo"],
        scope=x["plan"]["scope"],
        book=x.get("book"),
        population=x["plan"].get("population"),
        rules=rules,
        excluded=excluded,
        stats=stats,
        labels=cells.LABELS,
    )
    return SimpleNamespace(
        project=project,
        left=left,
        right=right,
        batch=batch,
        configs=dict(left=x, right=y),
        rules=rules,
        stats=stats,
        report=report,
    )


def handle(service, project, body):
    with service.db() as db:
        db.execute("BEGIN")
        if body["op"] == "twinChoices":
            return options(db, project, body)
        pair = pair_of(db, project, body)
    params = cells.filters(body, pair.rules)
    download = body["op"] in ("twinFile", "twinSampleFile")
    sampling = body["op"] in ("twinSample", "twinSampleFile")
    if (download or sampling or "token" in body) and body.get("token") != pair.report["token"]:
        raise ValueError("核对依据已变化，请重新核对两侧结果")
    if download and body.get("confirmed") is not True:
        raise ValueError("底稿包含业务键和送测原值，请确认内部导出权限")
    with cells.combine(service, pair) as (db, counts):
        if sampling:
            from . import quality_sample

            data = quality_sample.build(service, db, pair, params, body.get("limit"))
            return quality_sample.workbook(pair, data, body.get("stamp")) if download else data
        info = pair.report | dict(filters=params, **counts)
        if download:
            from . import quality_twin_files

            return quality_twin_files.download(db, pair, info)
        rows = cells.view(db, pair, params, body.get("page", 1))
    from . import delta_quality

    with service.db() as db:
        delta_quality.assigned(db, project, pair.batch["id"], rows["items"])
    return info | dict(rows=rows)
