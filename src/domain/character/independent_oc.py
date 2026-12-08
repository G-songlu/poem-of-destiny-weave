"""把原始酒馆条目复制为单条世界书，解除已核验的工坊管理标记。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from sys import float_info


# Creative Workshop 2.3.1 install-identity.ts, reconcile and DLC repair.
_IDENTITY_FIELDS = frozenset({
    "cw_project_id", "cw_entry_key", "cw_project_name_display",
    "cw_project_version", "cw_remote_version", "cw_name_format_version",
})
_EXTRA_FIELDS = _IDENTITY_FIELDS | {"fate_project_name", "cw_update_stage", "cw_transfer_stage"}
_OWNED_SEPARATOR = "cw_owned_content_separator"
_BODY_START = re.compile(r"<%# poem-workshop-meta:v1-start(?P<eol>\r?\n)")
_BODY_START_SHARED = re.compile(r"<%#\s*poem-workshop-meta:v1-start[\t \r\n]+")
_BODY_END_SHARED = re.compile(r"\s+poem-workshop-meta:v1-end[\t ]*$")
_BODY_FRAGMENT = re.compile(
    r"<%#\s*poem-workshop-meta:|^poem-workshop-meta:[^\r\n]*-end(?:[^\S\r\n]*%>|[\t ]*$)", re.MULTILINE
)
_CATEGORY = r"(\[[^\]]+\])"
_REPAIR_TITLES = tuple(re.compile(prefix) for prefix in (
    r"^\[WS\]\[DLC\]" + _CATEGORY,
    r"^\[DLC\]" + _CATEGORY + r"\[WS\]",
    r"^\[DLC\]" + _CATEGORY + r"\[[^\]]+\]\[WS\]",
    r"^\[DLC\]" + _CATEGORY,
))


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("工坊正文标记内有重复字段。")
    return result


def _read_body_block(encoded: str, *, all_workshop_fields: bool = False) -> tuple[tuple[str, str], str]:
    try:
        fields = json.loads(encoded, object_pairs_hook=_unique_json_fields)
    except (ValueError, RecursionError) as exc:
        raise ValueError("正文工坊标记已损坏，无法安全生成独立世界书。") from exc
    if not isinstance(fields, dict):
        raise ValueError("正文工坊标记不是可识别的记录。")
    unknown = fields.keys() - _IDENTITY_FIELDS - {_OWNED_SEPARATOR}
    if unknown and (not all_workshop_fields or any(not key.startswith("cw_") for key in unknown)):
        raise ValueError("正文工坊标记包含未识别的字段，需要先核对原件。")
    project, key = fields.get("cw_project_id"), fields.get("cw_entry_key")
    format_version = fields.get("cw_name_format_version")
    has_display = isinstance(fields.get("cw_project_name_display"), str)
    has_format = isinstance(format_version, str) or (type(format_version) in (int, float)
                                                      and abs(format_version) <= float_info.max)
    if (not all(isinstance(value, str) and value for value in (project, key))
            or not (has_display or all_workshop_fields and "cw_project_name_display" not in fields)
            or any(value is not None and not isinstance(value, str)
                   for value in (fields.get("cw_project_version"), fields.get("cw_remote_version")))
            or not (has_format or all_workshop_fields and "cw_name_format_version" not in fields)):
        raise ValueError("正文工坊标记的字段不完整或无法识别。")
    separator = fields.get(_OWNED_SEPARATOR, "")
    if _OWNED_SEPARATOR in fields and (not isinstance(separator, str) or not re.fullmatch(r"(?:\r?\n){1,2}", separator)):
        raise ValueError("正文工坊标记的换行边界无法确认。")
    return (project, key), separator


def _without_body_metadata(content: str, *, all_workshop_fields: bool = False) -> str:
    kept = []
    cursor = 0
    identity = None
    start_pattern = _BODY_START_SHARED if all_workshop_fields else _BODY_START
    while start := start_pattern.search(content, cursor):
        text = content[cursor:start.start()]
        if _BODY_FRAGMENT.search(text) or text.rfind("<%") > text.rfind("%>"):
            raise ValueError("正文工坊标记与残损的模板边界重叠，需要先核对原件。")
        if all_workshop_fields:
            close = content.find("%>", start.end())
            marker = content[start.end():close] if close >= 0 else ""
            ending = _BODY_END_SHARED.search(marker)
            if ending is None:
                raise ValueError("正文工坊标记缺少结束边界，需要先核对原件。")
            encoded, marker_end = marker[:ending.start()], close + 2
        else:
            close_marker = start["eol"] + "poem-workshop-meta:v1-end %>"
            close = content.find(close_marker, start.end())
            if close < 0:
                raise ValueError("正文工坊标记缺少结束边界，需要先核对原件。")
            encoded, marker_end = content[start.end():close], close + len(close_marker)
        found, separator = _read_body_block(encoded, all_workshop_fields=all_workshop_fields)
        if identity is not None and found != identity:
            raise ValueError("正文有不同的工坊身份标记，需要先核对原件。")
        if not content.startswith(separator, marker_end):
            raise ValueError("正文工坊标记的换行与原件不匹配。")
        kept.append(text)
        cursor = marker_end + len(separator)
        identity = found
    kept.append(content[cursor:])
    remaining = "".join(kept)
    if _BODY_FRAGMENT.search(remaining):
        raise ValueError("正文仍有不完整或不支持的工坊标记，需要先核对原件。")
    return remaining


def _independent_title(
    title: str,
    content: str,
    *,
    allow_title_mention: bool = False,
    warnings: list[str] | None = None,
) -> str:
    for pattern in _REPAIR_TITLES:
        match = pattern.match(title)
        if not match:
            continue
        tail = title[match.end():]
        cleaned = match[1] + tail
        if not tail.strip() or any(pattern.match(cleaned) for pattern in _REPAIR_TITLES):
            raise ValueError("无法从工坊标题头可靠分出角色名称。")
        if title in content:
            if not allow_title_mention:
                raise ValueError("正文可能引用完整旧条目名。核对这处引用后再导出独立世界书。")
            if warnings is not None:
                note = f"条目「{title}」正文可能引用了完整旧条目名，去标后标题已改为「{cleaned}」，请在酒馆中按需核对引用。"
                if note not in warnings:
                    warnings.append(note)
        return cleaned
    return title


def build_independent_worldbook(
    entry: dict,
    *,
    all_workshop_fields: bool = False,
    allow_title_mention: bool = False,
) -> dict:
    """从原始世界书条目构造另一份只含它的世界书。"""
    if not isinstance(entry, dict) or not isinstance(entry.get("content"), str):
        raise ValueError("原件不是带正文的酒馆世界书条目。")
    uid = entry.get("uid")
    numeric_uid = int(uid) if isinstance(uid, str) and re.fullmatch(r"0|[1-9][0-9]{0,15}", uid) else uid
    if type(numeric_uid) is not int or not 0 <= numeric_uid < 2**53:
        raise ValueError("原条目编号无法在酒馆中无损保留。")

    independent = deepcopy(entry)
    content = _without_body_metadata(entry["content"], all_workshop_fields=all_workshop_fields)
    independent["content"] = content
    warnings: list[str] = []
    for field in ("comment", "name"):
        if isinstance(entry.get(field), str):
            independent[field] = _independent_title(
                entry[field],
                content,
                allow_title_mention=allow_title_mention,
                warnings=warnings,
            )
    for field, owned in (("extra", _EXTRA_FIELDS), ("extensions", {"cw_entry_id"})):
        values = independent.get(field)
        if isinstance(values, dict):
            for key in tuple(values):
                if key in owned or (all_workshop_fields and key.startswith("cw_")):
                    del values[key]
    result: dict = {"entries": {str(uid): independent}}
    if allow_title_mention:
        result["warnings"] = warnings
    return result
