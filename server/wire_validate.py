"""按报文规范包校验结构、编码、字段、摘要、签章、命名与打包。作者：张彦龙。"""

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from io import BytesIO
from xml.etree import ElementTree

from . import wire_crypto, wire_keys
from .workbench import checked


def _issue(level, code, message):
    return dict(level=level, code=code, message=message)


def _check_value(field, value, issues, line):
    text = (value or "").strip()
    if not text:
        if field["required"]:
            issues.append(_issue("阻断", "required", f"第 {line} 笔缺少 {field['name']}"))
        return
    kind = field["type"]
    if kind == "amount":
        raw = text.replace(",", "")
        if raw.count(".") > 1 or not re.fullmatch(r"[0-9]+(\.[0-9]+)?", raw):
            issues.append(_issue("阻断", "amount", f"第 {line} 笔 {field['name']} 金额无效"))
        elif field["scale"] and "." in raw and len(raw.split(".")[1]) > field["scale"]:
            issues.append(_issue("阻断", "scale", f"第 {line} 笔 {field['name']} 小数位超过规范"))
    elif kind == "integer" and not text.isdigit():
        issues.append(_issue("阻断", "integer", f"第 {line} 笔 {field['name']} 须为整数"))
    elif kind == "date":
        compact = text.replace("-", "")
        try:
            datetime.strptime(compact, "%Y%m%d")
        except ValueError:
            issues.append(_issue("阻断", "date", f"第 {line} 笔 {field['name']} 日期无效"))
    if field["pattern"] and not re.fullmatch(field["pattern"], text):
        issues.append(_issue("阻断", "pattern", f"第 {line} 笔 {field['name']} 不符合格式"))
    if field["length"] and kind != "amount" and len(text) > field["length"] and field.get("start") is None:
        issues.append(_issue("阻断", "length", f"第 {line} 笔 {field['name']} 超过长度"))


def _parse_delimited(pack, text, issues):
    structure = pack["structure"]
    sep = structure["delimiter"]
    lines = [line for line in text.splitlines() if line != ""]
    if not lines:
        issues.append(_issue("阻断", "empty", "报文没有记录"))
        return 0
    start = 0
    if structure["header"]:
        header = lines[0].split(sep)
        expect = [f["name"] for f in structure["fields"]]
        if header != expect:
            issues.append(_issue("阻断", "header", "表头与规范字段不一致"))
        start = 1
    trailer = structure["control"]["trailerMark"]
    body = lines[start:]
    declared = None
    if trailer:
        if not body or not body[-1].startswith(trailer):
            issues.append(_issue("阻断", "trailer", "缺少控制尾记录"))
        else:
            parts = body[-1].split(sep)
            if len(parts) >= 2 and parts[1].isdigit():
                declared = int(parts[1])
            body = body[:-1]
    for i, line in enumerate(body, 1):
        cols = line.split(sep)
        if len(cols) != len(structure["fields"]):
            issues.append(_issue("阻断", "columns", f"第 {i} 笔列数与规范不符"))
            continue
        for field, value in zip(structure["fields"], cols):
            _check_value(field, value, issues, i)
    if declared is not None and declared != len(body):
        issues.append(_issue("阻断", "count", f"尾记录笔数 {declared} 与明细 {len(body)} 不符"))
    return len(body)


def _parse_fixed(pack, raw, issues):
    structure = pack["structure"]
    encoding = structure["encoding"]
    width = sum(f["length"] for f in structure["fields"])
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        issues.append(_issue("阻断", "encoding", "文件编码与规范不符"))
        return 0
    lines = [line for line in text.splitlines() if line != ""]
    control = structure["control"]
    start = 0
    if control["headerMark"]:
        if not lines or not lines[0].startswith(control["headerMark"]):
            issues.append(_issue("阻断", "header", "缺少控制头记录"))
        start = 1
    declared = None
    body = lines[start:]
    if control["trailerMark"]:
        if not body or not body[-1].startswith(control["trailerMark"]):
            issues.append(_issue("阻断", "trailer", "缺少控制尾记录"))
        else:
            digits = "".join(ch for ch in body[-1][len(control["trailerMark"]) :] if ch.isdigit())
            declared = int(digits) if digits else None
            body = body[:-1]
    for i, line in enumerate(body, 1):
        encoded = line.encode(encoding)
        if len(encoded) != width:
            issues.append(_issue("阻断", "width", f"第 {i} 笔长度与定长规范不符"))
            continue
        for field in structure["fields"]:
            chunk = encoded[field["start"] : field["start"] + field["length"]].decode(encoding).strip()
            _check_value(field, chunk, issues, i)
    if declared is not None and declared != len(body):
        issues.append(_issue("阻断", "count", f"尾记录笔数 {declared} 与明细 {len(body)} 不符"))
    return len(body)


def _parse_xml(pack, raw, issues):
    structure = pack["structure"]
    try:
        text = raw.decode(structure["encoding"])
        root = ElementTree.fromstring(text)
    except (UnicodeDecodeError, ElementTree.ParseError):
        issues.append(_issue("阻断", "xml", "XML 无法按规范编码解析"))
        return 0
    records = list(root.findall(structure["recordTag"]))
    count_field = structure["control"]["countField"]
    if count_field:
        node = root.find(count_field)
        if node is None or not (node.text or "").isdigit():
            issues.append(_issue("阻断", "count", "缺少声明笔数"))
        elif int(node.text) != len(records):
            issues.append(_issue("阻断", "count", "声明笔数与明细不符"))
    for i, record in enumerate(records, 1):
        for field in structure["fields"]:
            node = record.find(field["name"])
            _check_value(field, "" if node is None else (node.text or ""), issues, i)
    return len(records)


def _open_payload(pack, raw, name, service, project, body, issues):
    payload = raw
    manifest = {}
    if name.lower().endswith(".zip") or raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                names = archive.namelist()
                if "manifest.json" not in names:
                    issues.append(_issue("阻断", "pack", "压缩包缺少清单"))
                    return b"", {}
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                payload_name = manifest.get("file") or next((n for n in names if n != "manifest.json"), "")
                if payload_name not in names:
                    issues.append(_issue("阻断", "pack", "压缩包缺少报文文件"))
                    return b"", manifest
                payload = archive.read(payload_name)
                name = payload_name
        except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError):
            issues.append(_issue("阻断", "pack", "压缩包无法读取"))
            return b"", {}
    if pack["encryption"]["required"] or manifest.get("encrypted"):
        key_id = checked(body.get("cipherKey") or pack["encryption"].get("keyId"), 40)
        if not key_id:
            issues.append(_issue("阻断", "cipher", "加密报文须提供本机 SM4 密钥编号"))
            return b"", manifest
        try:
            secret, _ = wire_keys.load_private(service, project, key_id, "sm4")
            payload = wire_crypto.cipher_for("SM4").decrypt(payload, secret)
        except ValueError as exc:
            issues.append(_issue("阻断", "cipher", str(exc)))
            return b"", manifest
    if pack["digest"]["required"] or pack["digest"]["alg"]:
        digest = wire_crypto.digest_for(pack["digest"]["alg"] or "SM3").digest(payload).hex()
        expect = manifest.get("digest") or checked(body.get("digest", ""), 128)
        if pack["digest"]["required"] and not expect:
            issues.append(_issue("阻断", "digest", "缺少 SM3 摘要"))
        elif expect:
            try:
                matched = wire_crypto.same_digest(bytes.fromhex(digest), bytes.fromhex(expect))
            except ValueError:
                matched = False
            if not matched:
                issues.append(_issue("阻断", "digest", "SM3 摘要与报文不符"))
    if pack["signature"]["required"] or manifest.get("signature"):
        signature = manifest.get("signature") or checked(body.get("signature", ""), 200)
        public = manifest.get("publicKey") or ""
        key_id = checked(body.get("signKey") or pack["signature"].get("keyId"), 40)
        if key_id and not public:
            public = wire_keys.public_record(service, project, key_id).get("public", "")
        if not signature or not public:
            issues.append(_issue("阻断", "sign", "缺少 SM2 签章或公钥"))
        else:
            try:
                ok = wire_crypto.signer_for("SM2").verify(
                    payload, bytes.fromhex(signature), bytes.fromhex(public)
                )
            except ValueError:
                ok = False
            if not ok:
                issues.append(_issue("阻断", "sign", "SM2 签章校验失败"))
    return payload, manifest | dict(file=name)


def validate(service, project, pack, raw, name, body=None):
    body = body or {}
    issues = []
    name = checked(name or "upload.txt", 180)
    if pack["naming"]["pattern"] and body.get("checkName", True):
        pattern = pack["naming"]["pattern"]
        regex = re.escape(pattern)
        for token in pack["naming"]["tokens"]:
            regex = regex.replace(r"\{" + token + r"\}", r"[A-Za-z0-9._-]+")
        stem = name.rsplit(".", 1)[0]
        expect_ext = pattern.rsplit(".", 1)[-1]
        actual = name
        if name.lower().endswith(".zip"):
            actual = stem + "." + expect_ext
        if name.lower().endswith(".sm4"):
            actual = stem + "." + expect_ext
        if not re.fullmatch(regex, actual) and not name.lower().endswith((".zip", ".sm4")):
            issues.append(_issue("阻断", "name", "文件名不符合规范命名"))
    payload, manifest = _open_payload(pack, raw, name, service, project, body, issues)
    records = 0
    if payload:
        layout = pack["structure"]["layout"]
        if layout == "delimited":
            try:
                text = payload.decode(pack["structure"]["encoding"])
            except UnicodeDecodeError:
                issues.append(_issue("阻断", "encoding", "文件编码与规范不符"))
                text = ""
            if text:
                records = _parse_delimited(pack, text, issues)
        elif layout == "fixed":
            records = _parse_fixed(pack, payload, issues)
        elif layout == "xml":
            records = _parse_xml(pack, payload, issues)
        else:
            issues.append(_issue("阻断", "layout", "未知报文结构"))
    blocked = any(item["level"] == "阻断" for item in issues)
    return dict(
        ok=not blocked,
        records=records,
        issues=issues,
        manifest=manifest,
        packId=pack["id"],
        source=pack["source"],
        sourceDate=pack["sourceDate"],
        disclaimer=pack["disclaimer"],
        note="字段比对零差异不能代替本清单。示例规范不代表监管口径。",
    )
