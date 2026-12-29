"""Regulatory reporting sandbox release tool and optional pinned SSH receiver.

Only this module's CLI runs on the destination. Never execute a user-provided
command, unpack an archive or install a package in the sandbox process.
"""

import base64
import hashlib
import http.client
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

SSH = "/usr/bin/ssh"
RECEIVER = ["/usr/bin/python3", "/usr/local/libexec/resoft-release.py", "--receive"]
MAX_JAR_BYTES = 512 * 1024 * 1024
VERSION = r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}(?:-[a-zA-Z0-9.-]{1,24})?"
ALIAS = r"[A-Za-z][A-Za-z0-9_-]{0,47}"
SHA = r"[0-9a-f]{64}"


def templates():
    version = {
        "key": "version",
        "label": "应用版本",
        "value": "1.0.0",
        "help": "使用三段式版本号，如 1.0.1 或 1.1.0-rc1。",
    }
    return {
        "deploy": [
            version.copy(),
            {
                "key": "action",
                "label": "操作",
                "value": "发布",
                "help": "发布或回滚。仅操作本项目的本地演示应用，回滚至上一版时忽略版本号。",
            },
        ],
        "ssh": [
            {
                "key": "target",
                "label": "目标环境",
                "value": "uat",
                "help": "管理员配置的 SSH 环境别名。预检只读取本地配置和制品，确认后才会连接。",
            },
            version.copy(),
        ],
    }


def _checked(value, pattern, description):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"{description}格式无效")
    return value


def _report(summary, metrics, rows, filename, issues=0, **kwargs):
    columns = ["检查项", "状态", "说明"]
    lines = ["# " + summary, ""] + [f"- {k}：{v}" for k, v in metrics]
    lines += ["", "| 检查项 | 状态 | 说明 |", "| --- | --- | --- |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return {
        "summary": summary,
        "metrics": [{"label": k, "value": v} for k, v in metrics],
        "columns": columns,
        "rows": rows,
        "content": "\n".join(lines) + "\n",
        "filename": filename,
        "steps": [f"{name} · {status}" for name, status, _ in rows],
        "issues": issues,
        **kwargs,
    }


@contextmanager
def _locked_windows(root, read_only):
    # Windows cannot flock a directory. First publication creates a persistent
    # lock file. Opening it on preview never creates a directory or file.
    file = root / ".publication.lock"
    if any(
        path.is_symlink()
        or (
            path.exists()
            and getattr(path.stat(follow_symlinks=False), "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        for path in (root, file)
    ):
        raise ValueError("沙箱应用目录不可用")
    try:
        fd = os.open(file, os.O_RDWR | os.O_BINARY | (0 if read_only else os.O_CREAT), 0o600)
    except FileNotFoundError:
        raise ValueError("本项目尚未发布本地演示应用") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("本地发布记录不可用")
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("已有发布任务运行中，请稍后重试") from None
        try:
            yield
        finally:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


@contextmanager
def _locked(root, *, read_only=False):
    """Read an active release consistently without creating anything on a GET."""
    if not read_only:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "nt":
        with _locked_windows(root, read_only):
            yield
        return
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            lock = fcntl.LOCK_SH if read_only else fcntl.LOCK_EX
            fcntl.flock(fd, lock | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已有发布任务运行中，请稍后重试") from None
        yield
    finally:
        os.close(fd)


# Keep existing on-disk releases byte-identical. A sandboxed frame cannot
# submit a form, so the preview invokes the same calculation on a local click.
_SAMPLE_JS = """
const form = document.querySelector('form'), result = document.querySelector('output');
form.oninput = () => {result.value = ''};
form.onsubmit = event => {
  event.preventDefault();
  const [assets, liabilities, equity] = [...form.querySelectorAll('input')].map(field => field.valueAsNumber);
  const diff = assets - liabilities - equity;
  result.value = diff === 0 ? '试算平衡' : '差额 ' + diff + ' 万元';
};
"""
_PREVIEW_JS = (
    _SAMPLE_JS
    + """
const check = form.querySelector('button');
check.type = 'button';
check.onclick = event => { if (form.reportValidity()) form.onsubmit(event); };
"""
)
PREVIEW_HASH = "sha256-" + base64.b64encode(hashlib.sha256(_PREVIEW_JS.encode()).digest()).decode("ascii")
_PREVIEW_META = (
    '<meta http-equiv="Content-Security-Policy" '
    f"content=\"default-src 'none'; connect-src 'none'; script-src '{PREVIEW_HASH}'; "
    "style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'\">"
)


def _html(version, *, preview=False):
    _checked(version, VERSION, "版本号")
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
APP_META<title>监管数据核对 · APP_VERSION</title>
<style>
body{font:16px/1.6 system-ui;margin:8vh auto;padding:0 24px;max-width:620px;color:#173253}
label{display:flex;align-items:center;justify-content:space-between;border-top:1px solid #e2e8f0;padding:14px 0}
input,button{padding:8px 16px;font:inherit;border:1px solid #b5c8dc;border-radius:6px}
input{width:40%;text-align:right}button{background:#185ac7;color:white;margin:16px 12px 0 0;cursor:pointer}
</style><h1>G01 资产负债核对</h1>
<p>本地沙箱 · APP_VERSION · 以下均为合成数据，单位为万元</p>
<form>
<label>资产<input type="number" value="1250" required></label>
<label>负债<input type="number" value="1000" required></label>
<label>所有者权益<input type="number" value="250" required></label>
<button>核对平衡关系</button><output></output></form>
<script>APP_JS</script></html>"""
    html = html.replace("APP_META", _PREVIEW_META if preview else "")
    return html.replace("APP_JS", _PREVIEW_JS if preview else _SAMPLE_JS).replace("APP_VERSION", version)


def _sample(version):
    html = _html(version)
    return {
        "index.html": html.encode(),
        "health.json": json.dumps(
            {"status": "ok", "version": version, "sha256": hashlib.sha256(html.encode()).hexdigest()}
        ).encode(),
    }


def _verify_sample(root, version):
    files = _sample(version)
    release = root / version
    if release.is_symlink() or not release.is_dir():
        raise ValueError("沙箱版本目录缺失或不可用")
    for name, data in files.items():
        path = release / name
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != len(data)
            or path.read_bytes() != data
        ):
            raise ValueError("应用文件校验失败，请核对已发布的制品")
    return json.loads(files["health.json"])["sha256"]


def preview(workdir):
    """Return trusted markup only, never HTML or scripts loaded from a project."""
    root = workdir / "sandbox-app"
    if workdir.is_symlink() or root.is_symlink():
        raise ValueError("沙箱应用目录不可用")
    if not root.is_dir():
        raise ValueError("本项目尚未发布本地演示应用")
    try:
        with _locked(root, read_only=True):
            active = root / "active.json"
            if active.is_symlink() or not active.is_file() or active.stat().st_size > 4096:
                raise ValueError("沙箱部署记录不可用")
            state = json.loads(active.read_text("utf-8"))
            if not isinstance(state, dict):
                raise ValueError("沙箱部署记录格式无效")
            version = _checked(state.get("current"), VERSION, "当前版本号")
            _verify_sample(root, version)
            return {"version": version, "html": _html(version, preview=True)}
    except (OSError, json.JSONDecodeError, UnicodeError):
        raise ValueError("无法读取当前沙箱应用，请检查部署记录及制品") from None


def _local(payload, context):
    action = payload.get("action", "发布")
    if action not in ("发布", "回滚"):
        raise ValueError("操作仅支持发布或回滚")
    root = Path(context["workdir"]) / "sandbox-app"
    with _locked(root):
        active = root / "active.json"
        if active.is_symlink():
            raise ValueError("部署记录不可用")
        old_state = json.loads(active.read_text("utf-8")) if active.exists() else {}
        current, previous = old_state.get("current"), old_state.get("previous")
        if current:
            _checked(current, VERSION, "原版本号")
        if previous:
            _checked(previous, VERSION, "回滚版本号")
        if action == "回滚" and not previous:
            raise ValueError("暂无可回滚的上一版本，请先发布两个不同版本")
        version = previous if action == "回滚" else payload.get("version", "1.0.0")
        files = _sample(version)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            release = root / version
            if action == "发布" and not release.exists() and not release.is_symlink():
                stage = Path(tmp) / "staging"
                stage.mkdir()
                for name, data in files.items():
                    (stage / name).write_bytes(data)
                stage.rename(release)
            digest = _verify_sample(root, version)
            if version != current:
                state = Path(tmp) / "active.json"
                state.write_text(json.dumps({"current": version, "previous": current}), "utf-8")
                os.replace(state, active)
    return _report(
        f"本地演示应用 {version} 已{action}，静态文件校验通过。",
        [("执行环境", "本地沙箱"), ("当前版本", version), ("操作", action)],
        [
            ["发布前检查", "通过", f"原版本 {current or '无'}，目标版本 {version}"],
            ["制品校验", "通过", "index.html 和 health.json 校验通过，SHA-256 " + digest],
            [
                "版本切换",
                "完成",
                f"已指向 sandbox-app/{version}/index.html"
                if version != current
                else "同版本复验，保留原回滚点",
            ],
            ["运行范围", "本地", "已写入项目沙箱，未启动服务或修改远程环境"],
        ],
        f"sandbox-{version}.md",
        receipt=dict(version=version, previous=current or "", sha256=digest, status="verified"),
    )


def _trusted_file(path):
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"[\s%$]", path):
        raise ValueError("管理员配置需使用无空格的绝对路径")
    file = Path(path)
    if file.is_symlink() or not file.is_file():
        raise ValueError("管理员配置的文件不可用")
    if file.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError("配置及制品文件不可对组或其他用户开放写权限")
    return file


def _hash(stream, output=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_JAR_BYTES:
            raise ValueError("JAR 超过 512 MiB")
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    if not size:
        raise ValueError("JAR 文件为空")
    return digest.hexdigest()


def _destination(alias, version, context):
    if os.name == "nt":
        raise ValueError("Windows 本机沙箱不执行 SSH 发布，请在连接中心打开已授权的团队服务")
    config = os.getenv("RESOFT_DEPLOY_CONFIG")
    if not config:
        raise ValueError("尚未设置 RESOFT_DEPLOY_CONFIG，请联系管理员配置受信任目标")
    target = json.loads(_trusted_file(config).read_text("utf-8"))["targets"][alias]
    project = context.get("project_id")
    if not project or target["project"] != project:
        raise ValueError("当前项目未获该目标的部署授权")
    host = target["host"]
    try:
        ipaddress.ip_address(host)
        if not isinstance(host, str) or "%" in host:
            raise ValueError
    except ValueError:
        _checked(host, r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", "主机名")
    user = _checked(target["user"], r"[a-z_][a-z0-9_-]{0,31}", "部署账号")
    if user == "root":
        raise ValueError("请配置非 root 部署账号")
    port = target.get("port", 22)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("SSH 端口无效")
    known = _trusted_file(target["knownHosts"])
    identity = _trusted_file(target["identityFile"]) if "identityFile" in target else None
    if identity and identity.stat().st_mode & 0o077:
        raise ValueError("SSH 身份文件只允许所有者访问")
    if not known.stat().st_size:
        raise ValueError("目标登记的主机指纹文件为空")
    if type(target.get("requireProof", True)) is not bool:
        raise ValueError("请核对目标的验证依据设置")
    if target.get("requireProof", True) and context.get("proof_verified") is not True:
        raise ValueError("该目标要求关联已通过的测试证据，请从发布中心选择")
    artifact = target["artifacts"][version]
    path = _trusted_file(artifact["file"])
    expected = _checked(artifact["sha256"], SHA, "制品 SHA-256")
    if path.suffix != ".jar":
        raise ValueError("只允许发布已登记的 JAR")
    with path.open("rb") as stream:
        if _hash(stream) != expected:
            raise ValueError("制品摘要不匹配，发布已阻止")
    options = [
        "BatchMode=yes",
        "StrictHostKeyChecking=yes",
        f"UserKnownHostsFile={known}",
        "GlobalKnownHostsFile=/dev/null",
        "UpdateHostKeys=no",
        "PreferredAuthentications=publickey",
        "ClearAllForwardings=yes",
        "ForwardAgent=no",
        "ForwardX11=no",
        "ConnectTimeout=10",
        "ServerAliveInterval=10",
        "ServerAliveCountMax=3",
    ]
    cmd = [SSH, "-F", "/dev/null", "-T"]
    for option in options:
        cmd.extend(["-o", option])
    if identity:
        cmd.extend(["-o", "IdentitiesOnly=yes", "-i", str(identity)])
    cmd.extend(["-p", str(port), "-l", user, host, *RECEIVER, version, expected])
    fingerprint = hashlib.sha256(
        json.dumps([alias, project, target, version], sort_keys=True).encode() + known.read_bytes()
    ).hexdigest()
    return cmd, path, expected, f"{user}@{host}:{port}", fingerprint


class ReleaseError(ValueError):
    """The receiver may have already acted. Never infer 'unchanged' just because SSH failed."""

    def __init__(self, outcome, message):
        super().__init__(message)
        self.outcome = outcome


def _ssh(payload, context):
    alias = _checked(payload.get("target", "uat"), ALIAS, "目标别名")
    version = _checked(payload.get("version", "1.0.0"), VERSION, "版本号")
    confirmed = context.get("confirmed") is True
    metrics = [("目标环境", alias), ("版本", version)]
    filename = f"ssh-{alias}-{version}.md"
    try:
        cmd, path, digest, address, fingerprint = _destination(alias, version, context)
        size = path.stat().st_size
    except (KeyError, OSError, TypeError, ValueError) as exc:
        reason = str(exc) if type(exc) is ValueError else "请检查项目授权、目标别名、版本及配置文件"
        if confirmed:
            raise ValueError(f"远程发布已阻止，{reason}") from None
        return _report(
            "SSH 发布预检未通过，未连接远程服务器。",
            metrics + [("执行状态", "未连接")],
            [["本地预检", "阻止", reason], ["远程发布", "未执行", "未发起网络连接"]],
            filename,
            issues=1,
            canConfirm=False,
        )
    rows = [["目标环境", "已登记", address], ["JAR 校验", "通过", "SHA-256 " + digest]]
    if not confirmed:
        rows.append(["远程发布", "待确认", "将传输制品、切换版本、重启服务并检查健康状态。失败时尝试回滚。"])
        return _report(
            f"SSH 本地预检通过，尚未连接 {alias}。确认后将重启目标应用。",
            metrics + [("执行状态", "待确认")],
            rows,
            filename,
            canConfirm=True,
            previewId=fingerprint,
            artifact=dict(sha256=digest, bytes=size, version=version),
        )
    if context.get("preview_id") != fingerprint:
        raise ValueError("预检记录缺失或已变更，请重新预检并确认")
    try:
        # Transmit the exact bytes just revalidated, not a path that can be replaced mid-transfer.
        with tempfile.TemporaryFile() as stream:
            with path.open("rb") as source:
                if _hash(source, stream) != digest:
                    raise ValueError("制品在执行前发生变化，未发起远程变更")
            stream.seek(0)
            result = subprocess.run(
                cmd,
                stdin=stream,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=180,
                check=False,
            )
    except (subprocess.TimeoutExpired, OSError):
        raise ReleaseError("uncertain", "SSH 连接异常或超时，远程状态未知，请先核实服务状态") from None
    if result.returncode == 40:
        raise ReleaseError("recovered", "新版本健康检查失败，已恢复上一版本并复验通过")
    if result.returncode == 41:
        raise ReleaseError("uncertain", "远程发布失败，未能验证恢复状态，请立即人工检查")
    if result.returncode:
        raise ReleaseError(
            "uncertain", f"SSH 发布失败（退出码 {result.returncode}），请核实主机指纹、授权和服务状态"
        )
    try:
        receipt = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        receipt = None
    if receipt != {"version": version, "sha256": digest, "status": "healthy"}:
        raise ReleaseError("uncertain", "未收到匹配的远程回执，请核实服务状态")
    rows.append(["远程发布", "完成", "接收端已校验制品，切换版本并通过服务健康检查"])
    return _report(
        f"{alias} 已发布 {version}，健康检查通过。",
        metrics + [("执行状态", "已发布")],
        rows,
        filename,
        canConfirm=False,
        receipt=receipt,
    )


def run(kind, payload, context):
    if kind == "deploy":
        return _local(payload, context)
    if kind == "ssh":
        return _ssh(payload, context)
    raise ValueError("未知部署工具")


# Optional Linux receiver. Install only on approved application hosts. See docs/deployment.md.
def _systemctl(action):
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "--user", action, "resoft.service"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _restart_and_check(port):
    if not _systemctl("restart"):
        return False
    for _ in range(15):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", "/actuator/health")
            response = conn.getresponse()
            if response.status == 200 and json.loads(response.read(65536)).get("status") == "UP":
                return True
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        time.sleep(1)
    return False


def _receive(root, config, version, digest, stream, *, restart=None, stop=None):
    restart = restart or _restart_and_check
    stop = stop or _systemctl
    _checked(version, VERSION, "版本号")
    _checked(digest, SHA, "制品摘要")
    if config["versions"].get(version) != digest:
        raise ValueError("目标服务器未授权此制品")
    port = config["healthPort"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("健康检查端口无效")
    with _locked(root), tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / "upload.jar"
        with staged.open("wb") as out:
            if _hash(stream, out) != digest:
                raise ValueError("传输校验失败")
        current = root / "current.jar"
        previous = None
        if current.is_symlink():
            previous = _checked(os.readlink(current), SHA + r"\.jar", "旧版链接")
            old = root / previous
            if old.is_symlink() or not old.is_file():
                raise ValueError("旧版制品不可用")
            with old.open("rb") as src:
                if _hash(src) != old.stem:
                    raise ValueError("旧版制品已损坏")
        elif current.exists():
            raise ValueError("current.jar 必须由发布接收端管理")

        def select(name):
            link = Path(tmp) / "active"
            link.symlink_to(name)
            os.replace(link, current)

        new = digest + ".jar"
        os.replace(staged, root / new)
        select(new)
        if restart(port):
            return 0
        if previous and previous != new:
            select(previous)
            if restart(port):
                return 40
        elif not previous:
            stop("stop")
            current.unlink()
        return 41


def _main():
    if sys.argv[1:] == ["--forced"]:
        original = os.getenv("SSH_ORIGINAL_COMMAND", "").split(" ")
        if len(original) != 5 or original[:3] != RECEIVER:
            return 2
        version, digest = original[3:]
    elif len(sys.argv) == 4 and sys.argv[1] == "--receive":
        version, digest = sys.argv[2:]
    else:
        return 2
    try:
        config = json.loads(_trusted_file("/etc/resoft-release.json").read_text("utf-8"))
        status = _receive(Path.home() / ".resoft-release", config, version, digest, sys.stdin.buffer)
    except (KeyError, ValueError, TypeError, OSError, AttributeError):
        return 30
    if status == 0:
        print(json.dumps({"status": "healthy", "version": version, "sha256": digest}))
    return status


if __name__ == "__main__":
    sys.exit(_main())
