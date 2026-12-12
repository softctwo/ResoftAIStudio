"""Exercise the installed receiver's file selection and recovery logic with disposable bytes."""

from __future__ import annotations

import hashlib
import io
import tempfile
from pathlib import Path
from . import deploy


def run(scenario):
    names = {"healthy": "正常切换", "rollback": "新版本健康检查失败", "unknown": "回退后仍不健康"}
    if scenario not in names:
        raise ValueError("请选择演练场景")
    # Never read operator configuration, start a process or contact a host in rehearsal.
    payloads = {"1.0.0": b"synthetic stable build", "1.1.0": b"synthetic candidate build"}
    versions = {tag: hashlib.sha256(data).hexdigest() for tag, data in payloads.items()}
    rows = []
    config = dict(versions=versions, healthPort=10080)
    checks = []

    def denied(action):
        raise ValueError("离线演练不允许执行系统操作")

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)

        def apply(tag, probe):
            return deploy._receive(
                root, config, tag, versions[tag], io.BytesIO(payloads[tag]), restart=probe, stop=denied
            )

        def health(_port):
            current = (root / "current.jar").resolve()
            digest = hashlib.sha256(current.read_bytes()).hexdigest()
            tag = next((version for version, h in versions.items() if digest == h), "")
            if not tag or current.stem != digest:
                raise ValueError("演练制品摘要不符")
            checks.append(tag)
            ok = len(checks) == 1 or scenario == "healthy" or scenario == "rollback" and tag == "1.0.0"
            step = ["装载基线", "切换目标", "恢复基线"][len(checks) - 1]
            rows.append([step, "通过" if ok else "失败", f"模拟健康响应 · {tag} · SHA-256 {digest[:16]}"])
            return ok

        if apply("1.0.0", health) != 0:
            raise ValueError("演练基线未就绪")
        code = apply("1.1.0", health)
        expected = {"healthy": 0, "rollback": 40, "unknown": 41}[scenario]
        if code != expected:
            raise ValueError("演练结果与预期路径不一致")
        active = checks[-1] if code != 41 else ""
    outcome = {0: "正常切换", 40: "恢复并复验通过", 41: "恢复状态待核实"}[code]
    message = "离线演练 · " + outcome + "。使用临时合成文件，未连接服务器或重启服务。"
    return deploy._report(
        message,
        [("场景", names[scenario]), ("接收端返回码", code), ("模拟在用版本", active or "未知")],
        rows,
        "rehearsal.md",
        receipt=dict(
            status="simulated", code=code, version=active, scenario=scenario, sha256=versions["1.1.0"]
        ),
    )
