"""按报文规范包从合成表格生成明文或封装报文。失败时不留下半成品。作者：张彦龙。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from . import materials, wire_crypto, wire_keys, wire_spec
from .workbench import checked


def _rows(csv_text, fields):
    text = checked(csv_text, 2_000_000)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("请提供带表头的合成 CSV")
    missing = [f["name"] for f in fields if f["name"] not in reader.fieldnames]
    if missing:
        raise ValueError("CSV 缺少字段：" + "、".join(missing))
    rows = []
    for row in reader:
        item = {f["name"]: (row.get(f["name"]) or "").strip() for f in fields}
        rows.append(item)
        if len(rows) > 100_000:
            raise ValueError("单次生成最多 10 万笔合成记录")
    if not rows:
        raise ValueError("CSV 没有数据记录")
    return rows


def _amount(value, scale):
    text = value.replace(",", "")
    if text.count(".") > 1:
        raise ValueError("金额格式无效")
    if "." in text:
        whole, frac = text.split(".")
        if not whole.isdigit() or not frac.isdigit() or len(frac) > scale:
            raise ValueError("金额格式无效")
        return whole + "." + frac.ljust(scale, "0") if scale else whole
    if not text.isdigit():
        raise ValueError("金额格式无效")
    return text + (("." + "0" * scale) if scale else "")


def _normalize(field, value):
    if not value:
        if field["required"]:
            raise ValueError(field["name"] + " 不能为空")
        return ""
    kind = field["type"]
    if kind == "amount":
        value = _amount(value, field["scale"])
    elif kind == "integer":
        if not value.isdigit():
            raise ValueError(field["name"] + " 须为整数")
    elif kind == "date":
        compact = value.replace("-", "")
        if len(compact) != 8 or not compact.isdigit():
            raise ValueError(field["name"] + " 须为日期")
        try:
            datetime.strptime(compact, "%Y%m%d")
        except ValueError:
            raise ValueError(field["name"] + " 须为日期") from None
        if field["length"] == 8:
            value = compact
        else:
            value = compact[:4] + "-" + compact[4:6] + "-" + compact[6:]
    if field["pattern"] and not wire_spec.matches(field["pattern"], value):
        raise ValueError(field["name"] + " 不符合格式")
    if field["length"] and field["type"] != "amount" and len(value) > field["length"]:
        raise ValueError(field["name"] + " 超过长度")
    return value


def render_payload(pack, rows):
    structure = pack["structure"]
    fields = structure["fields"]
    cleaned = [{f["name"]: _normalize(f, row[f["name"]]) for f in fields} for row in rows]
    layout = structure["layout"]
    encoding = structure["encoding"]
    control = structure["control"]
    for row in cleaned:
        for field in fields:
            value = row[field["name"]]
            if "\n" in value or "\r" in value:
                raise ValueError(field["name"] + " 不能包含换行")
            if layout == "delimited" and structure["delimiter"] in value:
                raise ValueError(field["name"] + " 不能包含分隔符")
    if layout == "delimited":
        sep = structure["delimiter"]
        lines = []
        if structure["header"]:
            lines.append(sep.join(f["name"] for f in fields))
        for row in cleaned:
            lines.append(sep.join(row[f["name"]] for f in fields))
        if control["trailerMark"]:
            lines.append(control["trailerMark"] + sep + str(len(cleaned)))
        text = "\n".join(lines) + "\n"
        return text.encode(encoding), cleaned
    if layout == "fixed":
        width = sum(f["length"] for f in fields)
        lines = []
        if control["headerMark"]:
            mark = control["headerMark"].encode(encoding)
            if len(mark) > width:
                raise ValueError("控制头记录超过定长")
            lines.append((mark + b" " * (width - len(mark))).decode(encoding))
        for row in cleaned:
            parts = []
            for field in fields:
                value = row[field["name"]]
                raw = value.encode(encoding)
                if len(raw) > field["length"]:
                    raise ValueError(field["name"] + " 超过定长")
                parts.append(raw + b" " * (field["length"] - len(raw)))
            lines.append(b"".join(parts).decode(encoding))
        if control["trailerMark"]:
            tail = (control["trailerMark"] + str(len(cleaned))).encode(encoding)
            if len(tail) > width:
                raise ValueError("控制尾记录超过定长，不能截断笔数")
            lines.append((tail + b" " * (width - len(tail))).decode(encoding))
        text = "\n".join(lines) + "\n"
        return text.encode(encoding), cleaned
    if layout == "xml":
        tag = structure["recordTag"]
        declared = "UTF-8" if encoding == "utf-8" else "GB18030"
        chunks = [f'<?xml version="1.0" encoding="{declared}"?>', "<wire>"]
        if control["countField"]:
            chunks.append(f"<{control['countField']}>{len(cleaned)}</{control['countField']}>")
        for row in cleaned:
            chunks.append(f"<{tag}>")
            for field in fields:
                name = field["name"]
                chunks.append(f"<{name}>{escape(row[name])}</{name}>")
            chunks.append(f"</{tag}>")
        chunks.append("</wire>")
        return ("\n".join(chunks) + "\n").encode(encoding), cleaned
    raise ValueError("未知报文结构")


def _write_atomic(folder, name, data):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".wire-")
    path = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        target = folder / name
        path.replace(target)
        return target
    except Exception:
        path.unlink(missing_ok=True)
        raise


def generate(service, project, pack, body):
    csv_text = body.get("csv") or pack.get("sampleCsv") or ""
    if body.get("material"):
        with service.db() as db:
            doc = materials.get(db, project, body.get("material"))
        path = service.root / project / "inputs" / doc["sha"]
        csv_text = path.read_text(encoding="utf-8")
    rows = _rows(csv_text, pack["structure"]["fields"])
    payload, cleaned = render_payload(pack, rows)
    tokens = dict(
        org=checked(body.get("org", "0101"), 32) or "0101",
        date=checked(body.get("date", "20261130"), 32) or "20261130",
        seq=checked(body.get("seq", "01"), 32) or "01",
        pack=pack["id"],
    )
    payload_name = wire_spec.filename(pack, tokens)
    digest_hex = ""
    signature_hex = ""
    public_hex = ""
    blob = payload
    if pack["digest"]["alg"]:
        digest_hex = wire_crypto.digest_for(pack["digest"]["alg"]).digest(payload).hex()
    if pack["signature"]["alg"] or pack["signature"]["required"]:
        key_id = checked(body.get("signKey") or pack["signature"].get("keyId"), 40)
        if not key_id:
            raise ValueError("该规范要求 SM2 签章，请先在本机生成密钥")
        private, record = wire_keys.load_private(service, project, key_id, "sm2")
        signature_hex = wire_crypto.signer_for("SM2").sign(payload, private).hex()
        public_hex = record["public"]
    if pack["encryption"]["alg"] or pack["encryption"]["required"]:
        key_id = checked(body.get("cipherKey") or pack["encryption"].get("keyId"), 40)
        if not key_id:
            raise ValueError("该规范要求 SM4 加密，请先在本机生成密钥")
        secret, _ = wire_keys.load_private(service, project, key_id, "sm4")
        blob = wire_crypto.cipher_for("SM4").encrypt(payload, secret)
        payload_name = payload_name.rsplit(".", 1)[0] + ".sm4"
    manifest = dict(
        packId=pack["id"],
        packVersion=pack["packVersion"],
        source=pack["source"],
        sourceDate=pack["sourceDate"],
        kind=pack["kind"],
        file=payload_name,
        encoding=pack["structure"]["encoding"],
        records=len(cleaned),
        digestAlg=pack["digest"]["alg"],
        digest=digest_hex,
        signatureAlg=pack["signature"]["alg"] if signature_hex else "",
        signature=signature_hex,
        publicKey=public_hex,
        encrypted=bool(pack["encryption"]["alg"] or pack["encryption"]["required"]),
        disclaimer=pack["disclaimer"],
    )
    folder = service.root / project / "wire-out"
    archive_name = payload_name.rsplit(".", 1)[0] + ".zip"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(payload_name, blob)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        if digest_hex:
            archive.writestr("digest.sm3", digest_hex + "\n")
        if signature_hex:
            archive.writestr("signature.sm2", signature_hex + "\n")
    archive_bytes = buffer.getvalue()
    archive_path = _write_atomic(folder, archive_name, archive_bytes)
    material = None
    material_note = ""
    if not manifest["encrypted"]:
        stored_name = payload_name if payload_name.endswith((".txt", ".dat", ".xml")) else payload_name + ".txt"
        try:
            material = materials.store(service, project, stored_name, len(payload), io.BytesIO(payload))
        except (ValueError, OSError, sqlite3.Error):
            material = None
            material_note = "报文包已生成，但未能写入项目材料"
    return dict(
        file=payload_name,
        archive=archive_name,
        path=str(archive_path.name),
        sha=hashlib.sha256(archive_bytes).hexdigest(),
        records=len(cleaned),
        manifest=manifest,
        material=material,
        materialNote=material_note,
        preview=payload.decode(pack["structure"]["encoding"])[:1200] if not manifest["encrypted"] else "",
    )
