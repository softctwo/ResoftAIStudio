"""Immutable, scoped governance workbooks. Issue files, not messages or access grants."""

from __future__ import annotations
from collections import defaultdict
import io
import json
import time
from uuid import uuid4
import zipfile
from . import (
    govern_evidence as proof,
    govern_store as store,
    handover,
    mapping_excel,
    quality,
    quality_evidence,
    quality_plan,
    standards,
)
from .etl_runtime import dump
from .interview_form import digest
from .meeting_export import sheet

SCHEMA = """
CREATE TABLE IF NOT EXISTS govern_packets(
 id TEXT PRIMARY KEY, family TEXT NOT NULL REFERENCES govern_boards(family),run TEXT NOT NULL REFERENCES quality_runs(id),
 created INTEGER NOT NULL, actor TEXT NOT NULL, member TEXT NOT NULL, payload TEXT NOT NULL,
 revoked INTEGER NOT NULL DEFAULT 0, by_actor TEXT DEFAULT '',by_member TEXT DEFAULT '', reason TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS govern_packets_family ON govern_packets(family,created);
CREATE TABLE IF NOT EXISTS govern_receipts(
 packet TEXT NOT NULL REFERENCES govern_packets(id), code TEXT NOT NULL,
 received INTEGER NOT NULL, actor TEXT NOT NULL,member TEXT NOT NULL,source TEXT NOT NULL,answer TEXT NOT NULL,
 PRIMARY KEY(packet,code)
);
"""

INPUT = ["核实原因", "原因及核实结论", "处置措施", "依据编号", "反馈人"]
HEADERS = ["序号", "规则", "检查字段", "计划完成日", "本轮异常", *INPUT, "任务标记"]
CONTEXT = [
    "序号",
    "规则",
    "检查字段",
    "级别",
    "检查项",
    "参数",
    "跳过空值",
    "检查口径",
    "分派轮次",
    "分派时异常",
    "本轮异常",
]
ORIGIN = ["原材料 SHA-256", "原行示例", "本轮材料 SHA-256", "本轮行示例"]
SAMPLE = 12
LIMIT = 100
NAMES = {t[0]: t[1] for t in quality_plan.TYPES}


def batch(db, r, body):
    board = store.require_active(db, r)
    versions = body.get("versions")
    if not isinstance(versions, dict) or not 1 <= len(versions) <= proof.LIMIT:
        raise ValueError("请选择已分派且处于整改中的任务")
    tasks = store.items(db, r)
    selected = defaultdict(list)
    for code, v in versions.items():
        t = tasks.get(code)
        if not t or type(v) is not int or v != t["version"] or t["status"] != "整改中":
            raise ValueError("版本已变化或包含未分派、已提交的任务，请刷新并重新选择")
        selected[(t["unit"], t["owner"])].append(t)
    if len(selected) > LIMIT:
        raise ValueError(f"一次最多生成 {LIMIT} 份独立工作簿，请按单位或责任人分批导出")
    sets = []
    for (unit, owner), items in sorted(selected.items()):
        ordered = sorted(items, key=lambda t: t["rule"])
        sets.append(
            dict(
                unit=unit,
                owner=owner,
                total=len(items),
                issues=sum(t["current"] for t in items),
                rules=[t["rule"] for t in ordered],
                tasks=ordered,
            )
        )
    lines = body.get("locators") is True
    if lines and len({t["anchor"] for group in sets for t in group["tasks"]} | {r["id"]}) > 12:
        raise ValueError("源行定位涉及超过 12 轮底稿，请分批选择或关闭定位")
    token = digest([r["id"], r["project"], r["sha"], board["dimension"], versions, lines])
    return dict(dimension=board["dimension"], digest=token, locators=lines, groups=sets, total=len(versions))


def preview(plan):
    return plan | dict(groups=[{k: v for k, v in g.items() if k != "tasks"} for g in plan["groups"]])


def locate(service, db, r, plan):
    """Bounded line-number samples only. No identity, actual, reason, raw cells, or file names."""
    if not plan["locators"]:
        return {}
    sources = defaultdict(dict)
    for g in plan["groups"]:
        for t in g["tasks"]:
            for key in (t["anchor"], r["id"]):
                sources[key][t["rule"], t["unit"]] = []
    index = {}
    for key, targets in sources.items():
        run = quality._get(db, r["project"], key)
        if run["family"] != r["family"]:
            raise ValueError("原始底稿范围不匹配")
        cfg = json.loads(run["config"])
        col = proof.dimension(cfg, plan["dimension"])
        rules = sorted({pair[0] for pair in targets})
        query = f"""SELECT h.rule,{col},h.line FROM hits h JOIN records r ON r.line=h.line
        WHERE h.rule IN ({",".join("?" for _ in rules)}) ORDER BY h.line"""
        with quality_evidence.evidence(service, run) as saved:
            for rule, unit, line in saved.execute(query, rules):
                values = targets.get((rule, unit))
                if values is not None and len(values) < SAMPLE:
                    values.append(str(line))
        for (rule, unit), lines in targets.items():
            index[key, rule, unit] = [cfg["sha"], "、".join(lines) or "无"]
    return index


def payload(r, plan, g, rules, positions):
    uid = uuid4().hex
    entries = []
    for i, t in enumerate(g["tasks"], 1):
        serial = f"G{i:03}"
        rule = rules[t["rule"]]
        fixed = [serial, rule["id"], rule["field"], t["due"], str(t["current"])]
        row = [
            *fixed[:3],
            rule["level"],
            NAMES[rule["check"]],
            rule["arg"],
            "是" if rule["skipBlank"] else "否",
            rule["message"],
            str(t["sequence"]),
            str(t["initial"]),
            str(t["current"]),
        ]
        if plan["locators"]:
            for key in (t["anchor"], r["id"]):
                row.extend(positions[key, t["rule"], t["unit"]])
        mark = "T" + digest([uid, t["code"], t["version"], fixed, row])[:20]
        entries.append(dict(code=t["code"], version=t["version"], fixed=fixed, context=row, marker=mark))
    return dict(
        id=uid,
        dimension=plan["dimension"],
        unit=g["unit"],
        owner=g["owner"],
        revision=r["revision"],
        locators=plan["locators"],
        rows=entries,
    )


def template(data):
    unit = (data["unit"] or "【未填写】") if data["dimension"] else "全辖"
    note = [
        ["工作簿编号", data["id"]],
        ["责任范围", data["dimension"] or "按规则"],
        ["分组值", unit],
        ["责任人", data["owner"]],
        ["复测轮次", str(data["revision"])],
        ["操作", "只在「整改反馈」的 F 至 J 列填写。每项完整填写五列或整项留空，可按整行排序，不能增删。"],
        ["核实原因", "、".join(store.CAUSES)],
        ["长度", "结论与措施各限 700 字，依据编号 180 字，反馈人 40 字。请用单行文本，保留编号前导零。"],
        ["用途", "限指定项目组内部核查，不填客户明细、账号或凭据内容。回收后仍须复测和核验。"],
        [
            "版本",
            "表头、检查范围和标记列用于核对来源。不要使用公式或链接。改派、更换轮次或撤回后请重新领取。",
        ],
        [
            "定位",
            f"列出原分派及本轮各至多 {SAMPLE} 个异常源行号，需配合对应材料。"
            if data["locators"]
            else "本表不含行号或明细值。如需定位，请联系项目组核对原始记录。",
        ],
    ]
    rows = [x["fixed"] + [""] * len(INPUT) + [x["marker"]] for x in data["rows"]]
    cols = CONTEXT + (ORIGIN if data["locators"] else [])
    widths = [10, 14, 21, 11, 19, 26, 13, 46, 14, 16, 14] + ([35, 35, 35, 35] if data["locators"] else [])
    return [
        sheet("整改反馈", HEADERS, rows, [10, 15, 19, 17, 13, 22, 44, 44, 25, 17, 27], "C2"),
        sheet("核查范围", cols, [x["context"] for x in data["rows"]], widths, "C2"),
        sheet("填写说明", ["项目", "内容"], note, [18, 90]),
    ]


def pack(service, db, r, plan):
    positions = locate(service, db, r, plan)
    rules = {t["id"]: t for t in json.loads(r["config"])["plan"]["rules"]}
    packets = [payload(r, plan, g, rules, positions) for g in plan["groups"]]
    if len(packets) == 1:
        one = packets[0]
        return packets, standards.download(
            mapping_excel.write_workbook(template(one)), "RegPilot-Response-" + one["id"][:12]
        )
    target = io.BytesIO()
    directory = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for i, p in enumerate(packets, 1):
            path = f"{i:03}-Response-{p['id'][:12]}.xlsx"
            z.writestr(path, mapping_excel.write_workbook(template(p)))
            directory.append(
                [
                    path,
                    p["unit"] or ("【未填写】" if p["dimension"] else "全辖"),
                    p["owner"],
                    str(len(p["rows"])),
                    str(p["revision"]),
                ]
            )
        index = sheet(
            "内部索引",
            ["文件名", plan["dimension"] or "范围", "责任人", "整改组数", "轮次"],
            directory,
            [42, 24, 24, 14, 12],
        )
        z.writestr("00-Internal-Index.xlsx", mapping_excel.write_workbook([index]))
    size = target.tell()
    target.seek(0)
    return packets, handover.Download(target, size, "RegPilot-Governance-" + packets[0]["id"][:12] + ".zip")


def issue(db, r, packets, who):
    now = int(time.time())
    for p in packets:
        db.execute(
            "INSERT INTO govern_packets(id,family,run,created,actor,member,payload) VALUES(?,?,?,?,?,?,?)",
            (p["id"], r["family"], r["id"], now, *who, dump(p)),
        )
