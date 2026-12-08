"""扩展世界书的条目结构、UID、命名空间与静态 EJS 校验。"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Sequence
from typing import Any

from src.core.safety import sha256_text
from src.core.scanner import invoke_node_ejs_parser


SCHEMA_VERSION = "1.0"
_MAX_UID = 2**53
_EXPANSION_UID_MIN = 200000
_EXPANSION_UID_SPAN = 790000


# 官方世界书 `官方世界书` `uid=5` (`[InitVar]世界初始设定`) 与 `uid=7` (`[mvu_update]变量更新规则`) 核心顶层根键
OFFICIAL_MVU_ROOT_KEYS: frozenset[str] = frozenset(
    {"事件", "世界", "任务列表", "主角", "命运点数", "关系列表", "新闻"}
)


class ExpansionCompileError(ValueError):
    """当扩展世界书在编译预检（如静态 EJS 语法错误或严格协议阻断）失败时抛出。"""


# ============================================================================
# 基础清洗、UID 生成与标准酒馆 World Info 字段构造
# ============================================================================


def _clean_tag_token(raw: str, *, strip_prefixes: str = "") -> str:
    text = str(raw or "").strip()
    if text.startswith(("[", "［")) and text.endswith(("]", "］")):
        text = text[1:-1].strip()
    if strip_prefixes:
        while text and text[0] in strip_prefixes:
            text = text[1:].strip()
    text = re.sub(r"[\[\]［］\r\n]+", "", text).strip()
    return text


def _dedupe_clean_list(values: Iterable[str], *, strip_prefixes: str = "") -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        token = _clean_tag_token(item, strip_prefixes=strip_prefixes)
        if token and token not in seen:
            seen.add(token)
            result.append(token)
    return result


def _strip_macro_delimiters(text: str) -> str:
    """移除 EJS 注释/脚本中的定界符与裸酒馆宏，防止破坏静态解析或运行时宏注入。"""
    cleaned = str(text or "")
    cleaned = cleaned.replace("<%", "＜%").replace("%>", "%＞")
    cleaned = cleaned.replace("{{", "｛｛").replace("}}", "｝｝")
    cleaned = re.sub(r"<(user|char)>", lambda m: f"＜{m.group(1)}＞", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _sanitize_namespace_key(raw: str, fallback_seed: str = "") -> str:
    cleaned = re.sub(r"[\s/\\.\[\]\"'`<>{}%:;!?！？,，。]+", "_", str(raw or "").strip()).strip("_")
    if not cleaned or cleaned in OFFICIAL_MVU_ROOT_KEYS:
        suffix = sha256_text(fallback_seed or raw or "expansion")[:6]
        cleaned = f"扩展_{cleaned}_{suffix}" if cleaned else f"扩展_{suffix}"
    return cleaned[:48]


def _deterministic_uid(seed: str, used: set[int] | None = None) -> int:
    uid = _EXPANSION_UID_MIN + (int(sha256_text(seed)[:8], 16) % _EXPANSION_UID_SPAN)
    if used is not None:
        while uid in used:
            uid += 1
            if uid >= _MAX_UID:
                uid = _EXPANSION_UID_MIN
        used.add(uid)
    return uid


def _validate_uid(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,15}", value.strip()):
        value = int(value.strip())
    if type(value) is int and 0 <= value < _MAX_UID:
        return value
    return None


def _build_worldbook_entry(
    *,
    uid: int,
    comment: str,
    content: str,
    order: int,
    position: int = 0,
    depth: int = 4,
    constant: bool = False,
    disable: bool = False,
    selective: bool = True,
    selective_logic: int = 0,
    key: Sequence[str] = (),
    keysecondary: Sequence[str] = (),
    role: int | None = 0,
    display_index: int = 0,
    exclude_recursion: bool = True,
    prevent_recursion: bool = True,
) -> dict[str, Any]:
    """构造完整对齐 SillyTavern / TauriTavern 标准字段集的 World Info 条目。"""
    return {
        "uid": int(uid),
        "displayIndex": int(display_index),
        "comment": str(comment),
        "disable": bool(disable),
        "constant": bool(constant),
        "selective": bool(selective),
        "key": [str(k) for k in key if str(k).strip()],
        "selectiveLogic": int(selective_logic),
        "keysecondary": [str(k) for k in keysecondary if str(k).strip()],
        "scanDepth": None,
        "vectorized": False,
        "position": int(position),
        "role": role,
        "depth": int(depth),
        "order": int(order),
        "content": str(content),
        "useProbability": True,
        "probability": 100,
        "excludeRecursion": bool(exclude_recursion),
        "preventRecursion": bool(prevent_recursion),
        "delayUntilRecursion": False,
        "sticky": None,
        "cooldown": None,
        "delay": None,
        "addMemo": True,
        "matchPersonaDescription": False,
        "matchCharacterDescription": False,
        "matchCharacterPersonality": False,
        "matchCharacterDepthPrompt": False,
        "matchScenario": False,
        "matchCreatorNotes": False,
        "group": "",
        "groupOverride": False,
        "groupWeight": 100,
        "caseSensitive": None,
        "matchWholeWords": None,
        "useGroupScoring": None,
        "automationId": "",
        "ignoreBudget": False,
        "outletName": "",
        "triggers": [],
        "characterFilter": {"isExclude": False, "names": [], "tags": []},
    }


def _normalize_worldbook_entry(entry: dict[str, Any], *, fallback_uid: int, display_index: int = 0) -> dict[str, Any]:
    """保留原有标准字段并补齐缺失的酒馆 World Info 必填键。"""
    uid = _validate_uid(entry.get("uid"))
    if uid is None:
        uid = fallback_uid
    base = _build_worldbook_entry(
        uid=uid,
        comment=str(entry.get("comment") or ""),
        content=str(entry.get("content") or ""),
        order=int(entry.get("order", 100)) if isinstance(entry.get("order"), (int, float)) else 100,
        position=int(entry.get("position", 0)) if isinstance(entry.get("position"), (int, float)) else 0,
        depth=int(entry.get("depth", 4)) if isinstance(entry.get("depth"), (int, float)) else 4,
        constant=bool(entry.get("constant", False)),
        disable=bool(entry.get("disable", False)),
        selective=bool(entry.get("selective", True)),
        selective_logic=int(entry.get("selectiveLogic", 0))
        if isinstance(entry.get("selectiveLogic"), (int, float))
        else 0,
        key=entry.get("key") if isinstance(entry.get("key"), list) else [],
        keysecondary=entry.get("keysecondary") if isinstance(entry.get("keysecondary"), list) else [],
        role=entry.get("role", 0),
        display_index=display_index,
        exclude_recursion=bool(entry.get("excludeRecursion", True)),
        prevent_recursion=bool(entry.get("preventRecursion", True)),
    )
    merged = copy.deepcopy(entry)
    for field, default_val in base.items():
        if field not in merged:
            merged[field] = default_val
    merged["uid"] = uid
    merged["displayIndex"] = int(display_index)
    merged["comment"] = str(merged.get("comment") or "")
    merged["content"] = str(merged.get("content") or "")
    if not isinstance(merged.get("key"), list):
        merged["key"] = []
    if not isinstance(merged.get("keysecondary"), list):
        merged["keysecondary"] = []
    if not isinstance(merged.get("characterFilter"), dict):
        merged["characterFilter"] = {"isExclude": False, "names": [], "tags": []}
    return merged


def verify_expansion_entries_ejs(entries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """经 `node_helper/parse_ejs.mjs` 对扩展条目批量执行零执行静态 EJS 语法与安全预检。"""
    payload: list[dict[str, Any]] = []
    synthetic_map: dict[int, tuple[int, str]] = {}
    for idx, entry in enumerate(entries):
        uid = _validate_uid(entry.get("uid"))
        probe_uid = idx + 1
        synthetic_map[probe_uid] = (uid if uid is not None else idx, str(entry.get("comment") or ""))
        payload.append({"uid": probe_uid, "content": str(entry.get("content") or "")})

    if not payload:
        return {
            "ok": True,
            "checked_count": 0,
            "ejs_entry_count": 0,
            "errors": [],
            "warnings": [],
            "results_by_uid": {},
        }

    parsed_map = invoke_node_ejs_parser(payload)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    results_by_uid: dict[int, dict[str, Any]] = {}
    ejs_entry_count = 0

    for probe_uid, parsed in parsed_map.items():
        real_uid, comment = synthetic_map[probe_uid]
        results_by_uid[real_uid] = parsed
        if parsed.get("has_ejs"):
            ejs_entry_count += 1
        if not parsed.get("syntax_ok", True):
            errors.append(
                {
                    "uid": real_uid,
                    "comment": comment,
                    "kind": "ejs_syntax_error",
                    "detail": str(parsed.get("syntax_error") or "EJS 静态语法校验失败"),
                }
            )
        for hazard in parsed.get("macro_hazards") or []:
            warnings.append(
                {
                    "uid": real_uid,
                    "comment": comment,
                    "kind": "macro_hazard",
                    "detail": str(hazard.get("reason") or "EJS 块内存在裸酒馆宏符号"),
                    "token": hazard.get("token"),
                }
            )
        for risk in parsed.get("init_risks") or []:
            warnings.append(
                {
                    "uid": real_uid,
                    "comment": comment,
                    "kind": str(risk.get("kind") or "init_risk"),
                    "detail": str(risk.get("reason") or "存在可能覆盖旧档数据的初始化风险"),
                }
            )
        for patch in parsed.get("json_patches") or []:
            if patch.get("invalid_official_op"):
                warnings.append(
                    {
                        "uid": real_uid,
                        "comment": comment,
                        "kind": "invalid_json_patch_op",
                        "detail": "JSON Patch 使用了非官方 op='add'，应改为 insert 或 replace",
                        "path": patch.get("path"),
                    }
                )

    return {
        "ok": len(errors) == 0,
        "checked_count": len(payload),
        "ejs_entry_count": ejs_entry_count,
        "errors": errors,
        "warnings": warnings,
        "results_by_uid": results_by_uid,
    }
