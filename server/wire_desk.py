"""报文规范包的导入、生成、校验和本机落地入口。作者：张彦龙。"""

from __future__ import annotations

import base64
from pathlib import Path

from . import handover, materials, operations, wire_channel, wire_generate, wire_keys, wire_spec, wire_validate
from .workbench import checked

RIGHTS = {
    **{name: ("read", "") for name in ("packs", "pack", "keys", "channel")},
    **{name: ("batch", "") for name in ("importPack", "makeKey", "generate", "validate", "land")},
    "download": ("internal", "导出报文规范包生成结果"),
}


def _safe_name(name):
    text = checked(name, 180)
    if not text or "/" in text or "\\" in text or text != Path(text).name:
        raise ValueError("文件名不可包含路径")
    return text


def _pack(body):
    if body.get("id"):
        return wire_spec.load(body.get("id"))
    if body.get("text"):
        return wire_spec.import_text(body.get("text"))
    raise ValueError("请选择或导入报文规范包")


def handle(service, body, person=None):
    op = checked(body.get("op"), 20)
    project = checked(body.get("project"), 50)
    with service.db() as db:
        operations._require_project(db, project)
    if op == "packs":
        return wire_spec.catalog()
    if op == "pack":
        return wire_spec.load(body.get("id"))
    if op == "importPack":
        return wire_spec.import_text(body.get("text", ""))
    if op == "keys":
        return wire_keys.list_keys(service, project)
    if op == "makeKey":
        return wire_keys.create_key(service, project, body.get("keyId"), body.get("kind"))
    if op == "channel":
        return wire_channel.describe(body.get("protocol", "file-drop"))
    if op == "generate":
        pack = _pack(body)
        return wire_generate.generate(service, project, pack, body)
    if op == "validate":
        pack = _pack(body)
        name = checked(body.get("name", "upload.txt"), 180)
        if body.get("material"):
            with service.db() as db:
                doc = materials.get(db, project, body.get("material"))
            raw = (service.root / project / "inputs" / doc["sha"]).read_bytes()
            name = doc["name"]
        elif body.get("archive"):
            path = service.root / project / "wire-out" / _safe_name(body.get("archive"))
            if not path.is_file():
                raise ValueError("找不到已生成的报文包")
            raw = path.read_bytes()
            name = path.name
        else:
            encoded = checked(body.get("encoded", ""), 6_000_000)
            try:
                raw = base64.b64decode(encoded, validate=True)
            except Exception as exc:
                raise ValueError("请提交报文文件内容") from exc
        return wire_validate.validate(service, project, pack, raw, name, body)
    if op == "land":
        return wire_channel.land(service, project, _safe_name(body.get("archive")), body.get("protocol", "file-drop"))
    if op == "download":
        name = _safe_name(body.get("archive"))
        path = Path(service.root) / project / "wire-out" / name
        if not path.is_file():
            raise ValueError("找不到已生成的报文包")
        stream = path.open("rb")
        return handover.Download(stream, path.stat().st_size, name)
    raise ValueError("未知报文规范操作")
