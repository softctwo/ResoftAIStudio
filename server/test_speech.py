"""语音转写与合成。使用替身，不下载模型，不访问外部服务。"""

import base64
import io
import os
import tempfile
import unittest
import wave
from unittest.mock import patch

from server import model_hub, speech


def wav_bytes() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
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

    def test_disable_external_blocks_edge(self):
        model_hub.save(
            {
                "allow_edge_tts": True,
                "disable_external": True,
                "confirmed": True,
                "reason": "演练允许在线合成",
            }
        )
        result = speech.speak({"text": "管理员已禁用外部模型。", "engine": "edge-tts", "project": "proj-a"})
        self.assertEqual(result["engine"], "sherpa-tts")
        self.assertFalse(result["external"])
