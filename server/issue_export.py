"""Private ledger exports. Use the same snapshot and filters for every worksheet."""

from __future__ import annotations

import io
import json
import tempfile
import time
import zipfile

from . import handover, issue_source as schema, mapping_excel, operations
from .workbench import checked

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXCEL_ROWS = 8000
EXCEL_CHARS = 7_000_000
EXCEL_CELL = 32767
EXAMPLE = [
    [
        "SIT-001",
        "同币种余额合计漏计应收利息",
        "产品问题",
        "高",
        "待复测",
        "实施甲",
        "2026-12-18",
        "合计行与明细相差一笔利息",
        "已补齐加总逻辑，等待同批次复核",
        "汇总校验",
        "2026-12-01",
        "汇总表达式少一项",
        "3.2",
        "SIT 2",
    ],
    [
        "SIT-002",
        "币种列仍含旧代码",
        "数据问题",
        "中",
        "已关闭",
        "数据乙",
        "2026-12-19",
        "两条记录未换码",
        "已复核转换字典及重新装载结果，样本全部通过",
        "码值转换",
        "2026-12-02",
        "未加载最新版字典",
        "3.2",
        "SIT 2",
    ],
]


def _book(sheets, filename):
    value = mapping_excel.write_workbook(sheets)
    return handover.Download(io.BytesIO(value), len(value), filename, MIME)


def template():
    labels = [s[0] for s in schema.FIELDS.values()]
    widths = [21, 43, 18, 13, 16, 17, 19, 50, 54, 20, 18, 42, 17, 16]
    return _book(
        [
            handover._sheet("问题清单", labels, [], widths),
            handover._sheet("填写示例", labels, EXAMPLE, widths),
            handover._sheet(
                "填写说明",
                ["字段", "必填", "可选值或长度", "说明"],
                [
                    [
                        label,
                        "是" if k in schema.REQUIRED else "否",
                        "、".join(schema.OPTIONS.get(k, {})) or f"{limit} 字",
                        {
                            "external": "设为文本以保留前导零。同项目、同来源台账下唯一，区分大小写。",
                            "owner": "新问题留空时待分派。更新时空白不覆盖已有值。",
                            "priority": "新问题留空为中。P0/P1 为高，P2 为中，P3/P4 为低。",
                            "status": "默认待处理。已修复、已解决归入待复测。关闭须填写复测结论。",
                            "opened": "日期用 YYYY-MM-DD。发现时间与导入时间分别记录。",
                            "evidence": "原始证据保留首版，后续更正存入来源快照。",
                            "note": "关闭须复核处理说明。历史导入仅代表外部记录，不代替系统验收。",
                        }.get(k, "更新时只采纳有值且发生变化的字段。"),
                    ]
                    for k, (label, limit, _) in schema.FIELDS.items()
                ],
                [21, 12, 46, 78],
            ),
            handover._sheet(
                "值转换",
                ["字段", "标准值", "支持的别名"],
                [
                    [schema.FIELDS[k][0], canonical, aliases]
                    for k, items in schema.OPTIONS.items()
                    for canonical, aliases in items.items()
                ],
                [22, 20, 94],
            ),
        ],
        "RegPilot-issue-template.xlsx",
    )


def _cases(db):
    for r in db.execute("""SELECT c.*,k.external,k.base,i.label,m.name,t.title origin FROM issue_focus f
             JOIN cases c ON c.id=f.id LEFT JOIN issue_keys k ON k.ticket=c.id AND k.project=c.project
             LEFT JOIN issue_imports i ON i.id=k.last_import AND i.project=c.project
             LEFT JOIN materials m ON m.id=i.material AND m.project=c.project
             LEFT JOIN tasks t ON json_extract(c.content,'$.task')=t.id AND t.project=c.project
             ORDER BY c.updated DESC,c.rowid DESC"""):
        d = json.loads(r["content"])
        meta = json.loads(r["base"] or "{}")
        yield [
            r["id"],
            r["version"],
            d["title"],
            d["category"],
            d["priority"],
            d["status"],
            d["owner"],
            d["due"],
            d["note"],
            d["evidence"],
            d["actor"],
            handover._when(r["created"]),
            handover._when(r["updated"]),
            r["label"],
            r["external"],
            *(meta.get(k, "") for k in schema.META),
            r["name"],
            d["task"],
            r["origin"],
            d["retest"],
        ]


def _events(db):
    for r in db.execute("SELECT c.* FROM issue_focus f JOIN cases c ON c.id=f.id ORDER BY c.rowid"):
        for n, event in enumerate(json.loads(r["content"])["history"], 1):
            yield [
                r["id"],
                n,
                handover._when(event["time"]),
                *(
                    event.get(k, "")
                    for k in (
                        "actor",
                        "title",
                        "category",
                        "owner",
                        "status",
                        "priority",
                        "due",
                        "note",
                        "retest",
                    )
                ),
            ]


def _sources(db):
    for r in db.execute("""SELECT s.*,i.spec,i.label,i.actor,i.created,m.name,m.sha FROM issue_focus f
           JOIN issue_snapshots s ON f.id=s.ticket JOIN issue_imports i ON i.id=s.run
           JOIN materials m ON i.material=m.id AND i.project=m.project ORDER BY s.ticket,s.version"""):
        spec = json.loads(r["spec"])
        given = json.loads(r["supplied"])
        yield [
            r["ticket"],
            r["version"],
            r["action"],
            r["label"],
            r["name"],
            spec["source"]["sheet"],
            r["line"],
            r["actor"],
            handover._when(r["created"]),
            r["sha"],
            r["run"],
            *(given.get(k, "") for k in schema.FIELDS),
            json.dumps(spec, ensure_ascii=False),
        ]


def _links(db, project):
    for r in db.execute(
        """SELECT DISTINCT f.id,k.id item,k.version,k.content,
              (SELECT state FROM product_feedback WHERE project=? AND item=k.id AND cycle=p.cycle
                 ORDER BY version DESC LIMIT 1) reply
           FROM issue_focus f JOIN (
             SELECT ticket, item FROM product_signals WHERE project=?
             UNION SELECT ticket,id FROM knowledge WHERE project=?
             UNION SELECT a.ticket,p.item FROM diagnosis_cases a JOIN diagnosis_publications p
               ON p.record=a.record AND p.version=a.version JOIN investigations i ON i.id=p.record WHERE i.project=?
           ) x ON x.ticket=f.id JOIN knowledge k ON k.id=x.item LEFT JOIN product_plans p ON p.item=k.id""",
        (project, project, project, project),
    ):
        d = json.loads(r["content"])
        yield [
            r["id"],
            r["item"],
            r["version"],
            *(d.get(k, "") for k in ("kind", "title", "area", "status", "release", "acceptance")),
            r["reply"],
        ]


def _hits(db):
    for label, table, reason in (
        ("批次核对", "batch_hits", "b.reason"),
        ("测试与勾稽", "quality_hits", "h.rule"),
        ("ETL 联调", "extract_hits", "h.signature"),
    ):
        extra = " JOIN batch_issues b ON b.ticket=h.ticket" if table == "batch_hits" else ""
        yield from db.execute(
            f"""SELECT f.id,?,h.run,{reason},h.amount FROM issue_focus f
                              JOIN {table} h ON h.ticket=f.id {extra} ORDER BY f.id,h.rowid""",
            (label,),
        )
    yield from db.execute("""SELECT f.id,'客户元数据',h.asset,h.address,1 FROM issue_focus f
                            JOIN customer_cases h ON h.ticket=f.id""")


def _cells(row):
    return ["" if v is None else mapping_excel._BAD_CHARS.sub(" ", str(v)) for v in row]


def _focus(db, project, body):
    filters = body.get("filters", {})
    if not isinstance(filters, dict):
        raise ValueError("筛选条件无效")
    query, params = operations.filters(project, filters)
    db.execute("CREATE TEMP TABLE issue_focus(id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO issue_focus SELECT c.id" + query, params)
    count = db.execute("SELECT count(*) FROM issue_focus").fetchone()[0]
    if not count:
        raise ValueError("当前条件没有问题记录")
    if type(body.get("expected", count)) is not int or body.get("expected", count) != count:
        raise ValueError("问题数量已变化，请刷新台账后重新导出")
    return count, filters


def _sheets(db, project, count, actor, name, filters):
    criteria = {
        "q": "关键词",
        "owner": "责任人",
        "priority": "优先级",
        "status": "状态",
        "category": "分类",
        "task": "任务编号",
        "channel": "来源",
        "overdue": "仅逾期",
    }
    return [
        (
            "导出范围",
            ["项目", "值"],
            [
                ["使用范围", "仅供项目内部，含原始证据。请勿上传到交付经验库或直接外发。"],
                ["项目名称", name],
                ["问题数", count],
                ["经办人", actor],
                ["导出时间", handover._when(time.time())],
                [
                    "外部记录",
                    "历史状态源于外部台账，项目验收以实际签收记录为准。来源快照列仅列出当次填写的标准值。",
                ],
                *[[v, filters[k]] for k, v in criteria.items() if filters.get(k)],
            ],
            [24, 100],
        ),
        (
            "问题台账",
            [
                "内部编号",
                "版本",
                "问题标题",
                "问题分类",
                "优先级",
                "处理状态",
                "责任人",
                "截止日期",
                "处理说明",
                "原始证据",
                "经办人",
                "登记时间",
                "更新时间",
                "来源台账",
                "外部编号",
                *(schema.FIELDS[k][0] for k in schema.META),
                "来源文件",
                "任务编号",
                "任务标题",
                "复测任务",
            ],
            _cases(db),
            [39, 9, 42, 16, 12, 17, 15, 17, 60, 66],
        ),
        (
            "处理历史",
            [
                "内部编号",
                "顺序",
                "时间",
                "经办人",
                "标题",
                "分类",
                "责任人",
                "进展",
                "优先级",
                "截止日期",
                "处理说明",
                "复测任务",
            ],
            _events(db),
            [39, 9, 24, 16, 42, 17, 19, 15, 13, 17, 68],
        ),
        (
            "来源快照",
            [
                "内部编号",
                "版本",
                "动作",
                "来源台账",
                "文件",
                "工作表",
                "原行",
                "经办人",
                "导入时间",
                "SHA-256",
                "导入批号",
                *(s[0] for s in schema.FIELDS.values()),
                "列对应与值转换",
            ],
            _sources(db),
            [39, 9, 15, 23, 28, 20, 10, 16, 22, 65],
        ),
        (
            "测试命中",
            ["内部编号", "来源", "执行或版本编号", "检查项", "异常数"],
            _hits(db),
            [39, 18, 39, 60, 14],
        ),
        (
            "知识与研发",
            [
                "内部编号",
                "条目编号",
                "版本",
                "类型",
                "标题",
                "模块",
                "进展",
                "研发版本",
                "验收标准",
                "当前轮本项目回访",
            ],
            _links(db, project),
            [38, 38, 9, 17, 43, 18, 17, 19, 56, 23],
        ),
    ]


def _measure(sheets):
    remaining = EXCEL_CHARS
    report = []
    reasons = []
    packed = False
    for title, _, rows, _ in sheets:
        n = 0
        wide = False
        crossed = False
        for row in rows:
            cells = _cells(row)
            n += 1
            before = remaining
            remaining -= sum(map(len, cells))
            if before >= 0 and remaining < 0:
                crossed = True
            if any(len(c) > EXCEL_CELL for c in cells):
                wide = True
        overflow = n > EXCEL_ROWS or wide or crossed
        report.append(dict(name=title, rows=n, overflow=overflow))
        if n > EXCEL_ROWS:
            reasons.append(f"{title} {n} 行")
        elif wide:
            reasons.append(f"{title} 有单元格超过 {EXCEL_CELL} 字")
        elif crossed:
            packed = True
    if packed:
        reasons.append("整包超出 Excel 字符容量")
    excel_ok = not reasons
    detail = "；".join(reasons)
    message = (
        ""
        if excel_ok
        else f"Excel 每表最多 {EXCEL_ROWS} 行。当前{detail}。请下载 CSV 压缩包，或缩小筛选范围。"
    )
    return dict(excelLimit=EXCEL_ROWS, excelOk=excel_ok, sheets=report, reason=message)


def preview(db, project, body):
    actor = checked(body.get("actor", ""), 40)
    count, filters = _focus(db, project, body)
    name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
    return dict(count=count, **_measure(_sheets(db, project, count, actor, name, filters)))


def export(db, project, body):
    actor = checked(body.get("actor", ""), 40)
    if not actor or body.get("confirmed") is not True:
        raise ValueError("台账含项目内部证据与处理记录，请填写经办人并确认导出授权")
    count, filters = _focus(db, project, body)
    name = db.execute("SELECT name FROM projects WHERE id=?", (project,)).fetchone()[0]
    sheets = _sheets(db, project, count, actor, name, filters)
    if body.get("format", "xlsx") == "xlsx":
        packed = []
        measured_sheets = []
        for title, headers, rows, widths in sheets:
            values = [headers]
            kept = []
            for row in rows:
                kept.append(row)
                values.append(_cells(row))
            measured_sheets.append((title, headers, kept, widths))
            packed.append(dict(name=title, rows=values, widths=widths, headerRow=1, freeze="B2"))
        measured = _measure(measured_sheets)
        if not measured["excelOk"]:
            raise ValueError(measured["reason"])
        try:
            return _book(packed, "RegPilot-issues-internal.xlsx")
        except ValueError as exc:
            raise ValueError(f"{exc}。请改用 CSV 压缩包") from None
    if body.get("format") != "zip":
        raise ValueError("请选择 Excel 或 CSV 压缩包")
    handle = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as out:
            archive = handover.Package(out)
            for n, (title, headers, rows, _) in enumerate(sheets, 1):
                archive.csv(f"{n:02}_{title}.csv", headers, rows)
            out.writestr(
                "manifest.json",
                json.dumps(
                    dict(format="regpilot.issues.v1", scope="internal", count=count, files=archive.manifest),
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        length = handle.tell()
        handle.seek(0)
        return handover.Download(handle, length, "RegPilot-issues-internal.zip")
    except BaseException:
        handle.close()
        raise
