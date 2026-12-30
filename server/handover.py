"""Produce traceable, bounded-memory project delivery archives with two explicit scopes."""

from __future__ import annotations
from . import batch_conditions

import base64
import csv
import datetime as dt
import hashlib
import io
import json
import tempfile
import zipfile

from . import batch_filing, batches, batch_queries, mapping_excel, materials, report
from .reconciliation import required, SIDES
from .workbench import checked

MIME = "application/zip"
FORMAT = "regpilot.handover.v1"


class Download:
    def __init__(self, handle, size, filename, mime=MIME):
        self.stream = handle
        self.size = size
        self.filename = filename
        self.mime = mime


def _when(timestamp):
    return dt.datetime.fromtimestamp(timestamp, report.CST).strftime("%Y-%m-%d %H:%M:%S")


def _summary(item):
    s = item["summary"]
    cfg = item["config"]
    changes = s["changes"]
    headers = ["项目", "结果", "口径"]
    matrix = [
        ["本次记录", s["profiles"]["left"]["rows"], cfg["units"]["left"]],
        ["基准记录", s["profiles"]["right"]["rows"], cfg["units"]["right"]],
        ["核对单元", s["total"], "唯一业务键" if cfg["mode"] == "detail" else "汇总组"],
        ["匹配", s["matched"], "含容差内"],
        ["有差异", s["diff"], "按主要差异计数"],
        ["分组差异", s["groupDiff"], f"共 {s['groupCount']} 组"],
        ["规则异常", s["failures"], f"附加规则 {len(cfg['rules'])} 条"],
    ]
    if w := s.get("wire"):
        if not cfg["value"]["left"]:
            for row in matrix[:2]:
                row[2] = "报文原行"
        for side, i in (("left", 0), ("right", 1)):
            if side in w.get("xml", {}):
                matrix[i][2] = "XML 记录序号" + (" · " + cfg["units"][side] if cfg["value"][side] else "")
        matrix[3][2] = "按字段规则判断"
        matrix[5:6] = [
            ["逐字段核对", w["paired"], "两侧唯一配对的业务键"],
            ["未配对", w["unpaired"], "单侧、重复或缺失键"],
            ["字段差异", w["diff"], "不含无效与暂缓换算"],
            ["字段无效", w["invalid"], "配对后存在无效值"],
            ["规范后一致", w["format"], "原文有别，按规则一致"],
            ["暂不换算", w["hold"], "币种需要核实"],
        ]
    if conditions := s.get("conditions"):
        matrix.append(["条件覆盖", len(conditions), batch_conditions.note(s)])
    if item["parent"]:
        matrix.extend(
            [
                [k, changes.get(k, 0), "相对上一版"]
                for k in (
                    "新增",
                    "复发",
                    "持续",
                    "有变化",
                    "未再检出",
                    "已移除",
                    *(["条件待核"] if changes.get("条件待核") else []),
                )
            ]
        )
    return [headers] + [[str(v) for v in row] for row in matrix]


def _sheet(name, headers, rows, widths=None):
    return dict(
        name=name,
        headerRow=1,
        freeze="B2",
        widths=widths or [],
        rows=[headers] + [["" if cell is None else report._text(str(cell)) for cell in row] for row in rows],
    )


def _format(item, internal, public_note):
    prefix = "内部底稿" if internal else "客户摘要"
    cfg = item["config"]
    label = "报表指标逐格核对" if cfg.get("grid") else "逐笔核对" if cfg["mode"] == "detail" else "汇总核对"
    display = item["reviewed"] or "待复核 · 仅供核对"
    title = f"{item['name']} · 核对报告"
    if item["demo"]:
        title = "合成演练 · " + title
    blocks = [
        ("title", title),
        ("meta", f"{prefix}    {item['family'][:8].upper()} / V{item['revision']}    {display}"),
        ("section", "一、核对范围"),
        (
            "p",
            f"报送日 {cfg['date']}，{cfg['scheme']}，{label}，{batch_filing.caption(cfg)}。"
            f"本次单位为{cfg['units']['left']}，基准单位为{cfg['units']['right']}。",
        ),
        (
            "p",
            f"统一为元后计算本次减基准。逐笔容差 {cfg['tolerance']} 元，汇总容差 {cfg['groupTolerance']} 元。",
        ),
        (
            "p",
            "两侧按配置校验日期。"
            if all(cfg["dates"].values())
            else "至少一侧未指定日期列。报送日由经办人声明，需另行确认数据范围。",
        ),
        ("section", "二、核对结果"),
    ]
    if cfg.get("wire"):
        count = sum(c["kind"] == "omit" for c in cfg["wire"]["columns"])
        for i, (kind, content) in enumerate(blocks):
            if kind == "p" and content.startswith("报送日 "):
                blocks[i] = (
                    kind,
                    f"报送日 {cfg['date']}，{cfg['scheme']}，报文逐字段核对，{batch_filing.caption(cfg)}。排除项共 {count} 个。",
                )
            if kind == "p" and content.startswith("至少一侧未指定日期列"):
                from .wire_plan import dated

                if dated(cfg):
                    blocks[i] = (kind, "两侧已按约定核实文件或记录的报告日。")
            if kind == "p" and content.startswith("统一为元后"):
                blocks[i] = (
                    kind,
                    (
                        f"主金额按本次{cfg['units']['left']}、基准{cfg['units']['right']}折算到元，币种不同暂停换算。"
                        if cfg["value"]["left"]
                        else "本批次未指定主金额。"
                    )
                    + "其余字段逐列比较，不对不同列的差额求和。",
                )
    if cfg.get("grid"):
        grid = cfg["grid"]
        blocks.insert(
            -1, ("p", "按机构、报表、行码、列码和币种核对。报表内可能有小计和合计，不对多个指标差额作累加。")
        )
        if internal:
            blocks.insert(
                -1,
                (
                    "p",
                    f"表样 {grid['report']}，机构 {grid['org']}，币种 {grid['currency']}。取值复核依据 {grid['note'] or '经办人已确认范围'}。",
                ),
            )
    summary = _summary(item)
    blocks.append(("table", (summary[0], summary[1:], [3500, 2300, 3900])))
    counts = sorted(item["summary"]["reasons"].items(), key=lambda x: -x[1])
    blocks.extend(
        [
            ("section", "三、核对分布"),
            ("table", (["类型", "核对项数"], [[k, str(v)] for k, v in counts], [6500, 3200])),
            ("p", "一个核对单元只计一种主要差异。分组差异、规则触发与明细可能重叠，不宜直接相加。"),
            ("section", "四、验收与复核"),
        ]
    )
    checklist = [
        (c["label"], {"ok": "通过", "block": "待整改", "explain": "须说明"}[c["status"]], c["note"])
        for c in item["checks"]
    ]
    blocks.append(("table", (["验收项", "结果", "说明"], checklist, [2100, 1600, 6000])))
    if item["reviewed"]:
        r = item["review"]
        blocks.append(("p", f"{display} · {_when(r['created'])}（北京时间）"))
        if internal:
            blocks.append(("p", f"复核人 {r['actor']}。{r['note']}"))
            if r.get("exception"):
                blocks.append(("p", "例外依据 · " + r["exception"]))
            if r.get("conditionEvidence"):
                blocks.append(("p", "逐笔复核底稿 · " + r["conditionEvidence"]))
        elif r.get("exception"):
            blocks.append(("p", "本版保留例外。请结合双方确认的差异说明查阅。"))
    else:
        blocks.append(("p", "本报告尚未经复核签收，不作为验收通过的证明。"))
    if public_note and not internal:
        blocks.append(("p", "交付说明 · " + public_note))
    blocks.extend(
        [
            ("p", "核对结果仅适用于本批次锁定材料与配置。未覆盖的制度口径仍需业务人员独立复核。"),
            ("p", "经办人 ______________    复核人 ______________    日期 ______________"),
        ]
    )
    safe = [(kind, report._text(content) if kind != "table" else content) for kind, content in blocks]
    document = base64.b64decode(report._docx(safe, "RegPilot    /    " + prefix))
    sheets = [
        _sheet("核对概览", summary[0], summary[1:], [26, 20, 40]),
        _sheet("差异分布", ["主要类型", "数量"], counts, [30, 24]),
        _sheet("验收清单", ["验收项", "结果", "说明"], checklist, [25, 20, 64]),
        _sheet(
            "材料校验",
            ["角色", "文件字节数", "SHA-256"],
            [
                ["本次" if side == "left" else "基准", item["docs"][side]["size"], item["docs"][side]["sha"]]
                for side in SIDES
            ],
            [15, 20, 70],
        ),
    ]
    if internal:
        if stats := item["summary"].get("conditions"):
            sheets.append(
                _sheet(
                    "条件覆盖",
                    [
                        "规则",
                        "目标字段",
                        "条件",
                        "实际触发",
                        "未触发",
                        "符合例外",
                        "触发值待核",
                        "历史未重验",
                        "其中需逐笔依据",
                    ],
                    [
                        [
                            s.get(k, 0)
                            for k in (
                                "id",
                                "field",
                                "condition",
                                "triggered",
                                "inactive",
                                "exempt",
                                "unknown",
                                "holds",
                                "manual",
                            )
                        ]
                        for s in stats
                    ],
                    [20, 24, 34, 14, 14, 14, 16, 16, 21],
                )
            )
        sheets.extend(
            [
                _sheet(
                    "规则执行",
                    ["规则编号", "检查字段", "检查项", "参数", "说明", "异常次数", "依据"],
                    [
                        (
                            r["id"],
                            r["field"],
                            r["check"],
                            r["arg"],
                            r["message"],
                            item["summary"]["ruleCounts"].get(r["id"], 0),
                            r["reference"],
                        )
                        for r in cfg["rules"]
                    ],
                ),
                _sheet(
                    "问题清单",
                    ["标题", "关联类型", "本版命中", "分类", "优先级", "负责人", "状态", "截止日期", "备注"],
                    [
                        (
                            t["title"],
                            ref["reason"],
                            ref["count"],
                            t["category"],
                            t["priority"],
                            t["owner"],
                            t["status"],
                            t["due"],
                            t["note"],
                        )
                        for ref in item["links"]
                        for t in [ref["ticket"]]
                    ],
                ),
                _sheet(
                    "操作记录",
                    ["时间（北京）", "经办人", "操作", "说明"],
                    [
                        (_when(e["created"]), e["actor"], e["action"], e["note"])
                        for e in reversed(item["events"])
                    ],
                ),
            ]
        )
    return document, sheets


def _safe(value):
    text = "" if value is None else str(value)
    # Excel can treat text beginning with these characters as executable formulae.
    if text.lstrip(" \t\r\n\ufeff").startswith(("=", "@", "+", "-")):
        import re

        if not re.fullmatch(r"-[0-9]+(?:\.[0-9]+)?", text):
            text = "'" + text
    return text


def _row(r):
    return [
        " / ".join(json.loads(r["k"])),
        " / ".join(json.loads(r["g"])),
        r["reason"],
        r["change"],
        r["prior"],
        r["lc"],
        r["rc"],
        r["lv"],
        r["rv"],
        r["delta"],
        r["leftAddr"] if "leftAddr" in r.keys() else r["ll"],
        r["rightAddr"] if "rightAddr" in r.keys() else r["rl"],
        r["failures"],
        "；".join(json.loads(r["tags"])),
    ]


HEAD = [
    "业务键或分组",
    "汇总维度",
    "主要结论",
    "复测变化",
    "上版结论",
    "本次笔数",
    "基准笔数",
    "本次元",
    "基准元",
    "差额元",
    "本次首行",
    "基准首行",
    "规则触发",
    "补充线索",
]


class Package:
    def __init__(self, zipfile):
        self.archive = zipfile
        self.manifest = []

    def write(self, name, parts):
        digest = hashlib.sha256()
        size = 0
        with self.archive.open(name, "w", force_zip64=True) as out:
            for value in parts:
                out.write(value)
                size += len(value)
                digest.update(value)
        self.manifest.append(dict(name=name, bytes=size, sha256=digest.hexdigest()))

    def data(self, name, value):
        self.write(name, [value])

    def json(self, name, value):
        self.data(name, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))

    def csv(self, name, headers, rows):
        def encoded():
            out = io.StringIO(newline="")
            writer = csv.writer(out)
            out.write("\ufeff")
            writer.writerow([_safe(v) for v in headers])
            for row in rows:
                writer.writerow([_safe(v) for v in row])
                if out.tell() > 65536:
                    yield out.getvalue().encode()
                    out.seek(0)
                    out.truncate()
            yield out.getvalue().encode()

        self.write(name, encoded())


def _internal(archive, path, item, sheets, service, project):
    archive.json(
        "底稿/配置与材料.json", dict(config=item["config"], docs=item["docs"], resultSHA256=item["sha"])
    )
    archive.json("底稿/问题处理历史.json", item["links"])
    archive.json("底稿/复核记录.json", dict(review=item["review"], events=item["events"]))
    with batch_queries.reader(path) as db:
        batch_conditions.export(archive, db, item)
        if item["config"].get("wire"):
            from . import wire_read

            wire_read.export(archive, db, item, sheets, service, project)
        matrix = item["config"].get("grid")
        headers = HEAD.copy()
        xml = item["summary"].get("wire", {}).get("xml", {})
        if "left" in xml:
            headers[10] = "本次 XML 记录序号"
        if "right" in xml:
            headers[11] = "基准 XML 记录序号"
        query = "SELECT * FROM results r"
        if matrix:
            query = """SELECT r.*,a.addr leftAddr,b.addr rightAddr FROM results r
                LEFT JOIN grid_refs a ON a.k=r.k AND a.side=0
                LEFT JOIN grid_refs b ON b.k=r.k AND b.side=1"""
            headers[10:12] = ["本次原格", "基准原格"]
            archive.csv(
                "底稿/表样取值定位.csv",
                ["来源", "业务键", "原工作表与单元格", "指标名称", "原始值", "元", "投影序号"],
                (
                    [
                        "本次" if not s["side"] else "基准",
                        s["k"],
                        s["addr"],
                        s["title"],
                        s["raw"],
                        s["amount"],
                        s["line"],
                    ]
                    for s in db.execute("SELECT * FROM raw JOIN grid_refs USING(side,k) ORDER BY side,line")
                ),
            )
        rows = []
        budget = 1_200_000
        for r in db.execute(query + " WHERE flag=1 ORDER BY flag DESC,ord DESC,r.k LIMIT 2000"):
            values = _row(r)
            budget -= sum(len(str(cell)) for cell in values)
            if budget < 0:
                break
            rows.append(values)
        sheets.append(_sheet("重点差异节选", headers, rows))
        archive.csv("底稿/核对全量.csv", headers, (_row(r) for r in db.execute(query + " ORDER BY r.k")))
        if item["mode"] == "detail" and not item["config"].get("wire"):
            archive.csv(
                "底稿/汇总核对.csv", HEAD, (_row(r) for r in db.execute("SELECT * FROM rollups ORDER BY k"))
            )
        archive.csv(
            "底稿/规则异常.csv",
            ["业务键", "本次行号", "规则", "实际值", "预期"],
            (
                [" / ".join(json.loads(r["k"])), r["line"], r["rule"], r["actual"], r["expected"]]
                for r in db.execute("SELECT * FROM checks ORDER BY line")
            ),
        )
        archive.csv(
            "底稿/差异原始行.csv",
            [
                "来源",
                "投影序号" if matrix else "XML 记录序号或表格行" if xml else "行号",
                "业务键",
                "分组",
                "原始值",
                "元",
                "比对属性（依配置顺序）",
            ],
            (
                [
                    "本次" if not r["side"] else "基准",
                    r["line"],
                    r["k"],
                    r["g"],
                    r["raw"],
                    r["amount"],
                    r["fields"],
                ]
                for r in db.execute(
                    "SELECT a.* FROM raw a JOIN results r USING(k) WHERE r.flag=1 ORDER BY a.k,a.side,a.line"
                )
            ),
        )
        archive.data(
            "底稿/使用说明.txt",
            (
                "Excel 仅列出部分重点差异，完整核对结果见 CSV。请通过数据导入指定 UTF-8、文本列，以保留前导零和金额精度。"
                "危险公式前缀已加单引号保护。字段顺序、两侧计量单位与表头位置详见配置。请勿将内部底稿直接转发给其他项目。\n"
            ).encode(),
        )


def build(service, body):
    project = checked(body.get("project"), 50)
    key = checked(body.get("id"), 40)
    scope = body.get("scope")
    if scope not in ("internal", "client"):
        raise ValueError("请选择交付范围")
    internal = scope == "internal"
    actor = required(body.get("actor"), 40, "请填写导出经办人")
    if internal and body.get("confirmed") is not True:
        raise ValueError("内部底稿包含敏感明细，请确认导出范围")
    public_note = checked(body.get("note", ""), 600)
    item = batches.detail(service, project, key)
    with service.db() as db:
        run = batches._run(db, project, key, True)
    if item["reviewed"] == "附说明签收" and not internal and not public_note:
        raise ValueError("本版存在例外，请提供可向客户披露的说明")
    path = batches.verify_result(service, project, run)
    for doc in item["docs"].values():
        materials.verify(service, project, doc)
    handle = tempfile.TemporaryFile(dir=service.root)
    try:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as out:
            doc, sheets = _format(item, internal, public_note)
            archive = Package(out)
            archive.data("01_核对报告.docx", doc)
            if internal:
                _internal(archive, path, item, sheets, service, project)
            archive.data("02_验收清单.xlsx", mapping_excel.write_workbook(sheets))
            manifest = dict(
                format=FORMAT,
                scope=scope,
                id=key,
                family=item["family"],
                revision=item["revision"],
                date=item["date"],
                review=item["reviewed"] or "待复核",
                exercise=bool(item["demo"]),
                files=archive.manifest,
            )
            out.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        length = handle.tell()
        handle.seek(0)
        with service.db() as db:
            batches.log(
                db,
                key,
                actor,
                "导出内部底稿" if internal else "导出客户摘要",
                f"V{item['revision']} · {length:,} 字节",
            )
        return Download(handle, length, f"RegPilot-{key[:8]}-{scope}.zip")
    except BaseException:
        handle.close()
        raise
