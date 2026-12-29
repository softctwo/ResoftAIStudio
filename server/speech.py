"""访谈录音转写与语音合成。默认离线 FunASR / sherpa-onnx，edge-tts 需管理员允许且项目确认。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from . import local_runtime, model_catalog, model_hub

# 作者：张彦龙

EDGE_NOTICE = "文本会发送到外部服务"


def status(project: str = "") -> dict:
    cfg = model_hub.load()
    asr = _asr_ready()
    tts = _tts_ready()
    engine = current_tts_engine(cfg, project)
    return {
        "asr": asr,
        "tts": tts,
        "tts_engine": engine,
        "tts_engine_label": _tts_label(engine),
        "edge_notice": EDGE_NOTICE if engine == "edge-tts" else "",
        "allow_edge_tts": bool(cfg.get("allow_edge_tts")),
        "project_edge_tts": model_hub.project_edge_tts(cfg, project),
        "offline_default": True,
    }


def current_tts_engine(cfg: dict | None = None, project: str = "") -> str:
    cfg = cfg or model_hub.load()
    if cfg.get("disable_external"):
        return "sherpa-tts" if _tts_ready()["available"] else "none"
    route = (cfg.get("routes") or {}).get("tts") or {}
    primary = route.get("primary") or "sherpa-tts"
    allowed = model_hub.project_edge_tts(cfg, project)
    if primary == "edge-tts" and allowed and _online():
        return "edge-tts"
    if _tts_ready()["available"]:
        return "sherpa-tts"
    if primary == "edge-tts" and allowed:
        return "edge-tts"
    return "none"


def transcribe(body: dict) -> dict:
    audio = _decode_audio(body.get("audio"), body.get("mime") or "audio/wav")
    engine = _asr_engine()
    if engine is None:
        raise ValueError("未安装 FunASR 运行时或模型，无法转写")
    text = engine(audio)
    return {
        "text": text,
        "engine": "FunASR",
        "model": _asr_model()["id"] if _asr_model() else "",
        "local": True,
        "notice": "录音只在本机转写，不会上传到外部服务",
    }


def speak(body: dict) -> dict:
    text = str(body.get("text") or "").strip()
    if not text or len(text) > 500:
        raise ValueError("请提供 1 至 500 字的合成文本")
    cfg = model_hub.load()
    project = str(body.get("project") or "")
    requested = str(body.get("engine") or "")
    engine = requested or current_tts_engine(cfg, project)
    fallback = False
    if engine == "edge-tts":
        if not model_hub.project_edge_tts(cfg, project):
            engine = "sherpa-tts"
            fallback = True
        else:
            try:
                wav = _edge_tts(text)
                return _speech_result(wav, "edge-tts", external=True, fallback=False)
            except ValueError:
                engine = "sherpa-tts"
                fallback = True
    if engine != "sherpa-tts" or not _tts_ready()["available"]:
        if _tts_ready()["available"]:
            engine = "sherpa-tts"
            fallback = True
        else:
            raise ValueError("离线语音合成不可用")
    wav = _sherpa_tts(text)
    return _speech_result(wav, "sherpa-tts", external=False, fallback=fallback)


def _speech_result(wav: bytes, engine: str, external: bool, fallback: bool) -> dict:
    return {
        "audio": base64.b64encode(wav).decode(),
        "mime": "audio/wav",
        "engine": engine,
        "engine_label": _tts_label(engine),
        "external": external,
        "fallback": fallback,
        "notice": EDGE_NOTICE if external else "语音在本机合成，文本不会发送到外部服务",
    }


def _tts_label(engine: str) -> str:
    return {
        "sherpa-tts": "离线 sherpa-onnx 中文合成",
        "edge-tts": "edge-tts 在线合成",
        "none": "语音合成不可用",
    }.get(engine, engine)


def _asr_ready() -> dict:
    if os.getenv("RESOFT_SPEECH_STUB") == "1":
        return {"available": True, "engine": "FunASR", "model": "stub", "reason": ""}
    model = _asr_model()
    binary = _sherpa_bin("sherpa-onnx-offline")
    if model and binary:
        return {"available": True, "engine": "FunASR", "model": model["id"], "reason": ""}
    if model and not binary:
        return {"available": False, "engine": "FunASR", "model": model["id"], "reason": "未找到 sherpa-onnx 运行时"}
    return {"available": False, "engine": "FunASR", "model": "", "reason": "未安装 FunASR 模型"}


def _tts_ready() -> dict:
    if os.getenv("RESOFT_SPEECH_STUB") == "1":
        return {"available": True, "engine": "sherpa-onnx", "model": "stub", "reason": ""}
    model = _tts_model()
    binary = _sherpa_bin("sherpa-onnx-offline-tts")
    if model and binary:
        return {"available": True, "engine": "sherpa-onnx", "model": model["id"], "reason": ""}
    if model and not binary:
        return {"available": False, "engine": "sherpa-onnx", "model": model["id"], "reason": "未找到离线 TTS 运行时"}
    return {"available": False, "engine": "sherpa-onnx", "model": "", "reason": "未安装离线中文 TTS 模型"}


def _asr_model() -> dict | None:
    return _installed("asr")


def _tts_model() -> dict | None:
    return _installed("tts")


def _installed(kind: str) -> dict | None:
    root = local_runtime.models_dir() / kind
    for item in model_catalog.items(kind):
        folder = root / item["file"]
        marker = folder / (item.get("model_file") or "model.int8.onnx")
        if marker.is_file():
            return item | {"path": str(folder)}
    return None


def _sherpa_bin(name: str) -> Path | None:
    env_key = "RESOFT_SHERPA_OFFLINE" if name.endswith("offline") else "RESOFT_SHERPA_TTS"
    env = os.getenv(env_key)
    if env and Path(env).is_file():
        return Path(env)
    root = local_runtime.runtime_dir() / "sherpa"
    if root.exists():
        for found in root.rglob(name):
            if found.is_file():
                return found
        exe = name + ".exe"
        for found in root.rglob(exe):
            if found.is_file():
                return found
    which = shutil.which(name)
    return Path(which) if which else None


def _asr_engine():
    override = os.getenv("RESOFT_SPEECH_STUB")
    if override == "1":
        return lambda audio: "合成访谈：贷款余额按借据汇总。"
    model = _asr_model()
    binary = _sherpa_bin("sherpa-onnx-offline")
    if not model or not binary:
        return None

    def run(audio: bytes) -> str:
        folder = Path(model["path"])
        wav = _ensure_wav(audio)
        with tempfile.TemporaryDirectory() as temp:
            wav_path = Path(temp) / "clip.wav"
            wav_path.write_bytes(wav)
            proc = subprocess.run(
                [
                    str(binary),
                    f"--tokens={folder / model['tokens']}",
                    f"--paraformer={folder / model['model_file']}",
                    "--num-threads=2",
                    str(wav_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                env=_runtime_env(binary),
            )
        if proc.returncode != 0:
            raise ValueError("FunASR 转写失败")
        return _parse_asr(proc.stdout.decode("utf-8", "replace"))

    return run


def _sherpa_tts(text: str) -> bytes:
    if os.getenv("RESOFT_SPEECH_STUB") == "1":
        return _silence_wav()
    model = _tts_model()
    binary = _sherpa_bin("sherpa-onnx-offline-tts")
    if not model or not binary:
        raise ValueError("离线语音合成不可用")
    folder = Path(model["path"])
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "speech.wav"
        cmd = [
            str(binary),
            f"--vits-model={folder / model['model_file']}",
            f"--vits-tokens={folder / model['tokens']}",
            f"--vits-lexicon={folder / model['lexicon']}",
            f"--output-filename={out}",
            text,
        ]
        fst = []
        for name in ("phone.fst", "date.fst", "number.fst"):
            path = folder / name
            if path.is_file():
                fst.append(str(path))
        if fst:
            cmd.insert(-1, "--tts-rule-fsts=" + ",".join(fst))
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env=_runtime_env(binary),
        )
        if proc.returncode != 0 or not out.is_file():
            raise ValueError("离线语音合成失败")
        return out.read_bytes()


def _edge_tts(text: str) -> bytes:
    if os.getenv("RESOFT_SPEECH_STUB") == "1":
        return _silence_wav()
    try:
        import edge_tts  # type: ignore
    except ImportError:
        cli = shutil.which("edge-tts")
        if not cli:
            raise ValueError("未安装 edge-tts")
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "edge.mp3"
            proc = subprocess.run(
                [cli, "--text", text, "--write-media", str(out)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
            )
            if proc.returncode != 0 or not out.is_file():
                raise ValueError("edge-tts 合成失败")
            return _mp3_to_wav(out)
    communicate = edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural")
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "edge.mp3"
        communicate.save_sync(str(out))
        return _mp3_to_wav(out)


def _decode_audio(value, mime: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError("请提供录音数据")
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise ValueError("录音数据无效") from None
    if not raw or len(raw) > 12_000_000:
        raise ValueError("录音超出大小限制")
    if mime not in {"audio/wav", "audio/wave", "audio/x-wav", "audio/webm", "audio/ogg"}:
        raise ValueError("暂只支持 WAV 及浏览器常见录音格式")
    return raw


def _ensure_wav(audio: bytes) -> bytes:
    if audio[:4] == b"RIFF":
        return audio
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("非 WAV 录音需要本机 ffmpeg 转换，或请上传 WAV")
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / "in.bin"
        dst = Path(temp) / "out.wav"
        src.write_bytes(audio)
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if proc.returncode != 0 or not dst.is_file():
            raise ValueError("无法转换录音格式")
        return dst.read_bytes()


def _mp3_to_wav(path: Path) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return path.read_bytes()
    with tempfile.TemporaryDirectory() as temp:
        dst = Path(temp) / "out.wav"
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(path), str(dst)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if proc.returncode == 0 and dst.is_file():
            return dst.read_bytes()
    return path.read_bytes()


def _parse_asr(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith("{") and "text" in line:
            try:
                data = json.loads(line)
                if isinstance(data, dict) and data.get("text"):
                    return str(data["text"])
            except json.JSONDecodeError:
                pass
        if not line.startswith("/") and "sherpa" not in line.lower() and len(line) < 500:
            if any("\u4e00" <= ch <= "\u9fff" for ch in line) or line.isascii():
                return line
    raise ValueError("未识别到有效文本")


def _online() -> bool:
    if os.getenv("RESOFT_OFFLINE") == "1":
        return False
    return True


def _silence_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def _runtime_env(binary: Path) -> dict:
    env = os.environ.copy()
    lib = binary.parent.parent / "lib"
    folders = [str(binary.parent)]
    if lib.is_dir():
        folders.append(str(lib))
    extra = os.pathsep.join(folders)
    for key in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[key] = extra + (os.pathsep + env[key] if env.get(key) else "")
    env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    return env


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
