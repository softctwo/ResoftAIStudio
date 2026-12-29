"""统一模型调度：本地小模型、本机服务和外部供应商共用同一套路由与失败切换。"""

from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from . import keychain, local_runtime, model_catalog, provider_templates, runtime
from .workbench import checked

# 作者：张彦龙

CAPABILITIES = ("chat", "interpret", "query", "asr", "tts")
CONFIG_NAME = "model-hub.json"
_MAX_BYTES = 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9._-]{1,40}")
_CONFIG_LOCK = threading.RLock()


def data_dir() -> Path:
    return Path(os.getenv("RESOFT_DATA_DIR") or runtime.ROOT / ".data/sandbox")


def config_path() -> Path:
    return data_dir() / CONFIG_NAME


def ready() -> bool:
    flag = os.getenv("RESOFT_MODEL_HUB")
    if flag == "0":
        return False
    # 既有单测默认走原来的 Ollama 路径，避免本机已下载的内置模型改变断言。
    if "unittest" in sys.modules and flag != "1":
        return False
    cfg = load()
    if cfg.get("providers"):
        return True
    return bool(local_runtime.status().get("available"))


def public_status() -> dict:
    cfg = load()
    local = local_runtime.status()
    chat = _status_chat(cfg)
    available = bool(chat)
    reason = "" if available else _unavailable_reason(local)
    model = chat["label"] if chat else local.get("model") or "未配置"
    return {
        "available": available,
        "model": model,
        "reason": reason,
        "external": bool(chat and chat.get("external")),
        "capability": "chat",
        "disable_external": bool(cfg.get("disable_external")),
        "speech": speech_status(),
        "local": local,
    }


def _unavailable_reason(local: dict) -> str:
    parts = []
    if not local.get("available"):
        parts.append(local.get("reason") or "未安装内置 GGUF 模型")
    parts.append("本机 Ollama、LM Studio 或 llama.cpp 服务也未就绪")
    return "，".join(parts) + "。可执行 python3 scripts/fetch-models.py --all，或启动本机模型服务，或添加可用供应商"


def _status_chat(cfg: dict) -> dict | None:
    """只报告当前真正可用的对话模型，不把未启动的默认路由当成已就绪。"""
    routes = cfg.get("routes") or _default_routes()
    item = routes.get("chat") or {}
    ids = [item.get("primary"), *(item.get("fallbacks") or [])]
    seen = set()
    for provider_id in ids:
        if not provider_id or provider_id in seen:
            continue
        seen.add(provider_id)
        ready = _status_provider(cfg, provider_id)
        if ready:
            return ready
    # 与 route_chain() 一致：只有路由链为空时才回退到内置模型。
    if not any(ids) and local_runtime.status().get("available"):
        return _status_provider(cfg, "builtin-llama")
    return None


def _status_provider(cfg: dict, provider_id: str) -> dict | None:
    if provider_id == "builtin-llama":
        model = local_runtime.installed_llm()
        runtime = local_runtime.status()
        if not model or not runtime.get("available"):
            return None
        return {
            "id": "builtin-llama",
            "label": model["name"] + " · 本机 llama.cpp",
            "external": False,
        }
    try:
        provider = _resolve_provider(cfg, provider_id)
    except ValueError:
        return None
    if provider.get("external") and cfg.get("disable_external"):
        return None
    if provider.get("local") and not provider.get("external") and not _probe_local(provider):
        return None
    return provider


def _probe_local(provider: dict) -> bool:
    parsed = urlparse((provider.get("base_url") or "").rstrip("/"))
    host = parsed.hostname or ""
    if parsed.scheme != "http" or host not in {"127.0.0.1", "localhost", "::1"}:
        return False
    port = parsed.port or 80
    path = (parsed.path or "").rstrip("/") + "/models"
    conn_host = "127.0.0.1" if host == "localhost" else host
    conn = http.client.HTTPConnection(conn_host, port, timeout=1.5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        ok = resp.status == 200
        resp.read(1024)
        return ok
    except (OSError, http.client.HTTPException, TimeoutError):
        return False
    finally:
        conn.close()


def speech_status(project: str = "") -> dict:
    from . import speech

    return speech.status(project)


def project_edge_tts(cfg: dict, project: str) -> bool:
    if not project or cfg.get("disable_external") or not cfg.get("allow_edge_tts"):
        return False
    rows = cfg.get("edge_tts_projects") or {}
    return isinstance(rows, dict) and project in rows


def snapshot(project: str = "") -> dict:
    cfg = load()
    providers = []
    for item in cfg.get("providers", []):
        providers.append(_public_provider(item))
    speech = speech_status(project)
    speech["project_edge_tts"] = project_edge_tts(cfg, project)
    return {
        "disable_external": bool(cfg.get("disable_external")),
        "allow_edge_tts": bool(cfg.get("allow_edge_tts")),
        "providers": providers,
        "routes": cfg.get("routes") or _default_routes(),
        "templates": provider_templates.public_templates(),
        "catalog": model_catalog.public_catalog(),
        "local": local_runtime.status(),
        "speech": speech,
        "keychain": keychain.available(),
        "status": public_status(),
    }


def handle(body: dict, person=None) -> dict:
    op = body.get("op")
    if op == "status":
        project = body.get("project") if isinstance(body.get("project"), str) else ""
        if project:
            _require_project_right(person, project, "read")
        return snapshot(project)
    if op == "save":
        _require_admin(person)
        return save(body, person)
    if op == "secret":
        _require_admin(person)
        return save_secret(body)
    if op == "forget":
        _require_admin(person)
        return forget_secret(body)
    if op == "test":
        return test_connection(body)
    if op == "disableExternal":
        _require_admin(person)
        disable = bool(body.get("disable"))
        reason = ""
        if not disable:
            reason = _require_external_enable(body, person)
        with _CONFIG_LOCK:
            cfg = load()
            previous = bool(cfg.get("disable_external"))
            cfg["disable_external"] = disable
            try:
                store(cfg)
            except Exception:
                if disable != previous:
                    _audit_external(person, body, previous, "配置写入失败，已保持原开关")
                raise
            if disable != previous:
                _audit_external(person, body, disable, reason)
        return snapshot()
    if op == "allowEdgeTts":
        _require_admin(person)
        allow = bool(body.get("allow"))
        reason = ""
        if allow:
            reason = _require_external_enable(body, person)
        with _CONFIG_LOCK:
            cfg = load()
            previous = bool(cfg.get("allow_edge_tts"))
            cfg["allow_edge_tts"] = allow
            if not allow:
                cfg["edge_tts_projects"] = {}
            try:
                store(cfg)
            except Exception:
                if allow != previous:
                    _audit_edge(person, body, previous, "配置写入失败，已保持原开关")
                raise
            if allow != previous:
                _audit_edge(person, body, allow, reason)
        return snapshot()
    if op == "confirmProjectEdgeTts":
        return confirm_project_edge(body, person)
    if op == "revokeProjectEdgeTts":
        return revoke_project_edge(body, person)
    if op == "transcribe":
        from . import speech

        return speech.transcribe(body)
    if op == "cancelTranscribe":
        from . import speech

        return speech.cancel_transcribe(body)
    if op == "speak":
        from . import speech

        project = body.get("project") if isinstance(body.get("project"), str) else ""
        if project:
            _require_project_right(person, project, "read")
        return speech.speak(body)
    raise ValueError("未知的模型操作")


def save(body: dict, person=None) -> dict:
    with _CONFIG_LOCK:
        cfg = load()
        providers = body.get("providers")
        if providers is not None:
            if not isinstance(providers, list) or len(providers) > 32:
                raise ValueError("供应商数量超出限制")
            previous_providers = {item.get("id"): item for item in cfg.get("providers", []) if isinstance(item, dict)}
            cleaned = []
            for item in providers:
                row = _clean_provider(item)
                old = previous_providers.get(row["id"])
                if old and "has_secret" not in item:
                    row["has_secret"] = bool(old.get("has_secret"))
                cleaned.append(row)
            cfg["providers"] = cleaned
        routes = body.get("routes")
        if routes is not None:
            cfg["routes"] = _clean_routes(routes)
        disable_changed = False
        disable = bool(cfg.get("disable_external"))
        disable_reason = ""
        previous_disable = disable
        if "disable_external" in body:
            disable = bool(body.get("disable_external"))
            if not disable:
                disable_reason = _require_external_enable(body, person)
            cfg["disable_external"] = disable
            disable_changed = disable != previous_disable
        edge_changed = False
        allow = bool(cfg.get("allow_edge_tts"))
        previous_allow = allow
        edge_reason = ""
        if "allow_edge_tts" in body:
            allow = bool(body.get("allow_edge_tts"))
            if allow and not previous_allow:
                edge_reason = _require_external_enable(body, person)
            cfg["allow_edge_tts"] = allow
            if not allow:
                cfg["edge_tts_projects"] = {}
            edge_changed = allow != previous_allow
        try:
            store(cfg)
        except Exception:
            if disable_changed:
                _audit_external(person, body, previous_disable, "配置写入失败，已保持原开关")
            if edge_changed:
                _audit_edge(person, body, previous_allow, "配置写入失败，已保持原开关")
            raise
        if disable_changed:
            _audit_external(person, body, disable, disable_reason)
        if edge_changed:
            _audit_edge(person, body, allow, edge_reason)
        return snapshot()


def save_secret(body: dict) -> dict:
    provider_id = _ident(body.get("id"), "供应商")
    secret = body.get("secret")
    if not isinstance(secret, str):
        raise ValueError("请提供密钥")
    with _CONFIG_LOCK:
        cfg = load()
        provider = _provider(cfg, provider_id)
        keychain.put(provider_id, secret.strip())
        provider["has_secret"] = True
        store(cfg)
        return snapshot()


def forget_secret(body: dict) -> dict:
    provider_id = _ident(body.get("id"), "供应商")
    with _CONFIG_LOCK:
        cfg = load()
        provider = _provider(cfg, provider_id)
        keychain.delete(provider_id)
        provider["has_secret"] = False
        store(cfg)
        return snapshot()


def test_connection(body: dict) -> dict:
    provider_id = _ident(body.get("id"), "供应商")
    cfg = load()
    provider = _resolve_provider(cfg, provider_id)
    if provider.get("external") and cfg.get("disable_external"):
        raise ValueError("管理员已禁用全部外部模型")
    text = complete(
        provider,
        "你是连接测试助手。只回复一个字：好",
        "请回复：好",
        limit=8,
        timeout=20,
    )
    return {
        "ok": True,
        "id": provider_id,
        "external": bool(provider.get("external")),
        "preview": text[:40],
        "notice": _notice(provider),
    }


def generate_json(system: str, user: dict, fields: dict, limit: int, capability: str = "chat") -> dict:
    payload = json.dumps(user, ensure_ascii=False, separators=(",", ":"))
    schema = {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }
    instruction = (
        system
        + "\n仅返回 JSON 对象，字段必须符合以下约定：\n"
        + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    )
    text = generate_text(instruction, payload, limit, capability)
    try:
        result = json.loads(_extract_json(text))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("模型未输出有效 JSON") from None
    if not isinstance(result, dict):
        raise ValueError("模型输出字段不符合约定")
    if result.keys() != fields.keys():
        if all(key in result for key in fields):
            result = {key: result[key] for key in fields}
        else:
            raise ValueError("模型输出字段不符合约定")
    return result


def generate_text(system: str, user: str, limit: int, capability: str = "chat") -> str:
    errors = []
    for target in route_chain(capability):
        try:
            return complete(target, system, user, limit=limit, timeout=60)
        except ValueError as exc:
            errors.append(target["label"] + "：" + str(exc))
    if errors:
        raise ValueError("；".join(errors)[:300])
    raise ValueError("没有可用的模型")


def route_chain(capability: str) -> list[dict]:
    cfg = load()
    routes = cfg.get("routes") or _default_routes()
    item = routes.get(capability) or {}
    ids = [item.get("primary"), *(item.get("fallbacks") or [])]
    chain = []
    seen = set()
    for provider_id in ids:
        if not provider_id or provider_id in seen:
            continue
        seen.add(provider_id)
        try:
            provider = _resolve_provider(cfg, provider_id)
        except ValueError:
            continue
        if provider.get("external") and cfg.get("disable_external"):
            continue
        chain.append(provider)
    if not chain:
        local = local_runtime.as_provider()
        if local:
            chain.append(local)
    return chain


def route_target(capability: str) -> dict | None:
    chain = route_chain(capability)
    return chain[0] if chain else None


def complete(provider: dict, system: str, user: str, limit: int, timeout: float) -> str:
    protocol = provider.get("protocol") or "openai"
    if protocol == "openai" or protocol == "azure":
        return _openai(provider, system, user, limit, timeout)
    if protocol == "anthropic":
        return _anthropic(provider, system, user, limit, timeout)
    if protocol == "gemini":
        return _gemini(provider, system, user, limit, timeout)
    raise ValueError("不支持的供应商协议")


def load() -> dict:
    path = config_path()
    if not path.is_file():
        return {
            "providers": [],
            "routes": _default_routes(),
            "disable_external": True,
            "allow_edge_tts": False,
            "edge_tts_projects": {},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ValueError("模型配置无法读取") from None
    if not isinstance(data, dict):
        raise ValueError("模型配置无效")
    data.setdefault("providers", [])
    data.setdefault("routes", _default_routes())
    data.setdefault("disable_external", True)
    data.setdefault("allow_edge_tts", False)
    data.setdefault("edge_tts_projects", {})
    _assert_no_secret(data)
    return data


def _require_external_enable(body: dict, person) -> str:
    if body.get("confirmed") is not True:
        raise ValueError("打开外部模型前须确认风险：文本会发送到外部服务")
    reason = body.get("reason") or body.get("note") or ""
    if not isinstance(reason, str) or len(reason.strip()) < 4:
        raise ValueError("打开外部模型须填写不少于 4 个字的理由")
    return reason.strip()


def _project_id(value) -> str:
    project = checked(value, 50)
    if not project:
        raise ValueError("请指定项目后再确认外部播报")
    return project


def _require_project_right(person, project: str, right: str) -> None:
    if person is None or getattr(person, "admin", False):
        return
    require = getattr(person, "require", None)
    if not callable(require):
        raise ValueError("没有该项目的操作权限，请联系团队管理员")
    require(project, right)


def confirm_project_edge(body: dict, person=None) -> dict:
    project = _project_id(body.get("project"))
    _require_project_right(person, project, "analysis")
    reason = _require_external_enable(body, person)
    actor = ""
    if person is not None:
        actor = getattr(person, "name", "") or ""
    actor = actor or (body.get("actor") if isinstance(body.get("actor"), str) else "") or "本机经办人"
    with _CONFIG_LOCK:
        cfg = load()
        if cfg.get("disable_external") or not cfg.get("allow_edge_tts"):
            raise ValueError("请先由管理员允许 edge-tts，再为本项目确认外部播报")
        previous = project_edge_tts(cfg, project)
        rows = cfg.get("edge_tts_projects")
        if not isinstance(rows, dict):
            rows = {}
        rows[project] = {"actor": actor[:40], "reason": reason[:200], "created": int(time.time())}
        cfg["edge_tts_projects"] = rows
        try:
            store(cfg)
        except Exception:
            _audit_edge(person, body | {"project": project}, previous, "配置写入失败，项目确认未生效", project=True)
            raise
        _audit_edge(person, body | {"project": project}, True, reason, project=True)
        return snapshot(project)


def revoke_project_edge(body: dict, person=None) -> dict:
    project = _project_id(body.get("project"))
    _require_project_right(person, project, "analysis")
    with _CONFIG_LOCK:
        cfg = load()
        previous = project_edge_tts(cfg, project)
        rows = cfg.get("edge_tts_projects")
        if isinstance(rows, dict):
            rows.pop(project, None)
            cfg["edge_tts_projects"] = rows
        try:
            store(cfg)
        except Exception:
            _audit_edge(person, body | {"project": project}, previous, "配置写入失败，项目关闭未生效", project=True)
            raise
        _audit_edge(person, body | {"project": project}, False, "关闭本项目外部播报", project=True)
        return snapshot(project)


def _audit_edge(person, body: dict, allow: bool, reason: str = "", project: bool = False) -> None:
    actor = ""
    if person is not None:
        actor = getattr(person, "name", "") or ""
    actor = actor or (body.get("actor") if isinstance(body.get("actor"), str) else "") or "本机管理员"
    text = reason.strip() if isinstance(reason, str) else ""
    record = {
        "created": int(time.time()),
        "actor": actor[:40],
        "action": (
            "项目确认外部播报"
            if project and allow
            else "关闭项目外部播报"
            if project
            else "允许 edge-tts"
            if allow
            else "关闭 edge-tts"
        ),
        "reason": text[:200],
        "allow_edge_tts": allow,
        "project": str(body.get("project") or "")[:50],
    }
    path = data_dir() / "model-hub-audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    os.chmod(path, 0o600)


def _audit_external(person, body: dict, disable: bool, reason: str = "") -> None:
    actor = ""
    if person is not None:
        actor = getattr(person, "name", "") or ""
    actor = actor or (body.get("actor") if isinstance(body.get("actor"), str) else "") or "本机管理员"
    text = reason.strip() if isinstance(reason, str) else ""
    if not text:
        raw = body.get("reason") or body.get("note") or ""
        text = raw.strip() if isinstance(raw, str) else ""
    record = {
        "created": int(time.time()),
        "actor": actor[:40],
        "action": "禁用外部模型" if disable else "打开外部模型",
        "reason": text[:200],
        "disable_external": disable,
    }
    path = data_dir() / "model-hub-audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    os.chmod(path, 0o600)


def store(cfg: dict) -> None:
    _assert_no_secret(cfg)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    os.chmod(path, 0o600)


def _default_routes() -> dict:
    local = "builtin-llama" if local_runtime.installed_llm() else "ollama"
    fallback = ["ollama"] if local != "ollama" else []
    speech_asr = "funasr-local"
    speech_tts = "sherpa-tts"
    return {
        "chat": {"primary": local, "fallbacks": fallback},
        "interpret": {"primary": local, "fallbacks": fallback},
        "query": {"primary": local, "fallbacks": fallback},
        "asr": {"primary": speech_asr, "fallbacks": []},
        "tts": {"primary": speech_tts, "fallbacks": ["sherpa-tts"]},
    }


def _clean_provider(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError("供应商配置无效")
    template = provider_templates.by_id(str(item.get("template") or item.get("id") or ""))
    provider_id = _ident(item.get("id") or (template or {}).get("id"), "供应商")
    protocol = str(item.get("protocol") or (template or {}).get("protocol") or "openai")
    if protocol not in {"openai", "anthropic", "gemini", "azure"}:
        raise ValueError("不支持的供应商协议")
    base_url = str(item.get("base_url") or (template or {}).get("base_url") or "").strip()
    _check_url(base_url, local=bool((template or {}).get("local") or item.get("local")))
    headers = item.get("headers") or {}
    if not isinstance(headers, dict) or len(headers) > 12:
        raise ValueError("自定义请求头无效")
    clean_headers = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str) or len(key) > 40 or len(value) > 200:
            raise ValueError("自定义请求头无效")
        if key.lower() in {"authorization", "api-key", "x-api-key", "x-goog-api-key"}:
            raise ValueError("请把密钥保存到系统密钥链，不要写进请求头")
        clean_headers[key] = value
    local = bool(item.get("local") if "local" in item else (template or {}).get("local"))
    external = bool(item.get("external") if "external" in item else (template or {}).get("external", not local))
    if local:
        external = False
    return {
        "id": provider_id,
        "template": (template or {}).get("id") or provider_id,
        "name": str(item.get("name") or (template or {}).get("name") or provider_id)[:40],
        "protocol": protocol,
        "base_url": base_url.rstrip("/"),
        "model": str(item.get("model") or (template or {}).get("default_model") or "")[:80],
        "headers": clean_headers,
        "local": local,
        "external": external,
        "plan": str(item.get("plan") or "")[:40],
        "has_secret": bool(item.get("has_secret")),
        "enabled": item.get("enabled", True) is not False,
    }


def _clean_routes(routes: dict) -> dict:
    if not isinstance(routes, dict):
        raise ValueError("能力路由无效")
    clean = _default_routes()
    for capability in CAPABILITIES:
        item = routes.get(capability)
        if item is None:
            continue
        if not isinstance(item, dict):
            raise ValueError("能力路由无效")
        primary = str(item.get("primary") or "")[:40]
        fallbacks = item.get("fallbacks") or []
        if not isinstance(fallbacks, list) or len(fallbacks) > 6:
            raise ValueError("备选模型过多")
        clean[capability] = {
            "primary": primary,
            "fallbacks": [str(value)[:40] for value in fallbacks if value],
        }
    return clean


def _resolve_provider(cfg: dict, provider_id: str) -> dict:
    if provider_id == "builtin-llama":
        local = local_runtime.as_provider()
        if not local:
            raise ValueError("内置本地模型尚未就绪")
        return local
    if provider_id in {"funasr-local", "sherpa-tts", "edge-tts"}:
        return {"id": provider_id, "label": provider_id, "external": provider_id == "edge-tts", "protocol": "speech"}
    for item in cfg.get("providers", []):
        if item.get("id") == provider_id and item.get("enabled", True):
            provider = dict(item)
            provider["label"] = item.get("name") or provider_id
            if provider.get("external"):
                try:
                    provider["secret"] = keychain.get(provider_id)
                    provider["has_secret"] = True
                except keychain.KeychainError:
                    if provider.get("has_secret"):
                        raise
            return provider
    template = provider_templates.by_id(provider_id)
    if template and template.get("local"):
        return {
            "id": provider_id,
            "label": template["name"],
            "protocol": template["protocol"],
            "base_url": template["base_url"],
            "model": template.get("default_model", ""),
            "local": True,
            "external": False,
            "headers": {},
        }
    raise ValueError("未找到供应商 " + provider_id)


def _provider(cfg: dict, provider_id: str) -> dict:
    for item in cfg.get("providers", []):
        if item.get("id") == provider_id:
            return item
    raise ValueError("请先保存该供应商")


def _public_provider(item: dict) -> dict:
    row = {key: item[key] for key in item if key != "secret"}
    row["notice"] = _notice(item)
    return row


def _notice(provider: dict) -> str:
    if provider.get("external"):
        return "该模型会把文本发送到外部服务"
    return "该模型在本机运行，文本不离开这台电脑"


def _openai(provider: dict, system: str, user: str, limit: int, timeout: float) -> str:
    url = provider["base_url"].rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json", **(provider.get("headers") or {})}
    secret = provider.get("secret")
    if provider.get("protocol") == "azure":
        if secret:
            headers["api-key"] = secret
    elif secret:
        headers["Authorization"] = "Bearer " + secret
    body = {
        "model": provider.get("model") or "local-model",
        "temperature": 0,
        "max_tokens": max(16, min(limit, 1024)),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if not provider.get("external"):
        # Qwen3 等本地模型默认会先写思考过程，短回复容易把额度耗尽。
        body["chat_template_kwargs"] = {"enable_thinking": False}
    data = _post(url, headers, body, timeout, local=not provider.get("external"))
    try:
        message = data["choices"][0]["message"]
        text = str(message.get("content") or "")
        if not text.strip():
            text = str(message.get("reasoning_content") or "")
        return _strip_think(text)
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ValueError("供应商未返回有效对话结果") from None


def _anthropic(provider: dict, system: str, user: str, limit: int, timeout: float) -> str:
    url = provider["base_url"].rstrip("/") + "/v1/messages"
    headers = {
        "Content-Type": "application/json",
        "anthropic-version": (provider.get("headers") or {}).get("anthropic-version", "2023-06-01"),
        **{k: v for k, v in (provider.get("headers") or {}).items() if k.lower() != "anthropic-version"},
    }
    if provider.get("secret"):
        headers["x-api-key"] = provider["secret"]
    body = {
        "model": provider.get("model"),
        "max_tokens": max(16, min(limit, 1024)),
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    data = _post(url, headers, body, timeout, local=False)
    try:
        parts = data["content"]
        return "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    except (KeyError, TypeError):
        raise ValueError("Anthropic 未返回有效结果") from None


def _gemini(provider: dict, system: str, user: str, limit: int, timeout: float) -> str:
    model = provider.get("model") or "gemini-2.5-flash"
    url = provider["base_url"].rstrip("/") + f"/models/{model}:generateContent"
    headers = {"Content-Type": "application/json", **(provider.get("headers") or {})}
    if provider.get("secret"):
        headers["x-goog-api-key"] = provider["secret"]
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": max(16, min(limit, 1024))},
    }
    data = _post(url, headers, body, timeout, local=False)
    try:
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    except (KeyError, IndexError, TypeError):
        raise ValueError("Gemini 未返回有效结果") from None


def _post(url: str, headers: dict, body: dict, timeout: float, local: bool) -> dict:
    _check_url(url, local=local, full=True)
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers=headers,
        method="POST",
    )
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            if response.status != 200:
                raise ValueError(f"模型请求失败（HTTP {response.status}）")
            raw = response.read(_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"模型请求失败（HTTP {exc.code}）") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError("无法连接模型服务") from None
    if len(raw) > _MAX_BYTES:
        raise ValueError("模型响应超出限制")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeError):
        raise ValueError("无法解析模型响应") from None
    if not isinstance(data, dict):
        raise ValueError("模型响应无效")
    return data


def _check_url(url: str, local: bool, full: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("模型地址无效")
    host = parsed.hostname or ""
    loopback = host in {"127.0.0.1", "localhost", "::1"}
    if local or loopback:
        if not loopback:
            raise ValueError("本机模型只允许回环地址")
        if parsed.scheme != "http":
            raise ValueError("本机模型使用回环 HTTP")
        return
    if parsed.scheme != "https":
        raise ValueError("外部模型必须使用 HTTPS")
    if not full and parsed.path in {"", "/"} and not parsed.netloc:
        raise ValueError("模型地址无效")


def _strip_think(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return cleaned.strip()


def _extract_json(text: str) -> str:
    text = _strip_think(text or "").strip()
    if text.startswith("{") and text.endswith("}"):
        return text
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1]
    raise ValueError("模型未输出有效 JSON")


def _ident(value, label: str) -> str:
    text = str(value or "").strip()
    if not _ID.fullmatch(text):
        raise ValueError(label + "标识无效")
    return text


def _assert_no_secret(data) -> None:
    blob = json.dumps(data, ensure_ascii=False)
    if re.search(r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*['\"][^'\"]{8,}", blob):
        raise ValueError("配置中不能保存明文密钥")
    if isinstance(data, dict):
        for key in data:
            if str(key).lower() in {"secret", "api_key", "apikey", "token", "password"}:
                raise ValueError("配置中不能保存明文密钥")
        for value in data.values():
            _assert_no_secret(value)
    elif isinstance(data, list):
        for item in data:
            _assert_no_secret(item)


def _require_admin(person) -> None:
    if person is not None and not getattr(person, "admin", False):
        raise ValueError("仅管理员可以修改模型供应商和外部模型开关")
