"""内置一表通与可信区口径目录。只提供公开规范元数据和合成样板。作者：张彦龙"""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from pathlib import Path

from . import blueprint, mapping_excel, standard_spec as spec

DATA = Path(__file__).resolve().parent / "regime_data"
CATALOGS = ("ybt-2.0", "trusted-2.0")
SAMPLE_LABEL = "示例/非正式口径"


@lru_cache(maxsize=4)
def load(catalog_id):
    if catalog_id not in CATALOGS:
        raise ValueError("请选择一表通或可信区口径")
    path = DATA / f"{catalog_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def summary(catalog):
    tables = catalog["tables"]
    return dict(
        id=catalog["id"],
        code=catalog["code"],
        title=catalog["title"],
        version=catalog["version"],
        sources=catalog["sources"],
        notes=catalog["notes"],
        tables=len(tables),
        fields=sum(len(t["fields"]) for t in tables),
        resourceCatalog=catalog.get("resourceCatalog", ""),
        status="sample",
        label=SAMPLE_LABEL,
        versionDate=catalog.get("versionDate", ""),
    )


def index():
    items = [summary(load(key)) for key in CATALOGS]
    ybt = load("ybt-2.0")
    trusted = load("trusted-2.0")
    return dict(
        items=items,
        tables=[
            dict(
                catalog="ybt-2.0",
                code=t["code"],
                table=t["table"],
                label=t["label"],
                domain=t["domain"],
                fields=len(t["fields"]),
                schedule=t["schedule"],
            )
            for t in ybt["tables"]
        ],
        trustedTables=[
            dict(table=t["table"], label=t["label"], domain=t["domain"], fields=len(t["fields"]))
            for t in trusted["tables"]
        ],
        orgTypes=trusted["orgTypes"],
        rules=dict(
            intra=len(trusted["rules"]["intra"]),
            cross=len(trusted["rules"]["cross"]),
        ),
        crossSample="当前内置跨制度样例仍是 1104 与 EAST。一表通和可信区使用本页的合成接口样板。",
        sample=True,
        label=SAMPLE_LABEL,
        notice="内置目录为示例/非正式口径，不能代替银行现行有效制度，也不能写入交付结论。",
    )


@lru_cache(maxsize=1)
def _not_null_fields():
    """附件 5 示例里写明不为空的字段。只使用仓库已收录的样板规则。"""
    found = set()
    for rule in load("trusted-2.0")["rules"]["intra"]:
        if rule.get("kind") == "不为空" and rule.get("table") and rule.get("field"):
            found.add((rule["table"], rule["field"]))
    return found


def effective_fields(item):
    """样板必填：示例规则已写不为空的升为 Y；缺声明或条件必填缺触发条件时保持待核实。"""
    rules = _not_null_fields()
    label = item.get("label", "")
    rows = []
    for field in item.get("fields", []):
        row = list(field)
        while len(row) < 5:
            row.append("")
        flag = str(row[4] or "").strip().upper()
        if (label, row[0]) in rules:
            row[4] = "Y"
        elif flag in ("Y", "N", "C"):
            row[4] = flag
        else:
            row[4] = "C"
        rows.append(row[:5])
    return rows


def pending_required(field):
    return str(field[4] if len(field) > 4 else "").upper() == "C"


def table(catalog_id, name):
    catalog = load(catalog_id)
    key = (name or "").strip()
    for item in catalog["tables"]:
        if key in {item["table"], item.get("code", ""), item["label"]}:
            return item | dict(fields=effective_fields(item))
    if catalog_id == "trusted-2.0":
        resource = load("ybt-2.0")
        for item in resource["tables"]:
            if key in {item["table"], item.get("code", ""), item["label"]}:
                return item | dict(catalog="ybt-2.0", fields=effective_fields(item))
    raise ValueError("口径目录中找不到这张表")


def standard_tables(catalog_id, names=None):
    catalog = load(catalog_id)
    chosen = catalog["tables"]
    if catalog_id == "trusted-2.0" and names:
        resource = {t["table"]: t for t in load("ybt-2.0")["tables"]}
        extra = [resource[n] for n in names if n in resource]
        chosen = catalog["tables"] + extra
    if names:
        wanted = {n.strip() for n in names if str(n).strip()}
        chosen = [t for t in chosen if t["table"] in wanted or t.get("code") in wanted]
        if not chosen:
            raise ValueError("请至少选择一张口径表")
    return [
        dict(table=t["table"], label=t["label"], domain=t.get("domain", ""), fields=effective_fields(t))
        for t in chosen
    ]


def _disclaimer_rows(catalog):
    return [
        ["项目", "说明"],
        ["状态", SAMPLE_LABEL],
        ["口径", catalog["title"]],
        ["版本", catalog["version"]],
        ["来源", "；".join(catalog["sources"])],
        ["限制", "本文件来自公开规范样板，不是银行现行有效制度，不得作为正式报送口径。"],
    ]


def standard_workbook(catalog_id, names=None):
    catalog = load(catalog_id)
    raw = spec.workbook(standard_tables(catalog_id, names))
    book = mapping_excel.read_workbook("standard.xlsx", base64.b64encode(raw).decode())
    sheets = book["sheets"]
    sheets.append(dict(name="口径说明", headerRow=1, freeze="B2", rows=_disclaimer_rows(catalog)))
    return mapping_excel.write_workbook(sheets)


def mapping_workbook(catalog_id, names=None):
    tables = standard_tables(catalog_id, names)
    data = blueprint.empty()
    catalog = load(catalog_id)
    schedule_rows = [["表号", "目标表", "表中文名", "主题域", "全国性银行报送", "地方法人报送", "说明"]]
    interview = [["表号", "目标表", "字段", "中文名", "类型", "主键", "必填", "待确认事项"]]
    for index, item in enumerate(tables, 1):
        tid = f"T{index:02d}"
        source = table(catalog_id if catalog_id == "ybt-2.0" else "trusted-2.0", item["table"])
        data["目标表目录"].append([tid, item["table"], item["label"], item.get("domain", ""), ""])
        data["取数场景"].append([f"S{index:02d}", tid, item["label"] + "全量", "", ""])
        plan = source.get("schedule")
        if plan:
            schedule_rows.append(
                [
                    source.get("code", ""),
                    item["table"],
                    item["label"],
                    item.get("domain", ""),
                    " / ".join(plan["national"].values()),
                    " / ".join(plan["local"].values()),
                    plan.get("note", ""),
                ]
            )
        for n, field in enumerate(item["fields"], 1):
            fid = f"{tid}-F{n:03d}"
            note = (
                "条件必填尚未配置触发条件，保持待核实"
                if pending_required(field)
                else catalog["title"]
            )
            data["目标字段"].append([tid, fid, field[0], field[1], field[2], field[3], field[4], "", note])
            data["字段映射"].append(
                [f"S{index:02d}", fid, "", "", "", "", "", "", "", "", "", "", "", "", ""]
            )
            interview.append(
                [
                    source.get("code", ""),
                    item["table"],
                    field[0],
                    field[1],
                    field[2],
                    field[3],
                    field[4],
                    (
                        "条件必填尚未配置触发条件，保持待核实"
                        if pending_required(field)
                        else "确认来源系统、物理字段、码值和过滤条件"
                    ),
                ]
            )
    sheets = blueprint.sheets(data)
    sheets.append(
        dict(
            name="报送安排",
            headerRow=1,
            freeze="C2",
            rows=schedule_rows
            if len(schedule_rows) > 1
            else [["说明"], ["管理类表按可信区服务和台账要求维护，不套用一表通报送频度。"]],
        )
    )
    sheets.append(dict(name="访谈提纲", headerRow=1, freeze="C2", rows=interview))
    sheets.append(
        dict(
            name="口径说明",
            headerRow=1,
            freeze="B2",
            rows=[
                ["项目", "说明"],
                ["口径", catalog["title"]],
                ["状态", SAMPLE_LABEL],
                ["来源", "；".join(catalog["sources"])],
                ["填写", "来源系统、源表、源字段和加工逻辑留空，由项目组按客户字典和访谈补齐。"],
                ["样例", "本模板不含客户名称、人员或真实业务数据。示例/非正式口径不得写入交付结论。"],
            ],
        )
    )
    return mapping_excel.write_workbook(sheets)


def interview_workbook(catalog_id, names=None):
    tables = standard_tables(catalog_id, names)
    catalog = load(catalog_id)
    catalog_rows = [["表号", "目标表", "表中文名", "主题域", "报送方式", "频度", "时效", "访谈状态", "待确认事项"]]
    field_rows = [["目标表", "字段", "中文名", "类型", "主键", "必填", "来源系统", "源表", "源字段", "加工逻辑", "访谈纪要"]]
    code_rows = [["码表", "代码", "名称", "说明"]]
    for item in tables:
        source = table(catalog_id, item["table"])
        plan = source.get("schedule", {}).get("national", {})
        catalog_rows.append(
            [
                source.get("code", ""),
                item["table"],
                item["label"],
                item.get("domain", ""),
                plan.get("load", ""),
                plan.get("freq", ""),
                plan.get("sla", ""),
                "待访谈",
                "确认是否报送、取数范围和责任岗位",
            ]
        )
        for field in item["fields"]:
            field_rows.append(
                [
                    item["table"],
                    field[0],
                    field[1],
                    field[2],
                    field[3],
                    field[4],
                    "",
                    "",
                    "",
                    "",
                    "条件必填尚未配置触发条件，保持待核实" if pending_required(field) else "",
                ]
            )
    if catalog_id == "trusted-2.0":
        for row in load("trusted-2.0")["orgTypes"]:
            code_rows.append(["监管对象机构类型", row["code"], row["name"], row["meaning"]])
    return mapping_excel.write_workbook(
        [
            dict(name="接口目录", headerRow=1, freeze="C2", rows=catalog_rows),
            dict(name="字段确认", headerRow=1, freeze="C2", rows=field_rows),
            dict(name="码表", headerRow=1, freeze="B2", rows=code_rows),
            dict(
                name="填写说明",
                headerRow=1,
                freeze="B2",
                rows=[
                    ["工作表", "填写方法"],
                    ["接口目录", "按表确认是否报送、频度和访谈状态。不要填写客户人员姓名或联系方式。"],
                    ["字段确认", "逐字段补来源和加工。空白表示尚未确认。"],
                    ["码表", "只保留本次口径需要的公开码值。客户内部码表留在项目字典。"],
                    ["口径", catalog["title"] + " " + catalog["version"]],
                    ["状态", SAMPLE_LABEL],
                ],
            ),
        ]
    )
