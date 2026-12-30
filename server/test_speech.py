"""语音转写与合成。使用替身，不下载模型，不访问外部服务。"""

import base64
import io
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from server import model_hub, speech
from server.team import Denied, Principal


def wav_bytes(seconds: float = 0.1) -> bytes:
    buffer = io.BytesIO()
    frames = max(1, int(16000 * seconds))
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


class SpeechTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(
            os.environ,
            {
                "RESOFT_DATA_DIR": self.temp.name,
                "RESOFT_SPEECH_STUB": "1",
                "RESOFT_KEYCHAIN": "memory",
            },
        )
        env.start()
        self.addCleanup(env.stop)

    def test_transcribe_stays_local(self):
        result = speech.transcribe({"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav"})
        self.assertIn("合成访谈", result["text"])
        self.assertEqual(result["engine"], "FunASR")
        self.assertTrue(result["local"])
        self.assertIn("不会上传", result["notice"])

    def test_tts_defaults_to_offline_engine(self):
        result = speech.speak({"text": "请复核合成口径说明。"})
        self.assertEqual(result["engine"], "sherpa-tts")
        self.assertFalse(result["external"])
        self.assertEqual(result["notice"], "语音在本机合成，文本不会发送到外部服务")
        raw = base64.b64decode(result["audio"])
        self.assertTrue(raw.startswith(b"RIFF"))

    def enable_edge(self, project="proj-a"):
        cfg = model_hub.load()
        cfg["disable_external"] = False
        cfg["allow_edge_tts"] = True
        cfg["routes"] = {"tts": {"primary": "edge-tts", "fallbacks": ["sherpa-tts"]}}
        model_hub.store(cfg)
        model_hub.handle(
            {
                "op": "confirmProjectEdgeTts",
                "project": project,
                "confirmed": True,
                "reason": "演练项目确认外发合成",
                "actor": "本机经办人",
            }
        )

    def test_edge_tts_requires_opt_in_and_warns(self):
        denied = speech.speak({"text": "请复核合成口径说明。", "engine": "edge-tts"})
        self.assertEqual(denied["engine"], "sherpa-tts")
        self.assertTrue(denied["fallback"])
        cfg = model_hub.load()
        cfg["disable_external"] = False
        cfg["allow_edge_tts"] = True
        cfg["routes"] = {"tts": {"primary": "edge-tts", "fallbacks": ["sherpa-tts"]}}
        model_hub.store(cfg)
        blocked = speech.speak({"text": "请复核合成口径说明。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(blocked["engine"], "sherpa-tts")
        self.assertTrue(blocked["fallback"])
        self.enable_edge("proj-a")
        allowed = speech.speak({"text": "请复核合成口径说明。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(allowed["engine"], "edge-tts")
        self.assertTrue(allowed["external"])
        self.assertEqual(allowed["notice"], "文本会发送到外部服务")
        other = speech.speak({"text": "请复核合成口径说明。", "engine": "edge-tts", "project": "proj-b"})
        self.assertEqual(other["engine"], "sherpa-tts")
        self.assertFalse(other["external"])

    def test_project_edge_tts_requires_confirm_and_writes_audit(self):
        with self.assertRaisesRegex(ValueError, "确认"):
            model_hub.handle({"op": "allowEdgeTts", "allow": True})
        model_hub.handle(
            {
                "op": "disableExternal",
                "disable": False,
                "confirmed": True,
                "reason": "演练打开外部模型",
            }
        )
        with self.assertRaisesRegex(ValueError, "确认"):
            model_hub.handle({"op": "allowEdgeTts", "allow": True})
        model_hub.handle(
            {
                "op": "allowEdgeTts",
                "allow": True,
                "confirmed": True,
                "reason": "演练允许在线合成",
                "actor": "本机管理员",
            }
        )
        with self.assertRaisesRegex(ValueError, "确认"):
            model_hub.handle({"op": "confirmProjectEdgeTts", "project": "proj-a"})
        model_hub.handle(
            {
                "op": "confirmProjectEdgeTts",
                "project": "proj-a",
                "confirmed": True,
                "reason": "演练项目确认外发合成",
                "actor": "本机经办人",
            }
        )
        audit = (model_hub.data_dir() / "model-hub-audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("允许 edge-tts", audit)
        self.assertIn("项目确认外部播报", audit)
        self.assertIn("proj-a", audit)
        self.assertNotIn("请复核合成口径说明", audit)

    def test_offline_falls_back_from_edge(self):
        self.enable_edge("proj-a")
        with patch.object(speech, "_online", return_value=False), patch.object(
            speech, "_edge_tts", side_effect=ValueError("offline")
        ):
            result = speech.speak({"text": "断网时使用离线引擎。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(result["engine"], "sherpa-tts")
        self.assertTrue(result["fallback"] or not result["external"])

    def test_edge_network_error_falls_back(self):
        self.enable_edge("proj-a")
        with patch.object(speech, "_edge_tts", side_effect=OSError("network")):
            result = speech.speak({"text": "外网失败时回退离线引擎。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(result["engine"], "sherpa-tts")
        self.assertTrue(result["fallback"])
        self.assertFalse(result["external"])

    def test_disable_external_blocks_edge(self):
        self.enable_edge("proj-a")
        model_hub.handle({"op": "disableExternal", "disable": True})
        with patch.object(speech, "_edge_tts") as edge:
            result = speech.speak({"text": "管理员已禁用外部模型。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(result["engine"], "sherpa-tts")
        self.assertFalse(result["external"])
        edge.assert_not_called()

    def test_project_consent_requires_target_project_right(self):
        self.enable_edge("proj-a")
        member = Principal("m-a", "成员甲", False, {"proj-a": "engineer"})
        reader = Principal("m-r", "只读乙", False, {"proj-a": "reader"})
        with self.assertRaises(Denied):
            model_hub.handle(
                {
                    "op": "confirmProjectEdgeTts",
                    "project": "proj-b",
                    "confirmed": True,
                    "reason": "越权确认其他项目",
                },
                member,
            )
        with self.assertRaises(Denied):
            model_hub.handle({"op": "revokeProjectEdgeTts", "project": "proj-b"}, member)
        with self.assertRaises(Denied):
            model_hub.handle(
                {
                    "op": "confirmProjectEdgeTts",
                    "project": "proj-a",
                    "confirmed": True,
                    "reason": "只读成员不能确认外发",
                },
                reader,
            )
        snap = model_hub.handle(
            {
                "op": "confirmProjectEdgeTts",
                "project": "proj-a",
                "confirmed": True,
                "reason": "本项目成员确认外发",
            },
            member,
        )
        self.assertTrue(snap["speech"]["project_edge_tts"])
        self.assertNotIn("proj-b", model_hub.load().get("edge_tts_projects") or {})

    def test_failed_project_write_keeps_audit_aligned(self):
        self.enable_edge("proj-a")
        with patch.object(model_hub, "store", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                model_hub.handle({"op": "revokeProjectEdgeTts", "project": "proj-a"})
        self.assertTrue(model_hub.project_edge_tts(model_hub.load(), "proj-a"))
        audit = (model_hub.data_dir() / "model-hub-audit.jsonl").read_text(encoding="utf-8")
        last = audit.strip().splitlines()[-1]
        self.assertIn("项目关闭未生效", last)
        self.assertIn('"allow_edge_tts": true', last)

    def test_concurrent_revoke_is_not_restored(self):
        self.enable_edge("proj-a")
        self.enable_edge("proj-b")
        gate = threading.Event()
        release = threading.Event()
        real_load = model_hub.load
        hits = {"n": 0}

        def hooked():
            cfg = real_load()
            hits["n"] += 1
            if hits["n"] == 1:
                gate.set()
                release.wait(3)
            return cfg

        errors = []

        def confirm_a():
            try:
                model_hub.handle(
                    {
                        "op": "confirmProjectEdgeTts",
                        "project": "proj-a",
                        "confirmed": True,
                        "reason": "并发确认本项目外发",
                    }
                )
            except Exception as exc:
                errors.append(exc)

        def revoke_b():
            try:
                model_hub.handle({"op": "revokeProjectEdgeTts", "project": "proj-b"})
            except Exception as exc:
                errors.append(exc)

        with patch.object(model_hub, "load", side_effect=hooked):
            worker = threading.Thread(target=confirm_a)
            worker.start()
            self.assertTrue(gate.wait(2))
            closer = threading.Thread(target=revoke_b)
            closer.start()
            release.set()
            worker.join(3)
            closer.join(3)
        self.assertFalse(errors)
        rows = real_load().get("edge_tts_projects") or {}
        self.assertIn("proj-a", rows)
        self.assertNotIn("proj-b", rows)

    def test_long_wav_is_transcribed_in_segments(self):
        seen = []

        def engine(audio: bytes) -> str:
            seen.append(len(audio))
            return f"第{len(seen)}段合成口径。"

        with patch.dict(os.environ, {"RESOFT_ASR_SEGMENT_SECONDS": "1"}), patch.object(
            speech, "_asr_engine", return_value=engine
        ):
            result = speech.transcribe(
                {"audio": base64.b64encode(wav_bytes(2.5)).decode(), "mime": "audio/wav"}
            )
        self.assertEqual(len(seen), 3)
        self.assertEqual(result["segments"], 3)
        self.assertEqual(result["text"], "第1段合成口径。第2段合成口径。第3段合成口径。")
        self.assertFalse(result.get("partial"))

    def test_transcribe_times_out_and_manual_entry_continues(self):
        def hang(audio: bytes) -> str:
            raise TimeoutError("slow")

        with patch.dict(os.environ, {"RESOFT_ASR_TIMEOUT": "1"}), patch.object(
            speech, "_asr_engine", return_value=hang
        ):
            with self.assertRaisesRegex(ValueError, "超时"):
                speech.transcribe({"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav"})
        again = speech.transcribe({"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav"})
        self.assertIn("合成访谈", again["text"])
        self.assertTrue(speech.status()["asr"]["available"])

    def test_slow_command_is_killed_on_timeout(self):
        with self.assertRaisesRegex(ValueError, "超时"):
            speech._run_command(
                ["python3", "-c", "import time; time.sleep(8)"],
                timeout=0.4,
            )

    def test_transcribe_can_be_cancelled(self):
        started = threading.Event()
        release = threading.Event()

        def hang(audio: bytes) -> str:
            started.set()
            release.wait(4)
            return "不应写入的合成口径。"

        errors = []
        results = []

        def worker():
            try:
                results.append(
                    speech.transcribe(
                        {
                            "audio": base64.b64encode(wav_bytes()).decode(),
                            "mime": "audio/wav",
                            "job": "job-cancel-1",
                        }
                    )
                )
            except Exception as exc:
                errors.append(exc)

        with patch.object(speech, "_asr_engine", return_value=hang):
            thread = threading.Thread(target=worker)
            thread.start()
            self.assertTrue(started.wait(2))
            cancelled = model_hub.handle({"op": "cancelTranscribe", "job": "job-cancel-1"})
            self.assertTrue(cancelled["cancelled"])
            release.set()
            thread.join(3)
        self.assertFalse(results)
        self.assertEqual(len(errors), 1)
        self.assertIn("取消", str(errors[0]))
        self.assertIn("手工", str(errors[0]))
        again = speech.transcribe({"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav"})
        self.assertIn("合成访谈", again["text"])

    def test_cancel_before_start_blocks_transcribe(self):
        cancelled = model_hub.handle({"op": "cancelTranscribe", "job": "job-early-1"})
        self.assertTrue(cancelled["cancelled"])
        with self.assertRaisesRegex(ValueError, "取消"):
            speech.transcribe(
                {
                    "audio": base64.b64encode(wav_bytes()).decode(),
                    "mime": "audio/wav",
                    "job": "job-early-1",
                }
            )
        again = speech.transcribe({"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav"})
        self.assertIn("合成访谈", again["text"])

    def test_cancel_during_command_keeps_finished_segments(self):
        started = threading.Event()
        calls = {"n": 0}

        def engine(audio: bytes) -> str:
            calls["n"] += 1
            if calls["n"] == 1:
                return "第一段合成口径。"
            started.set()
            speech._run_command(["python3", "-c", "import time; time.sleep(8)"], timeout=6)
            return "第二段不应出现。"

        results = []
        errors = []

        def worker():
            try:
                results.append(
                    speech.transcribe(
                        {
                            "audio": base64.b64encode(wav_bytes(2.2)).decode(),
                            "mime": "audio/wav",
                            "job": "job-pipe-1",
                        }
                    )
                )
            except Exception as exc:
                errors.append(exc)

        with patch.dict(os.environ, {"RESOFT_ASR_SEGMENT_SECONDS": "1"}), patch.object(
            speech, "_asr_engine", return_value=engine
        ):
            thread = threading.Thread(target=worker)
            thread.start()
            self.assertTrue(started.wait(2))
            time.sleep(0.2)
            model_hub.handle({"op": "cancelTranscribe", "job": "job-pipe-1"})
            thread.join(4)
        self.assertFalse(errors, errors)
        self.assertEqual(results[0]["text"], "第一段合成口径。")
        self.assertTrue(results[0]["partial"])
        self.assertIn("手工", results[0]["notice"])

    def test_timeout_keeps_finished_segments(self):
        calls = {"n": 0}

        def engine(audio: bytes) -> str:
            calls["n"] += 1
            if calls["n"] == 1:
                return "第一段合成口径。"
            raise TimeoutError("slow")

        with patch.dict(os.environ, {"RESOFT_ASR_SEGMENT_SECONDS": "1"}), patch.object(
            speech, "_asr_engine", return_value=engine
        ):
            result = speech.transcribe(
                {"audio": base64.b64encode(wav_bytes(2.2)).decode(), "mime": "audio/wav"}
            )
        self.assertTrue(result["partial"])
        self.assertEqual(result["text"], "第一段合成口径。")
        self.assertIn("手工", result["notice"])

    def encoded_bytes(self, suffix: str) -> bytes:
        if not shutil.which("ffmpeg"):
            self.skipTest("本机无 ffmpeg，跳过真实转码样例")
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / "clip.wav"
            dst = Path(temp) / f"clip{suffix}"
            src.write_bytes(wav_bytes())
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(src), str(dst)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return dst.read_bytes()

    def hide_ffmpeg(self):
        real = shutil.which

        def which(name, *args, **kwargs):
            if name == "ffmpeg":
                return None
            return real(name, *args, **kwargs)

        return patch.object(speech.shutil, "which", side_effect=which)

    def test_status_lists_formats_and_ffmpeg_guide(self):
        info = speech.status()
        labels = [item["label"] for item in info["formats"]]
        self.assertEqual(labels[0], "WAV")
        for label in ("WebM", "Ogg", "MP3", "M4A", "MP4", "AAC", "FLAC"):
            self.assertIn(label, labels)
        self.assertIn("ffmpeg", info)
        guide = info["ffmpeg_guide"]
        self.assertIn("ffmpeg -version", guide)
        self.assertIn("apt-get install ffmpeg", guide)
        self.assertIn("brew install ffmpeg", guide)
        self.assertIn("winget install ffmpeg", guide)
        self.assertIn("ffmpeg -y -i", guide)
        self.assertIn("手工", guide)

    def test_wav_works_without_ffmpeg(self):
        with self.hide_ffmpeg():
            result = speech.transcribe(
                {"audio": base64.b64encode(wav_bytes()).decode(), "mime": "audio/wav", "filename": "clip.wav"}
            )
        self.assertIn("合成访谈", result["text"])

    def test_mp3_without_ffmpeg_gives_local_steps(self):
        audio = base64.b64encode(self.encoded_bytes(".mp3")).decode()
        with self.hide_ffmpeg():
            with self.assertRaises(ValueError) as raised:
                speech.transcribe({"audio": audio, "mime": "audio/mpeg", "filename": "会议导出.mp3"})
        message = str(raised.exception)
        self.assertIn("ffmpeg", message)
        self.assertIn("apt-get install ffmpeg", message)
        self.assertIn("brew install ffmpeg", message)
        self.assertIn("winget install ffmpeg", message)
        self.assertIn("ffmpeg -y -i", message)
        self.assertIn("手工", message)

    def test_mp3_transcribes_when_ffmpeg_present(self):
        result = speech.transcribe(
            {
                "audio": base64.b64encode(self.encoded_bytes(".mp3")).decode(),
                "mime": "audio/mpeg",
                "filename": "会议导出.mp3",
            }
        )
        self.assertIn("合成访谈", result["text"])

    def test_m4a_filename_is_accepted_when_mime_missing(self):
        audio = base64.b64encode(self.encoded_bytes(".m4a")).decode()
        result = speech.transcribe({"audio": audio, "mime": "", "filename": "会议导出.m4a"})
        self.assertIn("合成访谈", result["text"])
        with self.hide_ffmpeg():
            with self.assertRaisesRegex(ValueError, "ffmpeg"):
                speech.transcribe({"audio": audio, "mime": "", "filename": "会议导出.m4a"})

    def test_unsupported_format_lists_supported_formats(self):
        with self.assertRaises(ValueError) as raised:
            speech.transcribe(
                {
                    "audio": base64.b64encode(b"not-an-audio-clip").decode(),
                    "mime": "audio/midi",
                    "filename": "clip.mid",
                }
            )
        message = str(raised.exception)
        self.assertIn("WAV", message)
        self.assertIn("MP3", message)
        self.assertIn("M4A", message)
