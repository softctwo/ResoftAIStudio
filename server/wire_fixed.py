"""Strict fixed-width line contracts for local reporting evidence.

Byte offsets refer to original file bytes, excluding the BOM and CRLF/LF. Character offsets count
Unicode code points. Padding removal is opt-in, ASCII space only, before the normal wire comparison.
"""

from __future__ import annotations

import codecs
import io
import re
from . import materials

UNIT = {"bytes": "字节", "chars": "字符"}
PADS = {"keep": "原样", "left": "去左侧空格", "right": "去右侧空格"}
BOUND = 65536
DIGITS = re.compile(r"[0-9]+", re.ASCII)


def integer(value, limit, label, zero=False):
    start = 0 if zero else 1
    if type(value) is not int or not start <= value <= limit:
        raise ValueError(f"{label}应为 {start} 至 {limit} 的整数")
    return value


def control(obj, label, unit):
    if not isinstance(obj, dict):
        raise ValueError("请填写" + label + "的控制记录约定")
    prefix = obj.get("prefix")
    if (
        not isinstance(prefix, str)
        or not 1 <= len(prefix) <= 32
        or not prefix.isascii()
        or not prefix.isprintable()
        or not prefix.strip()
    ):
        raise ValueError(label + "标记应为 1 至 32 个可见 ASCII 字符")
    start = integer(obj.get("start"), BOUND, label + "笔数起始位")
    width = integer(obj.get("width"), 18, label + "笔数宽度")
    day = integer(obj.get("day", 0), BOUND - 7, label + "报告日起始位", True)
    if (
        start <= len(prefix)
        or start + width - 1 > BOUND
        or (day and (day <= len(prefix) or start < day + 8 and day < start + width))
    ):
        raise ValueError(f"{label}的标记、笔数和报告日位置重叠或越界，按{UNIT[unit]}指定")
    return dict(prefix=prefix, start=start, width=width, day=day)


def layout(doc, raw, source):
    from .wire_formats import names

    if doc["format"] != "csv":
        raise ValueError("定长报文仅适用于文本材料")
    obj = raw.get("fixed")
    if not isinstance(obj, dict) or not isinstance(obj.get("fields"), list):
        raise ValueError("请提供定长字段清单")
    cols = obj["fields"]
    if not 2 <= len(cols) <= 512 or any(not isinstance(c, dict) for c in cols):
        raise ValueError("定长报文需要 2 至 512 个有序字段")
    head = names([c.get("name") for c in cols])
    unit = obj.get("unit")
    if unit not in ("bytes", "chars"):
        raise ValueError("请按字节或字符指定宽度")
    encoding = obj.get("encoding", "auto")
    if encoding == "auto":
        encoding = doc["encoding"].replace("utf-8-sig", "utf-8")
    if encoding not in ("utf-8", "gb18030", "utf-16"):
        raise ValueError("不支持的定长报文编码")
    if (doc["encoding"] == "utf-16") != (encoding == "utf-16") or encoding == "utf-16" and unit == "bytes":
        raise ValueError("UTF-16 文件须带字节序标记，且仅支持字符宽度")
    fields = []
    offset = 0
    for f, name in zip(cols, head, strict=True):
        width = integer(f.get("width"), 8192 if unit == "bytes" else 2048, name + " 宽度")
        pad = f.get("pad", "keep")
        if pad not in ("keep", "left", "right"):
            raise ValueError(name + " 填充方向无效，请用原样或单侧空格")
        fields.append(dict(name=name, width=width, pad=pad, start=offset + 1, end=offset + width))
        offset += width
    if offset > BOUND:
        raise ValueError(f"每笔合计宽度不能超过 {BOUND} {UNIT[unit]}")
    fixed = dict(unit=unit, encoding=encoding, fields=fields, total=offset)
    for k, label in (("head", "文件头"), ("tail", "文件尾")):
        if obj.get(k) is not None:
            if k == "head" and source["header"] < 2:
                raise ValueError("文件头占第一行，请将首笔数据起始行设为 2 或更大")
            fixed[k] = control(obj[k], label, unit)
    return source | dict(method="fixed", names=head, fixed=fixed, sep="", terminated=False)


def lines(fp, fixed):
    unit = fixed["unit"]
    enc = fixed["encoding"]
    pre = fp.read(3)
    if pre == codecs.BOM_UTF8 and enc != "utf-8":
        raise ValueError("文件带 UTF-8 标记，请核实编码")
    if pre != codecs.BOM_UTF8:
        fp.seek(0)
    if enc == "utf-16" and not pre.startswith((codecs.BOM_UTF16_BE, codecs.BOM_UTF16_LE)):
        raise ValueError("UTF-16 文件缺少字节序标记")
    if unit == "chars":
        with io.TextIOWrapper(fp, encoding=enc, newline="\n") as text:
            yield from read_lines(text, unit, enc)
    else:
        yield from read_lines(fp, unit, enc)


def read_lines(fp, unit, enc):
    lb, cr = (b"\n", b"\r") if unit == "bytes" else ("\n", "\r")
    number = 1
    while True:
        try:
            line = fp.readline(BOUND + 3)
        except UnicodeError:
            raise ValueError(f"定长报文第 {number} 行附近编码与 {enc} 不匹配") from None
        if not line:
            break
        if line.endswith(lb):
            line = line[:-1]
            if line.endswith(cr):
                line = line[:-1]
        if cr in line:
            raise ValueError(f"定长报文第 {number} 行中含回车，请使用 LF 或 CRLF 换行")
        if len(line) > BOUND:
            raise ValueError(f"定长报文第 {number} 行宽度超出 {BOUND} {UNIT[unit]}")
        yield number, line
        number += 1


def decoded(raw, enc, line, desc):
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode(enc)
    except UnicodeError:
        raise ValueError(
            f"定长报文第 {line} 行 {desc} 无法完整解码，请核实 {enc} 编码或多字节字符边界"
        ) from None


def check(raw, number, fixed, k, date):
    label = "文件头" if k == "head" else "文件尾"
    r = fixed[k]
    prefix = r["prefix"]

    def piece(start, width, desc):
        value = raw[start - 1 : start + width - 1]
        if len(value) != width:
            raise ValueError(f"第 {number} 行{label}的{desc}超出记录宽度")
        return decoded(value, fixed["encoding"], number, label + desc)

    if piece(1, len(prefix), "标记") != prefix:
        raise ValueError(f"第 {number} 行缺少约定的{label}标记")
    count = piece(r["start"], r["width"], "声明笔数")
    if not DIGITS.fullmatch(count):
        raise ValueError(f"第 {number} 行{label}的声明笔数必须为数字")
    day = ""
    if r["day"]:
        from .wire_engine import calendar

        day = calendar(piece(r["day"], 8, "报告日"))
        if not day or date and day != date:
            raise ValueError(f"第 {number} 行{label}的报告日无效或与批次不符")
    return dict(line=number, kind=k, rows=int(count), date=day)


def split(raw, n, fixed, padded=None, details=False):
    required = fixed["total"]
    if len(raw) != required:
        unit = UNIT[fixed["unit"]]
        raise ValueError(
            f"定长报文第 {n} 行实际 {len(raw)} {unit}，约定 {required} {unit}，请核实宽度和行尾空格"
        )
    result = []
    enc = fixed["encoding"]
    for i, f in enumerate(fixed["fields"]):
        piece = raw[f["start"] - 1 : f["end"]]
        if isinstance(piece, bytes):
            try:
                original = piece.decode(enc)
            except UnicodeError:
                desc = f"{f['name']}（第 {f['start']}–{f['end']} 字节）"
                raise ValueError(
                    f"定长报文第 {n} 行 {desc} 无法完整解码，请核实 {enc} 编码或多字节字符边界"
                ) from None
        else:
            original = piece
        pad = f["pad"]
        value = (
            original.lstrip(" ") if pad == "left" else original.rstrip(" ") if pad == "right" else original
        )
        if len(original) > 2048 or materials._BAD.search(original):
            raise ValueError(f"定长报文第 {n} 行 {f['name']} 原字段超过 2048 字或含控制字符")
        if padded is not None and value != original:
            padded[i] += 1
        result.append(f | dict(raw=original, value=value) if details else value)
    return result


def rows(fp, spec, date, profile):
    fixed = spec["fixed"]
    padded = [0] * len(fixed["fields"])
    controls = []
    seen = 0
    source = lines(fp, fixed)
    for i in range(1, spec["header"]):
        item = next(source, None)
        if item is None:
            raise ValueError("文件在首笔定长数据前已结束")
        if i == 1 and "head" in fixed:
            controls.append(check(item[1], i, fixed, "head", date))
    last = None
    tail = "tail" in fixed
    for number, line in source:
        if tail:
            previous, last = last, (number, line)
            if previous is None:
                continue
            number, line = previous
        seen += 1
        yield number, split(line, number, fixed, padded)
    if tail:
        if last is None:
            raise ValueError("缺少文件尾控制记录")
        controls.append(check(last[1], last[0], fixed, "tail", date))
    for c in controls:
        if c["rows"] != seen:
            label = "文件头" if c["kind"] == "head" else "文件尾"
            raise ValueError(f"第 {c['line']} 行{label}声明 {c['rows']} 笔，实际明细 {seen} 笔")
    if len({c["date"] for c in controls if c["date"]}) > 1:
        raise ValueError("文件头、文件尾报告日不一致")
    if profile is not None:
        profile.update(padded=padded, controls=controls, rows=seen)


def inspect_line(service, project, db, cfg, body):
    side = body.get("side")
    if side not in ("left", "right") or cfg[side].get("method") != "fixed":
        raise ValueError("请选择当前批次的定长报文")
    number = integer(body.get("line"), materials.MAX_RECORDS + 100, "原始行号")
    spec = cfg[side]
    with service.db() as state:
        doc = materials.get(state, project, spec["id"])
    if cfg["wire"]["docs"][side] != doc["sha"]:
        raise ValueError("定长报文摘要与批次不符")
    if not db.execute("SELECT 1 FROM raw WHERE side=? AND line=?", (int(side == "right"), number)).fetchone():
        raise ValueError("所选行不在本批明细中")
    from itertools import islice

    path = materials.verify(service, project, doc)
    fixed = spec["fixed"]
    with path.open("rb") as fp:
        result = next(islice(lines(fp, fixed), number - 1, None), None)
        if result is None:
            raise ValueError("未定位到定长报文原始行")
        fields = split(result[1], number, fixed, details=True)
    return dict(sha=doc["sha"], line=number, unit=fixed["unit"], encoding=fixed["encoding"], fields=fields)


def export(cfg, profiles, archive, sheets):
    from .handover import _sheet

    header = [
        "来源",
        "编码",
        "单位",
        "首笔行",
        "每笔总宽",
        "字段",
        "起始位",
        "结束位",
        "宽度",
        "填充约定",
        "去空格笔数",
    ]
    rows = []
    head = [
        "来源",
        "控制记录",
        "行号",
        "标记",
        "声明笔数起始位",
        "宽度",
        "声明笔数",
        "实际明细",
        "日期起始位",
        "报告日",
        "原件摘要",
    ]
    records = []
    for side, profile in profiles.items():
        label = "本次" if side == "left" else "基准"
        spec = cfg[side]
        fixed = spec["fixed"]
        for f, count in zip(fixed["fields"], profile["padded"], strict=True):
            rows.append(
                [
                    label,
                    fixed["encoding"],
                    UNIT[fixed["unit"]],
                    spec["header"],
                    fixed["total"],
                    f["name"],
                    f["start"],
                    f["end"],
                    f["width"],
                    PADS[f["pad"]],
                    count,
                ]
            )
        for c in profile["controls"]:
            kind = c["kind"]
            what = "文件头" if kind == "head" else "文件尾"
            piece = fixed[kind]
            records.append(
                [
                    label,
                    what,
                    c["line"],
                    piece["prefix"],
                    piece["start"],
                    piece["width"],
                    c["rows"],
                    profile["rows"],
                    piece["day"] or "",
                    c["date"],
                    cfg["wire"]["docs"][side],
                ]
            )
        if not profile["controls"]:
            records.append(
                [label, "未设置", "", "", "", "", "", profile["rows"], "", "", cfg["wire"]["docs"][side]]
            )
    for title, cols, items, widths in [
        ("定长布局", header, rows, [10, 14, 11, 11, 12, 28, 12, 12, 12, 18, 16]),
        ("定长笔数核实", head, records, [10, 15, 11, 16, 18, 10, 14, 14, 14, 18, 72]),
    ]:
        sheets.append(_sheet(title, cols, items, widths))
        archive.csv("底稿/" + title + ".csv", cols, items)


def originals(service, project, db, item, side):
    """Merge ordered field locations with the immutable input in a single bounded pass."""
    import json

    cfg = item["config"]
    spec = cfg[side]
    fixed = spec["fixed"]
    doc = item["docs"][side]
    path = materials.verify(service, project, doc)
    if doc["sha"] != cfg["wire"]["docs"][side]:
        raise ValueError("定长报文原件已变化，请核查批次来源")
    positions = {f["name"]: i for i, f in enumerate(fixed["fields"])}
    marks = "SELECT line,col FROM wire_marks"
    if side == "right":
        marks = """SELECT t.rl,m.col FROM wire_marks m JOIN raw l ON l.side=0 AND l.line=m.line
                          JOIN results t ON l.k=t.k"""
    marked = db.execute(
        marks + " UNION SELECT line,col FROM wire_invalid WHERE side=? ORDER BY 1,2", (int(side == "right"),)
    )
    label = "本次" if side == "left" else "基准"
    with path.open("rb") as fp:
        it = lines(fp, fixed)
        n = 0
        values = []
        for line, index in marked:
            if line != n:
                for n, raw in it:
                    if n >= line:
                        break
                if n != line:
                    raise ValueError("无法定位定长报文原件中的差异字段")
                values = split(raw, line, fixed, details=True)
            field = cfg["wire"]["columns"][index][side]
            cell = values[positions[field]]
            yield [
                label,
                line,
                field,
                UNIT[fixed["unit"]],
                cell["start"],
                cell["end"],
                PADS[cell["pad"]],
                json.dumps(cell["raw"], ensure_ascii=False),
                json.dumps(cell["value"], ensure_ascii=False),
            ]
