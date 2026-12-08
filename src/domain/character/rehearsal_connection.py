"""Named local connections and bounded requests for the rehearsal room."""

from __future__ import annotations

import http.client
import json
import math
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from src.core.ai_gateway import (_extract_model_ids_from_payload, _normalize_chat_url, _normalize_models_url,
                         protect_secret, unprotect_secret)
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock
from src.domain.dossier.dossier_workflow import exact_text
from src.core.safety import assert_writable_path, filesystem_path


COMPATIBILITY_MODES = ("default", "merge", "semi_strict", "strict", "single_user")
PARAMETERS = {"temperature": (0, 2), "top_p": (0, 1), "frequency_penalty": (-2, 2),
              "presence_penalty": (-2, 2), "max_tokens": (1, 32768)}
_EXTRA_PARAMS_LIMIT = 8192
_EXTRA_PARAMS_MAX_DEPTH = 5
_RESERVED_EXTRA_KEYS = {"model", "messages", "stream", "api_key", "apiKey", "authorization"}
_RESERVED_EXTRA_KEYS_LOWER = {key.lower() for key in _RESERVED_EXTRA_KEYS}
CONNECTION_ACTIONS = {"connections", "connection_save", "connection_select", "connection_delete",
                      "connection_reveal", "connection_endpoint", "connection_models", "connection_test"}
_TEST_TEXT = "连接测试。请回复：连接成功。"
_FAILURES = {"auth": "鉴权失败，请核对 API 密钥和权限。",
             "model": "模型或补全接口不可用，请核对模型名与接口地址。",
             "timeout": "请求超时，请检查网络或服务商响应。",
             "network": "无法连接模型服务，请检查地址、网络与服务状态。",
             "format": "试戏接口未返回可用的角色回复，请检查接口响应格式。",
             "list": "接口未开放模型列表或未返回可用模型，仍可手填模型名。",
             "request": "模型接口未返回可用的回复，服务商拒绝请求。请核对模型、接口和高级参数。"}
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class ProviderError(ValueError):
    def __init__(self, kind: str):
        super().__init__(_FAILURES[kind])
        self.kind = kind


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2000 or re.search(r"[\s\\\x00-\x1f]", value):
        raise ValueError("请填写有效的 API 接口地址。")
    try:
        url = urlsplit(value)
        host, _ = url.hostname, url.port
    except ValueError:
        raise ValueError("接口地址格式有误。") from None
    if (not host or "?" in value or "#" in value or url.username is not None or "%" in url.netloc
            or not (url.scheme == "https" or url.scheme == "http" and host in _LOOPBACK)):
        raise ValueError("请输入 HTTPS 接口地址。本地模型可用 localhost 或回环地址。")
    return _normalize_chat_url(value)


def _json_depth(value, depth: int = 0) -> int:
    if isinstance(value, dict):
        if not value:
            return depth + 1
        return max(_json_depth(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        if not value:
            return depth + 1
        return max(_json_depth(item, depth + 1) for item in value)
    return depth


def _parse_extra_params(value) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return {}
        try:
            parsed = json.loads(stripped)
        except (ValueError, RecursionError):
            raise ValueError("附加参数须为合法的 JSON 对象。") from None
    elif isinstance(value, dict):
        parsed = value
    else:
        raise ValueError("附加参数须为 JSON 对象（例如 {\"reasoning_effort\": \"low\"}）。")
    if not isinstance(parsed, dict):
        raise ValueError("附加参数须为 JSON 对象（例如 {\"reasoning_effort\": \"low\"}）。")
    for key in parsed:
        if not isinstance(key, str):
            raise ValueError("附加参数的字段名须为文本。")
        if key in _RESERVED_EXTRA_KEYS or key.lower() in _RESERVED_EXTRA_KEYS_LOWER:
            raise ValueError(f"附加参数不可覆盖保留字段「{key}」。")
    try:
        if _json_depth(parsed) > _EXTRA_PARAMS_MAX_DEPTH:
            raise ValueError(f"附加参数的 JSON 嵌套深度不能超过 {_EXTRA_PARAMS_MAX_DEPTH} 层。")
        encoded = json.dumps(parsed, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except ValueError:
        raise
    except (TypeError, RecursionError):
        raise ValueError("附加参数包含无法序列化为 JSON 的值。") from None
    if len(encoded) > _EXTRA_PARAMS_LIMIT:
        raise ValueError(f"附加参数序列化后不能超过 {_EXTRA_PARAMS_LIMIT} 字节。")
    return json.loads(encoded.decode("utf-8"))


def provider_input(value, *, require_model=True):
    if not isinstance(value, dict):
        raise ValueError("请填写兼容 OpenAI 的接口地址和模型。")
    base = value.get("baseURL", "")
    target = endpoint(base)
    model = value.get("model", "")
    key = value.get("apiKey", "")
    if (not isinstance(model, str) or len(model.strip()) > 240 or require_model and not model.strip()
            or not isinstance(key, str) or len(key) > 4000 or key and not re.fullmatch(r"[!-~]+", key)):
        raise ValueError("模型名或 API 密钥的格式有误。")
    mode = value.get("compatibility", "default")
    if mode not in COMPATIBILITY_MODES:
        raise ValueError("提示词后处理模式须为默认、合并连续消息、半严格、严格或单条用户消息。")
    params = value.get("parameters", {})
    if not isinstance(params, dict) or params.keys() - PARAMETERS.keys():
        raise ValueError("高级参数含未支持的字段。")
    for name, amount in params.items():
        low, high = PARAMETERS[name]
        if (type(amount) not in (int, float) or not low <= amount <= high or not math.isfinite(amount)
                or name == "max_tokens" and type(amount) is not int):
            raise ValueError(f"高级参数 {name} 须在 {low} 到 {high} 之间。")
    extra = _parse_extra_params(value.get("extraParams"))
    return {"baseURL": base, "endpoint": target, "model": model.strip(), "apiKey": key,
            "compatibility": mode, "parameters": params, "extraParams": extra}


def _path(service):
    return service.dossiers.dossiers_dir.parent / "rehearsal"


def _load(root):
    try:
        with filesystem_path(assert_writable_path(root / "connections.json")).open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"activeId": None, "connections": []}


def _normalized_saved_endpoint(row: dict) -> str:
    raw_ep = row.get("endpoint") or ""
    raw_base = row.get("baseURL") or ""
    if raw_base:
        try:
            return endpoint(raw_base)
        except ValueError:
            pass
    return raw_ep


def _public(state):
    rows = [{k: v for k, v in row.items() if k != "encryptedKey"} |
            {"endpoint": _normalized_saved_endpoint(row),
             "keySaved": bool(row.get("encryptedKey")),
             "extraParams": row.get("extraParams") if isinstance(row.get("extraParams"), dict) else {}}
            for row in state["connections"]]
    return {"activeId": state["activeId"], "connections": rows}


def _row(state, identity):
    row = next((row for row in state["connections"] if row["id"] == identity), None)
    if row is None:
        raise ValueError("找不到这条试戏连接。")
    return row


def _store(root, state):
    target = assert_writable_path(root / "connections.json")
    _atomic_write(target, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode())


def resolve_provider(service, args, *, require_model=True, with_secret=True):
    identity = args.get("connectionId")
    if identity:
        saved = _row(_load(_path(service)), identity)
        values = args.get("provider")
        values = {**saved, **values} if isinstance(values, dict) else saved
        result = provider_input(values, require_model=require_model)
        saved_endpoints = {saved.get("endpoint"), _normalized_saved_endpoint(saved)}
        if (with_secret and not result["apiKey"] and result["endpoint"] in saved_endpoints
                and saved.get("encryptedKey") and not values.get("clearKey")):
            try:
                result["apiKey"] = unprotect_secret(saved["encryptedKey"])
            except (OSError, ValueError, RuntimeError):
                raise ValueError("无法解封本机保存的密钥，请重新输入。") from None
        return result
    return provider_input(args.get("provider"), require_model=require_model)


def prompt_for_provider(messages, mode):
    if mode == "default":
        return [{"role": message["role"], "content": message["content"]} for message in messages]
    if mode == "merge":
        merged = []
        for message in messages:
            role, content = message["role"], message["content"]
            if merged and merged[-1]["role"] == role:
                merged[-1]["content"] += "\n\n" + content
            else:
                merged.append({"role": role, "content": content})
        return merged
    if mode in ("semi_strict", "strict"):
        system, roles = [], []
        for message in messages:
            role, content = message["role"], message["content"]
            if role == "system":
                system.append(content)
            elif roles and roles[-1]["role"] == role:
                roles[-1]["content"] += "\n\n" + content
            else:
                roles.append({"role": role, "content": content})
        if mode == "strict" and (not roles or roles[0]["role"] != "user"):
            roles.insert(0, {"role": "user", "content": "[Start a new chat]"})
        return ([{"role": "system", "content": "\n\n".join(system)}] if system else []) + roles
    if mode == "single_user":
        system_parts, dialog_parts = [], []
        for message in messages:
            role, content = message["role"], message["content"]
            if role == "system":
                if content:
                    system_parts.append(content)
            elif role == "user":
                dialog_parts.append(f"【玩家】\n{content}")
            elif role == "assistant":
                dialog_parts.append(f"【角色】\n{content}")
            else:
                dialog_parts.append(f"【{role}】\n{content}")
        sections = []
        if system_parts:
            sections.append("\n\n".join(system_parts))
        sections.extend(dialog_parts)
        return [{"role": "user", "content": "\n\n".join(sections)}]
    raise ValueError("提示词后处理模式须为默认、合并连续消息、半严格、严格或单条用户消息。")


def request_envelope(provider, messages):
    extra = provider.get("extraParams") or {}
    return {**extra, "model": provider["model"],
            "messages": prompt_for_provider(messages, provider["compatibility"]),
            "stream": False, **provider["parameters"]}


def _send(provider, url, payload=None, *, timeout=15):
    key = provider["apiKey"]
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode()
    opener = (build_opener(ProxyHandler({}), _NoRedirect()) if urlsplit(url).hostname in _LOOPBACK
              else build_opener(_NoRedirect()))
    try:
        with opener.open(Request(url, data=body, headers=headers), timeout=timeout) as response:
            raw = response.read(512_001)
        if len(raw) > 512_000:
            raise ProviderError("format")
        return json.loads(raw)
    except HTTPError as exc:
        try:
            if exc.code in (401, 403):
                kind = "auth"
            elif payload is None and exc.code in (404, 405, 501):
                kind = "list"
            else:
                try:
                    error = json.loads(exc.read(4096))
                    code = error.get("error", {}).get("code")
                except (TypeError, ValueError, AttributeError, OSError):
                    code = None
                kind = ("model" if exc.code == 404 or code in ("model_not_found", "invalid_model") else
                        "timeout" if exc.code in (408, 504) else "request")
        finally:
            exc.close()
        raise ProviderError(kind) from None
    except TimeoutError:
        raise ProviderError("timeout") from None
    except URLError as exc:
        raise ProviderError("timeout" if isinstance(exc.reason, TimeoutError) else "network") from None
    except (OSError, http.client.HTTPException):
        raise ProviderError("network") from None
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError("format") from None


def complete(provider, payload, *, timeout=75):
    result = _send(provider, provider["endpoint"], payload, timeout=timeout)
    try:
        reply = result["choices"][0]["message"]["content"]
    except (TypeError, KeyError, IndexError):
        raise ProviderError("format") from None
    if not isinstance(reply, str) or not reply.strip() or len(reply) > 24_000:
        raise ProviderError("format")
    reply = reply.replace("\r\n", "\n").replace("\r", "\n")
    return reply.replace(provider["apiKey"], "〔密钥已隐去〕") if provider["apiKey"] else reply


def connection_action(service, args):
    action = args["action"]
    root = _path(service)
    if action == "connections":
        return _public(_load(root))
    if action == "connection_endpoint":
        return {"endpoint": endpoint(args.get("baseURL"))}
    if action == "connection_reveal":
        row = _row(_load(root), args.get("connectionId"))
        encrypted = row.get("encryptedKey")
        key = ""
        if encrypted:
            try:
                key = unprotect_secret(encrypted)
            except (OSError, ValueError, RuntimeError):
                raise ValueError("无法解封本机保存的密钥，请重新输入。") from None
        return {"connectionId": row["id"], "apiKey": key, "keySaved": bool(encrypted)}
    if action in ("connection_save", "connection_select", "connection_delete"):
        with _dossier_write_lock(root):
            state = _load(root)
            if action == "connection_select":
                state["activeId"] = _row(state, args.get("connectionId"))["id"]
            elif action == "connection_delete":
                target_row = _row(state, args.get("connectionId"))
                state["connections"].remove(target_row)
                if state.get("activeId") == target_row["id"]:
                    state["activeId"] = state["connections"][0]["id"] if state["connections"] else None
            else:
                values = args.get("provider")
                configured = provider_input(values)
                name = exact_text(args.get("name"), "连接名称", 80).strip()
                identity = args.get("connectionId")
                old = _row(state, identity) if identity else {}
                if not old and len(state["connections"]) >= 30:
                    raise ValueError("试戏连接最多保存 30 项。")
                key = configured.pop("apiKey")
                old_endpoints = {old.get("endpoint"), _normalized_saved_endpoint(old)} if old else set()
                retained = old.get("encryptedKey") if configured["endpoint"] in old_endpoints else None
                entry = {"id": identity or uuid4().hex, "name": name, **configured,
                         "encryptedKey": protect_secret(key) if key else (None if values.get("clearKey") else retained)}
                if old:
                    state["connections"][state["connections"].index(old)] = entry
                else:
                    state["connections"].append(entry)
                state["activeId"] = entry["id"]
            _store(root, state)
        return _public(state)
    try:
        provider = resolve_provider(service, args, require_model=action != "connection_models")
        if action == "connection_models":
            models = _extract_model_ids_from_payload(_send(provider, _normalize_models_url(provider["endpoint"])))
            key = provider["apiKey"]
            models = [name for name in models if len(name) <= 240 and (not key or key not in name)][:400]
            if not models:
                raise ProviderError("list")
            return {"ok": True, "models": models}
        test_provider = {**provider, "parameters": {}}
        payload = request_envelope(test_provider, [{"role": "user", "content": _TEST_TEXT}])
        started = time.perf_counter()
        reply_text = complete(provider, payload, timeout=15)
        elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
        return {
            "ok": True,
            "status": "模型已返回有效回复。",
            "reply": reply_text,
            "elapsedMs": elapsed_ms,
            "model": provider["model"],
        }
    except ProviderError as exc:
        return {"ok": False, "kind": exc.kind, "status": str(exc)}
