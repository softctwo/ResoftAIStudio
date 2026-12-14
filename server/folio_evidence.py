"""Project-only detail tables. Keep proof references and statuses, omit every customer row."""

from __future__ import annotations

import json
import itertools
from collections import Counter
from . import (
    blueprint,
    delta_store,
    ledger_store,
    meetings,
    meeting_export,
    quality_plan,
    rule_conditions,
    rulebooks,
    standards,
)
from .report import _text

LIMIT = 180
CHECKS = {k: label for k, label, *_ in quality_plan.TYPES}


def cell(value, limit=160):
    plain = " ".join(_text(str(value if value is not None else "")).split())
    return plain if len(plain) <= limit else plain[: limit - 1] + "…"


def table(title, headers, rows, widths, *, limit=LIMIT, note=""):
    assert len(headers) == len(widths) and sum(widths) == 100
    cut = list(itertools.islice(rows, limit + 1))
    if not cut:
        return None
    if len(cut) > limit:
        note = (note + f" 此表仅列前 {limit} 条，请按依据索引核对全部记录。").strip()
    values = [[cell(c) or "—" for c in row] for row in cut[:limit]]
    assert all(len(r) == len(headers) for r in values)
    return dict(heading=cell(title), labels=headers, rows=values, widths=widths, note=note)


def meeting(db, p, x):
    r = meetings.get(db, p, dict(id=x["id"]))
    data = meetings.unpack(r)
    items = meeting_export.extract(data)
    sample = data.get("impact", {}).get("trial")
    verified = ""
    if sample and sample.get("current"):
        stats = sample["stats"]
        label = "合成演练" if sample["demo"] else "业务验算"
        verified = (
            f"　{label}第 {sample['number']} 轮{sample['state']}，符合 {stats['passed']}/{stats['total']}。"
        )
    h = data["analysis"]["source"]
    plan = data["plan"]
    condition = plan["predicate"] or ("全量" if plan["allRows"] else "待定")
    return table(
        "字段确认 · " + r["tab"],
        ["目标字段", "处理", "取数与转换", "依据段", "现场核实"],
        (
            [
                v[0] + " · " + v[1],
                v[2],
                " ".join(filter(None, [".".join(filter(None, v[3:5])), *v[5:7]])),
                v[8],
                v[9] or v[10],
            ]
            for v in items
        ),
        [22, 13, 29, 11, 25],
        note=cell(f"{h['day']}　业务确认人 {h['owner']}　范围 {condition}" + verified),
    )


def mapping(db, p, x):
    row = db.execute(
        "SELECT data FROM mapping_books WHERE project=? AND version=?", (p, int(x["id"]))
    ).fetchone()
    sheets = standards.unpack(row[0])["sheets"]
    if [s["name"] for s in sheets[:6]] != list(blueprint.LAYOUT)[:6]:
        return None
    data = {s["name"]: s["rows"][1:] for s in sheets}
    n = Counter(r[0] for r in data["字段映射"] if r)
    tot = Counter(r[0] for r in data["目标字段"] if r)
    names = {r[0]: r[1] for r in data["目标表目录"] if len(r) > 1}

    def rows():
        for record in data["取数场景"]:
            if record:
                key, tab, scene, cond, owner = (record + [""] * 5)[:5]
                yield [scene or key, names.get(tab, tab), tot[tab], n[key], cond, owner]

    return table(
        "映射范围 · " + x["revision"],
        ["场景", "接口", "目标字段", "映射行", "筛选条件", "负责人"],
        rows(),
        [17, 20, 12, 10, 27, 14],
        note="按工作簿物理行计数。填写了映射行仍需核实其逻辑和测试结果。",
    )


def quality(db, p, x):
    row = rulebooks.get(db, p, x["id"])
    data = rulebooks.packet(row)

    def rows():
        for c, d in zip(data["analysis"]["items"], data["plan"]["items"], strict=True):
            code = (
                " / ".join(
                    f"{r['id']} {r.get('field', '')} {CHECKS.get(r['check'], r['check'])} {r.get('arg', '')}".strip()
                    for r in d["rules"]
                )
                if d["mode"] == "执行"
                else ""
            )
            yield [c["id"], cell(c["text"], 90), d["mode"], code, d["reason"]]

    return table(
        "条款核验 · " + row["title"],
        ["段号", "条文摘录", "处理", "规则与条件", "说明"],
        rows(),
        [9, 28, 13, 29, 21],
        note=cell(
            f"依据 {row['document']}　对象 {row['object']}　期限 {row['start'] or '未定'} 至 {row['end'] or '未限定'}。逐条执行结果请核对测试记录。"
        ),
    )


def delta(db, p, x):
    row = delta_store.get(db, p, x["id"])
    data = delta_store.packet(db, row["id"], row["current"])
    form = data["proof"]["form"]
    later = data.get("verification", {}).get("later") or {}
    marks = "、".join(f"{k} {v}" for k, v in later.get("counts", {}).items())
    return table(
        "调查处置 · " + row["title"],
        ["核实项", "本版记录"],
        [
            ["进度", row["state"]],
            ["记录原因", " / ".join(form["causes"]) or "待核实"],
            ["责任与期限", form["owner"] + " " + form["due"]],
            ["整改措施", form["action"]],
            ["验证路径", form["route"]],
            ["复测条件", form["retest"]],
            ["关联验证", marks or "请查阅该版本的处置记录"],
        ],
        [20, 80],
        note="原因按本版填报，待复核意见不作为定性结论。专项线索、金额及凭据留在原始调查。",
    )


def ledger(db, p, x):
    row = ledger_store.get(db, p, x["id"])
    data = ledger_store.packet(db, row, row["current"])
    form = data["form"]
    check = data["proof"]
    return table(
        "补录范围 · " + form["code"],
        ["控制项", "管理要求"],
        [
            ["责任人", form["owner"]],
            ["适用范围", form["scope"]],
            ["数据日期", form["date"]],
            ["停止使用日", form["expires"]],
            ["去重依据", " + ".join(c["field"] for c in form["columns"] if c["key"])],
            ["全量检查", "、".join(f"{k} {n}" for k, n in check["counts"].items())],
            ["退出安排", form["exit"]],
        ],
        [22, 78],
        note="系统快照和逐笔凭据在原台账中核对。独立登记不得直接合入系统数据。",
    )


def run_trends(db, p, items):
    rows = []
    for x in items:
        kind = x["kind"]
        if kind not in ("test", "compliance", "cross", "extract", "batch"):
            continue
        tab = {"extract": "extract_runs", "batch": "batch_runs"}.get(kind, "quality_runs")
        fam = "json_extract(config,'$.family')" if kind == "extract" else "family"
        rid = "json_extract(config,'$.round')" if kind == "extract" else "revision"
        current = db.execute(
            f"SELECT {fam}, {rid},state,summary FROM {tab} WHERE project=? AND id=?", (p, x["id"])
        ).fetchone()
        group, rev, state, raw = current
        prior = db.execute(
            f"""SELECT {rid},summary FROM {tab} WHERE project=? AND {fam}=? AND {rid}<? AND state='ready'
              ORDER BY {rid} DESC LIMIT 1""",
            (p, group, rev),
        ).fetchone()
        metric = "diff" if kind == "batch" else "issues"
        label = "差异项" if kind == "batch" else "异常项"
        now = json.loads(raw).get(metric) if state == "ready" else None
        then = json.loads(prior[1]).get(metric) if prior else None
        prev = f"第 {prior[0]} 轮 · {then:,}" if isinstance(then, int) else "无可比结果"
        delta = f"{now - then:+,}" if isinstance(now, int) and isinstance(then, int) else ""
        rows.append(
            [x["title"], label, prev, f"第 {rev} 轮 · {now:,}" if isinstance(now, int) else "暂无结果", delta]
        )
    return table(
        "同系列轮次对照",
        ["工作项", "统计项", "前一完成轮", "本轮", "增减"],
        rows,
        [30, 13, 22, 22, 13],
        note="同系列前一完成轮仅作参照。计数变化不能代替同一业务键的复测或关闭记录。",
    )


DETAIL = {"meeting": meeting, "mapping": mapping, "rulebook": quality, "delta": delta, "ledger": ledger}
FOCUS = {"business": {"meeting", "mapping"}, "quality": {"rulebook"}, "remedy": {"delta", "ledger"}}


def details(db, p, code, items):
    if code in ("test", "extract"):
        item = run_trends(db, p, items)
        if item:
            yield item
    count = 0
    for x in items:
        if x["kind"] in FOCUS.get(code, ()):
            count += 1
            if count > 16:
                yield dict(
                    heading="附表范围",
                    note="正文只展开前 16 份专项成果。其余成果仍在范围表和依据索引中，请按原记录查阅。",
                )
                break
            section = DETAIL[x["kind"]](db, p, x)
            if section:
                yield section


def rule_coverage(db, project, items):
    """A run counts against an edition only if the pinned content digest agrees."""
    editions = {}
    runs = []
    for x in items:
        if x["kind"] == "rulebook":
            r = rulebooks.get(db, project, x["id"])
            if r["state"] == "已发布":
                editions[(x["id"], r["digest"])] = rulebooks.packet(r)
        elif x["kind"] == "compliance":
            r = db.execute(
                "SELECT state,config,summary FROM quality_runs WHERE project=? AND id=?", (project, x["id"])
            ).fetchone()
            if r and r["state"] == "ready":
                runs.append((json.loads(r["config"]), json.loads(r["summary"])))
    hits = set()
    results = []
    manual = 0
    populations = []
    triggers = []
    legacy = 0
    for edition, data in editions.items():
        manual += len(data["proof"]["manual"])
        plans = [
            (cfg, summary)
            for cfg, summary in runs
            if (cfg.get("book", {}).get("id"), cfg.get("book", {}).get("digest")) == edition
        ]
        if plans:
            hits.add(edition)
        codes = {x["id"]: x for x in data["proof"]["plan"]["rules"]}
        for cfg, s in plans:
            pin = cfg["book"]
            if s.get("conditions"):
                triggers.extend(s["conditions"])
            elif any(r.get("check") in rule_conditions.CONDITIONAL for r in cfg["plan"]["rules"]):
                legacy += 1
            if s.get("population"):
                populations.append(s["population"])
            for r in s["counts"]:
                rule = codes.get(r["id"], {})
                results.append(
                    [
                        f"R{pin['revision']} · {pin['day']}",
                        r["id"],
                        rule.get("field", ""),
                        r["checked"],
                        r["skipped"],
                        r["failed"],
                    ]
                )
    caption = (
        f"选入已发布规则 {len(editions)} 版，{len(hits)} 版有同一版本的执行结果，另有 {manual} 项人工核验要求。"
        if editions
        else "本册未选入已发布的规则版本。"
    )
    if not hits or len(hits) < len(editions):
        caption += "缺少版本配对依据，无法确认全部条款的执行覆盖。"
    else:
        caption += "版本配对只说明引用一致，仍须确认跳过项、报告范围和人工核验凭据。"
    if legacy:
        caption += f"有 {legacy} 批使用旧版条件检查，建议按原口径复测。"
    if triggers:
        caption += f"按执行批次累计，条件触发 {sum(s['triggered'] for s in triggers):,} 项，未触发 {sum(s['inactive'] for s in triggers):,} 项。"
        if exempt := sum(s.get("exempt", 0) for s in triggers):
            caption += f"另有 {exempt:,} 项符合例外，需核实凭据。"
        missed = sum(not s["triggered"] for s in triggers)
        unknown = sum(s["unknown"] for s in triggers)
        held = sum(s["holds"] for s in triggers)
        if missed or unknown or held:
            caption += f"无触发样本 {missed} 条次，触发值待核 {unknown:,} 项，历史异常未重验 {held:,} 项。后三者可能重叠，不可相加。"
    if populations:
        original = sum(x["total"] for x in populations)
        checked = sum(x["included"] for x in populations)
        outside = sum(x["outside"] for x in populations)
        dated = sum(bool(x["day"]) for x in populations)
        caption += f"选入的执行记录中有 {len(populations)} 批核对送测范围，其中 {dated} 批逐行核对报告日。按批次累计 {original:,} 行，实际参检 {checked:,} 行，范围外 {outside:,} 行。范围外数据未执行规则。"
    return caption, table(
        "规则执行明细",
        ["版本与报告日", "规则编号", "字段", "检查", "跳过", "异常"],
        results,
        [23, 23, 21, 11, 11, 11],
        note="只统计本册中同时选入、编号与摘要均一致的已发布版本和已完成批次，每个报告日分别列示。",
    )


def changes(db, project, items):
    rows = []
    for x in items:
        if x["kind"] not in ("test", "compliance", "cross", "batch"):
            continue
        tab = "batch_runs" if x["kind"] == "batch" else "quality_runs"
        r = db.execute(
            f"SELECT summary FROM {tab} WHERE project=? AND id=? AND state='ready'", (project, x["id"])
        ).fetchone()
        if not r:
            continue
        summary = json.loads(r["summary"])
        counts = summary.get("changes", {})
        pending = [
            s for s in summary.get("conditions", []) if s["unknown"] or not s["triggered"] or s["holds"]
        ]
        if not counts and not pending:
            continue
        totals = "、".join(str(k) + " " + str(v) for k, v in counts.items() if v)
        if pending and not totals:
            totals = "本轮没有新增的变化项"
        if not totals:
            continue
        scope = summary.get("coverage", {})
        note = (
            "请核实复测范围"
            if not isinstance(scope, dict) or not scope.get("covered")
            else "已覆盖上轮业务键"
        )
        if pending:
            note = f"条件待核 {len(pending)} 条规则，查历史未重验与本次触发依据"
        rows.append([x["title"], x["revision"], totals, note])
    return table(
        "异常变化与复测范围",
        ["复测任务", "本轮", "变化分布", "覆盖提示"],
        rows,
        [26, 14, 37, 23],
        note="沿用各任务的变化分类，不对不同类型的问题合并计数。本轮未检出并不自动结案。",
    )
