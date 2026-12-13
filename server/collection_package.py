"""Only include physical names in the scope sent for review. Do not include project records or previous rows."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from collections import Counter

from . import mapping_excel, collection_sql as sql
from .handover import Download
from .trace_export import clean


def package(row):
    raw = row["query"].encode()
    spec = json.loads(row["spec"])
    if hashlib.sha256(raw).hexdigest() != spec["sha"]:
        raise ValueError("原采集脚本摘要不符，请重新开单")
    key = row["id"]
    targets = sql.names(spec["dialect"], spec["schema"], spec["tables"])
    canonical = {logical.casefold(): physical for physical, logical in targets}
    fields = json.loads(row["scope"])
    count = Counter(t.casefold() for t, _ in fields)
    headers = sql.headers(spec["comments"])
    sheets = []

    def sheet(title, rows, widths):
        sheets.append(
            dict(
                name=title,
                headerRow=1,
                freeze="B2",
                widths=widths,
                rows=[[clean(value) for value in r] for r in rows],
            )
        )

    sheet(
        "采集单",
        [
            ["核对项", "内容"],
            ["任务编号", key],
            ["数据库", sql.DIALECTS[spec["dialect"]]],
            ["模式", spec["schema"]],
            ["表数", len(targets)],
            ["引用列数", len(fields)],
            ["包含注释", "是" if spec["comments"] else "否"],
            ["SQL SHA-256", spec["sha"]],
            ["采集范围", "仅限清单对象的定义，禁止返回业务行、默认值、连接信息或额外列。"],
            ["完整性", "每张表须包含全部可见列。请核实授权范围与实际可见字段数。"],
            ["回传格式", "按原查询导出带列名的 UTF-8 CSV，空值留空。"],
        ],
        [22, 84],
    )
    sheet(
        "对象范围",
        [["模式", "物理表", "取数引用列数", "权限与范围核实"]]
        + [[spec["schema"], physical, count[logical.casefold()], ""] for physical, logical in targets],
        [25, 40, 18, 48],
    )
    if fields:
        for i, start in enumerate(range(0, len(fields), 24000), 1):
            sheet(
                f"取数引用{i}",
                [["物理表", "被引用的字段", "核实说明"]]
                + [[canonical[t.casefold()], field, ""] for t, field in fields[start : start + 24000]],
                [38, 38, 56],
            )
    sheet("回传格式", [["列名", "含义"]] + [[name, sql.COLUMNS[name]] for name in headers], [32, 72])
    template = io.StringIO(newline="")
    csv.writer(template).writerow(headers)
    notes = f"""# 元数据采集 {key}

适用 {sql.DIALECTS[spec["dialect"]]}，模式 {spec["schema"]}，共 {len(targets)} 张对象。
本包仅供已获授权的项目人员和管理员。请先核对任务有效性、对象范围和脚本摘要。

1. 核对 scope.xlsx 的对象名、大小写和授权。名称不符、已撤单或查询不适用时，退回重开。
2. 在可信的内网工具中，使用已批准的最小只读权限，审阅后执行 metadata.sql。无需提供数据库、账号或密码。
3. 确认所有对象全部可见，主键和可空性可由目录确认。目录可见性不足时勿据此推断删列。
4. 关闭导出行数限制。UTF-8 CSV 含表头，按 CSV 标准处理引号和换行，NULL 留空。
   columns.csv 只示范表头。不要修改任务号，不要返回业务明细、口令或连接信息。
5. 逐列确认没有越权注释或敏感信息。请以纯文本方式检查，避免用电子表格执行不可信单元格。
   如不能按本单回传，联系项目人员重新开单。仅通过经批准的项目渠道传输。

field_count 是当前目录可见列数，只能帮助检测导出缺行。文件摘要用于核对内容，不证明执行环境和人员身份。
"""
    files = {
        "metadata.sql": raw,
        "scope.xlsx": mapping_excel.write_workbook(sheets),
        "columns.csv": template.getvalue().encode("utf-8-sig"),
        "README.md": notes.encode(),
    }
    sums = "".join(f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in files.items())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
        z.writestr("SHA256SUMS", sums)
    size = out.tell()
    out.seek(0)
    return Download(out, size, "metadata-" + key + ".zip")
