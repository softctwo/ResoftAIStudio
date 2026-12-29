"""语音转写与合成。使用替身，不下载模型，不访问外部服务。"""

import base64
import io
import os
import tempfile
import threading
import unittest
import wave
from unittest.mock import patch

from server import model_hub, speech
from server.team import Denied, Principal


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
