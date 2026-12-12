"""Store a line-to-page index, never the local PDF or its raster images.

The client declares the original file hash. The sandbox verifies the reviewed text and its page
boundaries. A reviewer can reselect the original locally to check the declared hash.
"""

from __future__ import annotations

import json
import hashlib
import re

from .workbench import checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS notice_sources(
 task TEXT PRIMARY KEY REFERENCES tasks(id), project TEXT NOT NULL REFERENCES projects(id),
 sha TEXT NOT NULL, text_sha TEXT NOT NULL, manifest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notice_by_file ON notice_sources(project,sha);
"""
METHODS = {"text": "文字层", "ocr": "本机识别", "manual": "人工录入"}
BREAKS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]")


def _sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("PDF 来源摘要格式无效")
    return value


def normalize(raw, document):
    if not isinstance(raw, dict) or raw.get("confirmed") is not True:
        raise ValueError("请先逐页核对 PDF 文字并确认使用范围")
    name = checked(raw.get("name"), 180)
    if not name.lower().endswith(".pdf") or any(c in name for c in "/\\\n") or BREAKS.search(name):
        raise ValueError("PDF 文件名不符合要求")
    total = raw.get("total")
    pages = raw.get("pages")
    if (
        type(total) is not int
        or not 1 <= total <= 1000
        or not isinstance(pages, list)
        or not 1 <= len(pages) <= 200
    ):
        raise ValueError("原 PDF 最多 1000 页，每次请选择 1 至 200 页")
    if not document or len(document) > 50000 or document != document.strip() or BREAKS.search(document):
        raise ValueError("请核实选中文本并移除异常字符，每次解读最多 50000 个字符")
    if _sha(document) != _digest(raw.get("textSha")):
        raise ValueError("发文内容已改变，请重新核对 PDF 或移除页码关联")
    lines = document.split("\n")
    selected = []
    start = 0
    prior = 0
    for src in pages:
        if not isinstance(src, dict):
            raise ValueError("请检查 PDF 页码")
        page = src.get("number")
        count = src.get("lines")
        if (
            type(page) is not int
            or not prior < page <= total
            or type(count) is not int
            or not 1 <= count <= len(lines) - start
        ):
            raise ValueError("PDF 页码或行号有误，请核实顺序和选页范围")
        method = src.get("method")
        if not isinstance(method, str) or method not in METHODS or type(src.get("edited")) is not bool:
            raise ValueError("请核实 PDF 文字来源")
        section = "\n".join(lines[start : start + count])
        if not section or section != section.strip() or _sha(section) != _digest(src.get("sha")):
            raise ValueError(f"第 {page} 页的核对文字不匹配")
        selected.append(
            dict(
                number=page, lines=count, start=start + 1, method=method, edited=src["edited"], sha=src["sha"]
            )
        )
        prior = page
        start += count
    if start != len(lines):
        raise ValueError("存在未与 PDF 页码关联的文字")
    return dict(
        name=name,
        total=total,
        sha=_digest(raw.get("sha")),
        textSha=raw["textSha"],
        pages=selected,
        confirmed=True,
    )


def attach(db, project, key, job, payload):
    # intake.attach already verified the task, project, field and text. Inherit its
    # stored index instead of accepting a second client-supplied source.
    origin = (job.get("assets") or {}).get("document")
    if "pdfSource" in job:
        if job["kind"] not in ("policy", "metadata") or origin:
            raise ValueError("PDF 仅可绑定发文原文，不能与其他原文来源同时指定")
        source = job["pdfSource"]
    elif origin and origin.get("kind") == "task" and origin.get("field") == "document":
        source = read(db, project, checked(origin.get("id"), 50))
        if source is None:
            return
    else:
        return
    manifest = normalize(source, payload.get("document", ""))
    db.execute(
        "INSERT INTO notice_sources VALUES(?,?,?,?,?)",
        (key, project, manifest["sha"], manifest["textSha"], json.dumps(manifest, ensure_ascii=False)),
    )


def read(db, project, key):
    r = db.execute(
        "SELECT manifest FROM notice_sources WHERE project=? AND task=?", (project, key)
    ).fetchone()
    return json.loads(r["manifest"]) if r else None


def annotate(task, result):
    source = task.get("pdfSource")
    if not source:
        return
    pages = source["pages"]
    p = 0
    for clause in result.get("clauses", []):
        line = clause["line"]
        while p < len(pages) - 1 and line >= pages[p + 1]["start"]:
            p += 1
        seg = pages[p]
        if not seg["start"] <= line < seg["start"] + seg["lines"]:
            raise ValueError("原文定位超出核对页范围")
        clause["pdf"] = dict(
            task=task["id"],
            number=seg["number"],
            method=seg["method"],
            edited=seg["edited"],
            total=source["total"],
            sha=source["sha"],
            name=source["name"],
            line=line - seg["start"] + 1,
        )
    result["steps"].insert(0, f"已读取 {len(pages)} / {source['total']} 页核对文字，原 PDF 留在客户端")
    if "content" in result:
        lines = [
            "",
            "## PDF 页码索引",
            "",
            f"客户端登记的原件 SHA-256 `{source['sha']}`。仅解读已确认页面。",
            "",
            "| 原页 | 来源 | 解读文字行号 | 人工修改 |",
            "| --- | --- | --- | --- |",
        ]
        for x in pages:
            lines.append(
                f"| {x['number']} | {METHODS[x['method']]} | {x['start']}–{x['start'] + x['lines'] - 1} | {'是' if x['edited'] else '否'} |"
            )
        result["content"] += "\n".join(lines) + "\n"
