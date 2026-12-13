"""Use a completed comparison's pinned parser to run single-table checks on every source record."""

from __future__ import annotations

from contextlib import contextmanager
from itertools import islice
import json

from . import batches, materials, wire_engine, wire_formats, quality_direct
from .standard_spec import digest


def _binding(run, cfg, side, *, compact=False):
    spec = cfg[side]
    layout = {k: v for k, v in spec.items() if k != "id"}
    header = cfg["wire"]["headers"][side]
    columns = cfg["wire"]["columns"]
    origin = dict(run=run["id"], side=side, sha=run["sha"])
    source = dict(
        id=spec["id"], sheet=spec["sheet"], header=spec["header"], delimiter=spec["delimiter"], wire=origin
    )
    # Include local field roles, never the counterpart's file id or header order.
    contract = digest(
        [
            side,
            layout,
            header,
            cfg["date"],
            cfg["scheme"],
            cfg["units"][side],
            [(c[side], c["kind"], c["required"]) for c in columns if c[side]],
        ]
    )
    info = dict(
        **origin,
        family=run["family"],
        revision=run["revision"],
        name=cfg["name"],
        date=cfg["date"],
        method=spec["method"],
        contract=contract,
        record=spec.get("xml", {}).get("record", ""),
    )
    if compact:
        return source, info
    info.update(
        rows=json.loads(run["summary"])["profiles"][side]["rows"],
        columns=len(header),
        scheme=cfg["scheme"],
        dayField=cfg["dates"][side],
        amount=cfg["value"][side],
        unit=cfg["units"][side] if cfg["value"][side] else "",
        keys=[p[side] for p in cfg["keys"]],
        omitted=[c[side] for c in columns if c[side] and c["kind"] == "omit"],
    )
    return source, info


def catalog(db, project):
    # The chooser never needs large quality summaries, XML node trees or the list
    # of ignored columns. Fetch the source file identities in one indexed query.
    items = []
    for row in db.execute(
        """
        SELECT b.id,b.family,b.revision,b.sha,b.config,b.demo,
               l.name left_name,l.sha left_sha,r.name right_name,r.sha right_sha
          FROM batch_runs b
          JOIN material_uses a ON a.run=b.id AND a.role='left'
          JOIN material_uses z ON z.run=b.id AND z.role='right'
          JOIN materials l ON l.id=a.material AND l.project=b.project
          JOIN materials r ON r.id=z.material AND r.project=b.project
         WHERE b.project=? AND b.state='ready' AND json_type(b.config,'$.wire')='object'
         ORDER BY b.created DESC,b.rowid DESC""",
        (project,),
    ):
        cfg = json.loads(row["config"])
        for side in ("left", "right"):
            source, info = _binding(row, cfg, side, compact=True)
            items.append(
                dict(
                    source=source,
                    file=row[side + "_name"],
                    fileSha=row[side + "_sha"],
                    wire=info,
                    demo=bool(row["demo"]),
                )
            )
    return dict(items=items)


def resolve(db, project, spec):
    anchor = spec.get("wire") if isinstance(spec, dict) else None
    if not isinstance(anchor, dict) or anchor.get("side") not in ("left", "right"):
        raise ValueError("请选择已完成的报文核对及送测侧")
    side = anchor["side"]
    run = batches._run(db, project, anchor.get("run"), True)
    batch = json.loads(run["config"])
    if not batch.get("wire"):
        raise ValueError("请选择报文比对批次")
    source, info = _binding(run, batch, side)
    if spec != source:
        raise ValueError("报文批次、原件或解析参数已变化，请重新选择")
    doc = materials.get(db, project, source["id"])
    if doc["sha"] != batch["wire"]["docs"][side]:
        raise ValueError("报文原件摘要与核对批次不符")
    cfg = dict(
        source=source,
        headers=batch["wire"]["headers"][side],
        name=doc["name"],
        sha=doc["sha"],
        demo=bool(run["demo"]) or materials.is_exercise(db, project, doc["sha"]),
        wire=info,
    )
    return cfg, doc, run, batch[side]


def compatible(old, cfg):
    if "single" in old or "single" in cfg:
        return "single" in old and "single" in cfg and old["single"] == cfg["single"]
    prev = old.get("wire")
    current = cfg.get("wire")
    if not prev or not current:
        return not prev and not current
    if current["contract"] != prev["contract"] or current["side"] != prev["side"]:
        return False
    if current["side"] == "left":
        return current["family"] == prev["family"] and current["revision"] > prev["revision"]
    # Comparison retests intentionally freeze the baseline. A corrected historical baseline needs
    # a separate comparison with the same side-specific layout, reporting day and rules.
    return current["family"] != prev["family"] and cfg["sha"] != old["sha"]


def validate(cfg, previous, day):
    if cfg.get("single") and day and cfg["single"]["date"] != day:
        raise ValueError("单份报文报告日与测试计划报告日不同")
    if previous is not None and not compatible(previous, cfg):
        if "single" in cfg or "single" in previous:
            raise ValueError("单份报文复测必须沿用原文件结构、编码、解析方式与报告日")
        raise ValueError(
            "报文复测必须沿用同一送测侧、结构、报告日与单位。本次选同批后续版本，基准更正选同口径新批次。"
        )
    if cfg.get("wire") and day and cfg["wire"]["date"] != day:
        raise ValueError("报文核对日与测试计划报告日不同，请核实送测范围")


def _all(records, header, info):
    day = header.index(info["dayField"]) if info["dayField"] else None
    n = 0
    for n, (line, values) in enumerate(records, 1):
        if day is not None and wire_engine.calendar(values[day]) != info["date"]:
            raise ValueError(f"报文第 {line} 处报告日与原批次不符")
        yield line, values
    if n != info["rows"]:
        raise ValueError("实读报文笔数与原核对批次不符，请检查原件与结构")


@contextmanager
def table(service, project, doc, cfg, *, profile=None, index=None):
    if "single" in cfg:
        with wire_formats.table(
            service, project, doc, cfg["source"], date=cfg["single"]["date"], profile=profile, index=index
        ) as (header, rows):
            yield header, quality_direct.counted(rows, profile)
        return
    if not cfg.get("wire"):
        with materials.table(service, project, doc, cfg["source"]) as value:
            yield value
        return
    with service.db() as db:
        current, source, run, spec = resolve(db, project, cfg["source"])
    if (
        any(cfg[k] != v for k, v in current.items())
        or doc["id"] != source["id"]
        or doc["sha"] != source["sha"]
    ):
        raise ValueError("报文核对依据或输入版本已变化，请重新预检")
    batches.verify_result(service, project, run)
    info = cfg["wire"]
    with wire_formats.table(service, project, source, spec, date=info["date"]) as (header, rows):
        if header != cfg["headers"]:
            raise ValueError("送测报文字段与原批次不符")
        yield header, _all(rows, header, info)


def read(service, project, spec, preview=False):
    with service.db() as db:
        cfg, doc, _, _ = resolve(db, project, spec)
    with table(service, project, doc, cfg) as (header, rows):
        sample = [
            dict(line=i, values=[x[:240] for x in values]) for i, values in islice(rows, 4 if preview else 1)
        ]
    if not sample:
        raise ValueError("报文没有可送测记录")
    if not preview:
        return cfg
    return dict(
        doc=doc,
        wire=cfg["wire"],
        demo=cfg["demo"],
        sample=dict(headers=header, rows=sample, source=cfg["source"]),
    )


def evidence(cfg):
    info = cfg.get("wire")
    if not info:
        return [("表头行号", cfg["source"]["header"])]
    return [
        ("原报文批次", info["name"]),
        ("批次编号", info["run"]),
        ("报文版本", info["revision"]),
        ("来源侧", "本次" if info["side"] == "left" else "基准"),
        ("报告日", info["date"]),
        ("报文方式", info["method"]),
        ("原报文笔数", info["rows"]),
        ("XML 明细路径", info["record"]),
        ("原件位置", "XML 记录序号" if info["record"] else "原行号"),
        ("主金额字段", info["amount"]),
        ("主金额原单位", info["unit"]),
        ("报文业务键", " + ".join(info["keys"])),
        ("比对排除列仍可送测", "、".join(info["omitted"]) or "无"),
        ("报文批次结果 SHA-256", info["sha"]),
        ("解析约定 SHA-256", info["contract"]),
    ]
