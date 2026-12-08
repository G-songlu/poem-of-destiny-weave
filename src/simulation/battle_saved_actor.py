"""Read only the battle data of one named actor at a pinned save position."""

from __future__ import annotations

import re

from src.domain.character.character_panel import _ATTRIBUTES, _SAVE_REF, _number, _resources, _save_snapshot, _skills, _text, read_character_panel
from src.domain.knowledge_base import SOURCE_LABELS, full_entry_hash, worldbook_entry
from src.core.safety import resolve_active_chat, get_source_paths, sha256_bytes, sha256_text


_ACTOR_REF = re.compile(r"(primary_dlc|char_archive_book|official_worldbook|bound_worldbook)(?::file:[^:/\\]+)?:uid:(0|[1-9][0-9]*)")


def _battle_text(info: dict) -> str:
    swipe = info["swipe"] if info["swipe"] is not None else "无记录"
    lines = [f"角色 {info['name']}", f"身份条目 {info['refId']} · {info['title']}",
             f"作者正文 SHA-256 {info['contentSHA256']}",
             f"战斗存档 {info['saveRef']} · {info['saveLabel']} · 滑选 {swipe}",
             f"存档行 SHA-256 {info['saveSHA256']}"]
    for field, label in (("tier", "生命层级"), ("level", "等级")):
        if field in info:
            lines.append(f"{label} {info[field]}")
    lines.extend(f"{label} {value}" for label, value in info["attributes"].items())
    lines.extend(f"{label} 当前 {value}" for label, value in info["resources"].items())
    lines.extend(f"{label} 上限 {value}" for label, value in info["maxResources"].items())
    for skill in info["skills"]:
        lines.append(f"技能 {skill['name']}")
        for label, field in (("品质", "quality"), ("类型", "type"), ("消耗", "costText"), ("描述", "description")):
            if skill[field] is not None:
                lines.append(f"{label} {skill[field]}")
        if skill["tags"]:
            lines.append("标签 " + "、".join(skill["tags"]))
        lines.extend(f"效果 {effect['name']}\n{effect['text']}" for effect in skill["effects"])
    return "\n".join(lines)


def saved_battle_actor(actor: dict, uid: int) -> tuple[dict, str]:
    """Bind an authored identity to its exact relation entry in a selected chat row."""
    ref_id = actor.get("refId")
    ref_match = _ACTOR_REF.fullmatch(ref_id) if isinstance(ref_id, str) else None
    if not ref_match or ref_match[2] != str(uid):
        raise ValueError(f"存档角色 UID {uid} 须指定同 UID 的酒馆角色条目 refId。")
    save_ref = actor.get("saveRef")
    save_match = _SAVE_REF.fullmatch(save_ref) if isinstance(save_ref, str) else None
    if not save_match:
        raise ValueError("存档角色须指定 primary_chat:line:N 格式的准确存档行。")
    swipe = actor.get("swipe")
    if "swipe" in actor and (type(swipe) is not int or swipe < 0):
        raise ValueError("存档滑选 swipe 须为非负整数。")

    paths = get_source_paths()
    role, filename, _, entry = worldbook_entry(ref_id, paths)
    content = entry.get("content")
    if not isinstance(content, str):
        raise FileNotFoundError(f"{ref_id} 没有完整的身份条目正文。")
    title = str(entry.get("comment") or f"条目 #{uid}")
    author_hash = sha256_text(content)
    source_entry = {"ref_id": ref_id, "nextOffset": None, "title": title, "content": content,
                    "source_label": f"{SOURCE_LABELS[role]} · {filename}", "contentSHA256": author_hash}
    panel = read_character_panel({"refId": ref_id, "saveRef": "none"}, source_entry=source_entry)
    name = panel["characterName"]
    if not name:
        raise FileNotFoundError(f"{ref_id} 无法确定唯一的角色姓名。")

    chat = resolve_active_chat(paths)
    snapshot = _save_snapshot(chat, int(save_match[1]), swipe) if chat else None
    if snapshot is None:
        raise FileNotFoundError(f"{save_ref} 没有所选滑选的关系快照。")
    relations, line, actual_swipe, raw = snapshot
    character = relations.get(name)
    if not isinstance(character, dict):
        raise FileNotFoundError(f"{save_ref} 的所选滑选中找不到角色「{name}」。")
    saved_name = _text(character.get("姓名"))
    if saved_name and saved_name.strip() != name:
        raise FileNotFoundError(f"{save_ref} 的角色「{name}」与保存的姓名不一致。")

    raw_attrs = character.get("属性")
    if not isinstance(raw_attrs, dict):
        raw_attrs = {}
    attributes = {key: value for key in _ATTRIBUTES if (value := _number(raw_attrs.get(key))) is not None}
    pools = _resources(character)
    resources = {pool["label"]: pool["current"] for pool in pools if pool["current"] is not None}
    max_resources = {pool["label"]: pool["max"] for pool in pools if pool["max"] is not None}
    skills = _skills(character.get("技能"))
    if not (attributes or resources or max_resources or skills):
        raise FileNotFoundError(f"{save_ref} 的角色「{name}」没有可核对的战斗数据。")

    extra = entry.get("extra")
    version = str(extra.get("cw_project_version") or "") if isinstance(extra, dict) else ""
    info = {"uid": uid, "name": name, "title": title, "source": "save", "refId": ref_id,
            "file": filename, "contentSHA256": author_hash, "entrySHA256": full_entry_hash(entry),
            "version": version, "enabled": not bool(entry.get("disable")),
            "saveRef": save_ref, "saveFile": chat.name, "saveLine": line, "swipe": actual_swipe,
            "saveLabel": f"选定存档 · {chat.name} · 第 {line} 行", "saveSHA256": sha256_bytes(raw),
            "attributes": attributes, "resources": resources, "maxResources": max_resources, "skills": skills}
    level, tier = _number(character.get("等级")), _text(character.get("生命层级"))
    if level is not None:
        info["level"] = level
    if tier is not None:
        info["tier"] = tier
    return info, _battle_text(info)
