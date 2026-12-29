"""报文通讯只做本机文件落地和接口定义，不连接监管或客户系统。作者：张彦龙。"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

from .workbench import checked

PROTOCOLS = {
    "file-drop": dict(
        id="file-drop",
        title="本机文件落地",
        transport="filesystem",
        remote=False,
        note="只把已生成的报文包复制到本机出站目录，不连接任何真实监管或客户系统。",
    )
}


def describe(protocol="file-drop"):
    key = checked(protocol or "file-drop", 24)
    if key not in PROTOCOLS:
        raise ValueError("通讯协议只接受本机文件落地 file-drop")
    return PROTOCOLS[key]


def land(service, project, archive_name, protocol="file-drop"):
    describe(protocol)
    project = checked(project, 50)
    name = checked(archive_name, 180)
    if "/" in name or "\\" in name or not name.endswith(".zip"):
        raise ValueError("只能落地本项目已生成的 zip 报文包")
    if name != Path(name).name:
        raise ValueError("只能落地本项目已生成的 zip 报文包")
    source = Path(service.root) / project / "wire-out" / name
    if not source.is_file():
        raise ValueError("请先按规范包生成报文")
    dest_dir = Path(service.root) / project / "wire-landed"
    dest_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = dest_dir / name
    shutil.copy2(source, target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    receipt = dict(
        protocol="file-drop",
        remote=False,
        file=name,
        sha=digest,
        landedAt=int(time.time()),
        note="本机文件已落地。未连接监管或客户系统。",
    )
    (dest_dir / (name + ".receipt.json")).write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return receipt
