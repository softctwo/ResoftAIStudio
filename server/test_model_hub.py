"""模型中枢、供应商模板和失败切换。不访问真实外部服务，不使用真实密钥。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import keychain, model_hub, provider_templates


class ModelHubTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(
            os.environ,
            {
                "RESOFT_DATA_DIR": self.temp.name,
                "RESOFT_KEYCHAIN": "memory",
                "RESOFT_MODEL_HUB": "1",
                "RESOFT_MODELS_DIR": str(Path(self.temp.name) / "models"),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        keychain._MEMORY.clear()

    def test_templates_cover_required_vendors(self):
        ids = {item["id"] for item in provider_templates.TEMPLATES}
        for required in [
            "openai-compat",
            "openai",
            "anthropic",
            "gemini",
            "azure-openai",
            "deepseek",
            "bailian",
            "zhipu",
            "moonshot",
            "doubao",
            "qianfan",
            "hunyuan",
            "minimax",
            "siliconflow",
            "ollama",
            "lmstudio",
            "llamacpp",
        ]:
            self.assertIn(required, ids)
        bailian = provider_templates.by_id("bailian")
        self.assertTrue(any(plan["id"] == "coding-plan" for plan in bailian["plans"]))

    def test_secret_stays_out_of_config_and_snapshot(self):
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "lab-gateway",
                        "template": "openai-compat",
                        "base_url": "https://gateway.example.invalid/v1",
                        "model": "demo",
                        "protocol": "openai",
                    }
                ]
            }
        )
        model_hub.save_secret({"id": "lab-gateway", "secret": "sk-test-not-a-real-key"})
        raw = Path(self.temp.name, "model-hub.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-test-not-a-real-key", raw)
        snap = json.dumps(model_hub.snapshot(), ensure_ascii=False)
        self.assertNotIn("sk-test-not-a-real-key", snap)
        self.assertTrue(model_hub.snapshot()["providers"][0]["has_secret"])

    def test_plain_secret_in_config_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "明文密钥"):
            model_hub.store({"providers": [], "api_key": "sk-should-not-save"})

    def test_disable_external_skips_cloud_and_falls_back(self):
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "cloud",
                        "template": "openai",
                        "base_url": "https://api.openai.com/v1",
                        "model": "demo",
                    }
                ],
                "routes": {
                    "chat": {"primary": "cloud", "fallbacks": ["ollama"]},
                    "interpret": {"primary": "cloud", "fallbacks": []},
                    "query": {"primary": "cloud", "fallbacks": []},
                    "asr": {"primary": "funasr-local", "fallbacks": []},
                    "tts": {"primary": "sherpa-tts", "fallbacks": []},
                },
                "disable_external": True,
            }
        )
        chain = model_hub.route_chain("chat")
        self.assertTrue(all(not item.get("external") for item in chain))

    def test_generate_falls_back_after_primary_failure(self):
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "primary",
                        "template": "openai-compat",
                        "base_url": "https://primary.example.invalid/v1",
                        "model": "a",
                    },
                    {
                        "id": "backup",
                        "template": "openai-compat",
                        "base_url": "https://backup.example.invalid/v1",
                        "model": "b",
                    },
                ],
                "routes": {"chat": {"primary": "primary", "fallbacks": ["backup"]}},
            }
        )
        cfg = model_hub.load()
        cfg["disable_external"] = False
        model_hub.store(cfg)
        model_hub.save_secret({"id": "primary", "secret": "sk-primary-not-real"})
        model_hub.save_secret({"id": "backup", "secret": "sk-backup-not-real"})

        def fake_complete(provider, system, user, limit, timeout):
            if provider["id"] == "primary":
                raise ValueError("主模型失败")
            return '{"ok":"yes"}'

        with patch.object(model_hub, "complete", side_effect=fake_complete):
            result = model_hub.generate_json("sys", {"q": 1}, {"ok": {"type": "string"}}, 16)
        self.assertEqual(result, {"ok": "yes"})

    def test_external_url_must_be_https(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            model_hub.save(
                {
                    "providers": [
                        {
                            "id": "bad",
                            "template": "openai-compat",
                            "base_url": "http://example.invalid/v1",
                            "model": "x",
                        }
                    ]
                }
            )

    def test_local_provider_must_be_loopback(self):
        with self.assertRaisesRegex(ValueError, "回环"):
            model_hub.save(
                {
                    "providers": [
                        {
                            "id": "remote-ollama",
                            "template": "ollama",
                            "base_url": "http://192.168.1.8:11434/v1",
                            "model": "qwen",
                            "local": True,
                        }
                    ]
                }
            )

    def test_openai_payload_uses_bearer_from_keychain(self):
        captured = {}

        def fake_post(url, headers, body, timeout, local):
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = body
            return {"choices": [{"message": {"content": "好"}}]}

        provider = {
            "id": "openai",
            "protocol": "openai",
            "base_url": "https://api.openai.com/v1",
            "model": "demo",
            "external": True,
            "secret": "sk-mock",
            "headers": {},
        }
        with patch.object(model_hub, "_post", side_effect=fake_post):
            text = model_hub.complete(provider, "sys", "hi", 8, 5)
        self.assertEqual(text, "好")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-mock")
        self.assertTrue(captured["url"].endswith("/chat/completions"))

    def test_status_does_not_claim_default_ollama_when_unreachable(self):
        with patch.object(model_hub, "_probe_local", return_value=False):
            status = model_hub.public_status()
        self.assertFalse(status["available"])
        self.assertIn("未安装内置 GGUF 模型", status["reason"])
        self.assertIn("fetch-models.py --all", status["reason"])
        self.assertNotEqual(status["model"], "Ollama")

    def test_status_does_not_claim_builtin_when_saved_route_stays_on_unreachable_ollama(self):
        model_hub.save({"routes": {"chat": {"primary": "ollama", "fallbacks": []}}})
        with (
            patch.object(
                model_hub.local_runtime,
                "status",
                return_value={"available": True, "model": "qwen3-0.6b-q8", "reason": ""},
            ),
            patch.object(
                model_hub.local_runtime,
                "installed_llm",
                return_value={"name": "Qwen3 0.6B Q8_0"},
            ),
            patch.object(model_hub, "_probe_local", return_value=False),
        ):
            status = model_hub.public_status()
        self.assertFalse(status["available"])
        self.assertNotIn("llama.cpp", status["model"])

    def test_query_route_is_used_for_query_capability(self):
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "query-model",
                        "template": "openai-compat",
                        "base_url": "https://query.example.invalid/v1",
                        "model": "q",
                    },
                    {
                        "id": "chat-model",
                        "template": "openai-compat",
                        "base_url": "https://chat.example.invalid/v1",
                        "model": "c",
                    },
                ],
                "routes": {
                    "chat": {"primary": "chat-model", "fallbacks": []},
                    "query": {"primary": "query-model", "fallbacks": ["chat-model"]},
                },
            }
        )
        cfg = model_hub.load()
        cfg["disable_external"] = False
        model_hub.store(cfg)
        seen = []

        def fake_complete(provider, system, user, limit, timeout):
            seen.append(provider["id"])
            return '{"ok":"yes"}'

        with patch.object(model_hub, "complete", side_effect=fake_complete):
            result = model_hub.generate_json("sys", {"q": 1}, {"ok": {"type": "string"}}, 16, "query")
        self.assertEqual(result, {"ok": "yes"})
        self.assertEqual(seen, ["query-model"])

    def test_generate_json_includes_required_schema(self):
        captured = {}

        def fake_complete(provider, system, user, limit, timeout):
            captured["system"] = system
            return '{"paragraph":"1","source":"loan_id"}'

        with patch.object(model_hub, "complete", side_effect=fake_complete):
            with patch.object(model_hub, "route_chain", return_value=[{"id": "builtin-llama", "label": "本机"}]):
                result = model_hub.generate_json(
                    "sys",
                    {"q": 1},
                    {"paragraph": {"type": "string"}, "source": {"type": "string"}},
                    16,
                )
        self.assertEqual(result["paragraph"], "1")
        self.assertIn("paragraph", captured["system"])
        self.assertIn("source", captured["system"])
        self.assertIn("required", captured["system"])

    def test_updating_provider_keeps_saved_secret(self):
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "lab-gateway",
                        "template": "openai-compat",
                        "base_url": "https://gateway.example.invalid/v1",
                        "model": "demo",
                    }
                ]
            }
        )
        model_hub.save_secret({"id": "lab-gateway", "secret": "sk-test-not-a-real-key"})
        model_hub.save(
            {
                "providers": [
                    {
                        "id": "lab-gateway",
                        "template": "openai-compat",
                        "base_url": "https://gateway.example.invalid/v1",
                        "model": "demo-v2",
                    }
                ]
            }
        )
        snap = model_hub.snapshot()
        self.assertTrue(snap["providers"][0]["has_secret"])
        self.assertEqual(snap["providers"][0]["model"], "demo-v2")
        resolved = model_hub._resolve_provider(model_hub.load(), "lab-gateway")
        self.assertEqual(resolved["secret"], "sk-test-not-a-real-key")
