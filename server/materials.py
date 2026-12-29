"""Project-scoped, immutable reconciliation inputs. Never accept paths from the client."""

from __future__ import annotations

import base64
import codecs
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from itertools import islice
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from . import mapping_excel, volume_limits
from .operations import _require_project
from .workbench import checked

MIB = 1024 * 1024
MAX_INPUT = volume_limits.material_bytes()
MAX_RECORDS = volume_limits.material_rows()
DELIMITERS = (",", "\t", "|", ";")
SCHEMA = """
CREATE TABLE IF NOT EXISTS materials (
 id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
 name TEXT NOT NULL, sha TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL,
 meta TEXT NOT NULL, UNIQUE(project,name,sha)
);
CREATE INDEX IF NOT EXISTS materials_project ON materials(project,created);
CREATE TABLE IF NOT EXISTS material_uses (
 material TEXT NOT NULL REFERENCES materials(id) ON DELETE RESTRICT,
 run TEXT NOT NULL, role TEXT NOT NULL, PRIMARY KEY(run, role)
);
CREATE INDEX IF NOT EXISTS material_uses_ref ON material_uses(material);
"""
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


@lru_cache(maxsize=1)
def _example_digests():
    # Bundled practice files keep their classification when renamed or reused by another tool.
    from . import (
        batches,
        cross_demo,
        extracts,
        quality_plan,
        grid_example,
        quality_roster,
        wire_sample,
        rule_blank_lab,
    )

    bundled = [p.read_bytes() for p in Path(__file__).with_name("samples").glob("*.csv")]
    bundled.extend(wire_sample.sample(stage) for stage in range(3))
    bundled.extend(wire_sample.fixed_sample(stage) for stage in range(3))
    bundled.extend(wire_sample.xml_sample(stage) for stage in range(3))
    bundled.append(quality_roster.example())
    from . import grid_breakdown, etl_group_lab, compose_practice, blend_lab

    bundled.extend(etl_group_lab.samples().values())
    from . import compose_replay_lab, prior_lab, compose_trial_lab, probe_lab

    from . import blend_check_lab

    bundled.extend([*probe_lab.files(), probe_lab.overlap(), *blend_check_lab.files()])

    bundled.extend(
        [
            *compose_trial_lab.inputs(),
            compose_trial_lab.report(),
            compose_trial_lab.report(True),
            compose_trial_lab.evidence(),
        ]
    )

    bundled.extend(prior_lab.inputs())

    bundled.extend(compose_replay_lab.statements(v) for v in (True, False))
    bundled.extend(compose_practice.inputs())
    bundled.extend(raw for _, raw in blend_lab.files())
    bundled.append(blend_lab.combined())
    bundled.append(compose_practice.conflicting())

    bundled.extend(grid_example.example(stage) for stage in range(3))
    bundled.extend(grid_breakdown.example(side) for side in ("left", "right"))
    bundled.extend(rule_blank_lab.sample(stage) for stage in (1, 2, 3))
    bundled.extend(quality_plan.sample(stage) for stage in (1, 2, 3))
    bundled.extend(batches._exercise_bytes(stage) for stage in range(4))
    bundled.extend(extracts._sample(invalid)[0] for invalid in (True, False))
    return cross_demo.DIGESTS | {hashlib.sha256(v).hexdigest() for v in bundled}


def is_exercise(db, project, digest):
    return (
        digest in _example_digests()
        or db.execute(
            """SELECT 1 FROM materials WHERE project=? AND sha=? AND json_extract(meta,'$.mergeDemo')=1 LIMIT 1""",
            (project, digest),
        ).fetchone()
        is not None
        or db.execute(
            """SELECT 1 FROM ledger_releases l JOIN ledger_books b ON b.id=l.ledger
                   WHERE b.project=? AND l.sha=? AND b.demo=1 LIMIT 1""",
            (project, digest),
        ).fetchone()
        is not None
        or db.execute(
            """SELECT 1 FROM materials m JOIN pg_receipts p ON p.attachment=m.id AND m.project=p.project
            WHERE m.project=? AND m.sha=? AND json_extract(p.summary,'$.demo')=1 LIMIT 1""",
            (project, digest),
        ).fetchone()
        is not None
        or db.execute(
            """SELECT 1 FROM extract_runs e JOIN materials m ON m.id=e.output
        AND m.project=e.project WHERE e.project=? AND m.sha=? AND json_extract(e.config,'$.demo')=1""",
            (project, digest),
        ).fetchone()
        is not None
    )


def require_current(db, project, source, day=""):
    """Validate ledger materials for a new run, leaving historic evidence readable."""
    from . import requirements

    doc = get(db, project, source["id"])
    found = db.execute(
        """SELECT r.material,r.revision,r.expires,b.live,b.day,b.state,b.inquiry,d.state AS investigation,d.causes
            FROM ledger_releases r JOIN ledger_books b ON b.id=r.ledger
            LEFT JOIN delta_reports d ON b.project=d.project AND b.inquiry=d.id
            WHERE r.sha=? AND b.project=?""",
        (doc["sha"], project),
    ).fetchall()
    if not found:
        return
    matches = [v for v in found if v["material"] == doc["id"]]
    if not matches:
        raise ValueError("请直接使用原台账发布材料，不要另存或更名重复上传")
    live = next((v for v in matches if v["revision"] == v["live"] and v["state"] != "已停用"), None)
    if not live or live["expires"] <= requirements.today():
        raise ValueError("台账材料已替换、停用或到期，请选择有效版本")
    if live["inquiry"] and (
        live["investigation"] not in ("待验证", "已验证") or "手工台账缺口" not in json.loads(live["causes"])
    ):
        raise ValueError("关联的台账缺口已变化，请先到差异调查重新复核")
    if day and day != live["day"]:
        raise ValueError("台账材料与此次检查的数据日期不一致")
    if source.get("header", 1) != 1 or source.get("delimiter", ",") != "," or source.get("sheet"):
        raise ValueError("请保留台账发布材料的首行表头和逗号分隔符")


def row_info(row):
    metadata = json.loads(row["meta"])
    metadata.pop("xmlTree", None)
    return {k: row[k] for k in ("id", "name", "size", "created", "sha")} | metadata


def get(db, project, key):
    row = db.execute(
        "SELECT * FROM materials WHERE project=? AND id=?", (project, checked(key, 40))
    ).fetchone()
    if not row:
        raise ValueError("当前项目中找不到该材料，请重新选择文件")
    return row_info(row)


def list_files(service, project):
    with service.db() as db:
        _require_project(db, project)
        rows = db.execute(
            """SELECT m.id,m.name,m.sha,m.size,m.created,json_remove(m.meta,'$.xmlTree') AS meta, (SELECT count(*) FROM material_uses WHERE material=m.id) AS uses
               FROM materials m WHERE project=? ORDER BY created DESC,rowid DESC""",
            (project,),
        )
        return [row_info(r) | dict(uses=r["uses"]) for r in rows]


def drop(service, project, key):
    with service.db() as db:
        db.execute("BEGIN IMMEDIATE")
        doc = get(db, project, key)
        if db.execute("SELECT 1 FROM material_uses WHERE material=?", (key,)).fetchone():
            raise ValueError("材料已用于项目处理，请保留原始证据")
        db.execute("DELETE FROM materials WHERE id=?", (key,))
        if not db.execute(
            "SELECT 1 FROM materials WHERE project=? AND sha=?", (project, doc["sha"])
        ).fetchone():
            _path(service, project, doc).unlink(missing_ok=True)
    return dict(ok=True)


def _path(service, project, doc):
    return service.root / project / "inputs" / doc["sha"]


def _excel(path):
    book = mapping_excel.read_workbook("material.xlsx", base64.b64encode(path.read_bytes()).decode())
    if mapping_excel._WARNING_FORMULAS in book["warnings"]:
        raise ValueError("工作簿含公式。请复制为值后再上传，以免使用过期计算结果")
    return book


def _detect(path, name):
    if name.lower().endswith(".xml"):
        from . import wire_tree

        return wire_tree.detect(path)
    if name.lower().endswith(".xlsx"):
        book = _excel(path)
        sheets = [
            dict(name=s["name"], header=s.get("headerRow", 1), rows=len(s["rows"]))
            for s in book["sheets"]
            if not s.get("hidden") and s["rows"]
        ]
        if not sheets:
            raise ValueError("请选择有可见数据的工作簿")
        return dict(format="xlsx", sheets=sheets, warnings=book["warnings"], encoding="", delimiter="")
    with path.open("rb") as stream:
        first = stream.read(4)
        encoding = "utf-16" if first.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
        if not encoding.startswith("utf-16") and (
            first.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")) or b"\x00" in first
        ):
            raise ValueError("请使用真实的 CSV、TSV 或 XLSX 文件")
        stream.seek(0)
        for choice in dict.fromkeys([encoding, "gb18030"]):
            try:
                decoder = codecs.getincrementaldecoder(choice)()
                while part := stream.read(MIB):
                    if _BAD.search(decoder.decode(part)):
                        raise ValueError("文本表格包含控制字符，请检查文件格式")
                decoder.decode(b"", final=True)
                encoding = choice
                break
            except UnicodeError:
                stream.seek(0)
        else:
            raise ValueError("无法识别文本编码，请使用 UTF-8 或 GB18030")
    with path.open("r", encoding=encoding, newline="") as source:
        sample = source.read(16384).strip()
    if not sample:
        raise ValueError("表格内容为空")
    if name.lower().endswith(".tsv"):
        sep = "\t"
    else:
        try:
            sep = csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
        except csv.Error:
            sep = max(DELIMITERS, key=lambda x: sum(x in line for line in sample.splitlines()[:12]))
    return dict(format="csv", encoding=encoding, delimiter=sep, warnings=[], sheets=[])


def store(service, project, name, size, stream):
    project = checked(project, 50)
    name = checked(name, 180)
    if not re.fullmatch(r"[^\x00-\x1f/\\]+\.(?:csv|tsv|txt|dat|xlsx|xml)", name, re.I):
        raise ValueError("支持 CSV、TSV、TXT、DAT、XML 和 XLSX，文件名不可包含路径")
    max_size = 16 * MIB if name.lower().endswith(".xlsx") else MAX_INPUT
    if not 0 < size <= max_size:
        raise ValueError(f"请选择非空文件，当前格式单份上限为 {max_size // MIB} MB")
    with service.db() as db:
        _require_project(db, checked(project, 50))
    folder = service.root / project / "inputs"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest, remaining = hashlib.sha256(), size
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".receiving-")
    from pathlib import Path

    path = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as output:
            while remaining:
                chunk = stream.read(min(MIB, remaining))
                if not chunk:
                    raise ValueError("文件传输不完整，请重新选择")
                digest.update(chunk)
                output.write(chunk)
                remaining -= len(chunk)
            output.flush()
            os.fsync(output.fileno())
        sha = digest.hexdigest()
        meta = _detect(path, name)
        with service.db() as db:
            db.execute("BEGIN IMMEDIATE")
            key = uuid4().hex
            db.execute(
                "INSERT OR IGNORE INTO materials VALUES(?,?,?,?,?,?,?)",
                (key, project, name, sha, size, int(time.time()), json.dumps(meta, ensure_ascii=False)),
            )
            saved = db.execute(
                "SELECT * FROM materials WHERE project=? AND sha=? AND name=?", (project, sha, name)
            ).fetchone()
            # Identical content is safe to re-upload, including after a local file was lost.
            os.replace(path, folder / sha)
            return row_info(saved)
    finally:
        path.unlink(missing_ok=True)


def select(doc, item):
    if doc["format"] == "xml":
        raise ValueError("XML 请从交付批次的报文比对选择记录路径，不能作为表格读取")
    if not isinstance(item, dict):
        raise ValueError("请指定材料和表头")
    header = item.get("header", 1)
    if type(header) is not int or not 1 <= header <= 100:
        raise ValueError("表头行范围为 1 至 100")
    sheet = checked(item.get("sheet", ""), 64)
    delimiter = item.get("delimiter", doc["delimiter"])
    if doc["format"] == "xlsx":
        if sheet not in [s["name"] for s in doc["sheets"]]:
            raise ValueError("请重新选择可见的 Excel 工作表")
        delimiter = ""
    elif delimiter not in DELIMITERS or sheet:
        raise ValueError("文本表格的分隔符或工作表参数有误")
    return dict(id=doc["id"], header=header, sheet=sheet, delimiter=delimiter)


def verify(service, project, doc):
    path = _path(service, project, doc)
    if path.is_file() and path.stat().st_size == doc["size"]:
        with path.open("rb") as f:
            digest = hashlib.sha256()
            while chunk := f.read(MIB):
                digest.update(chunk)
            if digest.hexdigest() == doc["sha"]:
                return path
    raise ValueError("材料缺失或校验值已变化，请重新上传相同文件")


def _csv_records(f, delimiter):
    reader = csv.reader(f, delimiter=delimiter, strict=True)
    try:
        while True:
            first = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                return
            yield first, values
    except csv.Error:
        raise ValueError(f"第 {reader.line_num} 行引号格式错误或单元格过长") from None


def _normalize(headers, items, excel):
    count = 0
    for line, values in items:
        if not any(v.strip() for v in values):
            continue
        count += 1
        if count > MAX_RECORDS:
            raise ValueError(f"单表上限为 {MAX_RECORDS} 条，请按机构或日期拆分后分别核对")
        if excel and len(values) > len(headers) and not any(values[len(headers) :]):
            values = values[: len(headers)]
        if len(values) != len(headers):
            raise ValueError(f"第 {line} 行有 {len(values)} 列，表头有 {len(headers)} 列。请核对分隔符和空列")
        if any(len(v) > 32767 for v in values):
            raise ValueError(f"第 {line} 行单元格超过 32767 字，请缩短或移除无关字段")
        yield line, values
    if not count:
        raise ValueError("表头之后没有有效数据，不能作为核对依据")


@contextmanager
def table(service, project, doc, selection, *, cache=None):
    spec = select(doc, selection)
    path = verify(service, project, doc)
    excel = doc["format"] == "xlsx"
    with path.open("rb") as handle:
        if excel:
            if cache is None:
                book = _excel(path)
            else:
                # Reuse the verified workbook only within one multi-sheet request.
                if cache.get("sha") != doc["sha"]:
                    cache.clear()
                    cache.update(sha=doc["sha"], book=_excel(path))
                book = cache["book"]
            rows = next(s for s in book["sheets"] if s["name"] == spec["sheet"])["rows"]
            iterator = enumerate(rows, 1)
        else:
            reader = io.TextIOWrapper(handle, encoding=doc["encoding"], newline="")
            iterator = _csv_records(reader, spec["delimiter"])
        row = next(islice(iterator, spec["header"] - 1, None), None)
        if not row:
            raise ValueError("指定的表头行不存在")
        headers = [v.strip() for v in row[1]]
        if excel:
            while headers and not headers[-1]:
                headers.pop()
        limit = volume_limits.material_cols()
        if not 2 <= len(headers) <= limit or any(
            not h or len(h) > 128 or "\n" in h or "\r" in h for h in headers
        ):
            raise ValueError(f"请指定含 2 至 {limit} 个非空列名的表头行，单列名不超过 128 字")
        if len({v.casefold() for v in headers}) != len(headers):
            raise ValueError("表头包含重名列，请调整列名后重试")
        yield headers, _normalize(headers, iterator, excel)


def preview(service, project, selection):
    if not isinstance(selection, dict):
        raise ValueError("请指定材料")
    with service.db() as db:
        doc = get(db, project, selection.get("id"))
    spec = select(doc, selection)
    with table(service, project, doc, spec) as (headers, data):
        cells = [dict(line=i, values=[v[:120] for v in values]) for i, values in islice(data, 5)]
    return dict(headers=headers, rows=cells, source=spec)
