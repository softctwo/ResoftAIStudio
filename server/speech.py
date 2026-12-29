"""访谈录音转写与语音合成。默认离线 FunASR / sherpa-onnx，edge-tts 需管理员允许且项目确认。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path

from . import local_runtime, model_catalog, model_hub

# 作者：张彦龙

EDGE_NOTICE = "文本会发送到外部服务"
AUDIO_LIMIT = 20_000_000
FFMPEG_GUIDE = (
    "本机未找到 ffmpeg，无法转换该录音。请任选一步后重试，访谈仍可手工录入文字。\n"
    "1. 安装 ffmpeg，并确认终端可执行 ffmpeg -version。\n"
    "   Debian/Ubuntu：sudo apt-get install ffmpeg\n"
    "   macOS：brew install ffmpeg\n"
    "   Windows：winget install ffmpeg\n"
    "2. 或先在本机把录音转成 WAV 再上传：ffmpeg -y -i 原文件 -ac 1 -ar 16000 录音.wav"
)
AUDIO_FORMATS = (
    {"id": "wav", "label": "WAV", "needs_ffmpeg": False, "extensions": [".wav"], "mimes": ["audio/wav", "audio/wave", "audio/x-wav"]},
    {"id": "webm", "label": "WebM", "needs_ffmpeg": True, "extensions": [".webm"], "mimes": ["audio/webm", "video/webm"]},
    {"id": "ogg", "label": "Ogg", "needs_ffmpeg": True, "extensions": [".ogg", ".oga"], "mimes": ["audio/ogg", "application/ogg"]},
    {"id": "mp3", "label": "MP3", "needs_ffmpeg": True, "extensions": [".mp3"], "mimes": ["audio/mpeg", "audio/mp3", "audio/mpeg3"]},
    {"id": "m4a", "label": "M4A", "needs_ffmpeg": True, "extensions": [".m4a"], "mimes": ["audio/mp4", "audio/x-m4a", "audio/m4a"]},
    {"id": "mp4", "label": "MP4", "needs_ffmpeg": True, "extensions": [".mp4"], "mimes": ["video/mp4", "audio/mp4"]},
    {"id": "aac", "label": "AAC", "needs_ffmpeg": True, "extensions": [".aac"], "mimes": ["audio/aac"]},
    {"id": "flac", "label": "FLAC", "needs_ffmpeg": True, "extensions": [".flac"], "mimes": ["audio/flac", "audio/x-flac"]},
)
_MIME_FORMAT = {mime: item["id"] for item in AUDIO_FORMATS for mime in item["mimes"]}
_EXT_FORMAT = {ext: item["id"] for item in AUDIO_FORMATS for ext in item["extensions"]}
_JOB_ID = re.compile(r"[A-Za-z0-9._-]{8,40}")
_JOBS: dict[str, dict] = {}
_CANCELLED: dict[str, float] = {}
_JOBS_LOCK = threading.Lock()
_CURRENT = threading.local()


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
        "asr_timeout": _segment_timeout(),
        "asr_job_timeout": _job_timeout(),
        "asr_segment_seconds": _segment_seconds(),
        "audio_limit": AUDIO_LIMIT,
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "formats": [dict(item) for item in AUDIO_FORMATS],
        "ffmpeg_guide": FFMPEG_GUIDE,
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
    audio = _decode_audio(body.get("audio"), str(body.get("mime") or ""), str(body.get("filename") or ""))
    engine = _asr_engine()
    if engine is None:
        raise ValueError("未安装 FunASR 运行时或模型，无法转写")
    job_id = _job_id(body.get("job"))
    job = _begin_job(job_id)
    _CURRENT.job = job
    _CURRENT.deadline = time.monotonic() + _job_timeout()
    try:
        wav = _ensure_wav(audio)
        chunks = _split_wav(wav, _segment_seconds())
        texts: list[str] = []
        partial_reason = ""
        for chunk in chunks:
            try:
                _check_job(job)
                piece = engine(chunk)
                _check_job(job)
            except TimeoutError:
                partial_reason = "转写超时，访谈仍可手工录入文字"
                break
            except OSError:
                if job["cancel"].is_set():
                    partial_reason = "转写已取消，访谈仍可手工录入文字"
                    break
                raise
            except ValueError as exc:
                message = str(exc)
                if "超时" in message or "取消" in message:
                    partial_reason = message
                    break
                raise
            if piece:
                texts.append(piece)
        if not texts:
            if job["cancel"].is_set():
                raise ValueError("转写已取消，访谈仍可手工录入文字")
            raise ValueError(partial_reason or "未识别到有效文本")
        notice = "录音只在本机转写，不会上传到外部服务"
        partial = bool(partial_reason)
        if partial:
            notice = partial_reason.rstrip("。") + "。已保留已完成分段，其余内容请手工录入。"
        return {
            "text": "".join(texts),
            "engine": "FunASR",
            "model": _asr_model()["id"] if _asr_model() else "",
            "local": True,
            "notice": notice,
            "segments": len(chunks),
            "partial": partial,
            "job": job_id,
        }
    finally:
        _CURRENT.job = None
        _CURRENT.deadline = None
        _end_job(job_id)


def cancel_transcribe(body: dict) -> dict:
    job_id = _job_id(body.get("job"), required=True)
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        proc = job.get("proc") if job else None
        if job:
            job["cancel"].set()
        else:
            _CANCELLED[job_id] = time.monotonic()
    if proc is not None:
        _terminate(proc)
    return {"cancelled": True, "job": job_id}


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
            except Exception:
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
        wav = audio if audio[:4] == b"RIFF" else _ensure_wav(audio)
        with tempfile.TemporaryDirectory() as temp:
            wav_path = Path(temp) / "clip.wav"
            wav_path.write_bytes(wav)
            code, stdout, _stderr = _run_command(
                [
                    str(binary),
                    f"--tokens={folder / model['tokens']}",
                    f"--paraformer={folder / model['model_file']}",
                    "--num-threads=2",
                    str(wav_path),
                ],
                timeout=_remaining_timeout(),
                env=_runtime_env(binary),
            )
        if code != 0:
            raise ValueError("FunASR 转写失败")
        return _parse_asr(stdout.decode("utf-8", "replace"))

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


def _supported_format_text() -> str:
    labels = "、".join(item["label"] for item in AUDIO_FORMATS)
    return f"当前支持：{labels}。WAV 可直接转写；其余格式需要本机 ffmpeg 转换。"


def _magic_format(audio: bytes) -> str:
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        return "wav"
    if audio[:4] == b"OggS":
        return "ogg"
    if audio[:4] == b"fLaC":
        return "flac"
    if audio[:3] == b"ID3" or (len(audio) > 1 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0):
        return "mp3"
    if len(audio) >= 8 and audio[4:8] == b"ftyp":
        brand = audio[8:12]
        return "m4a" if brand in {b"M4A ", b"M4B ", b"mp42", b"isom", b"mp41"} else "mp4"
    if audio[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    return ""


def _detect_format(audio: bytes, mime: str, filename: str) -> str:
    magic = _magic_format(audio)
    if magic:
        return magic
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in _MIME_FORMAT:
        return _MIME_FORMAT[mime]
    suffix = Path(filename or "").suffix.lower()
    if suffix in _EXT_FORMAT:
        return _EXT_FORMAT[suffix]
    return ""


def _decode_audio(value, mime: str, filename: str = "") -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError("请提供录音数据")
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise ValueError("录音数据无效") from None
    if not raw or len(raw) > AUDIO_LIMIT:
        raise ValueError("录音超出大小限制")
    kind = _detect_format(raw, mime, filename)
    if not kind:
        raise ValueError("暂不支持该录音格式。" + _supported_format_text())
    if kind != "wav" and not shutil.which("ffmpeg"):
        raise ValueError(FFMPEG_GUIDE)
    return raw


def _ensure_wav(audio: bytes) -> bytes:
    if _magic_format(audio) == "wav" or audio[:4] == b"RIFF":
        return audio
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError(FFMPEG_GUIDE)
    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / "in.bin"
        dst = Path(temp) / "out.wav"
        src.write_bytes(audio)
        code, _stdout, _stderr = _run_command(
            [ffmpeg, "-y", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
            timeout=_remaining_timeout(),
        )
        if code != 0 or not dst.is_file():
            raise ValueError("无法转换录音格式。" + _supported_format_text() + "也可先按下面步骤在本机转成 WAV。\n" + FFMPEG_GUIDE)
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


def _segment_seconds() -> int:
    return _env_int("RESOFT_ASR_SEGMENT_SECONDS", 30, 1, 120)


def _segment_timeout() -> int:
    return _env_int("RESOFT_ASR_TIMEOUT", 60, 1, 600)


def _job_timeout() -> int:
    return _env_int("RESOFT_ASR_JOB_TIMEOUT", 600, 1, 3600)


def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return min(high, max(low, value))


def _job_id(value, required: bool = False) -> str:
    if value in (None, ""):
        if required:
            raise ValueError("请指定要取消的转写任务")
        return uuid.uuid4().hex[:16]
    if not isinstance(value, str) or not _JOB_ID.fullmatch(value):
        raise ValueError("转写任务编号无效")
    return value


def _prune_cancelled(now: float) -> None:
    stale = [job_id for job_id, stamp in _CANCELLED.items() if now - stamp > 60]
    for job_id in stale:
        _CANCELLED.pop(job_id, None)


def _begin_job(job_id: str) -> dict:
    job = {"cancel": threading.Event(), "proc": None}
    now = time.monotonic()
    with _JOBS_LOCK:
        _prune_cancelled(now)
        if job_id in _CANCELLED:
            _CANCELLED.pop(job_id, None)
            raise ValueError("转写已取消，访谈仍可手工录入文字")
        if job_id in _JOBS:
            raise ValueError("该转写任务仍在进行")
        _JOBS[job_id] = job
    return job


def _end_job(job_id: str) -> None:
    with _JOBS_LOCK:
        _JOBS.pop(job_id, None)


def _check_job(job: dict) -> None:
    if job["cancel"].is_set():
        raise ValueError("转写已取消，访谈仍可手工录入文字")
    deadline = getattr(_CURRENT, "deadline", None)
    if deadline is not None and time.monotonic() > deadline:
        raise ValueError("转写超时，访谈仍可手工录入文字")


def _remaining_timeout() -> float:
    timeout = float(_segment_timeout())
    deadline = getattr(_CURRENT, "deadline", None)
    if deadline is None:
        return timeout
    remain = deadline - time.monotonic()
    if remain <= 0:
        raise ValueError("转写超时，访谈仍可手工录入文字")
    return max(0.1, min(timeout, remain))


def _close_pipes(proc: subprocess.Popen) -> None:
    for stream in (proc.stdout, proc.stderr, proc.stdin):
        if stream is not None:
            stream.close()


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()


def _finish(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        _terminate(proc)
        try:
            proc.communicate(timeout=2)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass
    _close_pipes(proc)


def _run_command(cmd: list[str], timeout: float, env: dict | None = None) -> tuple[int, bytes, bytes]:
    job = getattr(_CURRENT, "job", None)
    if job:
        _check_job(job)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if job:
        job["proc"] = proc
    deadline = time.monotonic() + timeout
    try:
        while True:
            if job and job["cancel"].is_set():
                _terminate(proc)
                raise ValueError("转写已取消，访谈仍可手工录入文字")
            remain = deadline - time.monotonic()
            if remain <= 0:
                _terminate(proc)
                raise ValueError("转写超时，访谈仍可手工录入文字")
            try:
                stdout, stderr = proc.communicate(timeout=min(0.2, remain))
            except subprocess.TimeoutExpired:
                continue
            except OSError:
                if job and job["cancel"].is_set():
                    raise ValueError("转写已取消，访谈仍可手工录入文字") from None
                raise
            if job:
                _check_job(job)
            return proc.returncode or 0, stdout or b"", stderr or b""
    finally:
        if job:
            job["proc"] = None
        _finish(proc)


def _split_wav(audio: bytes, seconds: int) -> list[bytes]:
    try:
        with wave.open(io.BytesIO(audio), "rb") as src:
            rate = src.getframerate() or 16000
            frames_per = max(1, rate * seconds)
            total = src.getnframes()
            if total <= frames_per:
                return [audio]
            chunks = []
            while src.tell() < total:
                frames = src.readframes(frames_per)
                if not frames:
                    break
                buffer = io.BytesIO()
                with wave.open(buffer, "wb") as dst:
                    dst.setnchannels(src.getnchannels())
                    dst.setsampwidth(src.getsampwidth())
                    dst.setframerate(rate)
                    dst.writeframes(frames)
                chunks.append(buffer.getvalue())
            return chunks or [audio]
    except wave.Error:
        return [audio]
