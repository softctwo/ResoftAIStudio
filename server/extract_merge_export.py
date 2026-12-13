"""Bounded review package for project staff. Never use the spreadsheet-safe CSV as ETL input."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from . import extracts, extract_coverage, mapping_excel, materials
from .etl_runtime import safe_cell
from .handover import Download

LABELS = {"conflict": "同键不同值", "same": "同键同值", "reuse": "主表行多取", "all": "全部场景输出"}


def overview(row, cfg, summary):
    review = json.loads(row["review"])
    info = [["核对事项", "登记值"]]
    for key, value in [
        ("用途", "内部排查，清单对潜在公式作防护。请勿将清单当作原值输入或正式报送文件。"),
        ("材料性质", "演练" if cfg["demo"] else "项目内部"),
        ("目标表", cfg["target"]),
        ("日期", cfg["date"]),
        ("Mapping 版本", cfg["version"]),
        ("Mapping SHA256", cfg["digest"]),
        ("场景组", cfg["group"]),
        ("取数依据", cfg["note"]),
        ("检查人", row["actor"]),
        ("业务主键", " + ".join(cfg["keys"])),
        ("主表总行数", summary["rows"]),
        ("已取源行", summary["covered"]),
        ("未取源行", summary["missing"]),
        ("多取源行", summary["reused"]),
        ("场景输出总笔数", summary["selected"]),
        ("重复主键组", summary["duplicate"]),
        ("同键不同值组", summary["conflict"]),
        ("涉及输出笔数", summary["affected"]),
        ("未纳入场景数", len(cfg["omitted"])),
        ("检查结论", row["step"]),
        ("核对 SHA256", row["sha"]),
        ("复核人", review.get("actor", "")),
        ("送测依据", review.get("note", "")),
        ("项目材料编号", row["output"]),
        ("覆盖口径", "按原件摘要、工作表和原始起始行定位。未取和多取需要结合业务口径复核。"),
        ("计数说明", "多取按源行计，主键冲突按组计。清单逐笔列出，两类异常可能重叠，不可相加。"),
    ]:
        info.append([key, str(value)])
    parts = [["场景", "业务", "取数条件", "主表序号", "表名", "文件", "行数", "联调编号", "联调 SHA256"]]
    parts.extend(
        [
            [
                p["scene"],
                p["name"],
                p["where"],
                str(p["source"] + 1),
                p["table"],
                p["file"],
                str(p["rows"]),
                p["id"],
                p["sha"],
            ]
            for p in cfg["parts"]
        ]
    )
    sources = [["序号", "文件", "工作表", "表头记录", "总行", "已取", "未取", "多取", "输出", "原件 SHA256"]]
    for i, (src, num) in enumerate(zip(cfg["sources"], summary["sources"], strict=True), 1):
        sources.append(
            [
                str(i),
                src["name"],
                src["spec"]["sheet"],
                str(src["spec"]["header"]),
                *[str(num[k]) for k in ("rows", "covered", "missing", "reused", "selected")],
                src["sha"],
            ]
        )
    omitted = [["场景", "范围"]] + [[k, "该目标表其他未入组场景，未计入本次结果"] for k in cfg["omitted"]]
    return mapping_excel.write_workbook(
        [
            dict(name=name, rows=rows, headerRow=1, freeze="B2")
            for name, rows in [
                ("核对结论", info),
                ("场景", parts),
                ("主表覆盖", sources),
                ("范围外", omitted),
            ]
        ]
    )


def download(service, project, row):
    cfg = json.loads(row["config"])
    summary = json.loads(row["summary"])
    output = tempfile.SpooledTemporaryFile(max_size=8 * materials.MIB)
    hashes = {}
    budget = 512 * materials.MIB

    def save(z, name, records):
        nonlocal budget
        digest = hashlib.sha256()
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
        with z.open(name, "w") as f:
            buffer.write("\ufeff")
            for record in records:
                writer.writerow([safe_cell(v) for v in record])
                data = buffer.getvalue().encode()
                budget -= len(data)
                if budget < 0:
                    raise ValueError("核对清单超过 512 MiB，请按日期或机构分批联调")
                digest.update(data)
                f.write(data)
                buffer.seek(0)
                buffer.truncate()
        hashes[name] = digest.hexdigest()

    def results(db, kind):
        yield ["合并序号", "场景", "场景结果序号", "主表序号", "原行", *cfg["headers"]]
        for pos, part, seq, src, line, _, payload in extract_coverage.query(db, kind):
            yield [pos, cfg["parts"][part]["scene"], seq, src + 1, line, *json.loads(payload)]

    def gaps(db, src):
        yield ["主表序号", "原行", *cfg["sources"][src]["columns"]]
        for line, raw in db.execute("SELECT line,sample FROM gaps WHERE src=? ORDER BY line", (src,)):
            yield [src + 1, line, *json.loads(raw)]

    try:
        with (
            extracts.evidence(service, project, row) as db,
            ZipFile(output, "w", compression=ZIP_DEFLATED) as z,
        ):
            xlsx = overview(row, cfg, summary)
            z.writestr("核对底稿.xlsx", xlsx)
            hashes["核对底稿.xlsx"] = hashlib.sha256(xlsx).hexdigest()
            for kind, label in LABELS.items():
                if summary["counts"].get(kind):
                    save(z, label + ".csv", results(db, kind))
            for i, s in enumerate(summary["sources"]):
                if s["missing"]:
                    save(z, f"主表{i + 1:02d}-未取.csv", gaps(db, i))
            z.writestr("SHA256.txt", "".join(v + "  " + k + "\n" for k, v in hashes.items()).encode())
        size = output.tell()
        output.seek(0)
        return Download(output, size, "RegPilot-Merge-" + row["id"][:8] + ".zip")
    except Exception:
        output.close()
        raise
