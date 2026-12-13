"""Reproducible preflight evidence for the selected rejected input, not a QA success receipt."""

import base64
import datetime as dt
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from . import handover, mapping_excel, materials, quality, quality_evidence, quality_population as population
from . import quality_roster, report, scope_returns, standards
from .reconciliation import required


def date_label(when):
    return dt.datetime.fromtimestamp(when, report.CST).strftime("%Y-%m-%d %H:%M")


def overview(data):
    selected = data["selected"]
    cfg = selected["config"]
    scope = cfg["plan"]["population"]
    s = selected["stats"]
    t = data["ticket"]
    card = data["cards"][selected["revision"] - 1]
    return [
        ("退回单编号", t["id"]),
        (
            "本次取证",
            f"第 {selected['revision']} 次退回 · {date_label(selected['created'])} · {selected['actor']}",
        ),
        ("计划", cfg["plan"]["name"]),
        ("当时责任人与期限", f"{selected['owner']} · {selected['due'] or '未指定'}"),
        ("退回时待核事项", selected["note"]),
        ("材料", cfg["name"]),
        ("工作表与表头", f"{cfg['source']['sheet'] or '文本文件'} · 第 {cfg['source']['header']} 行"),
        ("本次报告日", s["day"] or cfg.get("book", {}).get("day") or "未指定"),
        (
            "本次检查范围",
            f"材料 {s['total']:,} 行，范围内 {s['included']:,} 行，范围外 {s['outside']:,} 行，无法判定 {s['invalid']:,} 行",
        ),
        ("材料 SHA-256", cfg["sha"]),
        ("预检 SHA-256", selected["proof"]),
        ("退回记录 SHA-256", card["digest"]),
        ("当前处理状态", f"{t['status']} · {t['owner']} · {t['category']}"),
        *population.describe(scope, s["day"]),
    ]


def differences(selected):
    stats = selected["stats"]
    bounds = selected["config"]["plan"]["population"]
    rows = []
    title = "应报字段与代码"
    if stats.get("roster"):
        roster = bounds["roster"]
        title = " × ".join(roster["fields"])
        for item, count in zip(roster["entries"], stats["roster"]["counts"], strict=True):
            if count["state"] == "ok":
                continue
            rows.append(
                [
                    " / ".join(item["codes"]),
                    str(item["expected"]) if item["expected"] is not None else "至少 1",
                    str(count["rows"]),
                    quality_roster.STATUS[count["state"]],
                ]
            )
    else:
        for group in stats["groups"]:
            if group["requireAll"]:
                rows.extend(
                    [[group["field"] + " / " + code, "至少 1", "0", "未出现"] for code in group["missing"]]
                )
    if not rows:
        return []
    return [
        ("table", ([title, "应报行数", "实际行数", "差异"], rows[:5], [4600, 1700, 1700, 1700])),
        *([("p", f"另有 {len(rows) - 5} 项，请查阅工作簿中的完整清单。")] if len(rows) > 5 else []),
    ]


def document(data):
    s = data["selected"]["stats"]
    items = overview(data)
    steps = ["核实原始提取批次、报告日和已确认的代码清单。请依据原文件核对附件给出的行号。"]
    if s["invalid"]:
        steps.append("先核实无效日期和代码，检查空值、日期格式、额外空格和代码长度。未知归属行不可直接排除。")
    if s.get("roster"):
        steps.append("用来源清单逐项核对应报组合和笔数，含明确应为零笔的组合。总量吻合不代表组合正确。")
    if s["outside"]:
        steps.append("分清错期、超出范围和未列明组合，核查提取条件。范围外行只按原送测约定处理。")
    steps.append("重送请保留原计划、业务键和列名。若原约定有误，保留撤回审批编号和新版本依据。")
    record = data["ticket"]
    blocks = [
        ("title", "送测退回核对单"),
        (
            "meta",
            f"项目内部    /    {record['id'][:8].upper()}    /    第 {data['selected']['revision']} 次退回",
        ),
        ("table", (["选定轮次", "退回时记录"], [[k, report._text(v)] for k, v in items[1:9]], [2300, 7400])),
        ("section", "退回原因"),
        *[("p", report._text(v)) for v in s["blocks"]],
        *differences(data["selected"]),
        ("section", "复核安排"),
        *[("p", str(i) + "．" + v) for i, v in enumerate(steps, 1)],
        ("p", "本次预检未启动业务规则。此单保留退回时状态。请在工作簿中查阅后续处理。"),
    ]
    return base64.b64decode(report._docx(blocks, "RegPilot    /    送测退回    /    项目内部"))


def workbook(data):
    h = handover._sheet
    selected = data["selected"]
    s = selected["stats"]
    scope = selected["config"]["plan"]["population"]
    tabs = [
        h("退回核对", ["项目", "内容"], overview(data), [25, 96]),
        h("退回原因", ["序号", "原预检提示"], [[i, v] for i, v in enumerate(s["blocks"], 1)], [12, 90]),
        h(
            "历次退回",
            ["次数", "登记时间", "经办人", "材料", "工作表", "总行数", "范围内", "材料摘要", "退回记录摘要"],
            [
                [
                    v["revision"],
                    date_label(v["created"]),
                    v["actor"],
                    v["name"],
                    v["sheet"],
                    v["total"],
                    v["included"],
                    v["sha"],
                    v["digest"],
                ]
                for v in data["cards"]
            ],
            [12, 25, 18, 36, 18, 14, 14, 72, 72],
        ),
    ]
    if s["groups"]:
        tabs.append(
            quality_roster.coverage_sheet(
                h,
                "逐列覆盖",
                ["列", "代码", "实际行数", "要求"],
                [
                    [g["field"], v["code"], v["rows"], "须逐码覆盖" if g["requireAll"] else "允许缺码"]
                    for g in s["groups"]
                    for v in g["counts"]
                ],
                [26, 26, 18, 20],
            )
        )
    if s.get("roster"):
        tabs.append(quality_roster.sheet(h, scope["roster"], s["roster"]))
    if data["runs"]:
        tabs.append(
            h(
                "后续重送",
                [
                    "时间",
                    "经办人",
                    "状态",
                    "材料",
                    "工作表",
                    "总行数",
                    "参检行数",
                    "规则异常",
                    "运行编号",
                    "底稿摘要",
                ],
                [
                    [
                        date_label(r["created"]),
                        r["actor"],
                        r["step"],
                        r["name"],
                        r["sheet"],
                        r["total"],
                        r["included"],
                        r["issues"],
                        r["id"],
                        r["sha"],
                    ]
                    for r in data["runs"]
                ],
                [24, 18, 28, 32, 20, 13, 13, 14, 40, 72],
            )
        )
    if data["history"]:
        tabs.append(
            h(
                "核验记录",
                ["时间", "核验人", "处理结论", "依据", "归因", "说明", "重送底稿摘要"],
                [
                    [
                        date_label(v["created"]),
                        v["actor"],
                        v["decision"],
                        v["basis"],
                        v["category"],
                        v["note"],
                        v["proof"],
                    ]
                    for v in data["history"]
                ],
                [24, 18, 28, 40, 16, 64, 72],
            )
        )
    return mapping_excel.write_workbook(tabs)


def excluded(service, project, doc, record):
    cfg = record["config"]
    scope = cfg["plan"]["population"]
    with materials.table(service, project, doc, cfg["source"]) as (headers, rows):
        if headers != cfg["headers"]:
            raise ValueError("退回原材料表头发生变化")
        guard = population.Population(headers, scope, cfg.get("book", {}).get("day", ""))
        labels = {}
        for line, cells in rows:
            mask = guard.check(line, cells)
            if mask < 0:
                yield [line, "无法判定", guard.last_error]
            elif mask > 0:
                if mask not in labels:
                    labels[mask] = population.decode(scope, mask)
                yield [line, "范围外", labels[mask]]
    result = guard.summary()
    if result != record["stats"] or population.proof(result) != record["proof"]:
        raise ValueError("重算结果与选定轮次预检记录不一致")


def download(service, project, body, person):
    if person:
        person.require(project, "internal")
    ticket = required(body.get("id"), 40)
    rev = body.get("revision")

    def read():
        with service.db() as db:
            db.execute("BEGIN")
            data = scope_returns.detail(db, project, ticket, person, rev)
            standards.confirm(body, data["token"])
            if data["active"]:
                raise ValueError("重送检查中，请等待完成后重新打开")
            doc = materials.get(db, project, data["selected"]["config"]["source"]["id"])
            verified = quality._get(db, project, data["verified"]) if data["verified"] else None
            return data, doc, verified

    data, doc, verified = read()
    if verified:
        quality_evidence.path_for(service, verified)
    selected = data["selected"]
    target = tempfile.SpooledTemporaryFile(max_size=8 * materials.MIB)
    try:
        with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=4) as archive:
            pkg = handover.Package(archive)
            pkg.csv(
                "范围外及无法判定行号.csv",
                ["源行号", "分类", "核对原因"],
                excluded(service, project, doc, selected),
            )
            pkg.data("送测退回核对单.docx", document(data))
            pkg.data("送测退回底稿.xlsx", workbook(data))
            pkg.json(
                "manifest.json",
                dict(
                    format="regpilot.return.v1",
                    ticket=ticket,
                    revision=selected["revision"],
                    input=doc["sha"],
                    preflight=selected["proof"],
                    snapshot=data["token"],
                    files=list(pkg.manifest),
                ),
            )
        read()
        length = target.tell()
        target.seek(0)
        return handover.Download(target, length, f"RegPilot-Return-{ticket[:8]}-{selected['revision']}.zip")
    except BaseException:
        target.close()
        raise
