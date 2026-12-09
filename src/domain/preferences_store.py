"""跨宿主的本机创作准则与档案例外。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.domain.dossier.dossier_store import DossierConflict, _atomic_write, _dossier_write_lock
from src.core.safety import assert_writable_path, filesystem_path, sha256_text


# 《长期路线图与创意池》第一节 B（2026-11-29 玩家校准版）。
# 保存完整正文，自动注入时为未经改写的默认规则选用精炼文字。
_CONSTITUTION = (
    ("fair_protocol", "公平协议与反军备竞赛",
     "严守官方世界书与《更复杂与全面的战斗协议》通用协议（总纲：保留创意、约束强度、尊重位阶、保证交互、隔离修改、继承更新）；绝不写「无视一切防御/无法解除/永久锁血/无限叠层/强制必胜」特权词条，不给自家角色开小灶；唯一技能允许体现物种/个体不可替代的机制特殊性（不可降格成普通要素），但必留通用战术反制口；改合规时必须「保魂改法」，不砍废角色/装备灵魂特色。",
     "按官方世界书和扩展战斗协议保留创意、约束强度、尊重位阶、保证交互、隔离修改、继承更新；拒绝必胜特权，保留唯一技能的特色与通用反制。"),
    ("general_mechanics", "反「针对性定制词条」",
     "技能/要素/权能须走通用机制逻辑，严禁为了针对某一特定 BOSS、强绑某把特定武器或直接点名其他被动/要素名写定制补丁；偏好长期可迭代成长性，不过度臃肿。",
     "用可迭代的通用机制；避免点名特定 BOSS、武器、被动或要素来写定制补丁。"),
    ("native_execution", "基于官方世界书与《更复杂与全面的战斗协议》的 LLM 原生可执行性",
     "命定织谱的角色与事件世界书可直接装入酒馆。战斗机制、状态追踪与主场优势须沿用官方世界书与《更复杂与全面的战斗协议》框架，例如用「资产」、明确的「战斗账本」与双形态互斥装备，避免让战斗光环改动战斗结束后仍需保留的变量。",
     "角色与事件须用现有官方协议原生实现；用资产、显式战斗账本、互斥装备等可执行表达，战斗光环不得污染持久变量。"),
    ("ten_rounds", "10 回合体验红线与策略决胜",
     "高烈度战斗应以 10 回合内见分晓为体验红线，胜负核心收束于玩家战斗策略是否正确，反对靠无限回血拖成 30 轮僵局，也反对全靠场外叙事口胡白嫖优势；角色既要有主场压迫感，也要保证离场作为战友独立可用。",
     "高烈度战斗以 10 回合内策略决胜为红线；避免无限回复与场外白送优势，角色主场有压力、离场仍可作为战友。"),
    ("western_fantasy", "纯正西幻魔法语境（底层硬原则，严禁古风/仙侠味）",
     "《命定之诗》根本底色为西方奇幻，正文、技能与权能命名严禁出现东方仙侠/古风词汇（如“失礼了”“在下”“令妹”“剑意”等；哪怕偏日式西幻也远胜于古风穿帮），要求直给的西幻魔法画面感。",
     "正文、技能与权能命名用直给的西方奇幻表达，禁用仙侠、古风词汇。"),
    ("causal_identity", "机制服从生命本质与因果自洽",
     "构装体、法术铭文与原生种族特征都应符合角色设定。种族唯一被动体现本质，登神要素体现领悟。相近概念须交代边界，性格标签要有经历支撑，避免新角色与既有角色定位重复。",
     "机制体现角色生命本质，区分种族唯一被动与登神领悟；概念、性格与经历因果自洽，避免与旧 OC 撞定位。"),
    ("separate_events", "角色条目与事件链解耦权衡",
     "角色条目聚焦角色本体与客观环境/领地资产（如用框架内「资产」承载主场优势，避免角色条臃肿）；若确需多阶段遭遇或长剧情事件链，应独立另开事件世界书条目；EJS 绝不因技能数不足整包覆写旧档。",
     "角色条目聚焦本体和领地资产；长剧情或多阶段遭遇单列事件。EJS 不因技能数不足整包覆写。"),
    ("narrative_integrity", "叙事真实感、反 OOC 与生命层级标尺（锚定预设 + 扩展战斗协议 + 官方世界书）",
     "叙事约束与认知隔离参考成熟酒馆预设与《更复杂与全面的战斗协议》规范，严禁无铺垫媚男/倒贴 OOC 与突兀“霸道总裁”言行；生命层级格局、寿元与社会地位严格锚定官方世界书（uid=62 等）与扩展战斗协议；对第三方 DLC 坚持“留肉去毒”（保留长事件链、丰满人设与机制巧思，只切除特权数值与强制必胜）；协作沟通坚持反“摊大饼”、先大纲对比收敛再拍板、未获认可绝不擅自定案。",
     "守认知隔离与人物动机，生命层级、寿元与地位锚定官方（uid=62 等）；第三方保留创意、去必赢特权，先对比大纲再请玩家定案。"),
)
_LEGACY_DEFAULT_TITLES = {
    "native_execution": "基于官方世界书与 canDLC 的 LLM 原生可执行性",
    "narrative_integrity": "叙事真实感、反 OOC 与生命层级标尺（锚定预设 + canDLC + 官方世界书）",
}
_LEGACY_DEFAULT_SUMMARIES = {
    "fair_protocol": "严守官方世界书与 canDLC 通用协议（总纲：保留创意、约束强度、尊重位阶、保证交互、隔离修改、继承更新）；绝不写「无视一切防御/无法解除/永久锁血/无限叠层/强制必胜」特权词条，不给自家角色开小灶；唯一技能允许体现物种/个体不可替代的机制特殊性（不可降格成普通要素），但必留通用战术反制口；改合规时必须「保魂改法」，不砍废角色/装备灵魂特色。",
    "native_execution": "命定织谱的角色与事件世界书可直接装入酒馆。战斗机制、状态追踪与主场优势须沿用官方世界书与 canDLC 框架，例如用「资产」、明确的「战斗账本」与双形态互斥装备，避免让战斗光环改动战斗结束后仍需保留的变量。",
    "narrative_integrity": "叙事约束与认知隔离参考成熟酒馆预设与 canDLC 规范，严禁无铺垫媚男/倒贴 OOC 与突兀“霸道总裁”言行；生命层级格局、寿元与社会地位严格锚定官方世界书（uid=62 等）与 canDLC；对第三方 DLC 坚持“留肉去毒”（保留长事件链、丰满人设与机制巧思，只切除特权数值与强制必胜）；协作沟通坚持反“摊大饼”、先大纲对比收敛再拍板、未获认可绝不擅自定案。",
}
_DEFAULT_RULES = {key: (title, summary, short) for key, title, summary, short in _CONSTITUTION}
_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}")
_PREFERENCE_FIELDS = {"constitution", "global_custom", "dossier_overrides"}


def _default_constitution() -> list[dict]:
    return [{"id": key, "title": title, "summary": summary, "enabled": True}
            for key, title, summary, _ in _CONSTITUTION]


def _defaults() -> dict:
    return {
        "constitution": _default_constitution(),
        "global_custom": {"enabled": True, "rules": [], "freeform_note": ""},
        "dossier_overrides": {},
    }


def _id(value: object, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{label}标识无效。")
    return value


def _text(value: object, label: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ValueError(f"请填写有效的{label}。")
    return value


def _enabled(value: object) -> bool:
    if type(value) is not bool:
        raise ValueError("开关须为 true 或 false。")
    return value


def _object(value: object, fields: set[str], label: str) -> dict:
    if not isinstance(value, dict) or value.keys() - fields:
        raise ValueError(f"{label}包含无效字段。")
    return value


def _rules(value: object, text_key: str) -> list[dict]:
    if not isinstance(value, list):
        raise ValueError("创作准则须为列表。")
    rules = []
    ids = set()
    fields = {"id", "title", text_key, "enabled"}
    for raw in value:
        row = _object(raw, fields, "创作准则")
        rule_id = _id(row.get("id"), "规则")
        if rule_id in ids:
            raise ValueError("规则标识须唯一。")
        ids.add(rule_id)
        rules.append({"id": rule_id, "title": _text(row.get("title"), "规则名称"),
                      text_key: _text(row.get(text_key), "规则正文"), "enabled": _enabled(row.get("enabled"))})
    defaults = set(_DEFAULT_RULES)
    if (text_key == "summary" and ids != defaults) or (text_key == "content" and ids & defaults):
        raise ValueError("宪法规则的标识固定，自定义设定不得使用同一标识。")
    return rules


def _compact(text: str, limit: int) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit - 1] + "…"


def _rule_line(rule_id, title, content, exceptions):
    if rule_id in exceptions:
        reason = exceptions[rule_id]
        note = f"（{_compact(reason, 160)}）" if reason else ""
        return f"- 本项目豁免：{_compact(title, 55)}{note}"
    return f"- {_compact(title, 55)}：{_compact(content, 160)}"


def _preview(state: dict, dossier_id: str | None, pool: tuple[bool, list[dict]]) -> dict:
    from src.domain.memory_library import MemoryLibrary

    exceptions = state["dossier_overrides"].get(dossier_id, {})
    pool_enabled, pool_rules = pool
    pool_ids = {row["id"] for row in pool_rules if row.get("enabled", True)} if pool_enabled else set()
    lines = []
    for rule in state["constitution"] if state.get("constitution_enabled", True) else ():
        if not rule["enabled"]:
            continue
        title, summary, short = _DEFAULT_RULES[rule["id"]]
        content = short if rule["summary"] == summary else rule["summary"]
        short_title = title.split("（", 1)[0] if rule["title"] == title else rule["title"]
        lines.append(_rule_line(rule["id"], short_title, content, exceptions))
    if lines:
        lines.insert(0, "【系统内置通用准则】")

    custom = state["global_custom"]
    custom_lines = []
    if custom["enabled"]:
        for rule in custom["rules"]:
            if not rule["enabled"] or rule["id"] in pool_ids:
                continue
            content = rule["content"]
            custom_lines.append(_rule_line(rule["id"], rule["title"], content, exceptions))
        if custom["freeform_note"].strip():
            custom_lines.insert(0, f"- 自由设定：{_compact(custom['freeform_note'], 380)}")
    if custom_lines:
        lines.append("【全局自定义设定】")
        remaining = max(0, 3000 - sum(len(line) + 1 for line in lines))
        for index, line in enumerate(custom_lines):
            if len(line) + 1 > remaining:
                lines.append(f"- 另有 {len(custom_lines) - index} 项生效设定，见创作准则页。")
                break
            lines.append(line)
            remaining -= len(line) + 1
    personal = MemoryLibrary._active_text(pool_enabled, pool_rules, exceptions)
    if personal:
        lines = [*personal.splitlines(), *lines]
    return {"text": "\n".join(lines), "lineCount": len(lines)}


def _revision(state: dict) -> str:
    return sha256_text(json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


class PreferencesStore:
    def __init__(self, path: Path):
        self.path = path

    def _load(self) -> dict:
        try:
            stored = json.loads(filesystem_path(self.path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _defaults()
        except ValueError as exc:
            raise ValueError("本机创作准则文件无法读取，请检查文件内容。") from exc
        if (not isinstance(stored, dict) or stored.keys() - {"constitution_enabled", "source_projects"} != _PREFERENCE_FIELDS
                or type(stored.get("constitution_enabled", True)) is not bool):
            raise ValueError("本机创作准则文件格式有误，请检查文件内容。")
        # 仅在内置默认标题/正文未经玩家自定义修改时，将旧默认文案升级为正式协议全称。
        rules = stored.get("constitution")
        if isinstance(rules, list):
            upgraded = []
            for row in rules:
                if isinstance(row, dict) and row.get("id") in _DEFAULT_RULES:
                    rid = row["id"]
                    default_title, default_summary, _ = _DEFAULT_RULES[rid]
                    item = dict(row)
                    if item.get("title") == _LEGACY_DEFAULT_TITLES.get(rid):
                        item["title"] = default_title
                    if item.get("summary") == _LEGACY_DEFAULT_SUMMARIES.get(rid):
                        item["summary"] = default_summary
                    upgraded.append(item)
                else:
                    upgraded.append(row)
            stored = {**stored, "constitution": upgraded}
        return stored

    def active_text(self, dossier_id: str | None = None) -> str:
        return self.read(dossier_id)["preview"]["text"]

    def _view(self, state: dict, dossier_id: str | None) -> dict:
        from src.domain.memory_library import read_preference_pool

        pool = read_preference_pool(self.path.with_name("wo30_preferences.json"))
        return {**state, "revision": _revision(state), "preview": _preview(state, dossier_id, pool)}

    def read(self, dossier_id: str | None = None) -> dict:
        if dossier_id is not None:
            _id(dossier_id, "档案")
        return self._view(self._load(), dossier_id)

    def _apply(self, state: dict, changes: dict, dossier_id: str | None) -> dict:
        result = dict(state)
        if "constitution_enabled" in changes:
            if _enabled(changes["constitution_enabled"]):
                result.pop("constitution_enabled", None)
            else:
                result["constitution_enabled"] = False
        reset = changes.get("resetConstitution", False)
        if _enabled(reset):
            if "constitution" in changes:
                raise ValueError("请分别提交恢复默认与编辑宪法。")
            result["constitution"] = _default_constitution()
        if "constitution" in changes:
            result["constitution"] = _rules(changes["constitution"], "summary")
        if "global_custom" in changes:
            custom = dict(state["global_custom"])
            patch = _object(changes["global_custom"], {"enabled", "rules", "freeform_note"}, "全局自定义设定")
            if "enabled" in patch:
                custom["enabled"] = _enabled(patch["enabled"])
            if "rules" in patch:
                custom["rules"] = _rules(patch["rules"], "content")
            if "freeform_note" in patch:
                custom["freeform_note"] = _text(patch["freeform_note"], "自由设定", allow_empty=True)
            result["global_custom"] = custom
        if "overrides" in changes:
            if not dossier_id or not isinstance(changes["overrides"], dict):
                raise ValueError("档案例外须指定档案及规则说明。")
            current = dict(state["dossier_overrides"])
            previous = current.get(dossier_id, {})
            available = {*_DEFAULT_RULES, *(row["id"] for row in result["global_custom"]["rules"])}
            if changes["overrides"].keys() - available:
                from src.domain.memory_library import read_preference_pool
                _, rows = read_preference_pool(self.path.with_name("wo30_preferences.json"))
                available.update(row["id"] for row in rows)
            overrides = {}
            for key, reason in changes["overrides"].items():
                key = _id(key, "规则")
                if key not in available and (key not in previous or previous[key] != reason):
                    raise ValueError("档案例外须对应一条已有的创作准则。")
                overrides[key] = _text(reason, "档案例外说明", allow_empty=True)
            current.pop(dossier_id, None)
            if overrides:
                current[dossier_id] = overrides
            result["dossier_overrides"] = current
        return result

    @staticmethod
    def _source_project(state, project, change=None):
        key = project["dossierId"]
        projects = dict(state.get("source_projects") or {})
        record = {**projects.get(key, {}), **{k: project[k] for k in ("dossierId", "label", "sourceRef")}}
        if change is not None:
            from src.protocol.dossier_guardrail import human_exception_change
            record["accepted_exceptions"] = human_exception_change(record, change)
        if record.get("accepted_exceptions") or state["dossier_overrides"].get(key):
            projects[key] = record
        else:
            projects.pop(key, None)
        return {**state, "source_projects": projects}

    def change_source_exception(self, project, body):
        path = assert_writable_path(self.path)
        with _dossier_write_lock(path.parent):
            state = self._load()
            self._check_revision(body, state)
            state = self._source_project(state, project, body)
            _atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))
        return self._view(state, project["dossierId"])

    def update(self, changes: dict, *, source_project=None) -> dict:
        _object(changes, {"constitution", "constitution_enabled", "global_custom", "dossierId", "overrides", "resetConstitution",
                          "expectedRevision", "previewOnly"}, "创作准则提交")
        dossier_id = _id(changes["dossierId"], "档案") if "dossierId" in changes else None
        preview_only = _enabled(changes.get("previewOnly", False))
        if preview_only:
            state = self._load()
            self._check_revision(changes, state)
            return {**self._view(self._apply(state, changes, dossier_id), dossier_id), "revision": _revision(state)}

        path = assert_writable_path(self.path)
        with _dossier_write_lock(path.parent):
            state = self._load()
            self._check_revision(changes, state)
            result = self._apply(state, changes, dossier_id)
            if source_project:
                result = self._source_project(result, source_project)
            if result != state:
                payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
                _atomic_write(path, payload.encode("utf-8"))
        return self._view(result, dossier_id)

    def append_inbox_rule(self, rule: dict, previous_revision: str | None = None) -> dict:
        """Caller holds the shared data-directory lock while reading the inbox row."""
        path = assert_writable_path(self.path)
        state = self._load()
        rules = state["global_custom"]["rules"]
        if not any(item["id"] == rule["id"] for item in rules):
            if previous_revision is not None:
                self._check_revision({"expectedRevision": previous_revision}, state)
            state = self._apply(state, {"global_custom": {"rules": [*rules, rule]}}, None)
            _atomic_write(path, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return self._view(state, None)

    def _check_revision(self, changes: dict, state: dict) -> None:
        if "expectedRevision" in changes and changes["expectedRevision"] != _revision(state):
            raise DossierConflict("创作准则已在另一处更新，请重新读取后保存。")
