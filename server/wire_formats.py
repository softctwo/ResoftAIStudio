"""Streaming, physical-line preserving readers for structured reporting files."""

from __future__ import annotations
from contextlib import contextmanager
import io
from itertools import islice
from . import materials, wire_fixed, wire_xml
from .workbench import checked

LIMIT = 512
MAX_VALUE = 2048
MAX_ROW = 65536


def names(raw):
    if not isinstance(raw, list) or not 2 <= len(raw) <= LIMIT or not all(isinstance(v, str) for v in raw):
        raise ValueError("报文每行需 2 至 512 列，请核对分隔符与字段清单")
    header = [c.strip() for c in raw]
    if any(not c or len(c) > 128 or not c.isprintable() for c in header):
        raise ValueError("报文字段名不能为空、包含控制字符或超过 128 字")
    if len({c.casefold() for c in header}) != len(header):
        raise ValueError("报文列名重复，请使用唯一物理列名")
    return header


def layout(doc, raw):
    if not isinstance(raw, dict):
        raise ValueError("请指定报文结构")
    method = raw.get("method", "table")
    if method == "fixed":
        return wire_fixed.layout(doc, raw, materials.select(doc, raw | dict(delimiter=doc["delimiter"])))
    if method not in ("table", "plain"):
        raise ValueError("未知的报文解析方式")
    plain = method == "plain"
    if plain and doc["format"] == "xlsx":
        raise ValueError("Excel 请使用表格方式")
    sep = raw.get("sep", doc["delimiter"])
    if plain and (
        not isinstance(sep, str)
        or not 1 <= len(sep) <= 12
        or not (sep == "\t" or sep.strip() and sep.isprintable())
    ):
        raise ValueError("分隔符请填 1 至 12 个可见字符或制表符")
    options = materials.select(doc, raw | ({"delimiter": doc["delimiter"]} if plain else {}))
    custom = raw.get("names", [])
    if not isinstance(custom, list):
        raise ValueError("无表头模式需要按列序提供字段清单")
    skip = checked(raw.get("skipTrailer", ""), 16) if raw.get("skipTrailer") else ""
    bound = dict(
        method=method,
        names=names(custom) if custom else [],
        sep=sep if plain else "",
        terminated=plain and raw.get("terminated") is True,
        skipTrailer=skip,
    )
    if raw.get("formatPack"):
        bound["formatPack"] = checked(raw.get("formatPack"), 40)
    return options | bound


def _plain(reader, spec):
    sep = spec["sep"]
    for i, line in enumerate(reader, 1):
        raw = line.rstrip("\r\n")
        if len(raw) > MAX_ROW:
            raise ValueError(f"报文第 {i} 行超过 {MAX_ROW} 字")
        if i < spec["header"] or not raw:
            yield i, []
            continue
        if spec["terminated"]:
            if not raw.endswith(sep):
                raise ValueError(f"报文第 {i} 行缺少约定的行尾分隔符")
            raw = raw[: -len(sep)]
        yield i, raw.split(sep, LIMIT)


def _without_trailer(iterator, mark):
    prev = None
    held_empty = []
    for item in iterator:
        _line, row = item
        if not row:
            if prev is None:
                yield item
            else:
                held_empty.append(item)
            continue
        if prev is not None:
            yield prev
            yield from held_empty
            held_empty = []
        prev = item
    if prev is None:
        yield from held_empty
        return
    _line, row = prev
    if not (row and str(row[0]).startswith(mark)):
        yield prev
    yield from held_empty


def checked_rows(iterator, header, excel):
    total = 0
    for line, row in iterator:
        if not row or excel and not any(row):
            continue
        total += 1
        if total > materials.MAX_RECORDS:
            raise ValueError(f"每份报文最多 {materials.MAX_RECORDS} 条，请按范围拆分")
        if excel and len(row) > len(header) and not any(row[len(header) :]):
            row = row[: len(header)]
        if len(row) != len(header):
            raise ValueError(
                f"报文第 {line} 行有 {len(row)} 列，约定 {len(header)} 列。检查尾分隔符、空值和分隔方式"
            )
        if any(len(v) > MAX_VALUE for v in row) or sum(map(len, row)) > MAX_ROW:
            raise ValueError(f"报文第 {line} 行超过字段 {MAX_VALUE} 字或整行 {MAX_ROW} 字限制")
        yield line, row
    if not total:
        raise ValueError("报文没有数据记录，请核对是否误将第一笔当作表头")


@contextmanager
def table(service, project, doc, spec, *, date="", profile=None, index=None):
    path = materials.verify(service, project, doc)
    excel = doc["format"] == "xlsx"
    with path.open("rb") as fp:
        if spec["method"] == "xml":
            if doc["format"] != "xml" or spec["encoding"] != doc["encoding"]:
                raise ValueError("实际材料与 XML 编码约定不符")
            header = spec["names"]
            yield header, checked_rows(wire_xml.rows(fp, spec, date, profile, index=index), header, False)
            return
        if spec["method"] == "fixed":
            header = spec["names"]
            yield header, checked_rows(wire_fixed.rows(fp, spec, date, profile), header, False)
            return
        if excel:
            sheet = next(s for s in materials._excel(path)["sheets"] if s["name"] == spec["sheet"])
            iterator = enumerate(sheet["rows"], 1)
        else:
            reader = io.TextIOWrapper(fp, encoding=doc["encoding"], newline="")
            iterator = (
                _plain(reader, spec)
                if spec["method"] == "plain"
                else materials._csv_records(reader, spec["delimiter"])
            )
        iterator = islice(iterator, spec["header"] - 1, None)
        if spec["names"]:
            header = spec["names"]
        else:
            row = next(iterator, None)
            if not row:
                raise ValueError("报文起始记录不存在")
            header = row[1]
            if excel:
                while header and not header[-1]:
                    header.pop()
            header = names(header)
        if spec.get("skipTrailer") and not excel:
            iterator = _without_trailer(iterator, spec["skipTrailer"])
        yield header, checked_rows(iterator, header, excel)


def peek(service, project, doc, source, *, date=""):
    if doc["format"] == "xml" or isinstance(source, dict) and source.get("method") == "xml":
        spec = wire_xml.layout(service, project, doc, source)
    else:
        spec = layout(doc, source)
    with table(service, project, doc, spec, date=date) as (header, records):
        sample = [dict(line=i, values=[s[:240] for s in row]) for i, row in islice(records, 4)]
    return dict(source=spec, headers=header, sha=doc["sha"], sample=sample)


def inspect(service, project, body):
    source = body.get("source")
    if not isinstance(source, dict):
        raise ValueError("请指定材料")
    with service.db() as db:
        doc = materials.get(db, project, checked(source.get("id"), 40))
    return peek(service, project, doc, source)
