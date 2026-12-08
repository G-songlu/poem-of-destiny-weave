"""Read the active Tavern preset and remember rehearsal-only selections."""

from __future__ import annotations

import json
import re
from uuid import uuid4

from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock
from src.domain.dossier.dossier_workflow import exact_text
from src.domain.character.rehearsal_preset import PRESET_LIMIT, inspect_preset
from src.core.safety import assert_writable_path, filesystem_path, get_source_paths, sha256_text


PRESET_ACTIONS = {"preset_selection", "preset_select", "preset_import", "preset_adjust"}
SCENE_ACTIONS = {"scenes_list", "scene_save", "scene_delete", "scenes_reset"}
_MAX_CUSTOM_SCENES = 60
_SCENE_LABEL_LIMIT = 40
_SCENE_TEXT_LIMIT = 1_000
_UNSAFE_LABEL_CTRL = re.compile(r"[\r\n\x00-\x1f]")
_UNSAFE_TEXT_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

DEFAULT_SCENES = (
    {
        "id": "tavern-dusk",
        "label": "雨夜酒馆初逢",
        "text": "秋雨敲打着港城石砌酒馆的铅框窗，壁炉里的松木噼啪作响。我端着麦酒坐到邻桌，借着一桩边陲传闻向你试探搭话。",
        "builtin": True,
    },
    {
        "id": "council-rift",
        "label": "议事厅对峙",
        "text": "石拱议事厅内烛影摇曳，长桌两侧立场已然分歧。我因一项关乎领地安危的提议提出异议，气氛紧绷而克制。",
        "builtin": True,
    },
    {
        "id": "campfire-rest",
        "label": "营火休整夜谈",
        "text": "长途跋涉与战事暂歇，营火在林间空地安静燃烧。夜色沉静，你卸下几分戒备，我递过水囊与你闲谈近况。",
        "builtin": True,
    },
    {
        "id": "relic-discovery",
        "label": "遗迹深处抉择",
        "text": "古老石室的符文微微明灭，台座上静卧着一件来历不明的遗物，走廊外已有异动逼近。我催促你在瞬息间决定去留与取舍。",
        "builtin": True,
    },
    {
        "id": "parting-crossroads",
        "label": "临行岔路告别",
        "text": "晨雾漫过城门外的石碑岔路，各自的前路已至分岔。启程在即，我停步望向你，留出片刻等待你道出未尽之言。",
        "builtin": True,
    },
)
_BUILTIN_SCENE_IDS = {item["id"] for item in DEFAULT_SCENES}


def _root(service):
    return service.dossiers.dossiers_dir.parent / "rehearsal"


def _read(path, limit):
    with filesystem_path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("文件超出试戏预设可读取的大小。")
    return raw.decode("utf-8-sig")


def _write(path, body):
    _atomic_write(assert_writable_path(path), json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode())


def _library(service):
    source_paths = get_source_paths()
    live_root = source_paths.get("live_data_root")
    settings = source_paths.get("settings_file")
    if settings is None and live_root is not None:
        candidate = live_root / "settings.json"
        if filesystem_path(candidate).is_file():
            settings = candidate
    tavern_root = settings.parent if settings is not None else live_root
    root = _root(service)
    directory = tavern_root / "OpenAI Settings" if tavern_root is not None else None
    active = None
    selectors = []
    if tavern_root is not None:
        selectors.append(tavern_root / "settings" / "presets.json")
    if settings is not None:
        selectors.append(settings)
    elif tavern_root is not None:
        selectors.append(tavern_root / "settings.json")
    for selector in dict.fromkeys(selectors):
        try:
            data = json.loads(_read(selector, 12_000_000))
            oai = data.get("oai_settings") if isinstance(data, dict) else None
            name = oai.get("preset_settings_openai") if isinstance(oai, dict) else None
            if not (isinstance(name, str) and name.strip()) and isinstance(data, dict):
                alt = data.get("preset_settings_openai")
                if isinstance(alt, str) and alt.strip():
                    name = alt
            if isinstance(name, str) and name.strip():
                active = name.strip()
                break
        except (OSError, ValueError, AttributeError):
            continue
    paths = {}
    if directory and directory.is_dir():
        for file in sorted(directory.glob("*.json"), key=lambda p: p.name.casefold()):
            if file.is_file() and file.resolve().parent == directory.resolve():
                identity = "tavern-" + sha256_text(file.name)[:20]
                source = "酒馆当前预设" if file.stem == active else "酒馆预设"
                paths[identity] = (file.stem, source, file)
    try:
        local = json.loads(_read(root / "preset-imports.json", 200_000))
    except FileNotFoundError:
        local = {}
    for identity, name in local.items():
        paths[identity] = (name, "试戏房导入", root / f"{identity}.json")
    default = next((key for key, (_, source, _) in paths.items() if source == "酒馆当前预设"), None)
    return paths, default, local


def _state(root):
    try:
        return json.loads(_read(root / "preset-selection.json", 4_000_000))
    except FileNotFoundError:
        return {"selected": None, "adjustments": {}}


def _text(paths, identity):
    if not isinstance(identity, str) or identity not in paths:
        raise ValueError("所选预设已不可用，请重新选择。")
    try:
        return _read(paths[identity][2], 9_000_000)
    except OSError:
        raise ValueError("所选预设已不可读，请重新选择。") from None


def _pin(state, identity, text):
    digest = sha256_text(text)
    edits = state["adjustments"].get(identity) or {}
    return {"id": identity, "contentSHA256": digest, "orderId": edits.get("orderId") if edits.get("contentSHA256") == digest else None,
            "presetEdits": edits.get("presetEdits", []) if edits.get("contentSHA256") == digest else []}


def selected_preset(service, pin):
    if not isinstance(pin, dict) or not isinstance(pin.get("id"), str):
        raise ValueError("请重新选择这场试戏采用的预设。")
    paths, _, _ = _library(service)
    text = _text(paths, pin["id"])
    if pin.get("contentSHA256") != sha256_text(text):
        raise ValueError("预设原文已有变化。请重新查看、确认段落后再试戏。")
    return inspect_preset(text, pin.get("orderId"), pin.get("presetEdits"))


def _presentation(paths, default, state):
    choices = [{"id": identity, "name": name, "source": source} for identity, (name, source, _) in paths.items()]
    identity = state.get("selected")
    if identity is None:
        identity = default
    if identity == "none" or identity is None:
        return {"choices": choices, "selection": None, "selectedId": "none"}
    if identity not in paths:
        return {"choices": choices, "selection": None, "selectedId": "none", "notice": "上次选择的预设已不可用，请重新选择。"}
    text = _text(paths, identity)
    pin = _pin(state, identity, text)
    name, source, _ = paths[identity]
    persisted = state["adjustments"].get(identity, {})
    stale = bool(persisted and persisted.get("contentSHA256") != pin["contentSHA256"])
    return {"choices": choices, "selectedId": identity, "selection": {**pin, "name": name, "source": source},
            "preset": inspect_preset(text, pin["orderId"], pin["presetEdits"]),
            **({"notice": "预设来源已更新，当前按原启用状态重新清理。"} if stale else {})}


def preset_action(service, args):
    action = args["action"]
    root = _root(service)
    if action == "preset_selection":
        paths, default, _ = _library(service)
        return _presentation(paths, default, _state(root))
    with _dossier_write_lock(root):
        paths, default, local = _library(service)
        state = _state(root)
        if action == "preset_import":
            text = exact_text(args.get("presetText"), "试戏预设", PRESET_LIMIT).removeprefix("\ufeff")
            name = exact_text(args.get("name"), "试戏预设名称", 240).strip()
            # Keep only the prompt manager content. Connection settings embedded
            # in an exported Tavern file are unrelated to this selection.
            if text.lstrip().startswith("{"):
                try:
                    raw = json.loads(text)
                    text = json.dumps({k: raw[k] for k in ("prompts", "prompt_order") if k in raw}, ensure_ascii=False)
                except (TypeError, ValueError, RecursionError):
                    raise ValueError("无法读取酒馆预设 JSON。") from None
            inspect_preset(text)
            identity = "import-" + sha256_text(text)[:20]
            if identity not in local and len(local) >= 25:
                raise ValueError("试戏房最多保存 25 份导入预设。")
            target = assert_writable_path(root / f"{identity}.json")
            _atomic_write(target, text.encode())
            local[identity] = name
            _write(root / "preset-imports.json", local)
            paths[identity] = (name, "试戏房导入", target)
        elif action == "preset_select":
            identity = args.get("presetId")
            if identity != "none":
                _text(paths, identity)
        else:
            identity = args.get("presetId")
            digest = sha256_text(text := _text(paths, identity))
            if args.get("contentSHA256") != digest:
                raise ValueError("预设原文已有变化，请重新查看再调整。")
            parsed = inspect_preset(text, args.get("orderId"), args.get("presetEdits"))
            edits = args.get("presetEdits") or []
            if len(json.dumps(edits, ensure_ascii=False).encode()) > 250_000:
                raise ValueError("预设段落调整过多。")
            adjustments = state["adjustments"]
            adjustments.pop(identity, None)
            if len(adjustments) >= 12:
                del adjustments[next(iter(adjustments))]
            adjustments[identity] = {"contentSHA256": digest, "orderId": parsed["orderId"], "presetEdits": edits}
        state["selected"] = identity
        result = _presentation(paths, default, state)
        _write(root / "preset-selection.json", state)
        return result


def _clean_scene_label(value) -> str:
    if not isinstance(value, str):
        raise ValueError(f"情境标题须为 1 到 {_SCENE_LABEL_LIMIT} 字的纯文本。")
    if _UNSAFE_LABEL_CTRL.search(value):
        raise ValueError("情境标题不能包含换行或控制字符。")
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= _SCENE_LABEL_LIMIT:
        raise ValueError(f"情境标题须为 1 到 {_SCENE_LABEL_LIMIT} 字的纯文本。")
    return cleaned


def _clean_scene_text(value) -> str:
    if not isinstance(value, str):
        raise ValueError(f"情境内容须为 1 到 {_SCENE_TEXT_LIMIT} 字的纯文本。")
    if _UNSAFE_TEXT_CTRL.search(value):
        raise ValueError("情境内容包含无效的控制字符。")
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not 1 <= len(cleaned) <= _SCENE_TEXT_LIMIT:
        raise ValueError(f"情境内容须为 1 到 {_SCENE_TEXT_LIMIT} 字的纯文本。")
    return cleaned


def _scenes_state(root) -> dict:
    try:
        raw = json.loads(_read(root / "scenes.json", 500_000))
    except FileNotFoundError:
        return {"custom": [], "hiddenBuiltins": []}
    except ValueError:
        return {"custom": [], "hiddenBuiltins": []}
    if not isinstance(raw, dict):
        return {"custom": [], "hiddenBuiltins": []}
    custom = []
    for item in raw.get("custom") or []:
        if (isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
                and isinstance(item.get("label"), str) and isinstance(item.get("text"), str)):
            custom.append({
                "id": item["id"].strip(),
                "label": item["label"],
                "text": item["text"],
                "builtin": False,
            })
    hidden = [sid for sid in (raw.get("hiddenBuiltins") or []) if isinstance(sid, str) and sid in _BUILTIN_SCENE_IDS]
    return {"custom": custom[:_MAX_CUSTOM_SCENES], "hiddenBuiltins": list(dict.fromkeys(hidden))}


def _scenes_payload(state: dict) -> dict:
    hidden = set(state.get("hiddenBuiltins") or [])
    custom_items = [
        {"id": item["id"], "label": item["label"], "text": item["text"], "builtin": False}
        for item in (state.get("custom") or [])
    ]
    builtin_items = [dict(item) for item in DEFAULT_SCENES if item["id"] not in hidden]
    return {
        "scenes": custom_items + builtin_items,
        "builtinCount": len(builtin_items),
        "customCount": len(custom_items),
    }


def scene_action(service, args: dict) -> dict:
    action = args["action"]
    root = _root(service)
    if action == "scenes_list":
        return _scenes_payload(_scenes_state(root))
    with _dossier_write_lock(root):
        state = _scenes_state(root)
        if action == "scene_save":
            label = _clean_scene_label(args.get("label"))
            text = _clean_scene_text(args.get("text"))
            raw_id = args.get("sceneId")
            scene_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None
            existing = next((item for item in state["custom"] if item["id"] == scene_id), None) if scene_id else None
            if existing is not None:
                existing["label"] = label
                existing["text"] = text
                saved = dict(existing)
            else:
                if len(state["custom"]) >= _MAX_CUSTOM_SCENES:
                    raise ValueError(f"自定义试戏情境最多保存 {_MAX_CUSTOM_SCENES} 条。")
                saved = {"id": "scene-" + uuid4().hex[:12], "label": label, "text": text, "builtin": False}
                state["custom"].insert(0, saved)
            _write(root / "scenes.json", state)
            return {**_scenes_payload(state), "saved": saved}
        if action == "scene_delete":
            raw_id = args.get("sceneId")
            scene_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else ""
            if not scene_id:
                raise ValueError("请指定要删除的试戏情境。")
            custom_match = next((item for item in state["custom"] if item["id"] == scene_id), None)
            if custom_match is not None:
                state["custom"].remove(custom_match)
            elif scene_id in _BUILTIN_SCENE_IDS:
                if scene_id not in state["hiddenBuiltins"]:
                    state["hiddenBuiltins"].append(scene_id)
            else:
                raise ValueError("找不到这条试戏情境。")
            _write(root / "scenes.json", state)
            return _scenes_payload(state)
        if action == "scenes_reset":
            state["hiddenBuiltins"] = []
            _write(root / "scenes.json", state)
            return _scenes_payload(state)
    raise ValueError("未支持的试戏情境操作。")
