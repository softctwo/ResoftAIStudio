"""Project-only evidence for returned execution. The data output itself is never attached to this ZIP."""

from __future__ import annotations

import hashlib
import tempfile
import zipfile
from . import materials, mapping_excel
from .handover import Download
from .trace_export import clean, stamp


def export(service, project, data, raw):
    receipt = data["receipt"]
    summary = data["summary"]
    local = summary["local"]
    attachment = data["attachment"]
    path = materials.verify(service, project, attachment)
    overview = [
        ["核查项目", "记录"],
        ["回执编号", data["id"]],
        ["归档时间", stamp(data["created"])],
        ["经办人", data["actor"]],
        ["交接依据", data["note"]],
        ["样例识别", "合成演练" if summary["demo"] else "未识别到内置样例"],
        ["缺少同源证据的原因", summary["gap"]],
        ["工作簿版本", summary["version"]],
        ["场景", summary["scene"]],
        ["目标表", summary["target"]],
        ["执行报告日", summary["date"]],
        ["工程默认日", summary["exportDay"]],
        ["客户侧完成时间", receipt["completed"]],
        ["来源方式", "授权视图" if receipt["sourceMode"] == "views" else "来源文件"],
        ["数据库版本号", receipt["pgVersion"]],
        ["外部自报", "匹配" if receipt["state"] == "matched" else "异常拦截"],
        ["挂接联调", local["id"] if local else "未关联"],
        ["归档时核对结果", summary["status"]],
        ["归档时字典与导出时不同", "是" if summary["changed"] else "否"],
        ["投影总行数", receipt["projected"]],
        ["主表已排除行数", receipt["excluded"]],
        ["复算通过行数", receipt["verified"]],
        ["PostgreSQL 异常次数", receipt["postgresIssues"]],
        ["独立复算异常次数", receipt["referenceIssues"]],
        ["合并核查记录", receipt["findings"]["checkItems"]],
        ["涉及来源行位置", receipt["findings"]["sourcePositions"]],
        ["关联主键提示", receipt["findings"]["relatedKeys"]],
        ["引擎分歧项", receipt["findings"]["engineDifferences"]],
        [
            "边界",
            "工程回执为外部执行自报。摘要相等只能证明核验材料内容相同，不能认证人员、服务器或合法授权。",
        ],
        ["用途", "限本项目内部受控使用。工作台核对结果截至登记时，问题处理进度截至本次导出。"],
    ]
    sha = [
        ["对象", "名称", "SHA-256"],
        ["工作簿", f"V{summary['version']}", receipt["workbook"]],
        ["取数程序", receipt["scene"], receipt["program"]],
        ["归档附件", attachment["name"], attachment["sha"]],
        ["回执规范化内容", "receipt.json", data["digest"]],
    ]
    for item in summary["metadata"]:
        sha.append(["导出字典", item["system"] + f" V{item['version']}", item["digest"]])
    if local:
        sha.append(["本地联调证据", local["id"], local["sha"]])
        if local.get("fileSha"):
            sha.append(["本地输出", local["id"], local["fileSha"]])
    for name, digest in receipt["hashes"].items():
        sha.append(["外部自报文件", name, digest])
    sources = [["顺序", "来源文件或视图", "行数", "回执声明 SHA-256"]] + [
        [n, item["file"], item["rows"], item["sha"]] for n, item in enumerate(receipt["sources"], 1)
    ]
    if receipt.get("coverage"):
        sources[0].extend(
            ["上游系统", "角色", "筛入行", "选外行", "来源组", "命中主表", "未命中主表", "未命中处理"]
        )
        for row, v, lane in zip(sources[1:], receipt["coverage"], summary["lanes"], strict=True):
            row.extend(
                [
                    lane["system"],
                    lane["role"],
                    v["selected"],
                    v["outside"],
                    v["groups"],
                    v["matched"],
                    receipt["verified"] - v["matched"],
                    lane["missing"],
                ]
            )
    cases = [
        [
            "来源",
            "检查项",
            "原因",
            "涉及记录",
            "首行",
            "引擎分歧",
            "主键关联",
            "问题编号",
            "责任人",
            "状态",
            "关联方式",
        ]
    ]
    for g in data["groups"]:
        t = g.get("ticket", {})
        cases.append(
            [
                g["origin"],
                g["field"],
                g["reason"],
                g["count"],
                g["first"],
                g["differences"],
                g["linked"],
                t.get("id"),
                t.get("owner"),
                t.get("status"),
                "引用原问题" if t.get("reused") else "回执登记" if t else "未登记",
            ]
        )
    sheets = []
    for title, rows, widths in [
        ("核对说明", overview, [30, 82]),
        ("摘要清单", sha, [22, 44, 74]),
        (
            "来源快照",
            sources,
            [12, 36, 16, 74] + ([26, 12, 14, 14, 14, 14, 16, 18] if receipt.get("coverage") else []),
        ),
        ("异常跟进", cases, [27, 26, 40, 14, 14, 12, 12, 42, 18, 16, 18]),
    ]:
        sheets.append(
            dict(
                name=title,
                headerRow=1,
                freeze="B2",
                widths=widths,
                rows=[[clean(v) for v in r] for r in rows],
            )
        )
    files = {"receipt.json": raw.encode("utf-8"), "回执核对.xlsx": mapping_excel.write_workbook(sheets)}
    stream = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
            hashes = []
            for name, content in files.items():
                z.writestr(name, content)
                hashes.append(hashlib.sha256(content).hexdigest() + "  " + name)
            if receipt["state"] == "blocked":
                z.write(path, "triage.csv")
                hashes.append(attachment["sha"] + "  triage.csv")
            z.writestr("SHA256SUMS", "\n".join(hashes) + "\n")
        length = stream.tell()
        stream.seek(0)
        return Download(stream, length, f"RegPilot-Review-{data['id'][:10]}.zip")
    except Exception:
        stream.close()
        raise
