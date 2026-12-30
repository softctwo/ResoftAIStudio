"""Run rules against a single original reporting file without creating a comparison or a baseline."""

from __future__ import annotations

from datetime import date
from itertools import islice

from . import materials, wire_formats, wire_fixed, wire_locations, wire_spec, wire_validate
from .standard_spec import digest
from .workbench import checked


def read(service, project, raw, preview=False):
    if not isinstance(raw, dict) or "wire" in raw or not isinstance(raw.get("single"), dict):
        raise ValueError("请提供一份独立送测的报文和报告日")
    day = checked(raw["single"].get("date"), 10)
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError as exc:
        raise ValueError("请填写有效的报告日，格式 YYYY-MM-DD") from exc
    with service.db() as db:
        doc = materials.get(db, project, raw.get("id"))
        demo = materials.is_exercise(db, project, doc["sha"])
    if raw.get("method") not in ("plain", "table", "fixed", "xml"):
        raise ValueError("请选择单份报文的解析方式")
    raw = _bind_format_pack(service, project, doc, raw)
    peek = wire_formats.peek(service, project, doc, raw, date=day)
    spec, headers = peek["source"], peek["headers"]
    source = spec | dict(single=dict(date=day))
    enc = spec.get("fixed", {}).get("encoding") or doc["encoding"]
    contract = digest([day, enc, doc["format"], headers, {k: v for k, v in spec.items() if k != "id"}])
    info = dict(
        date=day,
        method=spec["method"],
        encoding=enc,
        record=spec.get("xml", {}).get("record", ""),
        contract=contract,
    )
    if preview:
        return dict(
            doc=doc, single=info, demo=demo, sample=dict(headers=headers, rows=peek["sample"], source=source)
        )
    return dict(source=source, headers=headers, sha=doc["sha"], name=doc["name"], single=info, demo=demo)


def _bind_format_pack(service, project, doc, raw):
    pack_id = checked(raw.get("formatPack") or "", 40)
    if not pack_id:
        return raw
    pack = wire_spec.load(pack_id)
    path = materials.verify(service, project, doc)
    checked_fmt = wire_validate.validate(
        service, project, pack, path.read_bytes(), doc["name"], {"checkName": False}
    )
    if not checked_fmt["ok"]:
        detail = "；".join(item["message"] for item in checked_fmt["issues"] if item.get("level") == "阻断")
        raise ValueError("格式校验未通过，已阻断。" + detail)
    bound = dict(raw, formatPack=pack_id)
    mark = pack["structure"]["control"]["trailerMark"]
    if mark and raw.get("method") in ("plain", "table"):
        bound["skipTrailer"] = mark
    return bound


def counted(rows, stats):
    n = 0
    for n, record in enumerate(rows, 1):
        yield record
    if stats is not None:
        stats["rows"] = n


class Locations:
    """Attach physical XML coordinates to the very same database transaction as the checks."""

    def bind(self, db):
        self.writer = wire_locations.Writer(db, 0)

    def add(self, number, start, col, end, fields):
        # Values live in the in-scope records table. Do not duplicate excluded business data.
        self.writer.add(number, start, col, end, [(line, column, "") for line, column, _ in fields])

    def flush(self):
        self.writer.flush()


def original(service, project, db, schema, cfg, line, values):
    """Only locate a record that was actually returned by a checked in-scope evidence query."""
    if "single" not in cfg:
        return {}
    spec = cfg["source"]
    method = spec["method"]
    if method not in ("fixed", "xml"):
        return {}
    with service.db() as state:
        doc = materials.get(state, project, spec["id"])
    if doc["sha"] != cfg["sha"]:
        raise ValueError("送测原件与测试材料摘要不同")
    path = materials.verify(service, project, doc)
    data = dict(sha=doc["sha"], method=method, encoding=cfg["single"]["encoding"])
    if method == "xml":
        item = wire_locations.Reader(db, "left", spec, schema=schema).at(line)
        for field in item["fields"]:
            field.pop("value")
        data.update(item, record=spec["xml"]["record"], namespaces=spec["xml"]["namespaces"])
    else:
        fixed = spec["fixed"]
        with path.open("rb") as fp:
            entry = next(islice(wire_fixed.lines(fp, fixed), line - 1, None), None)
            if entry is None:
                raise ValueError("未找到已检查的定长原始行")
            fields = wire_fixed.split(entry[1], line, fixed, details=True)
        if [c.pop("value") for c in fields] != values:
            raise ValueError("定长原文与送测记录不符")
        data.update(unit=fixed["unit"], fields=fields)
    return dict(original=data)


def evidence(cfg, stats):
    info = cfg["single"]
    source = cfg["source"]
    rows = [
        ("送测来源", "单份报文"),
        ("报告日", info["date"]),
        ("报文方式", info["method"]),
        ("解析编码", info["encoding"]),
        ("全文件明细笔数", stats["rows"]),
        ("解析约定 SHA-256", info["contract"]),
    ]
    if info["record"]:
        rows.append(("XML 明细路径", info["record"]))
        for name, v in stats["controls"].items():
            rows.append(("声明笔数" if name == "count" else "文件报告日", v["value"]))
    elif source["method"] == "fixed":
        rows.extend(
            [
                ("首笔行号", source["header"]),
                ("定长宽度", source["fixed"]["total"]),
                ("定长单位", source["fixed"]["unit"]),
            ]
        )
        for item in stats["controls"]:
            rows.append(
                (
                    "文件头" if item["kind"] == "head" else "文件尾",
                    f"第 {item['line']} 行 · {item['rows']} 笔 · {item['date']}",
                )
            )
    else:
        rows.append(("首笔行号" if source["names"] else "表头行号", source["header"]))
        if source["method"] == "plain":
            rows.extend(
                [("分隔串", repr(source["sep"])), ("行尾分隔串", "是" if source["terminated"] else "否")]
            )
    return rows
