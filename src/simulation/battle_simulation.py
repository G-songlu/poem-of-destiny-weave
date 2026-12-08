"""Validation for the display format shared by the browser and MCP Apps."""

import math
import re
from html import unescape

from src.simulation.battle_report import _count, _items, _object
from src.domain.dossier.dossier_workflow import exact_text


RESOURCES = ("HP", "MP", "SP")
DEFAULT_BLOCKS = ("summary_compare", "mechanism_kpis", "round_replay", "methodology")
RESOURCE_METRICS = ("resource", "mp")
_REPORT_BLOCKS = frozenset((*DEFAULT_BLOCKS, "custom_notes"))
_REPORT_METRICS = ("overall", "mechanism", "round_limit", *RESOURCE_METRICS)
_NATIVE_LOG = re.compile(r"<action_info>.+?</action_info>", re.S | re.I)
_NOTE_MARKUP = re.compile(r"</?[a-z][\w:-]*(?:\s[^<>]*)?\s*/?>|<![a-z-]", re.I)
_CUSTOM_MARKUP = re.compile(r"<\s*(?:/?\s*[a-z]|[!?])|(?:java|vb)script\s*:", re.I)
CUSTOM_BLOCK_TYPES = ("bar_compare", "metric_grid", "callout_note")
DYNAMIC_BAR_BINDINGS = (
    "strategy_avg_rounds",
    "strategy_win_rate",
    "strategy_ko_rate",
    "strategy_unresolved_rate",
    "participant_max_hp",
    "participant_max_mp",
    "participant_max_sp",
)
MAX_CUSTOM_BLOCKS = 6


def report_metric(options):
    metric = options.get("metric", "overall")
    if metric not in _REPORT_METRICS:
        raise ValueError("战报指标请选择 overall、mechanism、round_limit、resource 或 mp。")
    return metric


def _plain_note(value, label):
    if _NOTE_MARKUP.search(exact_text(value, label)):
        raise ValueError(f"{label}请填写纯文本。")


def _custom_text(value, label, limit=120):
    value = exact_text(value, label, limit)
    if _CUSTOM_MARKUP.search(unescape(value)):
        raise ValueError(f"{label}请填写纯文本。")
    return value


def _custom_number(value, label):
    if type(value) not in (int, float) or not -(2 ** 53 - 1) <= value <= 2 ** 53 - 1:
        raise ValueError(f"{label}请填写有限数字。")
    return value


def validate_custom_block(value):
    block = _object(value, "自定义积木")
    kind = block.get("type")
    if kind not in CUSTOM_BLOCK_TYPES:
        raise ValueError("请选择横向对比、指标组或专项结论积木。")
    fields = {"bar_compare": {"unit", "items", "binding"}, "metric_grid": {"items"}, "callout_note": {"points"}}
    if block.keys() - {"type", "title", "description"} - fields[kind]:
        raise ValueError("自定义积木包含未知字段。")
    result = {"type": kind, "title": _custom_text(block.get("title"), "积木标题")}
    if "description" in block:
        result["description"] = _custom_text(block["description"], "积木说明", 1200)
    if kind == "callout_note":
        result["points"] = [_custom_text(point, "结论要点", 1200)
                            for point in _items(block.get("points"), "结论要点", 1, 8)]
        return result
    bar = kind == "bar_compare"
    if "unit" in block:
        result["unit"] = _custom_text(block["unit"], "图表单位", 24)
    if bar and "binding" in block:
        if "items" in block:
            raise ValueError("动态跨战报柱图（binding）不能同时填写静态 items。")
        binding = block.get("binding")
        if not isinstance(binding, str) or binding not in DYNAMIC_BAR_BINDINGS:
            raise ValueError("动态图表数据维度无效，请使用受支持的标准维度。")
        result["binding"] = binding
        return result
    result["items"] = []
    for item in _items(block.get("items"), "积木数据项", 1 if bar else 2, 12 if bar else 6):
        row = _object(item, "积木数据项")
        if row.keys() - {"label", "value"} - ({"max", "note"} if bar else {"delta", "detail"}):
            raise ValueError("积木数据项包含未知字段。")
        label = _custom_text(row.get("label"), "数据项名称")
        raw_value = row.get("value")
        amount = (_custom_text(raw_value, "指标值") if not bar and isinstance(raw_value, str)
                  else _custom_number(raw_value, "数据项数值"))
        normalized = {"label": label, "value": amount}
        if "max" in row:
            maximum = _custom_number(row["max"], "柱状图上限")
            if maximum <= 0:
                raise ValueError("柱状图上限需大于零。")
            normalized["max"] = maximum
        for field, title, limit in (("note", "柱状图备注", 1200), ("delta", "变化量", 120), ("detail", "指标说明", 1200)):
            if field in row:
                value = row[field]
                normalized[field] = (_custom_number(value, title) if field == "delta" and type(value) in (int, float)
                                     else _custom_text(value, title, limit))
        result["items"].append(normalized)
    return result


def _validate_highlights(value, label="实战观察关键数据（highlights）"):
    return [_custom_text(item, label, 48) for item in _items(value, label, 0, 6)]


def _validate_blocks(simulation):
    for block in _items(simulation.get("customBlocks", []), "自定义积木", 0, MAX_CUSTOM_BLOCKS):
        validate_custom_block(block)
    if "blocks" in simulation:
        seen = set()
        for block in _items(simulation["blocks"], "战报模块（blocks）", 1, len(_REPORT_BLOCKS)):
            if not isinstance(block, str) or block not in _REPORT_BLOCKS:
                raise ValueError("战报模块（blocks）包含未知名称，请使用标准模块。")
            if block in seen:
                raise ValueError("战报模块（blocks）不能重复。")
            seen.add(block)
    for note in _items(simulation.get("customNotes", []), "实战观察（customNotes）", 0, 8):
        if isinstance(note, str):
            _plain_note(note, "实战观察")
        elif isinstance(note, dict) and {"topic", "summary"} <= note.keys() <= {"topic", "summary", "highlights"}:
            _plain_note(note["topic"], "观察主题")
            _plain_note(note["summary"], "观察内容")
            if "highlights" in note:
                _validate_highlights(note["highlights"])
        else:
            raise ValueError("实战观察请填写纯文本或包含 topic、summary（及可选 highlights）的对象。")


def _indexed(value, label, minimum, maximum):
    indexed = {}
    for item in _items(value, label, minimum, maximum):
        row = _object(item, label)
        key = exact_text(row.get("id"), "标识", 80)
        if key in indexed:
            raise ValueError(f"{label}的标识重复。")
        indexed[key] = row
    return indexed


def _snapshot(value, caps, *, allow_precombat=False):
    snapshot = _object(value, "战局快照")
    states = _object(snapshot.get("states"), "参战者资源")
    if states.keys() != caps.keys():
        raise ValueError("战局快照需记录所有参战者的资源。")
    for identity, limits in caps.items():
        resources = _object(states[identity], "参战者的 HP、MP 和 SP")
        for resource, maximum in limits.items():
            _count(resources.get(resource), resource, 0, maximum)
    positions = snapshot.get("positions", [])
    if positions:
        for identity, unit in _indexed(positions, "站位", 1, len(caps)).items():
            if identity not in caps:
                raise ValueError("站位标识需与参战者对应。")
            _count(unit.get("position"), "站位坐标", -10000, 10000)
            for status in _items(unit.get("statuses", []), "站位状态", 0, 16):
                exact_text(status, "状态", 120)
    elif positions != []:
        raise ValueError("请用列表填写站位。")
    if "precombatInfo" in snapshot:
        if not allow_precombat:
            raise ValueError("仅战前快照（initial）支持 precombatInfo。")
        precombat = snapshot.get("precombatInfo")
        if not isinstance(precombat, str) or len(precombat) > 24000 or not _NATIVE_LOG.search(precombat):
            raise ValueError("战前资源推演（precombatInfo）需提供完整的 <action_info> 记录。")


def validate_simulation(value):
    simulation = _object(value, "批量演练")
    _validate_blocks(simulation)
    exact_text(simulation.get("protocolVersion"), "参照协议版本", 120)
    for note in _items(simulation.get("assumptions"), "演练简化说明", 1, 16):
        exact_text(note, "简化说明", 1800)
    seed_range = _object(simulation.get("seedRange"), "骰运编号范围")
    start = _count(seed_range.get("start"), "起始骰运编号")
    end = _count(seed_range.get("end"), "末尾骰运编号", start)
    dice_groups = end - start + 1
    paired_rolls = simulation.get("pairedRolls", False)
    if type(paired_rolls) is not bool:
        raise ValueError("是否使用同骰运需填 true 或 false。")
    total = _count(simulation.get("totalBattles"), "总场次", 2 if paired_rolls else 1)
    caps = {}
    for identity, actor in _indexed(simulation.get("participants"), "参战者", 2, 8).items():
        exact_text(actor.get("name"), "参战者名称", 120)
        _count(actor.get("tier"), "参战者层级", 1, 7)
        maximums = _object(actor.get("maxResources"), "参战者资源上限")
        caps[identity] = {key: _count(maximums.get(key), key, int(key == "HP")) for key in RESOURCES}
        if "mc" in actor:
            _count(actor["mc"], "巨兽系数", 1, 100)
        if actor.get("portraitUrl") is not None:
            exact_text(actor["portraitUrl"], "立绘链接", 3000)
        if actor.get("sourceRef") is not None:
            exact_text(actor["sourceRef"], "角色来源标识", 400)
    if "strategySides" in simulation:
        sides = _object(simulation["strategySides"], "策略胜负双方")
        members = [exact_text(identity, "参战者标识", 80)
                   for side, label in (("protagonist", "策略方"), ("opponent", "对手方"))
                   for identity in _items(sides.get(side), label, 1, len(caps) - 1)]
        if len(members) != len(caps) or set(members) != caps.keys():
            raise ValueError("策略胜负双方需由所有参战者组成，每人只属于一方。")
    strategies = _indexed(simulation.get("strategies"), "推演策略", 2 if paired_rolls else 1, 12)
    for strategy in strategies.values():
        exact_text(strategy.get("name"), "策略名称", 120)
        if "description" in strategy:
            exact_text(strategy["description"], "策略说明", 1200)
        battles = _count(strategy.get("battles"), "单组场次", 1, dice_groups)
        if paired_rolls and battles != dice_groups:
            raise ValueError("同骰运对照需要各策略都演练全部骰运。")
        wins = _count(strategy.get("wins"), "胜场", 0, battles)
        _count(strategy.get("knockouts"), "击倒场次", 0, battles)
        _count(strategy.get("unresolved"), "未决场次", 0, battles - wins)
        average = strategy.get("averageRounds")
        if type(average) not in (int, float) or not 1 <= average <= 60:
            raise ValueError("平均回合数须在 1 到 60 回合之间。")
    if sum(strategy["battles"] for strategy in strategies.values()) != total:
        raise ValueError("各策略试验场次之和需等于总场次。")
    for metric in _items(simulation.get("kpis"), "机制专项指标", 2, 6):
        metric = _object(metric, "机制专项指标")
        exact_text(metric.get("label"), "指标名称", 120)
        if "value" in metric or not {"before", "after"} <= metric.keys():
            result = metric.get("value")
            if not (type(result) is int and abs(result) <= 2 ** 53 - 1 or type(result) is float and math.isfinite(result)):
                exact_text(result, "指标值", 120)
        for field, label in (("before", "改版前"), ("after", "改版后"), ("delta", "变化量")):
            if field in metric:
                exact_text(metric[field], f"指标{label}", 120)
        if "detail" in metric:
            exact_text(metric["detail"], "指标口径", 1200)
    representatives = _indexed(simulation.get("representatives"), "代表战局", 1 if len(strategies) == 1 else 2, 12)
    if "overview" in representatives:
        raise ValueError("代表战局标识不能使用 overview。")
    for case in representatives.values():
        exact_text(case.get("title"), "战局标题", 120)
        identity = exact_text(case.get("strategyId"), "战局策略标识", 80)
        if identity not in strategies:
            raise ValueError("代表战局应对应一个已有策略。")
        _count(case.get("seed"), "战局骰运编号", start, end)
        exact_text(case.get("outcome"), "战局结局", 1200)
        _snapshot(case.get("initial"), caps, allow_precombat=True)
        for number, snapshot in enumerate(_items(case.get("rounds"), "战局回合", 1, 60), 1):
            _snapshot(snapshot, caps)
            if _count(snapshot.get("number"), "回合编号", 1, 60) != number:
                raise ValueError("请从第 1 回合开始连续记录。")
            if not isinstance(snapshot.get("actionInfo"), str) or not _NATIVE_LOG.search(snapshot["actionInfo"]):
                raise ValueError("每回合需提供完整的 <action_info> 记录。")
