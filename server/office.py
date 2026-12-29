"""Read small, value-only OOXML inputs entirely in memory.

Only the main Word story and first visible Excel sheet are imported. Excel text
IDs retain leading zeros. Numeric cells use stored values, not formatting masks
or date serial conversion. Supply identifiers and ISO dates as text.
"""

import base64
import binascii
import csv
import io
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

from . import volume_limits

_LIMIT = 2 * 1024 * 1024
_FORMULA = "文件含公式或动态字段，请先复制并粘贴为纯值后再导入"
_ACTIVE = "不支持宏、嵌入程序、脚本或外部链接，请另存为纯值文件"


def _local(name):
    return name.rsplit("}", 1)[-1]


class _Tree(ET.TreeBuilder):
    """Stop expansion before reading any DTD and bound XML depth/node count."""

    def __init__(self):
        super().__init__()
        self.depth = self.count = 0

    def doctype(self, *args):
        raise ValueError("不支持含 DTD 或实体定义的 XML")

    def start_ns(self, prefix, uri):
        if len(uri) > 512:
            raise ValueError("文件中的 XML 命名空间过长")

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 64 or self.count > 160000 or len(attrs) > 128:
            raise ValueError("文件结构过于复杂，请拆分后导入")
        kind = _local(tag).lower()
        if kind in {"f", "formula", "formula1", "formula2", "fldsimple", "instrtext"}:
            raise ValueError(_FORMULA)
        if kind in {"script", "object", "oleobject", "altchunk", "hyperlink", "externalreference"}:
            raise ValueError(_ACTIVE)
        if kind == "relationship":
            target = attrs.get("Target", "").strip()
            if attrs.get("TargetMode", "").lower() == "external" or re.search(
                r"^[a-zA-Z][a-zA-Z+.-]*:|^[/\\]{2}", target
            ):
                raise ValueError(_ACTIVE)
        if kind in {"override", "default"} and re.search(
            r"macroenabled|vba|activex|oleobject|macrosheet", attrs.get("ContentType", ""), re.I
        ):
            raise ValueError(_ACTIVE)
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(data):
    text = data.decode("utf-8-sig")
    if "\x00" in text or re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("不支持含 DTD 或实体定义的 XML")
    return ET.fromstring(text, parser=ET.XMLParser(target=_Tree()))


def _parts(archive, excel):
    infos = archive.infolist()
    if (
        len(infos) > 256
        or sum(i.file_size for i in infos) > 12 * 1024 * 1024
        or any(i.file_size > 5 * 1024 * 1024 for i in infos)
    ):
        raise ValueError("文件解压后过大或包含过多部件，请拆分后导入")
    seen = set()
    roots = {}
    keep = (
        {"xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml"}
        if excel
        else {"word/document.xml"}
    )
    selected = None
    for info in infos:
        name = info.filename.lower()
        if info.flag_bits & 1:
            raise ValueError("不支持加密文件")
        if info.compress_type not in {zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED}:
            raise ValueError("文件使用不支持的压缩方式")
        if (
            name in seen
            or name.startswith("/")
            or "\\" in name
            or ".." in name.split("/")
            or re.search(
                r"vbaproject|activex|embeddings/|externallinks/|macrosheets/|"
                r"\.(bin|exe|js|vbs|html?|svg|ps1|cmd|bat|jar)$",
                name,
            )
        ):
            raise ValueError(_ACTIVE)
        seen.add(name)
    if "[content_types].xml" not in seen:
        raise ValueError("不是有效的 Office 文件")
    # Check every XML part, including hidden sheets, before accepting any text.
    for info in sorted(infos, key=lambda i: i.filename not in keep):
        name = info.filename
        if not name.lower().endswith((".xml", ".rels")):
            continue
        if excel and selected is None and name not in keep:
            selected = _first_sheet(roots)
        # Limit inflation even if the central directory lies about file_size.
        with archive.open(info) as part:
            raw = part.read(info.file_size + 1)
        if len(raw) != info.file_size:
            raise ValueError("Office 文件大小与目录记录不符")
        root = _xml(raw)
        if name in keep or name == selected:
            roots[name] = root
    return (
        _sheet(roots[selected], roots.get("xl/sharedStrings.xml"))
        if excel
        else _word(roots["word/document.xml"])
    )


def _first_sheet(roots):
    sheets = roots["xl/workbook.xml"].find("{*}sheets")
    if sheets is None:
        raise ValueError("工作簿没有工作表")
    for sheet in sheets:
        if sheet.get("state", "visible") != "visible":
            continue
        ref = next((v for k, v in sheet.attrib.items() if _local(k) == "id"), None)
        if ref:
            for rel in roots["xl/_rels/workbook.xml.rels"]:
                if rel.get("Id") == ref:
                    target = rel.get("Target", "")
                    if re.fullmatch(r"(?:/xl/)?worksheets/[\w.-]+\.xml", target):
                        return target[1:] if target.startswith("/") else "xl/" + target
        raise ValueError("无法读取第一个可见工作表")
    raise ValueError("工作簿没有可见工作表")


def _descendants(node, tag):
    return (e for e in node.iter() if _local(e.tag) == tag)


def _text(node):
    return "".join(e.text or "" for e in _descendants(node, "t"))


def _cell(cell, strings):
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return _text(cell)
    value = cell.findtext("{*}v", "")
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,6}", value) or int(value) >= len(strings):
            raise ValueError("工作表字符串索引无效")
        return strings[int(value)]
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if kind not in {"n", "d", "str"}:
        raise ValueError("工作表含错误值或不支持的单元格，请先转为文本")
    return value


def _sheet(sheet, shared):
    strings = [] if shared is None else [_text(item) for item in shared.findall("{*}si")]
    rows = []
    width = total = 0
    for row in sheet.findall("{*}sheetData/{*}row"):
        values = []
        for c in row.findall("{*}c"):
            ref = c.get("r", "")
            col = len(values) + 1
            if ref:
                match = re.fullmatch(r"([A-Z]{1,3})[0-9]{1,7}", ref)
                if not match:
                    raise ValueError("工作表列坐标无效")
                col = 0
                for a in match[1]:
                    col = col * 26 + ord(a) - 64
            limit = volume_limits.xlsx_cols()
            if col <= len(values) or col > limit:
                raise ValueError(f"工作表列顺序错误或超过 {limit} 列")
            value = _cell(c, strings)
            if value.lstrip().startswith(("=", "@")):
                raise ValueError(_FORMULA)
            total += len(value)
            if total > 200000:
                raise ValueError("导入文本超过 200000 个字符")
            values.extend([""] * (col - len(values) - 1))
            values.append(value)
        if any(values):
            rows.append(values)
            width = max(width, len(values))
            if len(rows) > 1501:
                raise ValueError("工作表最多包含 1500 条数据和一行表头")
            # Empty columns still produce CSV delimiters, even with sparse cells.
            if total + (width - 1) * len(rows) > 200000:
                raise ValueError("导入文本超过 200000 个字符")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        writer.writerow(row + [""] * (width - len(row)))
    return output.getvalue().rstrip("\r\n")


def _word(document):
    body = document.find("{*}body")
    if body is None:
        raise ValueError("文档缺少正文")
    lines = []
    size = 0

    def append(line):
        nonlocal size
        size += len(line) + 1
        if size > 200001:
            raise ValueError("导入文本超过 200000 个字符")
        lines.append(line)

    for node in body:
        if _local(node.tag) == "tbl":
            for row in node.findall("{*}tr"):
                cells = []
                for cell in row.findall("{*}tc"):
                    pieces = []
                    for el in cell.iter():
                        if _local(el.tag) in {"p", "br", "cr"} and pieces:
                            pieces.append(" ")
                        if _local(el.tag) == "t":
                            pieces.append(el.text or "")
                    cells.append("".join(pieces))
                append("\t".join(cells))
        else:
            for paragraph in _descendants(node, "p"):
                append(
                    "".join(
                        (el.text or "")
                        if _local(el.tag) == "t"
                        else "\t"
                        if _local(el.tag) == "tab"
                        else "\n"
                        for el in paragraph.iter()
                        if _local(el.tag) in {"t", "tab", "br", "cr"}
                    )
                )
    return "\n".join(lines).strip()


def convert(name: str, encoded: str) -> str:
    """Return plain text or CSV. Invalid, active or oversized documents raise ValueError."""
    if not isinstance(name, str) or not name.lower().endswith((".docx", ".xlsx")):
        raise ValueError("仅支持无宏的 DOCX 或 XLSX 文件")
    if not isinstance(encoded, str) or len(encoded) > ((_LIMIT + 2) // 3) * 4:
        raise ValueError("上传文件不能超过 2 MB")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("文件编码无效") from exc
    if len(raw) > _LIMIT:
        raise ValueError("上传文件不能超过 2 MB")
    if not raw.startswith(b"PK\x03\x04"):
        raise ValueError("文件格式无效或已加密")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            text = _parts(archive, name.lower().endswith(".xlsx"))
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
    ) as exc:
        raise ValueError("Office 文件结构或 XML 无效，请另存为无宏且未加密的文件") from exc
    if not text.strip() or len(text) > 200000:
        raise ValueError("未找到有效内容或导入文本超过 200000 个字符")
    return text
