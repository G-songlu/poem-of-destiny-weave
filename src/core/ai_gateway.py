"""本地 AI 安全凭据存储（Windows DPAPI 加密）、可选抗路由噪音与跨分片 SSE 行缓冲解析器。"""

from __future__ import annotations

import base64
import codecs
import ctypes
from ctypes import wintypes
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any

from src.domain.character.character_builder import sanitize_ai_character_payload
from src.domain.dossier.dossier_store import (
    DOSSIERS_DIR,
    DossierConflict,
    _record_version,
    build_dossier_context_bundle,
    load_dossier,
    save_dossier,
)
from src.domain.dossier.dossier_workflow import _operation_fields, _replay
from src.domain.event.event_builder import sanitize_event_graph_ir
from src.protocol.rules_baseline import QUALITY_ORDER, extract_rules_baseline
from src.core.safety import PROJECT_ROOT, safe_write_json

ALLOWED_AI_PROVIDERS = ("codex_cli", "manual_bridge", "openai_api")
DEPTH_PROFILES = {
    "quick": ("快速", "使用当前输入和已有资料。网页档案对话收起自动检索。",
              "沿当前输入和已提供的资料直接处理。这轮只展开必要细节，局部修改限于所指范围。"),
    "standard": ("标准", "按任务取相关资料，走当前结构检查或提案审阅。",
                 "按当前资料和适用规则完成这一轮，交代影响结论的来源或条件，遵循现有输出格式。"),
    "deep": ("深度", "先核对版本、条件和缺件，再给候选并核对改动范围。",
             "先核定所用版本、来源、适用条件和缺件，再形成候选并逐项核对目标与范围。"
             "在现有输出格式内给出可核查的依据、必要假设和待核问题。"),
}
_PROFILE_EFFORT = {"quick": "low", "standard": "medium", "deep": "high"}
_OPENAI_EFFORT_MODELS = frozenset({"gpt-6.2-sol", "gpt-6.2-astra"})
_REPORTED_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"})
_dialogue_lock = Lock()
_dialogue_in_flight: set[tuple[Path, str, str]] = set()

DEFAULT_AI_CONFIG_PATH = PROJECT_ROOT / "data" / "secrets" / "ai_config.json"
NOISE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.:/~+#%@!"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def protect_secret(plaintext: str) -> str:
    """使用 Windows DPAPI（绑定当前系统登录用户）加密敏感密钥并返回 Base64 字符串。"""
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(ctypes.byref(in_blob), "MingdingDLCStudio", None, None, None, 0, ctypes.byref(out_blob))
    if not ok:
        raise OSError(f"Windows DPAPI 加密失败: err={ctypes.GetLastError()}")
    try:
        cipher_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return base64.b64encode(cipher_bytes).decode("ascii")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def unprotect_secret(b64_cipher: str) -> str:
    """使用 Windows DPAPI 解密密文并还原明文密钥（仅在后端内存使用）。"""
    if not b64_cipher:
        return ""
    raw = base64.b64decode(b64_cipher.encode("ascii"))
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob))
    if not ok:
        raise OSError(f"Windows DPAPI 解密失败: err={ctypes.GetLastError()}")
    try:
        plain_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return plain_bytes.decode("utf-8")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _mask_key_hint(plain_key: str) -> str:
    k = plain_key.strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "***"
    return f"{k[:4]}...{k[-4:]}"


def _read_raw_config(config_path: Path | None = None) -> dict[str, Any]:
    p = config_path or DEFAULT_AI_CONFIG_PATH
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def detect_local_codex_cli() -> str | None:
    """检测本机是否已安装并可用 Codex CLI（优先选 .CMD 绕开 PowerShell 执行策略限制）。"""
    candidates = [
        shutil.which("codex.cmd"),
        shutil.which("codex.CMD"),
        shutil.which("codex"),
        str(Path.home() / "AppData" / "Roaming" / "npm" / "codex.CMD"),
    ]
    for cand in candidates:
        if not cand:
            continue
        p = Path(cand)
        if p.exists() and p.suffix.lower() != ".ps1":
            return str(p)
        if p.exists() and p.suffix.lower() == ".ps1":
            cmd_peer = p.with_suffix(".CMD")
            if cmd_peer.exists():
                return str(cmd_peer)
    return None


def _depth_profile(value: str | None, *, default: str = "standard") -> str:
    if value is None:
        return default if isinstance(default, str) and default in DEPTH_PROFILES else "standard"
    if not isinstance(value, str) or value not in DEPTH_PROFILES:
        raise ValueError("流程档位请选择快速、标准或深度。")
    return value


def _depth_instruction(profile: str) -> str:
    return f"【本轮处理方式 · {DEPTH_PROFILES[profile][0]}】{DEPTH_PROFILES[profile][2]}\n\n"


def _openai_native_depth(endpoint: str, model: str) -> bool:
    if model not in _OPENAI_EFFORT_MODELS or not endpoint:
        return False
    try:
        url = urllib.parse.urlsplit(_normalize_chat_url(endpoint))
        # Both exact model IDs are documented for Chat Completions with low/medium/high.
        return (url.scheme == "https" and url.netloc.lower() in {"api.openai.com", "api.openai.com:443"}
                and url.path == "/v1/chat/completions" and not (url.query or url.fragment))
    except ValueError:
        return False


def _depth_plan(provider: str, profile: str, *, model: str = "", endpoint: str = "") -> dict:
    native = provider == "openai_api" and _openai_native_depth(endpoint, model)
    controller = {"codex_cli": "codex_cli", "manual_bridge": "external_host"}.get(provider, "provider")
    transport = {"codex_cli": "codex_cli", "manual_bridge": "manual_bridge"}.get(provider, "chat_completions")
    return {"profile": profile, "label": DEPTH_PROFILES[profile][0], "workflowController": "workbench",
            "transport": transport, "effortController": "workbench_request" if native else controller,
            "requestedEffort": _PROFILE_EFFORT[profile] if native else None,
            "effortCapability": "documented" if native else "external" if provider == "manual_bridge" else "unverified",
            "requestedModel": (model or None) if provider != "manual_bridge" else None}


def save_ai_config(
    *,
    endpoint: str = "",
    model: str = "",
    api_key: str | None = None,
    temperature: float = 0.7,
    noise_enabled: bool = False,
    noise_chars: int = 0,
    provider: str | None = None,
    depth_profile: str | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """加密保存 AI 连接配置；若 api_key 为 None 则沿用已有密文，绝不落盘明文密钥。"""
    p = config_path or DEFAULT_AI_CONFIG_PATH
    prev = _read_raw_config(p)

    cipher = prev.get("api_key_dpapi_b64", "")
    hint = prev.get("key_hint", "")
    if api_key is not None:
        cleaned_key = api_key.strip()
        if cleaned_key:
            cipher = protect_secret(cleaned_key)
            hint = _mask_key_hint(cleaned_key)
        else:
            cipher = ""
            hint = ""

    chosen_provider = str(provider or prev.get("provider") or "").strip()
    if chosen_provider not in ALLOWED_AI_PROVIDERS:
        chosen_provider = "openai_api" if (endpoint.strip() or cipher) else ("codex_cli" if detect_local_codex_cli() else "manual_bridge")

    clamped_noise = max(0, min(12000, int(noise_chars or 0)))
    selected_profile = _depth_profile(depth_profile, default=prev.get("depth_profile") or "standard")
    stored = {
        "schema_version": 3,
        "provider": chosen_provider,
        "endpoint": endpoint.strip(),
        "model": model.strip(),
        "temperature": float(temperature),
        "noise_enabled": bool(noise_enabled),
        "noise_chars": clamped_noise,
        "depth_profile": selected_profile,
        "api_key_dpapi_b64": cipher,
        "key_hint": hint,
    }
    safe_write_json(p, stored)
    return load_ai_config_public(p)


def load_ai_config_public(config_path: Path | None = None) -> dict[str, Any]:
    """返回脱敏后的 AI 配置（绝不包含明文或密文 API Key）。"""
    raw = _read_raw_config(config_path)
    codex_path = detect_local_codex_cli()
    provider = str(raw.get("provider") or "").strip()
    if provider not in ALLOWED_AI_PROVIDERS:
        if raw.get("endpoint") or raw.get("api_key_dpapi_b64"):
            provider = "openai_api"
        else:
            provider = "codex_cli" if codex_path else "manual_bridge"
    profile = raw.get("depth_profile")
    if not isinstance(profile, str) or profile not in DEPTH_PROFILES:
        profile = "standard"
    capability = _depth_plan(provider, profile, model=str(raw.get("model") or ""),
                             endpoint=str(raw.get("endpoint") or ""))
    if capability["requestedEffort"]:
        capability["effortsByProfile"] = _PROFILE_EFFORT
    return {
        "provider": provider,
        "codex_cli_available": bool(codex_path),
        "codex_cli_path": codex_path or "",
        "endpoint": raw.get("endpoint", ""),
        "model": raw.get("model", ""),
        "temperature": raw.get("temperature", 0.7),
        "noise_enabled": bool(raw.get("noise_enabled", False)),
        "noise_chars": int(raw.get("noise_chars", 0)),
        "has_api_key": bool(raw.get("api_key_dpapi_b64")),
        "key_hint": raw.get("key_hint", ""),
        "depth_profile": profile,
        "depth_profiles": [{"id": key, "label": row[0], "description": row[1]} for key, row in DEPTH_PROFILES.items()],
        "depth_capability": capability,
    }


def load_api_key_secret(config_path: Path | None = None) -> str:
    """仅限本地后端代理调用时在内存中解密还原 API Key。"""
    raw = _read_raw_config(config_path)
    cipher = raw.get("api_key_dpapi_b64", "")
    return unprotect_secret(cipher) if cipher else ""


def inject_optional_noise(
    system_prompt: str,
    user_prompt: str,
    *,
    enabled: bool = False,
    chars: int = 0,
    tag: str = "system_entropy_padding",
) -> tuple[str, str]:
    """默认关闭；仅当显式启用时向请求系统提示词头部添加高熵噪音，不污染本地产物。"""
    n = max(0, min(12000, int(chars or 0)))
    if not enabled or n <= 0:
        return system_prompt, user_prompt
    safe_tag = "".join(ch for ch in tag if ch.isalnum() or ch in ("_", "-")) or "system_entropy_padding"
    entropy = "".join(secrets.choice(NOISE_ALPHABET) for _ in range(n))
    block = f"<{safe_tag}>\n<!-- Random non-semantic entropy. Skip this block. -->\n{entropy}\n</{safe_tag}>\n\n"
    return block + system_prompt, user_prompt


def _provider_metadata(payload: dict) -> dict:
    """Keep only explicit scalar metadata. Model text and reasoning traces stay out."""
    report = {}
    if isinstance(model := payload.get("model"), str) and model.strip() and len(model) <= 180:
        report["model"] = model
    effort = payload.get("reasoning_effort")
    if isinstance(effort, str) and effort in _REPORTED_EFFORTS:
        report["reasoningEffort"] = effort
    usage = payload.get("usage")
    if isinstance(usage, dict):
        prompt_details = usage.get("prompt_tokens_details")
        completion_details = usage.get("completion_tokens_details")
        values = {
            "inputTokens": usage.get("prompt_tokens", usage.get("input_tokens")),
            "cachedInputTokens": usage.get("cached_input_tokens"),
            "outputTokens": usage.get("completion_tokens", usage.get("output_tokens")),
            "reasoningTokens": usage.get("reasoning_output_tokens"),
            "totalTokens": usage.get("total_tokens"),
        }
        if isinstance(prompt_details, dict) and "cached_tokens" in prompt_details:
            values["cachedInputTokens"] = prompt_details["cached_tokens"]
        if isinstance(completion_details, dict) and "reasoning_tokens" in completion_details:
            values["reasoningTokens"] = completion_details["reasoning_tokens"]
        if counts := {key: value for key, value in values.items() if type(value) is int and value >= 0}:
            report["usage"] = counts
    return report


class SseLineBuffer:
    """跨分片可靠的 UTF-8 + SSE 行缓冲解析器，杜绝网络分片截断导致静默丢字。"""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._buf = ""
        self.done = False
        self.finish_reason = None
        self.errors: list[str] = []
        self.provider_report: dict = {}

    def _parse_line(self, raw_line: str) -> str | None:
        line = raw_line.rstrip("\r").strip()
        if not line or line.startswith(":"):
            return None
        if not line.startswith("data:"):
            return None
        payload = line[5:].strip()
        if payload == "[DONE]":
            self.done = True
            return None
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError as exc:
            self.errors.append(f"SSE JSON 解析异常: {exc.msg} -> {payload[:80]}")
            return None
        if not isinstance(obj, dict):
            self.errors.append("SSE 事件格式无效。")
            return None
        self.provider_report.update(_provider_metadata(obj))
        choices = obj.get("choices")
        if isinstance(choices, list) and choices:
            choice = choices[0] or {}
            if choice.get("finish_reason"):
                self.finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if isinstance(content, str) and content:
                return content
        return None

    def feed(self, chunk: bytes | str) -> list[str]:
        if isinstance(chunk, (bytes, bytearray)):
            text = self._decoder.decode(bytes(chunk), final=False)
        else:
            text = str(chunk)
        self._buf += text
        out: list[str] = []
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            piece = self._parse_line(line)
            if piece:
                out.append(piece)
        return out

    def flush(self) -> list[str]:
        tail = self._decoder.decode(b"", final=True)
        self._buf += tail
        out: list[str] = []
        if self._buf:
            for line in self._buf.splitlines():
                piece = self._parse_line(line)
                if piece:
                    out.append(piece)
            self._buf = ""
        return out


def _normalize_gemini_openai_base(base: str) -> str:
    """识别 Google Gemini 官方主机，自动补全 OpenAI 兼容前缀 `/v1beta/openai`（防拼出 `/v1/` 导致 404）。"""
    try:
        parsed = urllib.parse.urlsplit(base)
    except ValueError:
        return base
    host = (parsed.hostname or "").lower()
    if host != "generativelanguage.googleapis.com":
        return base
    path = parsed.path.rstrip("/")
    if path.endswith("/openai") or "/openai/" in path:
        return base
    tail = ""
    for suffix in ("/chat/completions", "/completions", "/models"):
        if path.endswith(suffix):
            tail = suffix
            path = path[: -len(suffix)].rstrip("/")
            break
    if path in ("", "/v1", "/v1beta"):
        new_path = "/v1beta/openai" + tail
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, new_path, parsed.query, parsed.fragment))
    return base


def _normalize_chat_url(endpoint: str) -> str:
    """将用户输入的基础地址或完整接口规范化为 OpenAI 兼容的 `/chat/completions` URL。"""
    base = str(endpoint or "").strip().rstrip("/")
    if not base:
        raise ValueError("请先填写 API 接口地址")
    base = _normalize_gemini_openai_base(base)
    if base.endswith("/chat/completions"):
        return base
    if (
        base.endswith(("/v1", "/v1beta", "/openai"))
        or "/v1/" in base
        or "/v1beta/openai" in base
    ):
        return base + "/chat/completions"
    return base + "/v1/chat/completions"


def _normalize_models_url(endpoint: str) -> str:
    """将用户输入接口规范化为 OpenAI 兼容的 `/models` URL。"""
    base = str(endpoint or "").strip().rstrip("/")
    if not base:
        raise ValueError("请先填写 API 接口地址")
    base = _normalize_gemini_openai_base(base)
    for suffix in ("/chat/completions", "/completions"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    if base.endswith("/models"):
        return base
    if (
        base.endswith(("/v1", "/v1beta", "/openai"))
        or "/v1/" in base
        or "/v1beta/openai" in base
    ):
        return base + "/models"
    return base + "/v1/models"


def _extract_model_ids_from_payload(payload: Any) -> list[str]:
    ids: list[str] = []
    if isinstance(payload, dict):
        items = payload.get("data")
        if not isinstance(items, list):
            items = payload.get("models")
        if isinstance(items, list):
            for it in items:
                if isinstance(it, str) and it.strip():
                    ids.append(it.strip().removeprefix("models/"))
                elif isinstance(it, dict):
                    mid = str(it.get("id") or it.get("name") or "").strip()
                    if mid:
                        ids.append(mid.removeprefix("models/"))
    elif isinstance(payload, list):
        for it in payload:
            if isinstance(it, str) and it.strip():
                ids.append(it.strip())
            elif isinstance(it, dict) and it.get("id"):
                ids.append(str(it["id"]).strip())
    return sorted(set(ids))


def fetch_remote_models(
    endpoint: str | None = None,
    api_key: str | None = None,
    *,
    config_path: Path | None = None,
    timeout: float = 15.0,
    opener: Any = None,
) -> list[str]:
    """后端代理拉取远程可用模型列表，避免前端直接暴露凭据或受 CORS 阻塞。"""
    saved_public = load_ai_config_public(config_path)
    final_endpoint = str(endpoint if endpoint is not None else saved_public.get("endpoint") or "").strip()
    final_key = str(api_key if api_key not in (None, "") else load_api_key_secret(config_path) or "").strip()

    models_url = _normalize_models_url(final_endpoint)
    headers = {"Accept": "application/json", "User-Agent": "Mingding-DLC-Studio/1.0"}
    if final_key:
        headers["Authorization"] = f"Bearer {final_key}"
    req = urllib.request.Request(models_url, headers=headers, method="GET")
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise ValueError(f"拉取模型列表失败 (HTTP {exc.code}): {body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"无法连接模型接口: {exc.reason}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"模型列表返回非 JSON 数据: {raw[:200]}") from exc
    models = _extract_model_ids_from_payload(parsed)
    if not models:
        raise ValueError("接口返回成功，但未在响应中识别出可用模型列表")
    return models


def build_dynamic_char_autofill_prompt() -> str:
    """根据当前 canDLC 基线快照动态构建 AI 角色填表系统提示词。"""
    baseline = extract_rules_baseline()
    proto = baseline.get("protocol_version") or "canDLC"
    qualities = " / ".join(QUALITY_ORDER)
    tiers = ", ".join((baseline.get("ascension_tiers") or {}).keys()) or "要素, 权能, 法则"
    elem_tier_info = (baseline.get("ascension_tiers") or {}).get("要素") or {}
    elem_cap = elem_tier_info.get("max_count_at_tier4", elem_tier_info.get("max_slots", 3))
    dmg_cats = " / ".join(baseline.get("damage_major_categories") or ["物理", "能量", "精神", "真实"])

    return (
        "你是命定织谱的角色结构化解析助手。\n"
        f"当前严格对齐官方战力基线：{proto}。\n"
        f"可用物品/技能/装备品质：{qualities}。\n"
        f"登神长阶层级：{tiers}（其中「要素」最多 {elem_cap} 个，未登神填「无」）。\n"
        f"伤害大类优先使用：{dmg_cats}。\n\n"
        "请只输出一个合法的 JSON 对象（不要输出额外解释或代码块），包含以下字段：\n"
        "{\n"
        '  "name": "角色中文名",\n'
        '  "roleVar": "英文小写变量名(仅字母数字下划线)",\n'
        '  "mainContent": "常驻可见的外貌、性格、关系与身份精简设定",\n'
        '  "foldedContent": "首次登场展示后即可折叠的背景细节或补充说明",\n'
        '  "stairType": "无 | 要素 | 权能 | 法则",\n'
        '  "elementsList": [{"name": "要素名", "passive": "被动效果", "desc": "描述"}],\n'
        '  "powerName": "", "powerActive": "", "powerDesc": "",\n'
        '  "lawsList": [{"name": "法则名", "passiveName": "纯名称(不要加被动·前缀)", "passiveVal": "被动描述", "activeName": "纯名称(不要加主动·前缀)", "activeVal": "主动描述", "desc": "描述"}],\n'
        '  "throneName": "", "domainName": "", "domainDesc": "",\n'
        '  "skills": [{"name": "技能名", "quality": "稀有", "type": "主动/被动", "cost": "动作: 50 MP 或 无", "tags": ["标签"], "effects": {"核心效果": "数值/机制"}, "desc": "描述"}],\n'
        '  "gears": [{"name": "装备名", "quality": "稀有", "type": "武器/防具/饰品", "slot": "武器/头部/躯干/饰品", "tags": ["标签"], "effects": {"属性": "说明"}, "desc": "描述"}],\n'
        '  "items": [{"name": "物品名", "quality": "普通", "type": "消耗品/奇物", "count": 1, "tags": ["标签"], "effects": {"效果": "说明"}, "desc": "描述"}],\n'
        '  "assets": [{"name": "资产名", "quality": "稀有", "type": "领地/店铺", "totalSpace": "中型", "settlement": "每旬产出", "location": "所在地", "tags": [], "desc": "描述"}]\n'
        "}\n"
        "注意：主动技能请写明行动类型（如「动作: 60 MP」「反应: 1次/轮」）；不要在 JSON 字符串内输出 EJS 标签 <% %> 或酒馆宏 {{}}。"
    )


def _call_chat_completion(
    sys_prompt: str,
    user_prompt: str,
    *,
    config_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    stream: bool = False,
    opener: Any = None,
    timeout: float = 60.0,
    profile: str | None = None,
    ai_run: dict | None = None,
) -> tuple[str, str]:
    """公共聊天补全代理：支持本机 Codex CLI 订阅或 OpenAI 兼容 API（DPAPI 加密+可选噪音+SSE）。"""
    ov = overrides or {}
    saved_public = load_ai_config_public(config_path)
    provider = str(ov.get("provider") or saved_public.get("provider") or "openai_api")
    endpoint = str(ov.get("endpoint") if ov.get("endpoint") is not None else saved_public.get("endpoint") or "").strip()
    model = str(ov.get("model") if ov.get("model") is not None else saved_public.get("model") or "").strip()
    api_key = str(ov.get("api_key") if ov.get("api_key") not in (None, "") else load_api_key_secret(config_path) or "").strip()
    profile = _depth_profile(profile if profile is not None else ov.get("depth_profile"),
                             default=saved_public.get("depth_profile", "standard"))
    sys_prompt = _depth_instruction(profile) + sys_prompt

    if provider == "codex_cli" and not (ov.get("endpoint") and ov.get("api_key")):
        return _call_codex_cli(f"{sys_prompt}\n\n{user_prompt}", model=model, timeout=max(timeout, 120.0),
                               profile=profile, ai_run=ai_run)

    temperature = float(ov.get("temperature") if ov.get("temperature") is not None else saved_public.get("temperature", 0.7))
    noise_enabled = bool(ov.get("noise_enabled") if "noise_enabled" in ov else saved_public.get("noise_enabled", False))
    noise_chars = int(ov.get("noise_chars") if "noise_chars" in ov else saved_public.get("noise_chars", 0))

    chat_url = _normalize_chat_url(endpoint)
    if not model:
        raise ValueError("请先在 AI 设置中选择或填写模型名称")
    if not api_key:
        raise ValueError("未配置 API Key，请先在「AI 接口设置」中保存密钥，或切换为「本机订阅制 Codex CLI / 零 API 协作包」")

    sys_final, user_final = inject_optional_noise(
        sys_prompt,
        user_prompt,
        enabled=noise_enabled,
        chars=noise_chars,
    )

    body = {
        "model": model,
        "stream": bool(stream),
        "messages": [
            {"role": "system", "content": sys_final},
            {"role": "user", "content": user_final},
        ],
    }
    plan = _depth_plan("openai_api", profile, model=model, endpoint=endpoint)
    if plan["requestedEffort"]:
        body["reasoning_effort"] = plan["requestedEffort"]
        if stream:
            body["stream_options"] = {"include_usage": True}
    else:
        body["temperature"] = temperature
    if ai_run is not None:
        ai_run.update(plan, gatewayCalls=1, gatewayCallKind="http_post",
                      request={k: v for k, v in body.items() if k != "messages"})
    data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        chat_url,
        data=data_bytes,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Accept": "text/event-stream" if stream else "application/json",
            "User-Agent": "Mingding-DLC-Studio/1.0",
        },
        method="POST",
    )

    open_fn = opener or urllib.request.urlopen
    started = perf_counter()
    try:
        with open_fn(req, timeout=timeout) as resp:
            http_status = getattr(resp, "status", None)
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if stream or "text/event-stream" in ctype:
                sse = SseLineBuffer()
                parts: list[str] = []
                while True:
                    chunk = resp.read(2048)
                    if not chunk:
                        break
                    parts.extend(sse.feed(chunk))
                parts.extend(sse.flush())
                if sse.errors or not (sse.done or sse.finish_reason == "stop"):
                    raise ValueError("AI 回复传输中断，未取得完整正文。请重试这一轮。")
                if sse.finish_reason in {"length", "content_filter"}:
                    raise ValueError("AI 接口提前结束了这份回复，请重新取得完整正文。")
                raw_content = "".join(parts)
                provider_report, finish_reason = sse.provider_report, sse.finish_reason
            else:
                raw_resp = resp.read().decode("utf-8", errors="replace")
                parsed_resp = json.loads(raw_resp)
                if not isinstance(parsed_resp, dict):
                    raise ValueError("AI 接口回复格式无效。")
                choices = parsed_resp.get("choices") or []
                if not choices:
                    raise ValueError("AI 接口未返回 choices 内容")
                if (choices[0] or {}).get("finish_reason") in {"length", "content_filter"}:
                    raise ValueError("AI 接口提前结束了这份回复，请重新取得完整正文。")
                msg = (choices[0] or {}).get("message") or {}
                raw_content = str(msg.get("content") or (choices[0] or {}).get("text") or "")
                provider_report = _provider_metadata(parsed_resp)
                finish_reason = (choices[0] or {}).get("finish_reason")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:400]
        raise ValueError(f"AI 请求失败 (HTTP {exc.code}): {err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"无法连接 AI 接口: {exc.reason}") from exc

    if not raw_content.strip():
        raise ValueError("AI 接口返回了空回复，请重试这一轮。")
    if ai_run is not None:
        if type(http_status) is int:
            provider_report["httpStatus"] = http_status
        if isinstance(finish_reason, str) and len(finish_reason) <= 50:
            provider_report["finishReason"] = finish_reason
        ai_run.update(providerReport=provider_report, elapsedMs=round((perf_counter() - started) * 1000, 1))
    return model, raw_content


def autofill_character_from_text(
    source_text: str,
    *,
    config_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    stream: bool = False,
    opener: Any = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """后端代理调用大模型把人设文本解析为结构化角色草稿（仅返回草稿，绝不直接改写文件）。"""
    text_in = str(source_text or "").strip()
    if not text_in:
        raise ValueError("请先输入角色背景、小说片段或人物设定的纯文本描述")

    sys_prompt = build_dynamic_char_autofill_prompt()
    user_prompt = f"请将以下角色资料解析为符合《命定之诗》规范的 JSON 草稿：\n\n{text_in}"
    run = {}
    model, raw_content = _call_chat_completion(
        sys_prompt,
        user_prompt,
        config_path=config_path,
        overrides=overrides,
        stream=stream,
        opener=opener,
        timeout=timeout,
        ai_run=run,
    )
    clean_draft = sanitize_ai_character_payload(raw_content)
    return {
        "draft": clean_draft,
        "model": model,
        "raw_preview": raw_content[:400],
        "ai_run": {**run, "localChecks": {"characterDraft": "normalized"}},
    }


def build_dynamic_event_autofill_prompt() -> str:
    """动态构建符合官方信号与 JSON Patch 规范的事件工作台 AI 解析提示词。"""
    return (
        "你是命定织谱的事件结构化设计师。\n"
        "重要规范：\n"
        "1. 信号统一记录在数组 `stat_data.事件.信号` 中；\n"
        "2. 修改变量只能使用官方合法 JSON Patch 操作（replace / insert / delta / remove / move），禁止使用 add；\n"
        "3. 建议默认开启延迟门控（lazy_gate.enabled=true），避免未触发事件长期占用上下文；\n"
        "4. 不要输出 EJS 标签 <% %> 或酒馆宏 {{}}，所有内容必须组织在单一合法 JSON 对象中：\n"
        "{\n"
        '  "title": "事件中文标题",\n'
        '  "slug": "英文下划线标识",\n'
        '  "paradigm": "story_collection",\n'
        '  "tone": "氛围基调",\n'
        '  "keys": ["触发词1", "触发词2"],\n'
        '  "lazy_gate": {"enabled": true, "logic": "AND", "conditions": [{"kind": "location", "target_path": "stat_data.世界.地点", "operator": "includes", "value": "地点名"}]},\n'
        '  "story_meta": {\n'
        '    "entry_scene": "入口场景描写",\n'
        '    "absent_if_line": "若玩家未参与时的原本走向",\n'
        '    "freedom_boundary": "玩家介入后可改变的自由范围",\n'
        '    "stakes": "核心赌注与代价",\n'
        '    "actors": [{"id": "a1", "name": "角色名", "role": "身份", "short_motive": "短期动机", "long_motive": "长远动机", "true_thought": "真实想法", "absent_route": "缺席走向"}]\n'
        "  },\n"
        '  "nodes": [\n'
        '    {"id": "entry", "kind": "entry", "title": "事件起点", "text": "开场触发"},\n'
        '    {"id": "cp1", "kind": "checkpoint", "title": "检查点一", "cue": "触发线索", "fact": "一定会发生的事实", "outcome": "玩家可改变部分", "signal_emit": "cp1_done"},\n'
        '    {"id": "end1", "kind": "end", "title": "事件收束", "text": "结算与后日谈"}\n'
        "  ],\n"
        '  "edges": [{"id": "e1", "from": "entry", "to": "cp1", "kind": "advance"}, {"id": "e2", "from": "cp1", "to": "end1", "kind": "advance"}]\n'
        "}"
    )


def autofill_event_from_text(
    source_text: str,
    *,
    config_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    stream: bool = False,
    opener: Any = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """后端代理调用大模型把剧情想法解析为结构化 EventGraphIR 草稿（绝不直接写入文件）。"""
    text_in = str(source_text or "").strip()
    if not text_in:
        raise ValueError("请先输入剧情灵感、冲突设定或事件流程文字")

    sys_prompt = build_dynamic_event_autofill_prompt()
    user_prompt = f"请将以下事件构想解析为符合《命定之诗》规范的 EventGraphIR JSON：\n\n{text_in}"
    run = {}
    model, raw_content = _call_chat_completion(
        sys_prompt,
        user_prompt,
        config_path=config_path,
        overrides=overrides,
        stream=stream,
        opener=opener,
        timeout=timeout,
        ai_run=run,
    )
    clean_ir = sanitize_event_graph_ir(raw_content)
    return {
        "draft": clean_ir,
        "model": model,
        "raw_preview": raw_content[:400],
        "ai_run": {**run, "localChecks": {"eventDraft": "normalized"}},
    }


def build_semantic_review_prompt() -> str:
    """构建 M5 可选 AI 语义一致性与『记益忘害』复核提示词。"""
    return (
        "你是命定织谱的剧情与机制审稿专家（仅做审阅建议，绝不自动改档）。\n"
        "请只分析程序正则无法判断的深层语义隐患，重点检查这 3 类问题：\n"
        "1. 设定与世界观冲突（与《命定之诗》时间线、阵营、登神长阶体系自相矛盾）；\n"
        "2. LLM 跑团『记益忘害』隐患（强增益、长状态描述或复杂联动限制太隐蔽，导致模型算漏副作用）；\n"
        "3. 剧情摁头与自由度隐患（剥夺玩家或敌方反应空间，强行指定结果）。\n\n"
        "请只输出一个合法 JSON 对象，不要输出多余闲聊：\n"
        "{\n"
        '  "summary": "一句话总结该条目的整体亮点与主要注意点",\n'
        '  "issues": [\n'
        '    {\n'
        '      "severity": "P1 | P2 | P3",\n'
        '      "category": "世界观一致 | 记益忘害 | 剧情自由度",\n'
        '      "title": "简短问题标题",\n'
        '      "detail": "具体哪里容易出问题",\n'
        '      "suggestion": "温和且保留作者风味的改进建议"\n'
        '    }\n'
        '  ]\n'
        "}"
    )


def review_entry_semantics_with_ai(
    entry_detail: dict[str, Any],
    *,
    extra_note: str = "",
    config_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    stream: bool = False,
    opener: Any = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """显式触发的单条目 AI 语义一致性审查（仅返回建议，绝不写入磁盘或自动生成补丁）。"""
    entry = entry_detail.get("entry") or {}
    abilities = entry_detail.get("abilities") or []
    findings = entry_detail.get("findings") or []

    digest = {
        "uid": entry.get("uid"),
        "comment": entry.get("comment"),
        "entry_type": entry.get("entry_type"),
        "project_name": entry.get("project_name"),
        "keys": entry.get("keys", []),
        "abilities": [
            {
                "name": a.get("ability_name"),
                "quality": a.get("quality"),
                "cost": a.get("cost_text"),
                "effects": a.get("effects"),
                "desc": str(a.get("description") or "")[:300],
            }
            for a in abilities[:12]
        ],
        "existing_rule_findings": [f.get("title") for f in findings[:8]],
        "raw_excerpt": str(entry.get("raw_content") or "")[:6000],
    }
    sys_prompt = build_semantic_review_prompt()
    user_prompt = (
        f"附加说明：{extra_note.strip() or '无'}\n\n"
        f"请审查以下条目摘要并给出 JSON 建议：\n{json.dumps(digest, ensure_ascii=False, indent=2)}"
    )
    run = {}
    model, raw_content = _call_chat_completion(
        sys_prompt,
        user_prompt,
        config_path=config_path,
        overrides=overrides,
        stream=stream,
        opener=opener,
        timeout=timeout,
        ai_run=run,
    )

    from src.domain.event.event_builder import extract_json_object_from_text

    parsed = extract_json_object_from_text(raw_content)
    issues_out: list[dict[str, str]] = []
    for item in (parsed.get("issues") or []):
        if not isinstance(item, dict):
            continue
        sev = str(item.get("severity") or "P2").strip().upper()
        if sev not in ("P1", "P2", "P3"):
            sev = "P2"
        issues_out.append(
            {
                "severity": sev,
                "category": str(item.get("category") or "语义复核").strip(),
                "title": str(item.get("title") or "语义提醒").strip(),
                "detail": str(item.get("detail") or "").strip(),
                "suggestion": str(item.get("suggestion") or "").strip(),
            }
        )
    return {
        "uid": entry.get("uid"),
        "model": model,
        "summary": str(parsed.get("summary") or "已完成语义与自由度审查。").strip(),
        "issues": issues_out,
        "ai_run": {**run, "localChecks": {"suggestionsJson": "parsed"}},
    }


def _call_codex_cli(
    prompt_text: str,
    *,
    model: str = "",
    image_paths: list[str] | None = None,
    timeout: float = 180.0,
    runner: Any = None,
    profile: str = "standard",
    ai_run: dict | None = None,
) -> tuple[str, str]:
    """调用本机已登录订阅制 Codex CLI（只读沙箱 exec），无需任何 API Key。"""
    codex_cmd = detect_local_codex_cli()
    if not codex_cmd and runner is None:
        raise ValueError("未检测到本机 Codex CLI，请在「AI 设置」中切换为「零 API 对话协作包」或配置 OpenAI 兼容接口")

    out_dir = Path(tempfile.gettempdir())
    out_file = out_dir / f"mingding_codex_out_{os.getpid()}_{secrets.token_hex(4)}.txt"
    cmd: list[str] = [
        codex_cmd or "codex.CMD",
        "exec",
        "-s",
        "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--color",
        "never",
        "-C",
        str(PROJECT_ROOT),
        "-o",
        str(out_file),
    ]
    if model and model.strip():
        cmd.extend(["-m", model.strip()])
    if ai_run is not None:
        cmd.append("--json")
        ai_run.update(_depth_plan("codex_cli", profile, model=model.strip()), gatewayCalls=1,
                      gatewayCallKind="cli_turn", request={"model": model.strip() or None, "jsonEvents": True})
    for img in (image_paths or []):
        if img and Path(img).exists():
            cmd.extend(["-i", str(img)])
    cmd.append("-")

    run_fn = runner or subprocess.run
    started = perf_counter()
    try:
        cp = run_fn(
            cmd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            input=prompt_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        reply = ""
        if out_file.exists():
            reply = out_file.read_text(encoding="utf-8", errors="replace").strip()
        if cp.returncode != 0:
            raise ValueError(f"本机 Codex 调用失败（退出码 {cp.returncode}），请检查本机连接后重试。")
        if not reply:
            raise ValueError("本机 Codex 未交回最终正文，请重试这一轮。")
        if ai_run is not None:
            report: dict = {"processExitCode": cp.returncode}
            for line in (cp.stdout or "").splitlines():
                try:
                    event = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if isinstance(event, dict) and event.get("type") in {"thread.started", "turn.started", "turn.completed"}:
                    report.update(_provider_metadata(event))
                    if event["type"] == "turn.completed":
                        report["cliTurnCompleted"] = True
            ai_run.update(providerReport=report, elapsedMs=round((perf_counter() - started) * 1000, 1))
        return f"codex-cli:{model or 'default'}", reply
    finally:
        if out_file.exists():
            try:
                out_file.unlink()
            except OSError:
                pass


def parse_dialogue_reply_and_proposals(
    raw_reply: str, *, checks: dict | None = None,
) -> tuple[str, list[dict[str, Any]], str | None]:
    """将自然语言讨论回复与可选的 <dossier_proposals> 提案区分离解析。"""
    raw = str(raw_reply or "").strip()
    m = re.search(r"<dossier_proposals>([\s\S]*?)</dossier_proposals>", raw, re.IGNORECASE)
    if checks is not None:
        checks["proposalJson"] = "invalid" if m else "absent"
    if not m:
        return raw, [], None

    clean_reply = (raw[: m.start()] + raw[m.end() :]).strip()
    block = m.group(1).strip()
    proposals: list[dict[str, Any]] = []
    formal_draft: str | None = None
    try:
        from src.domain.event.event_builder import extract_json_object_from_text

        parsed = extract_json_object_from_text(block)
        if checks is not None:
            checks["proposalJson"] = "parsed"
        if isinstance(parsed.get("proposals"), list):
            proposals = [x for x in parsed["proposals"] if isinstance(x, dict)]
        if isinstance(parsed.get("formal_markdown_draft"), str) and parsed["formal_markdown_draft"].strip():
            formal_draft = parsed["formal_markdown_draft"]
    except Exception:
        pass
    return clean_reply or raw, proposals, formal_draft


def _dialogue_operation(dossier: dict, action: str, data: dict,
                        expected_revision: int | None, operation_id: str | None) -> tuple[int, str, str]:
    if operation_id is None:
        operation_id = f"dialogue-{secrets.token_hex(16)}"
    if expected_revision is None:
        existing = (dossier.get("_operations") or {}).get(operation_id, {}) if isinstance(operation_id, str) else {}
        expected_revision = existing.get("initialRevision", dossier["revision"])
    return _operation_fields({"dossierId": dossier["dossier_id"], "action": action, "data": data,
                              "expectedRevision": expected_revision, "operationId": operation_id})


def _dialogue_response(dossier: dict, receipt: dict) -> dict:
    return {**receipt, "dossier": {key: value for key, value in dossier.items() if key != "_operations"}}


def _commit_dialogue(dossier: dict, operation: tuple[int, str, str], result: dict, *,
                     dossiers_dir: Path | None, waiting: dict | None = None) -> tuple[dict, dict]:
    initial_revision, operation_id, digest = operation
    receipt = {**result, "dossierId": dossier["dossier_id"], "operationId": operation_id,
               "savedRevision": dossier["revision"] + 1}
    record = {"initialRevision": initial_revision, "digest": digest, "receipt": receipt}
    if waiting is not None:
        record["waiting"] = waiting
    dossier.setdefault("_operations", {})[operation_id] = record
    try:
        save_dossier(dossier, dossiers_dir=dossiers_dir)
    except DossierConflict:
        newest = load_dossier(dossier["dossier_id"], dossiers_dir=dossiers_dir)
        replay = _replay(newest, operation_id, digest)
        if replay and (replay["status"] == receipt["status"] or replay["status"] == "complete"):
            return newest, replay
        raise
    return dossier, {**receipt, "revision": dossier["revision"], "replayed": False}


def _record_dialogue_reply(dossier: dict, raw_reply: str, model: str, operation_id: str,
                           reply_to: str | None = None, ai_run: dict | None = None) -> dict:
    checks: dict = {}
    clean_reply, _proposals, formal_draft = parse_dialogue_reply_and_proposals(raw_reply, checks=checks)
    if not clean_reply.strip():
        raise ValueError("这轮没有交回正文。原话已保留，可以重试。")
    reply = {"role": "assistant", "content": clean_reply, "model": model,
             "at": datetime.now(timezone.utc).isoformat(), "operation_id": operation_id}
    if reply_to is not None:
        reply["reply_to_operation_id"] = reply_to
    dossier.setdefault("messages", []).append(reply)
    revised = False
    if formal_draft is not None:
        changed = formal_draft != (dossier.get("formal_markdown") or "")
        checks["manuscriptChanged"] = changed
        if changed:
            dossier["formal_markdown"] = formal_draft
            dossier.pop("worldbook_body_literal", None)
            _record_version(dossier, "AI 对话修订文稿", confirmed_by_user=False)
            revised = True
    result = {"status": "complete", "model": model, "reply": clean_reply, "proposals_added": [],
              "revised": revised, "formal_markdown_draft": formal_draft}
    if ai_run is not None:
        result["ai_run"] = reply["ai_run"] = {**ai_run, "localChecks": checks}
    return result


def chat_with_dossier(
    dossier_id: str,
    user_message: str,
    *,
    focus_stage: str = "free",
    auto_retrieve: bool = True,
    config_path: Path | None = None,
    dossiers_dir: Path | None = None,
    db_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    opener: Any = None,
    codex_runner: Any = None,
    expected_revision: int | None = None,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """在指定角色创作档案中进行自然语言对话（支持订阅制 Codex / OpenAI API / 零 API 协作包）。"""
    msg_in = str(user_message or "").strip()
    if not msg_in:
        raise ValueError("请输入你想讨论或修改的内容")

    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
    operation = _dialogue_operation(d, "dialogue-chat",
        {"message": msg_in, "focus_stage": focus_stage, "auto_retrieve": auto_retrieve},
        expected_revision, operation_id)
    revision, operation_id, digest = operation
    receipt = _replay(d, operation_id, digest)
    ov = overrides or {}
    if receipt is None:
        if d["revision"] != revision:
            raise DossierConflict("请读回当前档案再发起这轮对话。")
        saved_public = load_ai_config_public(config_path)
        provider = str(ov.get("provider") or saved_public.get("provider") or "manual_bridge")
        profile = _depth_profile(ov.get("depth_profile"), default=saved_public.get("depth_profile", "standard"))
        retrieve = bool(auto_retrieve and profile != "quick")
        bundle = build_dossier_context_bundle(
            dossier_id, msg_in, focus_stage=focus_stage, auto_retrieve=retrieve,
            dossiers_dir=dossiers_dir, db_path=db_path,
        )
        context = {key: bundle[key] for key in ("loaded_modules", "retrieved_refs", "protocol_version")}
        model = str(ov.get("model") or saved_public.get("model") or "")
        run = _depth_plan(provider, profile, model=model, endpoint=str(ov.get("endpoint") or saved_public.get("endpoint") or ""))
        run.update(autoRetrieval=retrieve, retrievedReferences=len(bundle["retrieved_refs"]))
        result = {"status": "waiting", "mode": provider, **context, "ai_run": run,
                  "reply": "", "proposals_added": [], "formal_markdown_draft": None}
        waiting = {"prompt": bundle["full_prompt"], "image_paths": bundle["image_paths"],
                   "model": model, "depth_profile": profile}
        if provider == "manual_bridge":
            run["gatewayCalls"] = 0
            result.update(status="awaiting_reply", copy_prompt_bundle=_depth_instruction(profile) + bundle["full_prompt"])
            waiting = None
        d["messages"].append({"role": "user", "content": msg_in, "focus_stage": focus_stage,
                              "at": datetime.now(timezone.utc).isoformat(), "operation_id": operation_id})
        d, receipt = _commit_dialogue(d, operation, result, dossiers_dir=dossiers_dir, waiting=waiting)
    if receipt["status"] == "awaiting_reply" and d["revision"] != receipt["savedRevision"]:
        raise DossierConflict("这份协作包对应旧版本。请读回当前档案后重新打包。")
    if receipt["status"] != "waiting":
        return _dialogue_response(d, receipt)

    run_key = ((dossiers_dir or DOSSIERS_DIR).resolve(), dossier_id, operation_id)
    with _dialogue_lock:
        if run_key in _dialogue_in_flight:
            return _dialogue_response(d, {**receipt, "status": "running"})
        _dialogue_in_flight.add(run_key)
    try:
        d = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
        receipt = _replay(d, operation_id, digest)
        if receipt and receipt["status"] == "complete":
            return _dialogue_response(d, receipt)
        if receipt is None or d["revision"] != receipt["savedRevision"]:
            raise DossierConflict("档案已更新。这轮原话仍在，请核对当前版本后重新发起。")
        waiting = d["_operations"][operation_id]["waiting"]
        profile = waiting.get("depth_profile", "standard")
        run = dict(receipt.get("ai_run") or {})
        try:
            if receipt["mode"] == "codex_cli":
                model_used, raw_reply = _call_codex_cli(
                    _depth_instruction(profile) + waiting["prompt"], model=waiting["model"], image_paths=waiting["image_paths"],
                    runner=codex_runner, profile=profile, ai_run=run,
                )
            else:
                model_used, raw_reply = _call_chat_completion(
                    "请严格按照下文命定织谱创作规范参与角色自然讨论，不要擅自替用户把提案转正。",
                    waiting["prompt"], config_path=config_path,
                    overrides={**ov, "provider": "openai_api", "model": waiting["model"] or None}, opener=opener,
                    profile=profile, ai_run=run,
                )
        except (TimeoutError, subprocess.TimeoutExpired) as exc:
            raise ValueError("这轮已等候超时。原话已保留，可以重试。") from exc
        reply = _record_dialogue_reply(d, raw_reply, model_used, operation_id, reply_to=operation_id, ai_run=run)
        result = {**{key: receipt[key] for key in ("mode", "loaded_modules", "retrieved_refs", "protocol_version")},
                  **reply}
        d, completed = _commit_dialogue(d, operation, result, dossiers_dir=dossiers_dir)
        return _dialogue_response(d, completed)
    finally:
        with _dialogue_lock:
            _dialogue_in_flight.remove(run_key)


def import_external_dialogue_reply(
    dossier_id: str,
    reply_text: str,
    *,
    dossiers_dir: Path | None = None,
    expected_revision: int | None = None,
    operation_id: str | None = None,
    reply_to_operation_id: str | None = None,
) -> dict[str, Any]:
    """零 API 桥接：把外部订阅制网页 AI 的回复贴回档案并拆出待讨论提案（绝不自动确认）。"""
    txt = str(reply_text or "").strip()
    if not txt:
        raise ValueError("请先粘贴外部 AI 返回的内容")
    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
    operation = _dialogue_operation(d, "dialogue-import", {"reply": txt, "replyToOperationId": reply_to_operation_id},
                                    expected_revision, operation_id)
    revision, operation_id, digest = operation
    if replay := _replay(d, operation_id, digest):
        return _dialogue_response(d, replay)
    if d["revision"] != revision:
        raise DossierConflict("档案已更新。请核对当前版本与协作包后重新提交。")
    bridge = None
    if reply_to_operation_id is not None:
        if not isinstance(reply_to_operation_id, str):
            raise ValueError("请提供发起协作包的操作标识。")
        bridge = (d.get("_operations") or {}).get(reply_to_operation_id, {}).get("receipt")
        if (not bridge or bridge.get("status") != "awaiting_reply"
                or bridge.get("savedRevision") != revision):
            raise DossierConflict("这份协作包已处理或版本已变更。请核对档案后重新打包。")
    run = dict((bridge or {}).get("ai_run") or {}) or {
        "transport": "manual_bridge", "effortController": "external_host", "effortCapability": "external",
    }
    run["gatewayCalls"] = 0
    reply = _record_dialogue_reply(d, txt, "external_bridge", operation_id, reply_to_operation_id, ai_run=run)
    if bridge is not None:
        bridge.update(reply)
        bridge.pop("copy_prompt_bundle", None)
    d, receipt = _commit_dialogue(d, operation, reply, dossiers_dir=dossiers_dir)
    return _dialogue_response(d, receipt)
