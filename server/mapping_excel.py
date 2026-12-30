"""Read and publish bounded, value-only IT-Mapping workbooks.

Excel coordinates are preserved. No uploaded package members, XML, links or
formulas are reused when publishing; a new value-only XLSX is assembled.
"""

from __future__ import annotations

import base64
import binascii
import csv
import datetime as dt
import io
import math
import re
import unicodedata
import zipfile
import zlib
from decimal import Decimal, ROUND_HALF_UP
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from . import volume_limits

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_MB = 1024 * 1024
_MAX_FILE = 16 * _MB
_MAX_ROWS = 25_000
_DEFAULT_MAX_COLS = volume_limits.DEFAULT_XLSX_COLS
_ABS_MAX_COLS = volume_limits.ABS_COLS
_MAX_SHEETS, _MAX_TEXT = 200, 9_000_000
_MIN_CELLS, _MAX_CELLS = 2_000_000, 8_000_000
_SAVE_AS = (
    "请另存为未加密、不含宏的 XLSX，并核对："
    "取消打开密码；删除宏和嵌入程序；"
    "机构号、账号等前导零列改为文本；"
    "超过 15 位的长数字改为文本；"
    "取消隐藏行和隐藏列。"
)
_ACTIVE = "工作簿包含宏、脚本或嵌入程序，请另存为仅含数据的 XLSX。" + _SAVE_AS
_LEADING_ZERO = re.compile(r"^0\d+$")
_LONG_NUMBER = re.compile(r"^(?:\d{16,}|\d+(?:\.\d+)?[eE][+-]?(?:1[5-9]|[2-9]\d|\d{3,}))$")
_SAMPLE_LIMIT = 5
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_WARNING_LINKS = "已忽略外部链接和超链接，只保留单元格文字。"
_WARNING_VALUES = "导出会重建标准选项，不保留原批注、图片、自定义数据验证或条件格式。"
_WARNING_FORMULAS = "含公式。仅显示公式文本，未计算或引用外部数据。请核对后改为实际取值。"
_WARNING_FORMULA_CACHE = "公式单元格已采用缓存值，未重新计算，请核对。"
STREAM_WORKSHEETS = True
# 兼容旧测试与调用方读取的默认列上限。
_MAX_COLS = _DEFAULT_MAX_COLS


def column_limit(value=None):
    """解析可配置列上限，默认与 volume_limits 一致，可用 RESOFT_XLSX_MAX_COLS 或 REGPILOT_XLSX_MAX_COLS 覆盖。"""
    if value is None:
        return volume_limits.xlsx_cols()
    if type(value) is not int or not 1 <= value <= _ABS_MAX_COLS:
        raise ValueError("列上限须为 1 至 16384 的整数")
    return value


def _cell_limit(max_cols):
    return max(_MIN_CELLS, min(_MAX_ROWS * max_cols, _MAX_CELLS))


def _outside(max_cols):
    return f"工作表超出可处理范围，每表至多 {_MAX_ROWS} 行、{max_cols} 列"


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _label(index):
    letters = ""
    while index:
        index, char = divmod(index - 1, 26)
        letters = chr(65 + char) + letters
    return letters


def _position(ref):
    match = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})", str(ref))
    if not match:
        raise ValueError("工作表单元格坐标无效")
    column = 0
    for char in match[1].upper():
        column = column * 26 + ord(char) - 64
    return int(match[2]), column


def _merge_ranges(merges, max_cols=None):
    """校验合并区。按行使用列位图，避免重叠检查退化成逐格扫描。"""
    max_cols = column_limit(max_cols)
    if not isinstance(merges, list) or len(merges) > 25000:
        raise ValueError("工作表合并区域过多或参数无效")
    masks = {}
    for ref in merges:
        if not isinstance(ref, str) or ref.count(":") != 1:
            raise ValueError("合并区域应为 A1:B2 格式")
        first, last = ref.split(":")
        r, c = _position(first)
        end, right = _position(last)
        if end < r or right < c or (r == end and c == right):
            raise ValueError(f"合并区域 {ref} 无效")
        if end > _MAX_ROWS or right > max_cols:
            raise ValueError(_outside(max_cols))
        mask = ((1 << (right - c + 1)) - 1) << c
        for row in range(r, end + 1):
            if masks.get(row, 0) & mask:
                raise ValueError(f"合并区域 {ref} 与其他区域重叠")
            masks[row] = masks.get(row, 0) | mask
        yield r, c, end, right


def _name(name, used):
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 31
        or re.search(r"[\\/*?:\[\]\t\r\n]", name)
        or _BAD_CHARS.search(name)
        or name.startswith("'")
        or name.endswith("'")
    ):
        raise ValueError("工作表名称须为 1 到 31 个有效字符")
    key = name.casefold()
    if key in used:
        raise ValueError(f"工作表名称重复：{name}")
    used.add(key)
    return name


class _Limits:
    def __init__(self, max_cols=None):
        self.max_cols = column_limit(max_cols)
        self.max_cells = _cell_limit(self.max_cols)
        self.cells = self.chars = 0

    def table(self, height, width):
        if height > _MAX_ROWS or width > self.max_cols:
            raise ValueError(_outside(self.max_cols))
        self.cells += height * width
        if self.cells > self.max_cells:
            raise ValueError("工作簿过大，请将工作表拆分到多个文件")

    def cell(self, value):
        if not isinstance(value, str) or _BAD_CHARS.search(value) or len(value) > 32767:
            raise ValueError("单元格须为不超过 32767 个字符的有效文本")
        self.chars += len(value)
        if self.chars > _MAX_TEXT:
            raise ValueError("工作簿文字超出 900 万字上限，请拆分文件")
        return value


class _Tree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.count = 0

    def start_ns(self, prefix, uri):
        if len(uri) > 512:
            raise ValueError("工作簿 XML 命名空间过长")

    def doctype(self, *args):
        raise ValueError("工作簿不允许使用 XML 实体或 DTD")

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 64 or self.count > 50_000_000 or len(attrs) > 128:
            raise ValueError("工作簿 XML 层级或节点过多，请拆分工作表")
        if tag.rsplit("}", 1)[-1].lower() in {"script", "oleobject", "control", "object"}:
            raise ValueError(_ACTIVE)
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(archive, name):
    info = archive.getinfo(name)
    with archive.open(info) as part:
        raw = part.read(info.file_size + 1)
    if len(raw) != info.file_size:
        raise ValueError("工作簿部件长度与目录不匹配")
    text = raw.decode("utf-8-sig")
    if "\0" in text or re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("工作簿不允许使用 XML 实体或 DTD")
    return ET.fromstring(text, parser=ET.XMLParser(target=_Tree()))


def _directory(archive, warnings):
    entries = archive.infolist()
    if len(entries) > 1024 or sum(p.file_size for p in entries) > 48 * _MB:
        raise ValueError("工作簿解压后超过 48 MB 或部件过多，请拆分工作簿")
    names = set()
    for part in entries:
        key = part.filename.casefold()
        if part.flag_bits & 1:
            raise ValueError("无法读取加密的工作簿。" + _SAVE_AS)
        if part.file_size > 24 * _MB or part.compress_type not in (
            zipfile.ZIP_STORED,
            zipfile.ZIP_DEFLATED,
        ):
            raise ValueError("工作簿部件过大或压缩方式不支持")
        if key in names or key.startswith("/") or "\\" in key or ".." in key.split("/"):
            raise ValueError("工作簿目录无效")
        names.add(key)
        if re.search(r"vbaproject|macrosheets/|activex/|embeddings/|\.(bin|exe|js|vbs|cmd|bat|jar)$", key):
            raise ValueError(_ACTIVE)
        if "externallinks/" in key:
            warnings.add(_WARNING_LINKS)
        if re.search("comments|drawing|media/", key):
            warnings.add(_WARNING_VALUES)
    for part in _xml(archive, "[Content_Types].xml"):
        if re.search("macroenabled|vba|activex|oleobject|macrosheet", part.get("ContentType", ""), re.I):
            raise ValueError(_ACTIVE)
    rels = {}
    for entry in entries:
        if not entry.filename.endswith(".rels"):
            continue
        for rel in _xml(archive, entry.filename):
            if re.search("vbaProject|macrosheet|oleObject|activeX|/control$", rel.get("Type", ""), re.I):
                raise ValueError(_ACTIVE)
            target = rel.get("Target", "")
            if rel.get("TargetMode", "").lower() == "external" or re.match(
                r"^[a-z][\w.+-]*:|^[/\\]{2}", target, re.I
            ):
                warnings.add(_WARNING_LINKS)
                continue
            if entry.filename == "xl/_rels/workbook.xml.rels":
                ref = rel.get("Id")
                if not ref or ref in rels:
                    raise ValueError("工作表关系索引无效")
                rels[ref] = target
    return rels


def _rich(node):
    """Read only the text runs, not phonetic annotations."""
    return "".join(
        (n.text or "") if n.tag.rsplit("}", 1)[-1] == "t" else n.findtext("{*}t", "")
        for n in node
        if n.tag.rsplit("}", 1)[-1] in {"r", "t"}
    )


def _formats(archive):
    if "xl/styles.xml" not in archive.namelist():
        return []
    root = _xml(archive, "xl/styles.xml")
    custom = {fmt.get("numFmtId"): fmt.get("formatCode", "") for fmt in root.findall("{*}numFmts/{*}numFmt")}
    codes = {
        "9": "0%",
        "10": "0.00%",
        "14": "yyyy-mm-dd",
        "15": "yyyy-mm-dd",
        "16": "yyyy-mm-dd",
        "17": "yyyy-mm-dd",
        "22": "yyyy-mm-dd hh:mm:ss",
    }
    return [
        custom.get(x.get("numFmtId"), codes.get(x.get("numFmtId"), ""))
        for x in root.findall("{*}cellXfs/{*}xf")
    ]


class _Scan:
    """边读边检查部件长度、空字节和 DTD，避免把整页 XML 先拼成字符串。"""

    def __init__(self, raw, size):
        self.raw = raw
        self.size = size
        self.seen = 0
        self.tail = b""

    def read(self, n=-1):
        chunk = self.raw.read(n)
        if not chunk:
            return chunk
        self.seen += len(chunk)
        window = self.tail + chunk
        if b"\0" in chunk or re.search(br"<!DOCTYPE|<!ENTITY", window, re.I):
            raise ValueError("工作簿不允许使用 XML 实体或 DTD")
        self.tail = window[-16:]
        return chunk

    def finish(self):
        while self.read(65536):
            pass
        if self.seen != self.size:
            raise ValueError("工作簿部件长度与目录不匹配")


def _open_part(archive, name):
    info = archive.getinfo(name)
    if info.file_size > 24 * _MB:
        raise ValueError("工作簿部件过大或压缩方式不支持")
    return _Scan(archive.open(info), info.file_size)


def _pull(scan):
    """用拉取解析流式读 XML。自定义 TreeBuilder 不能配合 iterparse 事件。"""
    pull = ET.XMLPullParser(events=("start", "end"))
    depth = count = 0
    eof = False
    while not eof:
        chunk = scan.read(65536)
        if chunk:
            pull.feed(chunk)
        else:
            pull.close()
            eof = True
        for event, elem in pull.read_events():
            if event == "start":
                depth += 1
                count += 1
                if depth > 64 or count > 50_000_000 or len(elem.attrib) > 128:
                    raise ValueError("工作簿 XML 层级或节点过多，请拆分工作表")
                if _local(elem.tag).lower() in {"script", "oleobject", "control", "object"}:
                    raise ValueError(_ACTIVE)
            else:
                depth -= 1
            yield event, elem
    if scan.seen != scan.size:
        raise ValueError("工作簿部件长度与目录不匹配")


def _shared_strings(archive):
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    strings = []
    for event, elem in _pull(_open_part(archive, "xl/sharedStrings.xml")):
        if event == "end" and _local(elem.tag) == "si":
            strings.append(_rich(elem))
            elem.clear()
    return strings


def _formula_cached(cell):
    """公式单元格是否带有可读取的显示缓存。空字符串缓存也算有值。"""
    cached = cell.find("{*}v")
    inline = cell.find("{*}is")
    text_cache = cell.get("t", "n") in {"str", "inlineStr"}
    return inline is not None or not (cached is None or (not (cached.text or "") and not text_cache))


def _formula_record(cell, strings, formats, epoch1904, sheet_name, ref):
    formula = cell.find("{*}f")
    text = ("=" + formula.text) if formula is not None and formula.text else "共享公式"
    cached = _formula_cached(cell)
    value, display = "", False
    if cached:
        value, display = _formula_display(cell, strings, formats, epoch1904)
    shared = formula.get("si", "") if formula is not None and formula.get("t") == "shared" else ""
    return dict(
        sheet=sheet_name,
        cell=ref,
        formula=text,
        cached=cached,
        value=value,
        display=display,
        shared=shared,
    )


def _shift_formula(formula, origin, target):
    """把共享公式主单元格的相对引用平移到跟随单元格。无法可靠平移时返回空。"""
    if "!" in formula or "[" in formula:
        return ""
    try:
        origin_row, origin_col = _position(origin)
        target_row, target_col = _position(target)
    except ValueError:
        return ""
    row_delta, col_delta = target_row - origin_row, target_col - origin_col
    pieces, cursor = [], 0
    for match in re.finditer(r'"(?:[^"]|"")*"', formula):
        pieces.append(_shift_refs(formula[cursor : match.start()], row_delta, col_delta))
        pieces.append(match.group(0))
        cursor = match.end()
    pieces.append(_shift_refs(formula[cursor:], row_delta, col_delta))
    if any(piece is None for piece in pieces):
        return ""
    return "".join(pieces)


def _shift_refs(text, row_delta, col_delta):
    def replace(match):
        abs_col, col, abs_row, row = match.group(1), match.group(2), match.group(3), int(match.group(4))
        column = 0
        for char in col.upper():
            column = column * 26 + ord(char) - 64
        if not abs_col:
            column += col_delta
        if not abs_row:
            row += row_delta
        if column < 1 or row < 1 or column > 16384 or row > 1048576:
            raise ValueError("共享公式引用超出范围")
        return f"{abs_col}{_label(column)}{abs_row}{row}"

    try:
        return re.sub(
            r"(?<![A-Za-z0-9_])(\$?)([A-Za-z]{1,3})(\$?)([1-9][0-9]{0,6})(?![A-Za-z0-9_(])",
            replace,
            text,
        )
    except ValueError:
        return None


def _resolve_shared(formulas):
    masters = {}
    for item in formulas:
        if item.get("shared") and item["formula"] != "共享公式":
            masters[item["shared"]] = item
    for item in formulas:
        if item["formula"] != "共享公式" or not item.get("shared"):
            continue
        master = masters.get(item["shared"])
        if not master:
            item["formula"] = "共享公式 si=" + item["shared"]
            continue
        shifted = _shift_formula(master["formula"], master["cell"], item["cell"])
        item["formula"] = shifted or (
            "共享公式 si=" + item["shared"] + " 主单元格 " + master["cell"] + " " + master["formula"]
        )


def _formula_display(cell, strings, formats, epoch1904):
    """按单元格格式还原公式缓存的显示值。无法可靠还原时返回 display=False。"""
    kind = cell.get("t", "n")
    if kind in {"str", "inlineStr", "s", "b", "e"}:
        quiet = set()
        return _value(cell, strings, formats, epoch1904, quiet, True), True
    value = cell.findtext("{*}v", "")
    if kind != "n" or not value:
        return value, True
    idx = int(cell.get("s", "0"))
    fmt = formats[idx].split(";")[0] if 0 <= idx < len(formats) else ""
    shown = _render_number(value, fmt, epoch1904)
    if shown is None:
        return value, False
    return shown, True


def _render_number(value, fmt, epoch1904):
    code = fmt.strip()
    plain = code.lower()
    if not plain or plain in {"general", "0", "@"}:
        return value
    if re.fullmatch(r"0{2,64}", plain) and value.isdigit():
        return value.zfill(len(plain))
    percent = re.fullmatch(r"(0+)(?:\.(0+))?%", plain)
    if percent:
        places = len(percent.group(2) or "")
        scaled = (Decimal(value) * 100).quantize(
            Decimal("1") if places == 0 else Decimal("0." + "0" * (places - 1) + "1"),
            rounding=ROUND_HALF_UP,
        )
        return format(scaled, f".{places}f") + "%"
    fixed = re.fullmatch(r"0(?:\.(0+))?", plain)
    if fixed:
        places = len(fixed.group(1) or "")
        number = Decimal(value).quantize(
            Decimal("1") if places == 0 else Decimal("0." + "0" * (places - 1) + "1"),
            rounding=ROUND_HALF_UP,
        )
        return format(number, f".{places}f")
    if not re.search(r"[ymdhs]", plain) or re.search(r"[^ymdhs0\-/\.:\s年月日时分秒\"\\]", plain):
        return None
    if not re.fullmatch(r"\d{1,7}(?:\.\d+)?", value):
        return None
    days = float(value)
    if not epoch1904 and 60 <= days < 61:
        return None
    start = dt.datetime(1904, 1, 1) if epoch1904 else dt.datetime(1899, 12, 30 if days >= 60 else 31)
    try:
        stamp = start + dt.timedelta(days=days)
    except OverflowError:
        return None
    return _render_date(stamp, code)


def _render_date(stamp, fmt):
    tokens = (
        ("yyyy", f"{stamp.year:04d}"),
        ("yy", f"{stamp.year % 100:02d}"),
        ("mm", f"{stamp.month:02d}"),
        ("dd", f"{stamp.day:02d}"),
        ("hh", f"{stamp.hour:02d}"),
        ("ss", f"{stamp.second:02d}"),
        ("m", str(stamp.month)),
        ("d", str(stamp.day)),
        ("h", str(stamp.hour)),
        ("s", str(stamp.second)),
    )
    out, i, lower = [], 0, fmt.lower()
    while i < len(fmt):
        if fmt[i] == '"':
            end = fmt.find('"', i + 1)
            if end < 0:
                return None
            out.append(fmt[i + 1 : end])
            i = end + 1
            continue
        matched = False
        for token, text in tokens:
            if lower.startswith(token, i):
                out.append(text)
                i += len(token)
                matched = True
                break
        if matched:
            continue
        if fmt[i] in "-/.: 年月日时分秒":
            out.append(fmt[i])
            i += 1
            continue
        return None
    return "".join(out)


def _value(cell, strings, formats, epoch1904, warnings, formula_cache=False):
    formula = cell.find("{*}f")
    if formula is not None:
        warnings.add(_WARNING_FORMULAS)
        if formula_cache:
            ref = cell.get("r") or ""
            cached = cell.find("{*}v")
            inline = cell.find("{*}is")
            text_cache = cell.get("t", "n") in {"str", "inlineStr"}
            if inline is None and (cached is None or (not (cached.text or "") and not text_cache)):
                warnings.add(f"{ref} 公式单元格缺少缓存值，已留空，请用实际取值替换。".strip())
                return ""
            warnings.add(_WARNING_FORMULA_CACHE)
        elif formula.text:
            return "=" + formula.text
        else:
            warnings.add("共享公式或数组公式缺少独立表达式，已标记对应单元格，请用实际取值替换。")
            return "=【共享公式待确认】"
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        inline = cell.find("{*}is")
        return _rich(inline) if inline is not None else ""
    value = cell.findtext("{*}v", "")
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,7}", value) or int(value) >= len(strings):
            raise ValueError("工作簿共享字符串索引无效")
        return strings[int(value)]
    if kind == "b":
        return "TRUE" if value in {"1", "true"} else "FALSE"
    if kind == "e":
        warnings.add("工作簿含错误值，已保留原始错误标记，请检查。")
    if kind != "n" or not value:
        return value
    idx = int(cell.get("s", "0"))
    fmt = formats[idx].split(";")[0].lower() if 0 <= idx < len(formats) else ""
    if re.fullmatch(r"0{2,64}", fmt) and value.isdigit():
        return value.zfill(len(fmt))
    if "y" in fmt and "d" in fmt and "m" in fmt and re.fullmatch(r"\d{1,7}(?:\.\d+)?", value):
        days = float(value)
        if not epoch1904 and 60 <= days < 61:
            warnings.add("Excel 序列值 60 对应不存在的日期，已保留数值。")
            return value
        start = dt.datetime(1904, 1, 1) if epoch1904 else dt.datetime(1899, 12, 30 if days >= 60 else 31)
        try:
            date = start + dt.timedelta(days=days)
            return (
                date.isoformat(" ", timespec="seconds")
                if "h" in fmt or date.time() != dt.time()
                else date.date().isoformat()
            )
        except OverflowError:
            warnings.add("部分日期超出有效范围，已保留原始数值。")
    if fmt and fmt not in {"general", "0", "@"}:
        warnings.add("部分数字格式已简化为存储值，请复核编号、百分比和日期。")
    return value


def _fill_merges(rows, merges, max_cols):
    """把合并区左上角的值回填到区域内的空单元格。"""
    for r, c, end, right in _merge_ranges(merges, max_cols):
        if r > len(rows) or c > len(rows[r - 1]):
            continue
        origin = rows[r - 1][c - 1]
        for rr in range(r, min(end, len(rows)) + 1):
            for cc in range(c, min(right, len(rows[rr - 1])) + 1):
                if (rr, cc) != (r, c):
                    rows[rr - 1][cc - 1] = origin


def _hidden(element):
    return element.get("hidden", "0").lower() not in ("0", "false")


def _read_sheet(
    archive,
    path,
    strings,
    formats,
    epoch1904,
    warnings,
    limits,
    track_percent=False,
    visible_only=False,
    text_only=False,
    sheet_name="",
    fill_merges=False,
    formula_cache=False,
    hidden_error="反馈表包含隐藏行或列，请取消隐藏后核对并重新提交",
    formulas=None,
    formula_display=False,
):
    """流式读取单张工作表，处理完一行即释放该行节点。"""
    percent = {}
    rows = []
    merges = []
    colspecs = []
    width = prev = 0
    saw_data = False
    freeze = ""
    header = None
    formula_from = len(formulas) if formulas is not None else 0
    scan = _open_part(archive, path)
    for event, elem in _pull(scan):
        name = _local(elem.tag)
        if event == "start":
            if name in {"drawing", "conditionalFormatting", "dataValidations"}:
                warnings.add(_WARNING_VALUES)
            elif name == "hyperlinks":
                warnings.add(_WARNING_LINKS)
            elif name == "sheetData":
                saw_data = True
            continue
        if name == "row":
            if visible_only and _hidden(elem):
                raise ValueError(hidden_error)
            cells = [child for child in elem if _local(child.tag) == "c"]
            first = cells[0].get("r") if cells else None
            number = int(elem.get("r") or (_position(first)[0] if first else prev + 1))
            if number <= prev:
                raise ValueError("工作表行坐标无效或重复")
            prev = number
            values = []
            last = 0
            for cell in cells:
                ref = cell.get("r")
                r, c = _position(ref) if ref else (number, last + 1)
                if number != r or c <= last:
                    raise ValueError("工作表列坐标无效或重复")
                last = c
                if text_only:
                    if cell.find("{*}f") is not None:
                        raise ValueError(f"{sheet_name} {ref or ''} 含公式，请由业务人员提供独立的文本值")
                    if cell.get("t", "n") not in ("inlineStr", "s", "str") and cell.findtext("{*}v", ""):
                        raise ValueError(
                            f"{sheet_name} {ref or ''} 需要文本，避免前导零、日期或长数字被 Excel 改写。请按原始内容重新录入"
                        )
                if formulas is not None and cell.find("{*}f") is not None:
                    formulas.append(
                        _formula_record(
                            cell,
                            strings,
                            formats,
                            epoch1904,
                            sheet_name,
                            ref or f"{_label(c)}{r}",
                        )
                    )
                if formula_display and cell.find("{*}f") is not None:
                    value, shown = _formula_display(cell, strings, formats, epoch1904)
                    if not shown:
                        value = ""
                else:
                    value = _value(cell, strings, formats, epoch1904, warnings, formula_cache)
                if value and track_percent and cell.get("t", "n") == "n":
                    style = int(cell.get("s", "0"))
                    if 0 <= style < len(formats) and "%" in formats[style]:
                        percent[r] = percent.get(r, 0) | (1 << c)
                if not value and (r > _MAX_ROWS or c > limits.max_cols):
                    continue
                if r > _MAX_ROWS or c > limits.max_cols:
                    raise ValueError(_outside(limits.max_cols))
                values.extend([""] * (c - len(values) - 1))
                values.append(limits.cell(value))
            if number <= _MAX_ROWS:
                width = max(width, len(values))
                rows.extend([] for _ in range(number - len(rows) - 1))
                rows.append(values)
            elem.clear()
        elif name == "col":
            if visible_only and _hidden(elem):
                raise ValueError(hidden_error)
            colspecs.append(
                (elem.get("width", "0"), elem.get("min", "1"), elem.get("max", "1"))
            )
            elem.clear()
        elif name == "mergeCell":
            merges.append(elem.get("ref", ""))
            elem.clear()
        elif name == "pane" and elem.get("state") in {"frozen", "frozenSplit"}:
            x, y = int(float(elem.get("xSplit", "0"))), int(float(elem.get("ySplit", "0")))
            if 0 <= x <= limits.max_cols and 0 <= y <= _MAX_ROWS and (x or y):
                freeze = _label(x + 1) + str(y + 1)
        elif name == "autoFilter" and elem.get("ref"):
            header = _position(elem.get("ref").split(":")[0])[0]
        elif name == "sheetData":
            saw_data = True
            elem.clear()
    if not saw_data:
        raise ValueError("缺少工作表数据区域")
    for _, _, end, right in _merge_ranges(merges, limits.max_cols):
        width = max(width, right)
        rows.extend([] for _ in range(end - len(rows)))
    limits.table(len(rows), width)
    for row in rows:
        row.extend([""] * (width - len(row)))
    if fill_merges:
        _fill_merges(rows, merges, limits.max_cols)
    widths = [0.0] * width
    for raw_size, raw_min, raw_max in colspecs:
        size = float(raw_size)
        if 0 < size <= 255:
            start = max(int(raw_min), 1)
            stop = min(int(raw_max), width)
            for i in range(start - 1, stop):
                widths[i] = size
    result = dict(rows=rows, merges=merges, widths=widths, freeze=freeze)
    if track_percent:
        result["percent"] = percent
    if header is not None and header <= len(rows):
        result["headerRow"] = header
    if formulas is not None:
        _resolve_shared(formulas[formula_from:])
    return result


def _decode_file(encoded, remaining):
    if not isinstance(encoded, str) or len(encoded) > 4 * ((remaining + 2) // 3):
        raise ValueError("Mapping 文件大小合计不能超过 16 MB")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Mapping 文件编码无效") from exc
    if len(data) > remaining:
        raise ValueError("Mapping 文件大小合计不能超过 16 MB")
    return data


def read_workbook(
    name: str,
    encoded: str,
    *,
    visible_only=False,
    track_percent=False,
    text_only=False,
    max_cols=None,
    fill_merges=False,
    formula_cache=False,
    hidden_error="反馈表包含隐藏行或列，请取消隐藏后核对并重新提交",
    sample_identifiers=False,
    collect_formulas=False,
    formula_display=False,
) -> dict:
    """按流式方式读取 base64 XLSX，不把工作表整页展开成 DOM。"""
    if not isinstance(name, str) or not name.lower().endswith(".xlsx"):
        raise ValueError("请选择 XLSX 文件，旧版 XLS、宏簿和加密簿请先另存。" + _SAVE_AS)
    data = _decode_file(encoded, _MAX_FILE)
    if not data.startswith(b"PK\x03\x04"):
        raise ValueError("Mapping 文件格式无效或已加密。" + _SAVE_AS)
    sheets, warnings, names, limits = [], set(), set(), _Limits(max_cols)
    formulas = [] if collect_formulas else None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            links = _directory(archive, warnings)
            book = _xml(archive, "xl/workbook.xml")
            props = book.find("{*}workbookPr")
            epoch1904 = props is not None and props.get("date1904") in {"1", "true"}
            strings = _shared_strings(archive)
            formats = _formats(archive)
            entries = book.findall("{*}sheets/{*}sheet")
            if not 1 <= len(entries) <= _MAX_SHEETS:
                raise ValueError("Mapping 工作簿需有 1 至 200 个工作表")
            visited = set()
            for item in entries:
                ref = next((v for k, v in item.attrib.items() if k.rsplit("}", 1)[-1] == "id"), None)
                target = links.get(ref, "")
                if target.startswith(("chartsheets/", "/xl/chartsheets/")):
                    warnings.add("已跳过图表页，仅导入数据工作表。")
                    continue
                if not re.fullmatch(r"(?:/xl/)?worksheets/[\w.-]+\.xml", target):
                    raise ValueError("无法定位工作表，文件中的关系信息无效")
                path = target[1:] if target.startswith("/") else "xl/" + target
                if path in visited:
                    raise ValueError("工作表引用重复")
                visited.add(path)
                key = _name(item.get("name"), names)
                result = _read_sheet(
                    archive,
                    path,
                    strings,
                    formats,
                    epoch1904,
                    warnings,
                    limits,
                    track_percent,
                    visible_only,
                    text_only,
                    key,
                    fill_merges,
                    formula_cache,
                    hidden_error,
                    formulas,
                    formula_display,
                )
                result.update(name=key, hidden=item.get("state", "visible") != "visible")
                sheets.append(result)
    except (
        ET.ParseError,
        KeyError,
        zipfile.BadZipFile,
        UnicodeError,
        zlib.error,
        NotImplementedError,
        EOFError,
        OSError,
        LookupError,
        OverflowError,
    ) as exc:
        raise ValueError("工作簿损坏或 XML 结构不支持，请另存为标准 XLSX。" + _SAVE_AS) from exc
    if not any(not s["hidden"] for s in sheets):
        raise ValueError("没有可见的数据工作表")
    book = dict(sheets=sheets, warnings=sorted(warnings))
    if formulas is not None:
        book["formulas"] = formulas
    if sample_identifiers:
        sample_mapping_identifiers(book)
    return book


def sample_mapping_identifiers(book):
    """导入后抽查前导零与长数字，列出最多各 5 个单元格供核对原文。"""
    zeros, longs = [], []
    for sheet in book.get("sheets") or []:
        name = sheet.get("name") or "工作表"
        for row_no, row in enumerate(sheet.get("rows") or [], 1):
            for col_no, value in enumerate(row, 1):
                text = value if isinstance(value, str) else ""
                ref = f"{name}!{_label(col_no)}{row_no}={text}"
                if _LEADING_ZERO.fullmatch(text) and len(zeros) < _SAMPLE_LIMIT:
                    zeros.append(ref)
                elif _LONG_NUMBER.fullmatch(text) and len(longs) < _SAMPLE_LIMIT:
                    longs.append(ref)
    notes = ["导入后请抽查前导零与长数字是否仍为原文。"]
    if zeros:
        notes.append("已保留前导零：" + "、".join(zeros) + "。请对照原文件确认未被另存改写。")
    if longs:
        notes.append("发现长数字或科学计数：" + "、".join(longs) + "。请改回文本原文后再导入。")
    warnings = book.setdefault("warnings", [])
    for note in notes:
        if note not in warnings:
            warnings.append(note)
    return book


def _styles():
    # Styles 1/2/3: title, grouped headings, filter headings. 4/5: body stripes.
    fonts = [("26384D", 11, False), ("FFFFFF", 14, True), ("174772", 11, True), ("FFFFFF", 11, True)]
    font_xml = "".join(
        f'<font>{"<b/>" if bold else ""}<sz val="{size}"/><color rgb="FF{color}"/>'
        '<name val="Microsoft YaHei"/></font>'
        for color, size, bold in fonts
    )
    fills = "".join(
        '<fill><patternFill patternType="solid">'
        f'<fgColor rgb="FF{color}"/><bgColor indexed="64"/></patternFill></fill>'
        for color in ("17395A", "DDEDFB", "216AB0", "FFFFFF", "F2F7FB", "127469", "E7F8F2")
    )
    formats = "".join(
        f'<xf numFmtId="49" fontId="{font}" fillId="{idx + 1}" borderId="1" xfId="0" '
        'applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
        f'<alignment horizontal="{"center" if idx in (2, 3, 6) else "left"}" vertical="center" '
        'wrapText="1"/></xf>'
        for idx, font in enumerate((1, 2, 3, 0, 0, 3, 0), 1)
    )
    normal = '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"'
    return (
        _XML + f'<styleSheet xmlns="{_MAIN}"><fonts count="4">{font_xml}</fonts>'
        '<fills count="9"><fill><patternFill patternType="none"/></fill>'
        f'<fill><patternFill patternType="gray125"/></fill>{fills}</fills>'
        '<borders count="2"><border/><border><left/><right/><top/>'
        '<bottom style="thin"><color rgb="FFDAE4EF"/></bottom><diagonal/></border></borders>'
        f'<cellStyleXfs count="1">{normal}/></cellStyleXfs>'
        f'<cellXfs count="8">{normal} xfId="0"/>{formats}</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )


def _sheet_view(freeze, header):
    if freeze is None:
        freeze = f"A{header + 1}" if header else ""
    pane = ""
    if freeze and freeze != "A1":
        row, col = _position(freeze)
        if row > _MAX_ROWS + 1 or col > column_limit() + 1:
            raise ValueError("冻结窗格位置超出工作表范围")
        active = "bottomRight" if col > 1 and row > 1 else "topRight" if col > 1 else "bottomLeft"
        splits = (f' xSplit="{col - 1}"' if col > 1 else "") + (f' ySplit="{row - 1}"' if row > 1 else "")
        pane = f'<pane{splits} topLeftCell="{_label(col)}{row}" activePane="{active}" state="frozen"/>'
    return f'<sheetViews><sheetView showGridLines="0" workbookViewId="0">{pane}</sheetView></sheetViews>'


def _text_width(text):
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in text)


def _worksheet(sheet, limits):
    rows = sheet.get("rows")
    if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
        raise ValueError("工作表数据须为二维文本数组")
    height, width = len(rows), max((len(row) for row in rows), default=0)
    merged = {}
    refs = []
    for r, c, end, right in _merge_ranges(sheet.get("merges", []), limits.max_cols):
        height, width = max(height, end), max(width, right)
        merged[r, c] = right
        refs.append(f'<mergeCell ref="{_label(c)}{r}:{_label(right)}{end}"/>')
    limits.table(height, width)
    header = sheet.get("headerRow") or 0
    if type(header) is not int or not 0 <= header <= height:
        raise ValueError("筛选表头行号超出工作表范围")
    supplied = sheet.get("widths", [])
    if not isinstance(supplied, list) or len(supplied) > limits.max_cols:
        raise ValueError("工作表列宽列表无效")
    widths = [13] * width
    for i, row in enumerate(rows, 1):
        for j, value in enumerate(row, 1):
            value = limits.cell(value)
            if value and merged.get((i, j), j) == j:
                size = max((_text_width(line) for line in value.splitlines()), default=0)
                widths[j - 1] = max(widths[j - 1], min(52, size + (6 if i == header else 3)))
    for j, size in enumerate(supplied[:width]):
        if size is None or size == 0:
            continue
        if type(size) not in (int, float) or not 0 < size <= 255:
            raise ValueError("列宽必须在 0 至 255 之间")
        widths[j] = size
    fmt = (
        ' style="4"'
        if sheet.get("name") in ("台账回填", "逐笔核实", "整改反馈", "分路凭据", "合计凭据")
        else ""
    )
    columns = "".join(
        f'<col min="{j}" max="{j}" width="{size}" customWidth="1"{fmt}/>' for j, size in enumerate(widths, 1)
    )
    last = _label(width) or "A"
    parts = [
        _XML,
        f'<worksheet xmlns="{_MAIN}"><dimension ref="A1:{last}{max(height, 1)}"/>',
        _sheet_view(sheet.get("freeze"), header),
        '<sheetFormatPr defaultRowHeight="21"/>',
        f"<cols>{columns}</cols>" if width else "",
        "<sheetData>",
    ]
    feedback = sheet["name"] == "整改反馈" and header == 1
    # Only server-generated forms can choose the coloured input area. Data
    # remains ordinary text and never creates formulas or cell protection.
    trial = sheet.get("entry") if sheet.get("entry") in ("case", "sample", "meta", "brief", "parts") else ""
    nodes = 20 + width + len(refs)
    for i in range(1, height + 1):
        row = rows[i - 1] if i <= len(rows) else []
        title = i == 1 and header != 1 and merged.get((1, 1), 1) > 1
        style = 1 if title else 2 if i < header else 3 if i == header else 4 + (i - header - 1) % 2
        cells = []
        lines = 1
        for j in range(1, width + 1):
            value = row[j - 1] if j <= len(row) else ""
            editable = (feedback and 6 <= j <= 10) or (
                (trial == "case" and j >= 2)
                or (trial == "sample" and i >= header and j >= 5)
                or (trial == "meta" and 2 <= i <= 4 and j == 2)
                or (trial == "brief" and 5 <= j <= 9)
                or (trial == "parts" and 8 <= j <= 12)
            )
            cell_style = (6 if i == header else 7) if editable else style
            if not value:
                if editable or i <= header or (i == height and j == width):
                    cells.append(f'<c r="{_label(j)}{i}" s="{cell_style}"/>')
                    nodes += 1
                continue
            available = max(1, sum(widths[j - 1 : merged.get((i, j), j)]) - 2)
            lines = max(
                lines, sum(max(1, math.ceil(_text_width(line) / available)) for line in value.splitlines())
            )
            text = escape(value).replace("\r", "&#13;")
            cells.append(
                f'<c r="{_label(j)}{i}" s="{cell_style}" t="inlineStr">'
                f'<is><t xml:space="preserve">{text}</t></is></c>'
            )
            nodes += 3
        ht = max(33 if title else 27 if i <= header else 22, min(390, 15 * lines + 7))
        parts.append(f'<row r="{i}" ht="{ht}" customHeight="1">{"".join(cells)}</row>')
        nodes += 1
        if nodes > 750000:
            raise ValueError("工作表单元格过多，请拆分后再导出")
    parts.append("</sheetData>")
    if width and header:
        parts.append(f'<autoFilter ref="A{header}:{last}{height}"/>')
    if refs:
        parts.append(f'<mergeCells count="{len(refs)}">{"".join(refs)}</mergeCells>')
    # Generate our own constrained lists. Never reuse formulas or validation
    # ranges provided by the uploaded workbook.
    if header == 1 and rows:
        choices = {
            "验算场景": {
                "业务预期": "纳入,排除,拦截",
                "测试侧重": "正常,边界,跨期,例外,空值,重复,关联,换算,补录,码值,其他",
            },
            "字段确认": {"主键": "Y,N", "必填": "Y,N,C"},
            "取数回填": {
                "加工逻辑": "直取,去空格,转大写,转小写,日期转换,当期日期,分转元,常量,字典转换,优先级,置空,截取,拼接"
            },
            "目标字段": {"主键": "Y,N", "必填": "Y,N,C"},
            "字段映射": {
                "加工逻辑": "直取,去空格,转大写,转小写,日期转换,当期日期,分转元,常量,字典转换,优先级,置空,截取,拼接"
            },
            "源字段目录": {"是否可空": "是,否,待确认"},
            "核对指标": {"汇总方式": "求和,单值,计数", "单位": "分,元,千元,万元,亿元,笔"},
            "勾稽关系": {"级别": "阻断,提示"},
            "问题清单": {
                "问题分类": "数据问题,产品问题,实施问题,口径问题",
                "处理状态": "待处理,修复中,待复测,已关闭",
                "优先级": "高,中,低",
            },
            "整改反馈": {
                "核实原因": "源数据问题,取数映射问题,产品问题,口径理解差异,校验规则问题,历史报送差错,手工台账缺失,人工调整待核,其他"
            },
            "会前答复": {"回复状态": "已答复,需补证"},
            "归因填报": {
                "核实原因": "历史报送差错,系统加工逻辑,人工调整,手工台账缺口,源数据质量,统计口径差异,日期或版本差异,身份与维度映射"
            },
            "岗位答复": {"回复状态": "已答复,需补证"},
            "访谈问题": {"状态": "待确认,已反馈,已关闭"},
        }.get(sheet["name"], {})
        checks = []
        for index, key in enumerate(rows[0], 1):
            if key not in choices:
                continue
            column = _label(index)
            checks.append(
                f'<dataValidation type="list" allowBlank="1" showInputMessage="1" '
                f'promptTitle="{key}" prompt="可选择常用值或手工填写" sqref="{column}2:{column}25000">'
                f'<formula1>"{choices[key]}"</formula1></dataValidation>'
            )
        if checks:
            parts.append(f'<dataValidations count="{len(checks)}">{"".join(checks)}</dataValidations>')
    parts.append("</worksheet>")
    return "".join(parts).encode("utf-8")


def write_workbook(sheets: list[dict]) -> bytes:
    """Create a standalone XLSX from text matrices, never executable formulas."""
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= _MAX_SHEETS:
        raise ValueError("Mapping 工作簿需有 1 至 200 个工作表")
    limits, used = _Limits(), set()
    manifest, links, types = [], [], []
    active = None
    result = io.BytesIO()
    size = 0
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for i, sheet in enumerate(sheets, 1):
            if not isinstance(sheet, dict) or not isinstance(sheet.get("hidden", False), bool):
                raise ValueError("工作表属性无效")
            name = _name(sheet.get("name"), used)
            state = "hidden" if sheet.get("hidden") else "visible"
            if state == "visible" and active is None:
                active = i - 1
            target = f"worksheets/sheet{i}.xml"
            xml = _worksheet(sheet, limits)
            size += len(xml)
            if len(xml) > 24 * _MB or size > 47 * _MB:
                raise ValueError("工作簿内容过大，请拆分后再导出")
            archive.writestr("xl/" + target, xml)
            manifest.append(f'<sheet name={quoteattr(name)} sheetId="{i}" state="{state}" r:id="rId{i}"/>')
            links.append(f'<Relationship Id="rId{i}" Type="{_DOC}/worksheet" Target="{target}"/>')
            types.append(
                f'<Override PartName="/xl/{target}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        if active is None:
            raise ValueError("至少保留一个可见工作表")
        archive.writestr("xl/styles.xml", _styles())
        archive.writestr(
            "xl/workbook.xml",
            _XML + f'<workbook xmlns="{_MAIN}" xmlns:r="{_DOC}">'
            f'<bookViews><workbookView activeTab="{active}"/></bookViews>'
            f"<sheets>{''.join(manifest)}</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            _XML + f'<Relationships xmlns="{_PKG}">'
            f'{"".join(links)}<Relationship Id="styles" Type="{_DOC}/styles" Target="styles.xml"/></Relationships>',
        )
        archive.writestr(
            "_rels/.rels",
            _XML + f'<Relationships xmlns="{_PKG}">'
            f'<Relationship Id="rId1" Type="{_DOC}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        archive.writestr(
            "[Content_Types].xml",
            _XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            f"{''.join(types)}</Types>",
        )
    if result.tell() > _MAX_FILE:
        raise ValueError("导出工作簿超过 16 MB，请拆分后再导出")
    return result.getvalue()


def _csv_sheet_name(filename, names, warnings, index):
    if not isinstance(filename, str) or not filename.lower().endswith(".csv"):
        raise ValueError(f"第 {index} 个文件需为 CSV 格式")
    stem = filename[:-4]
    name = _BAD_CHARS.sub("_", re.sub(r"[\\/*?:\[\]\t\r\n]", "_", stem))
    name = name[:31].strip("'") or "Sheet"
    if not name.strip():
        name = "Sheet"
    candidate = name
    number = 2
    while candidate.casefold() in names:
        suffix = f" ({number})"
        candidate = name[: 31 - len(suffix)] + suffix
        number += 1
    if candidate != stem:
        warnings.append(f"第 {index} 个文件的表名无效或重复，已调整为「{candidate}」。")
    return _name(candidate, names)


def read_csv_sheets(files: list[dict]) -> dict:
    """Combine CSV tabs in request order without inferring or coercing cell types."""
    if not isinstance(files, list) or not 1 <= len(files) <= _MAX_SHEETS:
        raise ValueError("请选择 1 至 200 个 CSV 文件")
    remaining = _MAX_FILE
    sheets, warnings, names, limits = [], [], set(), _Limits()
    for index, file in enumerate(files, 1):
        if not isinstance(file, dict):
            raise ValueError("CSV 文件参数无效")
        name = _csv_sheet_name(file.get("name"), names, warnings, index)
        data = _decode_file(file.get("encoded"), remaining)
        remaining -= len(data)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = data.decode("gb18030")
            except UnicodeDecodeError as exc:
                raise ValueError(f"「{name}」请另存为 UTF-8 或 GB18030 编码的 CSV") from exc
        rows = []
        width = 0
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        try:
            for row in reader:
                width = max(width, len(row))
                if len(rows) >= _MAX_ROWS or width > limits.max_cols:
                    raise ValueError(_outside(limits.max_cols))
                for value in row:
                    limits.cell(value)
                rows.append(row)
        except csv.Error as exc:
            raise ValueError(
                f"「{name}」第 {reader.line_num} 行附近 CSV 格式异常，请检查引号或字段长度"
            ) from exc
        if not width:
            raise ValueError(f"「{name}」没有可导入的数据")
        limits.table(len(rows), width)
        for row in rows:
            row.extend([""] * (width - len(row)))
        header = 2 if name in {"接口目录", "DS字典映射"} and len(rows) > 1 else 1
        sheets.append(
            dict(
                name=name,
                rows=rows,
                merges=[],
                hidden=False,
                widths=[0.0] * width,
                freeze="C2",
                headerRow=header,
            )
        )
    return dict(sheets=sheets, warnings=warnings)
