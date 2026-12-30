"""可导入的报文规范包：结构、编码、字段、签章、加密、命名与打包。作者：张彦龙。"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from string import Formatter

from .workbench import checked

FORMAT = "resoft-wire-spec"
FORMAT_VERSION = 1
KINDS = ("example", "cited")
LAYOUTS = ("delimited", "fixed", "xml")
ENCODINGS = ("utf-8", "gb18030")
FIELD_TYPES = ("text", "code", "date", "amount", "integer")
DATA = Path(__file__).resolve().parent / "wire_specs"
BUILTINS = (
    "example-delimited",
    "example-fixed",
    "example-signed",
    "east-example",
    "ybt-example",
)
_NAME = re.compile(r"[A-Za-z0-9._-]+\.(?:txt|dat|xml|zip)")
_NAME_FIELDS = {"org", "date", "seq", "pack"}
_LINE_BREAK = set("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
_XML_NAME = re.compile(r"^[:A-Z_a-z\u00C0-\uFFFF][:A-Z_a-z0-9.\u00C0-\uFFFF-]*$")
_NESTED_QUANT = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*[+*{]")
_ALT_QUANT = re.compile(r"\((?:[^()\\]|\\.)*\|(?:[^()\\]|\\.)*\)\s*[+*{]")


def _date(value, title):
    text = checked(value, 10)
    try:
        if dt.date.fromisoformat(text).isoformat() != text:
            raise ValueError
    except ValueError:
        raise ValueError(title + "须为 YYYY-MM-DD") from None
    return text


def _flag(value, title):
    if value in (True, False):
        return value
    raise ValueError(title + "须为是或否")


def _pattern(value, title):
    text = checked(value, 80)
    if not text:
        return ""
    try:
        re.compile(text)
    except re.error:
        raise ValueError(title + " 格式无效") from None
    if "(?" in text or _NESTED_QUANT.search(text) or _ALT_QUANT.search(text):
        raise ValueError(title + " 含有可能长时间回溯的写法")
    return text


def matches(pattern, value):
    """按规范包格式匹配字段。超长值和空格式直接给出结果，避免无界回溯。"""
    if not pattern:
        return True
    if len(value) > 256:
        return False
    return re.fullmatch(pattern, value) is not None


def _xml_name(value, title):
    if not _XML_NAME.fullmatch(value):
        raise ValueError(title + " 不是可用的 XML 元素名")
    return value


def _naming_tokens(pattern):
    try:
        parts = list(Formatter().parse(pattern))
    except ValueError:
        raise ValueError("文件命名规则无效") from None
    tokens = []
    for _literal, field, spec, conv in parts:
        if field is None:
            continue
        if field not in _NAME_FIELDS or spec or conv:
            raise ValueError("文件命名规则无效")
        tokens.append(field)
    if not tokens:
        raise ValueError("文件命名须包含至少一个占位符")
    return tokens


def _fields(raw, layout):
    if not isinstance(raw, list) or not 2 <= len(raw) <= 64:
        raise ValueError("规范包须声明 2 至 64 个字段")
    fields = []
    names = set()
    offset = 0
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("字段须为对象")
        name = checked(item.get("name"), 64)
        kind = item.get("type")
        if not name or kind not in FIELD_TYPES:
            raise ValueError("字段须填写名称和类型")
        if name.casefold() in names:
            raise ValueError("字段名重复")
        if layout == "xml":
            _xml_name(name, "字段名")
        names.add(name.casefold())
        default_scale = 2 if kind == "amount" else 0
        field = dict(
            name=name,
            type=kind,
            required=_flag(item.get("required", True), name + "必填"),
            length=item.get("length", 0),
            scale=item.get("scale", default_scale),
            pattern=_pattern(item.get("pattern", ""), name),
        )
        if type(field["length"]) is not int or not 0 <= field["length"] <= 256:
            raise ValueError(name + " 长度无效")
        if type(field["scale"]) is not int or not 0 <= field["scale"] <= 8:
            raise ValueError(name + " 小数位无效")
        if layout == "fixed":
            if field["length"] < 1:
                raise ValueError(name + " 定长字段须声明长度")
            field["start"] = offset
            offset += field["length"]
        fields.append(field)
    return fields


def _section(raw, title):
    if raw in (None, {}):
        return dict(alg="", required=False, keyId="")
    if not isinstance(raw, dict):
        raise ValueError(title + "须为对象")
    alg = checked(raw.get("alg", ""), 16).upper()
    required = _flag(raw.get("required", False), title)
    key_id = checked(raw.get("keyId", ""), 40)
    return dict(alg=alg, required=required, keyId=key_id, mode=checked(raw.get("mode", ""), 16).upper())


def parse(doc):
    """校验规范包头和规则，不生成报文。"""
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except json.JSONDecodeError as exc:
            raise ValueError("报文规范包须为 JSON") from exc
    if not isinstance(doc, dict):
        raise ValueError("报文规范包须为对象")
    if doc.get("format") != FORMAT or doc.get("formatVersion") != FORMAT_VERSION:
        raise ValueError("请使用 resoft-wire-spec 第 1 版规范包")
    kind = doc.get("kind")
    if kind not in KINDS:
        raise ValueError("规范包类型须为 example 或 cited")
    pack = dict(
        format=FORMAT,
        formatVersion=FORMAT_VERSION,
        id=checked(doc.get("id"), 40),
        title=checked(doc.get("title"), 90),
        regime=checked(doc.get("regime"), 32),
        kind=kind,
        source=checked(doc.get("source"), 240),
        sourceDate=_date(doc.get("sourceDate"), "来源日期"),
        packVersion=checked(doc.get("packVersion"), 24),
        disclaimer=checked(doc.get("disclaimer"), 400),
    )
    if not pack["id"] or not pack["title"] or not pack["source"] or not pack["packVersion"]:
        raise ValueError("规范包须填写编号、名称、来源和版本")
    if kind == "example" and "示例" not in pack["title"] + pack["disclaimer"] + pack["source"]:
        raise ValueError("示例规范包须在名称、来源或声明中标明「示例」")
    if kind == "cited" and ("示例" in pack["source"] or not pack["source"]):
        raise ValueError("引用规范包须填写公开发布文件的出处，不能只写示例")
    structure = doc.get("structure")
    if not isinstance(structure, dict):
        raise ValueError("规范包须声明报文结构")
    layout = structure.get("layout")
    encoding = structure.get("encoding")
    if layout not in LAYOUTS:
        raise ValueError("报文结构须为 delimited、fixed 或 xml")
    if encoding not in ENCODINGS:
        raise ValueError("编码须为 utf-8 或 gb18030")
    delimiter = structure.get("delimiter", "|")
    if layout == "delimited" and (not isinstance(delimiter, str) or not 1 <= len(delimiter) <= 4):
        raise ValueError("分隔报文须声明 1 至 4 字分隔符")
    if layout == "delimited" and any(ch in _LINE_BREAK for ch in delimiter):
        raise ValueError("分隔符不能包含换行")
    record_tag = checked(structure.get("recordTag", "record"), 32) or "record"
    if layout == "xml":
        _xml_name(record_tag, "记录元素名")
    pack["structure"] = dict(
        layout=layout,
        encoding=encoding,
        delimiter=delimiter if layout == "delimited" else "",
        header=_flag(structure.get("header", layout == "delimited"), "表头"),
        recordTag=record_tag,
        fields=_fields(structure.get("fields"), layout),
        control=structure.get("control") if isinstance(structure.get("control"), dict) else {},
    )
    control = pack["structure"]["control"]
    pack["structure"]["control"] = dict(
        headerMark=checked(control.get("headerMark", ""), 16),
        trailerMark=checked(control.get("trailerMark", ""), 16),
        countField=checked(control.get("countField", ""), 32),
    )
    if layout == "delimited":
        for field in pack["structure"]["fields"]:
            if delimiter in field["name"]:
                raise ValueError("字段名不能包含分隔符")
    if layout == "xml" and pack["structure"]["control"]["countField"]:
        count_field = pack["structure"]["control"]["countField"]
        _xml_name(count_field, "笔数元素名")
        if count_field == record_tag:
            raise ValueError("笔数元素名不能与记录元素名相同")
    digest = _section(doc.get("digest"), "摘要")
    signature = _section(doc.get("signature"), "签章")
    encryption = _section(doc.get("encryption"), "加密")
    if digest["alg"] and digest["alg"] != "SM3":
        raise ValueError("当前摘要接口位只登记 SM3")
    if signature["alg"] and signature["alg"] != "SM2":
        raise ValueError("当前签章接口位只登记 SM2")
    if encryption["alg"] and encryption["alg"] != "SM4":
        raise ValueError("当前加密接口位只登记 SM4")
    if encryption["alg"]:
        mode = encryption["mode"] or "CBC"
        if mode != "CBC":
            raise ValueError("当前 SM4 只支持 CBC")
        encryption["mode"] = "CBC"
    if signature["required"] and not signature["alg"]:
        raise ValueError("要求签章时须声明 SM2")
    if encryption["required"] and not encryption["alg"]:
        raise ValueError("要求加密时须声明 SM4")
    pack["digest"] = digest
    pack["signature"] = signature
    pack["encryption"] = encryption
    naming = doc.get("naming") if isinstance(doc.get("naming"), dict) else {}
    pattern = checked(naming.get("pattern", "EX_{org}_{date}_{seq}.txt"), 80)
    if not pattern or "/" in pattern or "\\" in pattern:
        raise ValueError("文件命名规则无效")
    tokens = _naming_tokens(pattern)
    pack["naming"] = dict(pattern=pattern, tokens=tokens)
    packaging = doc.get("packaging") if isinstance(doc.get("packaging"), dict) else {}
    archive = checked(packaging.get("archive", "zip"), 8) or "zip"
    if archive != "zip":
        raise ValueError("当前只支持 zip 打包")
    pack["packaging"] = dict(archive=archive)
    channel = doc.get("channel") if isinstance(doc.get("channel"), dict) else {}
    protocol = checked(channel.get("protocol", "file-drop"), 24) or "file-drop"
    if protocol != "file-drop":
        raise ValueError("通讯协议只接受本机文件落地 file-drop")
    pack["channel"] = dict(mode="file", protocol=protocol, landing=checked(channel.get("landing", "outbox"), 32) or "outbox")
    sample = doc.get("sampleCsv", "")
    pack["sampleCsv"] = checked(sample, 8000) if sample else ""
    return pack


def catalog():
    items = []
    for key in BUILTINS:
        pack = parse(json.loads((DATA / f"{key}.json").read_text(encoding="utf-8")))
        items.append(
            dict(
                id=pack["id"],
                title=pack["title"],
                regime=pack["regime"],
                kind=pack["kind"],
                source=pack["source"],
                sourceDate=pack["sourceDate"],
                packVersion=pack["packVersion"],
                disclaimer=pack["disclaimer"],
                layout=pack["structure"]["layout"],
            )
        )
    return dict(items=items, format=FORMAT, formatVersion=FORMAT_VERSION)


def load(pack_id):
    key = checked(pack_id, 40)
    if key not in BUILTINS:
        raise ValueError("请选择内置报文规范包")
    return parse(json.loads((DATA / f"{key}.json").read_text(encoding="utf-8")))


def import_text(raw):
    return parse(checked(raw, 512 * 1024))


def filename(pack, tokens):
    values = {}
    for name in pack["naming"]["tokens"]:
        value = checked(tokens.get(name, ""), 32)
        if not value or not re.fullmatch(r"[A-Za-z0-9._-]+", value):
            raise ValueError("命名占位符 " + name + " 无效")
        values[name] = value
    name = pack["naming"]["pattern"].format(**values)
    if not _NAME.fullmatch(name):
        raise ValueError("生成的文件名不符合规范")
    return name
