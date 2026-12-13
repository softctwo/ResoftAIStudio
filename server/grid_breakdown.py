"""Trace a single report cell to eligible rows in a completed detail run, in both directions."""

from decimal import localcontext
import io
import json
from tempfile import TemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED
from . import (
    batch_queries,
    batches,
    grid_members as members,
    handover,
    materials,
    reconciliation as rec,
    report_grids,
    standards,
)
from .standard_spec import digest
from .workbench import checked


def sources(service, project, body):
    with service.db() as db:
        row = batches._run(db, project, body.get("id"), True)
        cfg = json.loads(row["config"])
        if not cfg.get("grid"):
            raise ValueError("请从已完成的报表表样选择指标")
        return row, cfg


def eligible(row, cfg, candidate, detail):
    return (
        candidate["state"] == "ready"
        and bool(candidate["demo"]) == bool(row["demo"])
        and detail["mode"] == "detail"
        and detail["date"] == cfg["date"]
        and detail["scheme"] == cfg["scheme"]
        and not detail.get("sameSource")
        and all(detail["value"][s] for s in rec.SIDES)
    )


def data(row, cfg):
    return dict(
        id=row["id"],
        revision=row["revision"],
        family=row["family"],
        name=cfg["name"],
        sha=row["sha"],
        wire=bool(cfg.get("wire")),
        units=cfg["units"],
        dates=cfg["dates"],
        value=cfg["value"],
    )


def options(service, project, body):
    row, cfg = sources(service, project, body)
    items = []
    with service.db() as db:
        for r in db.execute(
            "SELECT * FROM batch_runs WHERE project=? AND state='ready' ORDER BY rowid DESC", (project,)
        ):
            d = json.loads(r["config"])
            if eligible(row, cfg, r, d):
                docs = batches._docs(db, project, d)
                items.append(
                    data(r, d)
                    | dict(columns=members.columns(d), materials={s: docs[s]["name"] for s in rec.SIDES})
                )
    return dict(items=items, example=is_sample(row, cfg))


def cell(service, project, body, row, cfg):
    trace = report_grids.trace(service, project, body)
    if not all(trace[s] and trace[s]["amount"] is not None for s in rec.SIDES):
        raise ValueError("请先核实两侧指标均存在并且金额有效，不以零代替空缺")
    key = json.loads(body["k"])
    if key[:2] != [cfg["grid"]["org"], cfg["grid"]["report"]] or key[-1] != cfg["grid"]["currency"]:
        raise ValueError("机构、报表或币种与原批次不一致")
    return data(row, cfg) | dict(
        key=key,
        date=cfg["date"],
        scheme=cfg["scheme"],
        demo=bool(row["demo"]),
        **{
            s: {k: trace[s][k] for k in ("sha", "name", "sheet", "addr", "label", "amount", "raw", "unit")}
            for s in rec.SIDES
        },
    )


def inputs(service, project, row, cfg, body):
    with service.db() as db:
        run = batches._run(db, project, body.get("detail"), True)
        d = json.loads(run["config"])
        if not eligible(row, cfg, run, d):
            raise ValueError("请选择同项目、同日、同核对场景和同一数据性质的金额明细批次")
        docs = batches._docs(db, project, d)
    detail = data(run, d) | dict(
        columns=members.columns(d),
        materials={s: dict(name=docs[s]["name"], sha=docs[s]["sha"], id=d[s]["id"]) for s in rec.SIDES},
    )
    return run, d, docs, detail


def execute(service, project, body, archive=None):
    row, cfg = sources(service, project, body)
    run, d, _, detail = inputs(service, project, row, cfg, body)
    plan, filters = members.criteria(body, d, cfg["grid"])
    original = cell(service, project, body, row, cfg)
    path = batches.verify_result(service, project, run)
    totals = members.Summary()
    with localcontext() as ctx, batch_queries.reader(path) as db:
        ctx.prec = 64
        entries = members.rows(db, filters, totals, archive is not None)
        if archive is not None:
            archive.csv("逐键贡献.csv", members.HEAD, entries)
        else:
            for _ in entries:
                pass
        stats = totals.finish(original)
    expected = json.loads(run["summary"])["profiles"]
    if any(expected[s]["rows"] != stats["sides"][n]["rows"] for n, s in enumerate(rec.SIDES)):
        raise ValueError("复算记录数与原批次不符，请核实结果完整性")
    result = dict(version=1, cell=original, detail=detail, scope=plan, **stats)
    return result | dict(token=digest([project, result]))


def export(service, project, body):
    buf = TemporaryFile()
    try:
        with ZipFile(buf, "w", compression=ZIP_DEFLATED, compresslevel=3) as out:
            pkg = handover.Package(out)
            res = execute(service, project, body, pkg)
            standards.confirm(body, res["token"])
            pkg.json("取值与范围.json", res)
            pkg.csv(
                "归类汇总.csv",
                ["贡献类别", "业务键数", "净额", "绝对额"],
                ([x["label"], x["count"], x["net"], x["gross"]] for x in res["buckets"]),
            )
            pkg.csv(
                "指标复算.csv",
                ["项目", "金额元", "计算方向"],
                [
                    ["报表差额", res["report"], "本次表减基准表"],
                    ["本次表内外差", res["initialGap"], "本次表减本次明细"],
                    ["明细净差", res["net"], "本次明细减基准明细"],
                    ["基准表内外差", res["priorGap"], "基准明细减基准表"],
                    ["逐键差额的绝对值合计", res["gross"], "有待核项时为部分合计"],
                ],
            )
            pkg.data(
                "使用说明.txt",
                (
                    "\n".join(
                        res["warnings"]
                        + [
                            "仅供项目内部核实。汇总按元，币种见取值与范围。报表差额按本次减基准。",
                            "有待核项或一侧无纳入记录时不计算两侧表内外差，请先查明范围和数据问题。",
                            "单侧纳入只计该侧贡献，不表示另一侧实际金额为零。转入与转出仅表示是否落在本次指定范围。",
                            "行号沿用原明细批次定位。报文记录可回到原批次查原件。重复键需逐行查证。",
                            "CSV 请以 UTF-8 按文本导入。按单元格处理，勿运行公式。归类不代表业务原因或审批结论。",
                        ]
                    )
                    + "\n"
                ).encode(),
            )
            pkg.json("清单.json", dict(token=res["token"], files=pkg.manifest))
        size = buf.tell()
        buf.seek(0)
        return handover.Download(buf, size, "RegPilot-Indicator-" + res["token"][:12] + ".zip")
    except BaseException:
        buf.close()
        raise


def is_sample(row, cfg):
    return bool(
        row["demo"]
        and cfg["grid"]["org"] == "0017"
        and cfg["grid"]["currency"] == "CNY"
        and cfg["date"] == "2026-09-30"
        and cfg["grid"]["report"] == "EX01"
        and cfg["scheme"] == "历史报送"
    )


def example(side):
    common = "借据号,机构号,币种,贷款类别,本金余额,报送日期\n"
    # 434800 and 435900 yuan. Includes incoming/outgoing categories and independent outside groups.
    pairs = [
        ("A", "个人", 300000, "个人", 301400),
        ("B", "个人", 120000, "个人", 119500),
        ("C", "个人", 10000, None, 0),
        ("D", None, 0, "个人", 9000),
        ("E", "个人", 4800, "公司", 4700),
        ("F", "公司", 5800, "个人", 6000),
    ]
    for key, current, a, former, b in pairs:
        kind, amount = (current, a * 100) if side == "left" else (former, b)
        if kind:
            common += f"{key},0017,CNY,{kind},{amount},20260930\n"
    common += "X,0018,CNY,个人,99,20260930\nY,0017,USD,个人,77,20260930\n"
    return common.encode("utf-8-sig")


def sample(service, project, body):
    row, cfg = sources(service, project, body)
    if not is_sample(row, cfg) or body.get("confirmed") is not True:
        raise ValueError("请在 EX01 表样演练中确认创建合成明细批次")

    actor = rec.required(body.get("actor"), 40, "请填写经办人")

    def pair(name):
        return dict.fromkeys(rec.SIDES, name)

    def source(s):
        raw = example(s)
        doc = materials.store(
            service, project, "个人贷款演练-" + rec.NAMES[s] + ".csv", len(raw), io.BytesIO(raw)
        )
        return dict(id=doc["id"])

    plan = dict(
        name="个人贷款 · 合成明细核对",
        date=cfg["date"],
        mode="detail",
        scheme=cfg["scheme"],
        left=source("left"),
        right=source("right"),
        keys=[pair("借据号")],
        groups=[pair("机构号"), pair("币种"), pair("贷款类别")],
        value=pair("本金余额"),
        units=dict(left="分", right="元"),
        dates=pair("报送日期"),
    )
    return batches.submit(service, project, dict(actor=actor, config=plan), 4)


def handle(service, project, body, op):
    if op == "gridMembers":
        return options(service, project, body)
    if op == "gridSample":
        return sample(service, project, body)
    if op == "gridExplain":
        return execute(service, project, body)
    if op == "gridContributions":
        if body.get("confirmed") is not True or not checked(body.get("token"), 64):
            raise ValueError("请先完成复算并核实导出范围")
        return export(service, project, body)
    raise ValueError("未知指标复算操作")
