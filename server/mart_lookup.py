"""A single business key through the current delivery chain. No history or reports.

A lookup has its own scope and one-use permission. Each layer is queried twice
by exact key. The ordinary ETL and wire comparators decide matches and ambiguity.
"""

from __future__ import annotations

from base64 import b64encode
from collections import defaultdict
from decimal import localcontext
import json
import re

from . import (
    dbx_connector as cx,
    mart_plan,
    mart_checks as qc,
    mart_compare,
    mapping_excel,
)
from .meeting_export import sheet
from .workbench import checked

MAX_PER_VIEW = 100
MAX_MATCHES = 300
MAX_BYTES = 2 * 1024 * 1024
STEPS = ("source", "etl", "mart", "detail", "wire")
NOTICE = "仅核对同日同批次的选定明细、内置结构规则与加工差异。报表指标、历史报送、项目补充规则和制度版本请在联测中核实。"


def _key(question, entry, column):
    names = {"业务键", column}
    title = entry["titles"].get(column)
    if title:
        names.add(title)
    if title in ("借据号", "借据编号"):
        names.update(("借据号", "借据编号"))
    labels = "|".join(re.escape(s) for s in sorted(names, key=lambda s: (-len(s), s)))
    match = re.fullmatch(
        rf"(?:请|请帮我|帮我)?(?:追查|追踪|追溯|跨层核对)\s*(?:{labels})"
        rf"\s*(?:为|是|=|：|:)?\s*({cx.SAFE.pattern})(?:的)?(?:加工链路|跨层差异|来源|差异)?[？。?]?",
        checked(question, 240),
    )
    if not match:
        raise ValueError("请用“追查业务键 000204”指定一个完整编号，范围在上方选择")
    return cx.token(match[1])


def _exact(spec, key):
    return [(spec["fields"]["key"], key)]


def _statement(profile, spec, bounds, key):
    return cx.select(
        profile,
        cx.find(profile, spec["id"]),
        bounds,
        spec["columns"],
        exact=_exact(spec, key),
    )


def prepare(profile, body):
    if body.get("stamp") != cx.digest(profile):
        raise ValueError("连接授权已变更，请刷新后核对追查范围")
    opts = mart_plan._options(body.get("options"))
    scope = cx.scope(profile, body.get("scope"))
    raw = body.get("bindings")
    views, counts, fields = mart_plan._bindings(profile, raw, opts)
    if counts["report"] or not (counts["source"] or counts["wire"]):
        raise ValueError(
            "请在联测中选择集市及至少一张源系统或报文明细视图。报表指标请在联测里复算"
        )
    entry = cx.find(profile, body.get("view"))
    origin = next((b for b in raw if b["id"] == entry["id"]), None)
    if not origin or any(set(b) != {"id", "fields", "unit"} for b in raw):
        raise ValueError("请从联测已绑定的明细视图追查，仅使用已核实的列与单位")
    key = _key(body.get("question"), entry, origin["fields"]["key"])
    limit = min(profile["limit"], MAX_PER_VIEW)
    narrow = profile | dict(limit=limit)
    roles = [
        "org",
        "key",
        *(["second"] if "second" in fields else []),
        "currency",
        "value",
        *sorted(set(fields) - mart_plan.BASE - {"second"}),
    ]
    bindings = []
    for view, binding in zip(views, raw, strict=True):
        columns = [*view["scope"].values(), *(binding["fields"][r] for r in roles[1:])]
        spec = dict(
            binding,
            layer=view["layer"],
            label=view["label"],
            table=view["table"],
            scope=view["scope"],
            columns=columns,
        )
        spec["sql"] = _statement(narrow, spec, scope, key)
        bindings.append(spec)
    bindings.sort(key=lambda x: STEPS.index(x["layer"]))
    schemas = cx.inspect(profile, views)
    return dict(
        profile=profile["id"],
        label=profile["label"],
        view=entry["id"],
        stamp=cx.digest(profile),
        scope=scope,
        options=opts,
        key=key,
        bindings=bindings,
        roles=roles,
        limit=limit,
        schemaDigest=cx.digest(schemas),
        notice=NOTICE,
    )


def _schema(profile, cfg):
    schema = cx.inspect(profile, [cx.find(profile, s["id"]) for s in cfg["bindings"]])
    if cx.digest(schema) != cfg["schemaDigest"]:
        raise ValueError("追查期间视图结构发生变化，请重新预览")


def _fetch(profile, cfg, spec):
    if _statement(profile, spec, cfg["scope"], cfg["key"]) != spec["sql"]:
        raise ValueError("取数语句与预览不一致，请重新预览")
    view = cx.find(profile, spec["id"])
    return cx.read(
        profile, view, cfg["scope"], spec["columns"], exact=_exact(spec, cfg["key"])
    )


def _one(audit, profile, spec, raw):
    stage = spec["layer"]
    config = audit.cfg
    view = cx.find(profile, spec["id"])
    norm = []
    evidence = []
    raw.sort(key=cx.digest)
    for i, row in enumerate(raw, 1):
        ref = f"{spec['label']} · {i}"
        item = qc._normalize(audit, spec, row, ref, stage)
        norm.append(item)
        evidence.append(
            dict(
                match=qc.track_id(stage, qc.identity(item)),
                ref=ref,
                values=[
                    row[(spec["scope"] | spec["fields"])[r]] for r in config["roles"]
                ],
                yuan=qc.text(item["value"]) if item["value"] is not None else None,
            )
        )
    if raw:
        # Never run population-wide project rules over a single key.
        checks = mart_plan._checks(
            None,
            profile,
            view | {"columns": spec["columns"]},
            spec["fields"],
            config["options"],
            spec["unit"],
            {},
            config["scope"]["day"],
        )
        qc._rules(audit, spec | dict(checks=checks), raw, norm)
    return norm, dict(
        id=spec["id"],
        label=spec["label"],
        layer=stage,
        unit=spec["unit"],
        rows=evidence,
        digest=qc.snapshot(raw),
    )


def execute(profile, cfg):
    if cfg["stamp"] != cx.digest(profile):
        raise ValueError("连接配置已变更，请重新预览")
    _schema(profile, cfg)
    narrow = profile | dict(limit=cfg["limit"])
    audit = qc.Audit(cfg)
    layers = defaultdict(list)
    evidence = []
    count = 0
    size = 0
    with localcontext() as ctx:
        ctx.prec = 55
        for spec in cfg["bindings"]:
            raw = _fetch(narrow, cfg, spec)
            count += len(raw)
            size += len(json.dumps(raw, ensure_ascii=False).encode())
            if count > MAX_MATCHES or size > MAX_BYTES:
                raise ValueError(
                    "单键追查超过 300 笔或 2 MiB，请缩小机构范围或核实业务键"
                )
            norm, block = _one(audit, profile, spec, raw)
            layers[spec["layer"]].extend(norm)
            evidence.append(block)
        enabled = {s["layer"] for s in cfg["bindings"]}
        fields = [
            f for f in cfg["roles"] if f not in ("org", "key", "second", "currency")
        ]
        for stage, a, b in [("etl", "source", "mart"), ("detail", "mart", "wire")]:
            if {a, b} <= enabled and (layers[a] or layers[b]):
                mart_compare.compare(audit, stage, layers[a], layers[b], fields)

    for spec, block in reversed(list(zip(cfg["bindings"], evidence, strict=True))):
        if qc.snapshot(_fetch(narrow, cfg, spec)) != block["digest"]:
            raise ValueError("两次读取的记录不一致，已放弃追查。请核实跑批状态后重查")
    _schema(profile, cfg)
    if audit.overflow:
        raise ValueError("单键追查证据超过上限，请缩小机构范围后重查")
    issues = sorted(audit.issues, key=lambda item: STEPS.index(item["stage"]))
    # Highlight only fields compared for the same composite grain, on the
    # sides actually involved. Two agencies can legitimately reuse a number.
    compared = defaultdict(set)
    for issue in issues:
        if not issue["check"].startswith("DIFF."):
            continue
        col = cfg["roles"].index(issue["check"][5:])
        for side in ("source", "mart") if issue["stage"] == "etl" else ("mart", "wire"):
            compared[(issue["group"], side)].add(col)
    for block in evidence:
        for record in block["rows"]:
            record["changed"] = sorted(compared[(record.pop("match"), block["layer"])])
    first = issues[0]["stage"] if issues else ""
    answer = dict(
        total=count,
        scanned=count,
        evidence=evidence,
        issues=issues,
        stages={s: qc.STAGES[s] for s in STEPS},
        labels=[audit.labels[r] for r in cfg["roles"]],
        outcome=qc.STAGES[first]
        if first
        else "所选明细未检出差异"
        if count
        else "各层均未命中",
        advice=qc.ADVICE[first]
        if first
        else (
            "按当前口径未检出异常，仍需核实范围与完整性。"
            if count
            else "请核对业务键、批次和机构范围。无记录不能证明数据一致。"
        ),
        checks=sum(s["checked"] for s in audit.stages.values()),
        digest=cx.digest([cfg, [b["digest"] for b in evidence], issues]),
    )
    answer["workbook"] = _export(cfg, answer)
    return answer


def _export(cfg, r):
    scope = cfg["scope"]
    opts = cfg["options"]
    brief = [
        ["使用范围", "项目内部 · 保留业务编号与字段原值，请按项目权限保管"],
        ["数据源", cfg["label"]],
        ["报告日", scope["day"]],
        ["机构", "、".join(scope["orgs"])],
        ["批次", scope["batch"]],
        ["业务键", cfg["key"]],
        ["多源口径", "同键分路求和" if opts["combine"] == "sum" else "多路并集"],
        ["检查范围", NOTICE],
        ["读取笔数", str(r["total"])],
        ["异常项数", str(len(r["issues"]))],
        ["优先核实", r["outcome"]],
        ["建议", r["advice"]],
        ["追查摘要", r["digest"]],
        [
            "取数说明",
            "按完整业务键取数并复读核对。NULL 表示数据库空值，空白文本另行标出。两次读取不能保证跨库事务一致性。",
        ],
    ]
    for k in ("currencies", "states"):
        if opts[k]:
            brief.append(["币种范围" if k == "currencies" else "风险分类范围", opts[k]])
    rows = [
        [
            cx.LAYERS[b["layer"]],
            x["ref"],
            *[qc.text(v) if v != "" else "（空字符串）" for v in x["values"]],
            b["unit"],
            x["yuan"] or "无效金额",
        ]
        for b in r["evidence"]
        for x in b["rows"]
    ]
    fields = ["key", "field", "reason", "expected", "actual", "delta", "ref", "advice"]
    tabs = [
        sheet("追查范围", ["项目", "本次核对"], brief, [22, 86]),
        sheet(
            "各层原值",
            ["环节", "快照行", *r["labels"], "原始单位", "折合元"],
            rows,
            [18, 26, *[22] * len(r["labels"]), 14, 22],
        ),
        sheet(
            "差异与复核",
            [
                "环节",
                "级别",
                "组合键",
                "字段",
                "发现",
                "预期",
                "实际",
                "差额",
                "定位",
                "复核建议",
                "事实依据",
                "复核人",
            ],
            [
                [r["stages"][x["stage"]], x["level"], *(x[k] for k in fields), "", ""]
                for x in r["issues"]
            ],
            [18, 12, 34, 20, 38, 24, 24, 18, 42, 54, 32, 16],
        ),
        sheet(
            "取数凭据",
            [
                "视图",
                "物理表",
                "业务键列",
                "金额列",
                "原始单位",
                "命中笔数",
                "复读一致的行摘要",
            ],
            [
                [
                    s["label"],
                    s["table"],
                    s["fields"]["key"],
                    s["fields"]["value"],
                    s["unit"],
                    str(len(b["rows"])),
                    b["digest"],
                ]
                for s, b in zip(cfg["bindings"], r["evidence"], strict=True)
            ],
            [22, 28, 20, 22, 14, 14, 68],
        ),
        sheet(
            "字段对应",
            ["视图", "角色", "物理列"],
            [
                [s["label"], label, (s["scope"] | s["fields"])[name]]
                for s in cfg["bindings"]
                for name, label in zip(cfg["roles"], r["labels"], strict=True)
            ],
            [24, 22, 35],
        ),
    ]
    return b64encode(mapping_excel.write_workbook(tabs)).decode()
