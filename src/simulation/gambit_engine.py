"""Read-only character profiles and deterministic 1.7.8 tactical rehearsals."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from time import monotonic

from src.simulation.battle_report import _count, _items, _object
from src.simulation.battle_simulation import DEFAULT_BLOCKS, RESOURCES, RESOURCE_METRICS, report_metric, validate_simulation
from src.simulation.battle_simulation_demo import _rating
from src.domain.character.build_fields import skill_control
from src.domain.dossier.dossier_workflow import exact_text


ROUND_LIMIT = 25
GAME_COUNTS = (1, 50, 100, 200, 400, 800)
ATTRIBUTES = ("力量", "敏捷", "体质", "智力", "精神")
TIER_SCALE = (0, 2, 2.8, 4, 8, 15, 35, 80)
HP_SCALE = (0, 1, 2, 4, 10, 20, 40, 100)
ENERGY_SCALE = (0, 1, 2.5, 6, 15, 35, 80, 160)
SHAPE_SCALE = {"圆": 1, "扇": .8, "线": .5, "环": .8, "锥": .6}
CONDITIONS = {
    "always": "无条件 · 保底",
    "self_hp_lt_50": "自身 HP < 50%",
    "self_hp_lt_30": "自身 HP < 30%",
    "self_mp_ge_50": "自身 MP ≥ 50%",
    "self_sp_ge_50": "自身 SP ≥ 50%",
    "self_has_debuff": "自身有减益",
    "target_in_range": "目标在射程内",
    "target_melee": "敌方贴身（0）",
    "target_near_mid": "敌方近／中程（≤ 5）",
    "target_far": "敌方远程（> 5）",
    "enemies_clustered": "范围可覆盖 ≥ 2 敌",
    "target_lowest_hp": "优先残血敌方",
    "target_highest_hp": "优先高血敌方",
    "target_nearest": "优先最近敌方",
    "target_farthest": "优先最远敌方",
    "target_controlled": "敌方已受控",
    "target_uncontrolled": "敌方未受控",
    "ally_hp_lt_50": "友方 HP < 50%",
    "round_1": "第 1 回合起手",
    "round_ge_2": "第 2 回合起",
    "round_even": "偶数回合",
    "round_ge_5": "第 5 回合起",
}
_ORDER_CONDITIONS = {"target_lowest_hp", "target_highest_hp", "target_nearest", "target_farthest"}
_ENEMY_CONDITIONS = {"target_melee", "target_near_mid", "target_far", "target_controlled", "target_uncontrolled"}
_SLOTS = ("动作", "攻击")
_ALL_SLOTS = ("免费", "动作", "攻击", "反应")
_DISTANCE = re.compile(r"(?:层次|贴身|近程|中程|远程|超距|超视距)\s*[(（]\s*(\d+)(?:\s*[~～至-]\s*(\d+))?\s*[)）]")
_FORM_TAG = re.compile(r"^(?:限定)?形态(?:限定)?\s*[:：]\s*(.+)$|^(.+(?:形|型|态|体|模式|式))限定$")
_HUMANOID_FORM = re.compile(r"类人形态|人形|常人形态|化形(?:形态)?|常人|类人|化形")
_DUAL_BEAST_FORM = re.compile(r"真身|本体|巨兽形态|兽形|巨化形态|巨像形态|古龙形态|龙形")
_NAMED_BEAST_FORM = re.compile(
    r"(?:切换[为成至]?|化[为作]|变[为成]|恢复|显现|展开|与|和|及|、|/|在)\s*"
    r"(?:巨大的?|庞大的?|原本的?|真正的?|完全的?)?"
    r"([\u4e00-\u9fff]{0,4}(?:真身|巨兽形态|巨化形态|巨像形态|古龙形态|兽形|龙形|本体))"
)
_REACTION_COST = re.compile(r"(?:[\[［]\s*反应\s*[:：\]］]|(?<![\w])反应(?:动作|技能)?\s*[:：]|^反应(?:动作|技能)?$)")
_REACTION_TAG = re.compile(r"(?:类型\s*:\s*)?反应(?:动作|技能)?")
_REACTION_HIT_TRIGGER = re.compile(r"受击|受到攻击|被攻击|被命中|承受[^，。；]{0,8}伤害|遭到攻击|敌方攻击|命中自身|攻击自身")
_FREE_COST = re.compile(
    r"(?:[\[［]\s*(?:免费|自由)(?:动作)?\s*[:：\]］]|(?:免费动作|自由动作|无消耗主动(?:行动)?)"
    r"|不(?:占用?|消耗)\s*[\[［]?(?:攻击|动作)[\]］]?|[\[［]\s*消耗\s*[:：]\s*无\s*[\]］])"
)
_FREE_ACTIVE_EFFECT = re.compile(
    r"(?:[\[［]\s*消耗\s*[:：]\s*无\s*[\]］]|(?:单独|独立)主动(?:触发|释放|使用)"
    r"|不(?:占用?|消耗)[^，。；]{0,16}[\[［]?(?:攻击|动作)[\]］]?)"
)
_PLAIN_NUMBER = r"\d+(?:\.\d+)?"
_DURATION = re.compile(r"(?:持续|获得|陷入|进入|附加|施加|[\]】])\s*(\d+)\s*回合")
_STATE = re.compile(r"(?:获得|陷入|进入|施加|附加)\s*(?:\d+\s*回合)?\s*[\[【](.{1,40}?)[\]】]")
_BASE = {"普攻": "攻击", "拉近目标": "动作", "拉开距离": "动作", "待机回气": "动作"}
_PROVENANCE = ("canDLC（1.3.42），战斗规则 UID 109519／182309／741753／160142／583937，"
               "战前推演 UID 567034，官方世界书角色生成 UID 42。")


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _num(value, fallback=0):
    if type(value) in (float, int) and math.isfinite(value):
        return value
    if isinstance(value, str) and re.fullmatch(rf"[+-]?{_PLAIN_NUMBER}", value.strip()):
        return float(value)
    return fallback


def _tags(card):
    return [str(tag).strip("[]［］ ").replace("：", ":") for tag in card.get("tags") or []]


def _effects(card):
    effects = card.get("effects") or card.get("效果") or []
    if isinstance(effects, str):
        return (effects,)
    if isinstance(effects, dict):
        return tuple(value for value in effects.values() if isinstance(value, str))
    return tuple(row["text"] for row in effects if isinstance(row, dict) and isinstance(row.get("text"), str))


def _distance_tag(value):
    match = _DISTANCE.search(value)
    return int(match[2] or match[1]) if match else None


def _reach(card):
    for tag in _tags(card):
        if tag.startswith("有效距离") or _DISTANCE.fullmatch(tag):
            return _distance_tag(tag)
    return None


def _matches(card, form):
    forms = card_forms(card)
    return not forms or form in forms


def card_forms(card):
    value = card.get("forms") or card.get("form") or card.get("限定形态") or card.get("形态")
    values = list(value) if isinstance(value, list) else re.split(r"[/／、]", value) if isinstance(value, str) else []
    for tag in _tags(card):
        if match := _FORM_TAG.fullmatch(tag):
            values.append(match[1] or match[2])
    return tuple(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


def _beast_mc(length, authored_mc=None):
    if authored_mc is not None and authored_mc >= 1:
        return int(authored_mc)
    if length and length >= 10:
        return 2 + math.floor(math.log2(length / 10))
    return 1


def _form_scale_override(form, text, other_forms=()):
    if not form or not text:
        return None, None
    escaped = re.escape(form)
    # 仅匹配紧随本形态后的局部声明（允许紧贴括号及形态内 BL/MC 斜杠并列），严禁跨标点、并列连词或其他形态名串味，
    # 且不把公式开头（如 MC=2+floor(...)）误截为常数 2
    gap = r"[\s（(]{0,3}[^，。；\n（(）)与和及、]{0,20}"
    others = [other for other in other_forms if other and other != form]
    mc_val = None
    bl_val = None
    for match in re.finditer(
        rf"{escaped}(?P<mid>{gap})(?<![A-Za-z])MC(?![A-Za-z])\s*[:：=约为]*\s*(\d+)(?!\s*[+＋×x*/-])",
        text,
        re.I,
    ):
        if not any(other in match.group("mid") for other in others):
            mc_val = int(match.group(2))
            break
    for match in re.finditer(
        rf"{escaped}(?P<mid>{gap})(?:体长|(?<![A-Za-z])BL(?![A-Za-z]))\s*[:：=约为]*\s*(\d+(?:\.\d+)?)\s*[m米Ｍ]",
        text,
        re.I,
    ):
        if not any(other in match.group("mid") for other in others):
            bl_val = float(match.group(2))
            break
    return mc_val, bl_val


def _profile_forms(plan, text):
    raw_forms = plan.get("forms")
    forms = list(raw_forms) if isinstance(raw_forms, (list, tuple)) else []
    forms.extend(form for kind in ("skills", "equipment", "ascensions")
                 for row in plan.get(kind, ()) for form in card_forms(row))
    lengths = [float(val) for val in re.findall(r"(?:体长|(?<![A-Za-z])BL(?![A-Za-z]))\s*[:：=约为]*\s*(\d+(?:\.\d+)?)\s*[m米Ｍ]", text, re.I)]
    lengths.extend(float(val) for val in re.findall(r"log2\(\s*(\d+(?:\.\d+)?)\s*/\s*10\)", text, re.I))
    parsed_length = max(lengths, default=0)
    effective_length = _num(plan.get("bodyLength"), None) or parsed_length
    authored_mc = _num(plan.get("beastCoefficient"), None)
    has_giant_scale = bool(effective_length >= 10 or (authored_mc is not None and authored_mc > 1))
    if not forms and has_giant_scale:
        human_match = re.search(r"类人形态|人形|常人形态|化形形态", text)
        beast_match = _DUAL_BEAST_FORM.search(text)
        if human_match and beast_match:
            human_form = human_match[0]
            named = _NAMED_BEAST_FORM.search(text)
            beast_form = re.sub(r"^(?:的|为|成|与|和|及|在|其|自身|自己|原有)", "", named[1]) if named else beast_match[0]
            if not beast_form or _HUMANOID_FORM.fullmatch(beast_form):
                beast_form = beast_match[0]
            forms = [human_form, beast_form]
    declared = tuple(dict.fromkeys(form.strip() for form in forms if isinstance(form, str) and form.strip()))
    return tuple(sorted(declared, key=lambda form: not bool(_HUMANOID_FORM.search(form)))), parsed_length


def _max_number(text, pattern):
    values = [float(match) for match in re.findall(pattern, text, re.I)]
    return max(values, default=0)


@dataclass(frozen=True)
class Mods:
    accuracy: float = 0
    evasion: float = 0
    initiative: float = 0
    initiative_pct: float = 0
    damage_up: float = 0
    damage_down: float = 0
    pierce: float = 0
    dr: float = 0
    fixed_hit: float = 0
    fixed_guard: float = 0
    inflict: float = 0
    resist: float = 0
    checks: tuple = (0, 0, 0, 0, 0)


def _signed_percent_pairs(text, pattern, *, allow_plain_positive=True, extra_pos="", extra_neg="",
                          invert=False, skip_taken_context=False):
    pos_op = rf"(?:\+|＋|提高|提升|增加{extra_pos}" + (r"|[:：]" if allow_plain_positive else "") + r")"
    neg_op = rf"(?:-|－|−|降低|减少|削减{extra_neg})"
    opt = "?" if allow_plain_positive else ""
    regex = rf"{pattern}\s*(?:(?P<neg>{neg_op})|(?P<pos>{pos_op})){opt}\s*(?P<val>{_PLAIN_NUMBER})\s*%"
    pos_vals, neg_vals = [], []
    for match in re.finditer(regex, text, re.I):
        if skip_taken_context and re.search(r"受到|承受|受击", text[max(0, match.start() - 10):match.start()]):
            continue
        val = float(match["val"]) / 100
        is_neg = match["neg"] is not None
        if invert:
            is_neg = not is_neg
        (neg_vals if is_neg else pos_vals).append(val)
    return pos_vals, neg_vals


def _modifiers(text):
    def number(pattern):
        positive = _max_number(text, rf"{pattern}\s*(?:\+|＋|提高|提升|增加)\s*({_PLAIN_NUMBER})(?![\d.\s]*%)")
        negative = _max_number(text, rf"{pattern}\s*(?:-|－|−|降低|减少|削减)\s*({_PLAIN_NUMBER})(?![\d.\s]*%)")
        return positive - negative

    def signed_percent(pattern, *, allow_plain_positive=True, extra_pos="", extra_neg="",
                       invert=False, skip_taken_context=False):
        pos_vals, neg_vals = _signed_percent_pairs(
            text, pattern, allow_plain_positive=allow_plain_positive,
            extra_pos=extra_pos, extra_neg=extra_neg, invert=invert,
            skip_taken_context=skip_taken_context,
        )
        return max(pos_vals, default=0) - max(neg_vals, default=0)

    up_pos, up_neg = _signed_percent_pairs(
        text, r"(?:(?:攻击|最终)?伤害增幅|(?:攻击|最终)伤害加成)",
        allow_plain_positive=True, skip_taken_context=True,
    )
    up_pos2, up_neg2 = _signed_percent_pairs(
        text, r"(?:造成(?:的)?(?:(?:所有|全部|全)(?:类型)?|(?:物理|能量|精神|真实))?伤害|(?:攻击|最终)伤害)(?!减免|减伤)",
        allow_plain_positive=False, skip_taken_context=True,
    )
    damage_up = max(up_pos + up_pos2, default=0) - max(up_neg + up_neg2, default=0)

    down_pos, down_neg = _signed_percent_pairs(
        text, r"(?:减伤增幅|百分比减伤|伤害减免)", allow_plain_positive=True,
    )
    taken_pos, taken_neg = _signed_percent_pairs(
        text,
        r"(?:(?:受到|承受)(?:的)?|受击(?:时)?(?:所受)?)"
        r"(?:(?:所有|全部|全|后续全|最终)(?:类型)?|(?:物理|能量|精神|真实)(?:伤害[与和及](?:物理|能量|精神|真实))?)?伤害",
        allow_plain_positive=False, extra_pos=r"|加深", invert=True,
    )
    vuln_pos, vuln_neg = _signed_percent_pairs(
        text, r"易伤", allow_plain_positive=True, extra_pos=r"|加深", invert=True,
    )
    for match in re.finditer(rf"(?P<block>免疫|抵抗|无视|解除|降低|减少)?\s*(?P<val>{_PLAIN_NUMBER})\s*%\s*(?:的)?易伤", text, re.I):
        if not match["block"]:
            vuln_neg.append(float(match["val"]) / 100)
    damage_down = max(down_pos + taken_pos + vuln_pos, default=0) - max(down_neg + taken_neg + vuln_neg, default=0)

    return Mods(number(r"命中(?:检定)?"), number(r"闪避(?:检定)?"),
                number(r"先(?:手|攻)(?:检定)?"), signed_percent(r"先(?:手|攻)"),
                damage_up, damage_down,
                signed_percent(r"穿透"), signed_percent(r"(?<![A-Za-z])DR(?![A-Za-z])"),
                max(number(r"(?:额外)?固定(?:物理|能量|精神|真实)?伤害"),
                    _max_number(text, rf"附加\s*({_PLAIN_NUMBER})\s*点固定(?:物理|能量|精神|真实)?伤害")),
                number(r"(?:受击时?)?固定减伤"), number(r"(?:通用)?状态施加"), number(r"(?:通用)?状态抵抗"),
                tuple(number(attribute + r"(?:属性)?检定") for attribute in ATTRIBUTES))


_CONDITIONAL_MOD = re.compile(r"每回合|持续\d+回合|若|如果|其范围内|自己下一次|在[^，。]{0,12}期间|获得.*状态")


def _element_modifiers(card):
    if card.get("kind") not in ("element", "要素") and card.get("type") != "要素":
        return ()
    texts = _effects(card) or (_text(card.get("description") or card.get("描述")),)
    return tuple(mod for text in texts for clause in re.split(r"[。；\n]", text)
                 if not _CONDITIONAL_MOD.search(clause)
                 and not re.search(r"当|仅|每次|每场|下(?:一)?次|触发|叠层|每层|时[，,]|后[，,]|处于", clause)
                 and (mod := _modifiers(clause)) != Mods())


@dataclass(frozen=True)
class Effect:
    name: str
    duration: int
    hostile: bool
    bans: frozenset = frozenset()
    hp_tick: int = 0
    shield: int = 0
    heal: tuple = ()
    mods: Mods = Mods()
    dc: tuple | None = None
    push: int = 0
    dot_type: str = "真实"
    cleanse: int = 0


def _effects_model(card, target_kind, *, default_duration=0):
    effects = []
    for text in _effects(card):
        durations = _DURATION.findall(text)
        duration = min(25, int(durations[0])) if durations else default_duration
        state = _STATE.search(text)
        name = state[1] if state else card["name"]
        hostile = target_kind == "enemy" or bool(re.search(r"检定[^。；]{0,200}失败|豁免[^。；]{0,200}失败", text))
        if re.search(r"自身获得|恢复自身|自身下一次|受击时自身|受到攻击时(?:自身)?", text) and not state or state and "自身获得" in text[:state.end()]:
            hostile = False
        # Parse the numeric grammar of a direct, named effect. Dynamic clauses belong in the report assumptions.
        expression = re.search(r"(?P<guard>力量|敏捷|体质|智力|精神)(?:\s*(?:熟练|属性))?(?:检定|豁免)[^。；]{0,40}?"
                               r"(?:初始)?DC\s*[=＝]\s*(?P<base>\d+(?:\s*\+\s*\d+)?)\s*"
                               r"(?:\+\s*(?:(?P<scale>\d+(?:\.\d+)?)\s*[×x*]\s*)?"
                               r"(?:施加者|施放者|施术者|使用者|攻击者|本人)(?P<actor>力量|敏捷|体质|智力|精神))?", text, re.I)
        dc = None
        if expression:
            base = sum(float(part) for part in expression["base"].split("+"))
            dc = (ATTRIBUTES.index(expression["guard"]), base,
                  ATTRIBUTES.index(expression["actor"]) if expression["actor"] else None,
                  float(expression["scale"] or 1))
        clauses = text.split("失败", 1)[-1] if dc else text
        bans = set()
        control = skill_control(clauses)
        if "strong" in control:
            bans.add("all")
        elif ("weak" in control or re.search(
                r"(?:禁止|不能|无法|不可|不得|禁用)[^。；：\n]{0,40}"
                r"(?:\[?(?:位移|移动|疾跑)\]?|[\[［【](?:攻击|动作)[\]］】]|(?:攻击|动作)(?:行动|槽)|施法|施展法术|施展技能|普攻|普通攻击)",
                clauses)):
            cleaned = re.sub(r"(?:免疫|抵抗|解除|驱散|防止|避免)[「『【\[]?(?:眩晕|冻结|禁锢|沉默|完全失能|强控|弱控)", "", clauses)
            for body in re.findall(r"(?:禁止|不能|无法|不可|不得|禁用)((?:(?!(?:禁止|不能|无法|不可|不得|禁用))[^。；：\n]){1,80})", cleaned):
                truncated = re.split(r"(?:但?仍|依然|但可|可消耗|可以)", body, maxsplit=1)[0]
                for part in re.split(r"[、，,；;]|(?:以及|并且|与|和|及|或|并|且)", truncated):
                    part = part.strip()
                    if not part:
                        continue
                    if re.search(r"移动|位移|疾跑", part):
                        bans.add("move")
                    if re.search(r"(?:[\[［【]\s*攻击\s*[\]］】]|攻击(?:行动|槽))", part):
                        bans.add("攻击")
                    if re.search(r"(?:[\[［【]\s*动作\s*[\]］】]|动作(?:行动|槽))", part):
                        bans.add("动作")
                    if re.search(r"施法|施展法术|施展技能|施放[^，、]{0,12}(?:法术|MP消耗技能)", part):
                        bans.add("cast")
                    if re.search(r"普攻|普通攻击", part):
                        bans.add("basic")
        dot = _max_number(clauses, rf"每回合(?:开始|初)?[^，。；]{{0,20}}?受到\s*({_PLAIN_NUMBER})\s*点")
        hot = _max_number(clauses, rf"每回合(?:开始|初)?[^，。；]{{0,20}}?恢复\s*({_PLAIN_NUMBER})\s*点?\s*HP")
        shield = _max_number(clauses, rf"(?:获得|吸收(?:最多)?)\s*({_PLAIN_NUMBER})\s*点(?:护盾|(?:物理|能量)?伤害)")
        if not hostile and not re.search(r"共享|共同使用|每回合|若|如果|下一次|层数", clauses):
            numeric_shield = _max_number(clauses,
                rf"(?:生成|赋予|展开|构筑|附加|获得)\s*(?:目标|自身|友方)?\s*({_PLAIN_NUMBER})\s*点"
                r"(?:的)?(?:物理|能量|精神|魔法|通用|临时|生命|神圣)?护盾")
            absorption = _max_number(clauses, rf"(?:可(?:以)?吸收(?:最多)?|最多可吸收)\s*({_PLAIN_NUMBER})\s*点(?:伤害|物理伤害|能量伤害)的?护盾")
            shield = max(shield, numeric_shield, absorption)
            if (numeric_shield or absorption) and not duration:
                # A finite pool with no stated timer lasts until spent within this fight.
                effects.append(Effect(name, ROUND_LIMIT, False, shield=int(shield)))
                shield = 0
        push = _max_number(clauses, r"(?:击退|拉拽)\s*(?:\[位移[:：]\s*)?(\d+)(?:\]|格|个位置单位)")
        heal = []
        instant = clauses.split("每回合", 1)[0].split("持续", 1)[0]
        if not hostile and not re.search(r"仅已|仅在|若|如果|不触发|停用", instant):
            for match in re.finditer(rf"恢复\s*(?:自身|目标|其)?\s*({_PLAIN_NUMBER})\s*(%\s*(?:当前|最大)*)?\s*点?\s*(HP|MP|SP)", instant, re.I):
                heal.append((match[3].upper(), float(match[1]), bool(match[2])))
        cleanse = _max_number(instant, r"(?:驱散|移除)(?:自身|目标|其)?[^，。；]{0,10}?(?:最多)?\s*(\d+)\s*(?:条|项)(?:减益|负面状态)")
        mods = _modifiers(clauses) if duration else Mods()
        if hostile and dc is None:
            continue
        if duration and (bans or dot or hot or shield or mods != Mods()) or heal or push or cleanse:
            dtype = next((kind for kind in ("真实", "精神", "能量", "物理") if kind + "伤害" in clauses or kind + "持续伤害" in clauses), "真实")
            effects.append(Effect(name, duration, hostile, frozenset(bans), int(hot - dot), int(shield),
                                  tuple(heal), mods, dc, int(push), dtype, int(cleanse)))
    return tuple(effects[:80])


@dataclass(frozen=True)
class Skill:
    name: str
    slot: str
    power: float = 0
    cost_text: str = ""
    costs: tuple = ()
    damage: tuple = ()
    attribute: int = 0
    reach: int = 0
    area: int | None = None
    shape: str = "圆"
    target: str = "enemy"
    self_center: bool = False
    exclude_self: bool = False
    move: int = 0
    teleport: bool = False
    cooldown: int = 0
    segments: int = 1
    use_weapon: bool = True
    effects: tuple = ()
    mods: Mods = Mods()
    both: bool = False
    modeled: bool = True
    unmodeled_reason: str = ""
    target_count: int | None = None


def _skill(card, form, weapon_reach, *, official=False):
    cost = _text(card.get("costText") or card.get("cost") or card.get("消耗"))
    slots = [slot for slot in _SLOTS if re.search(rf"(?:[\[［]\s*{slot}\s*[:：\]］]|(?<![\w]){slot}\s*[:：])", cost)]
    card_type = _text(card.get("type") or card.get("类型"))
    tags = _tags(card)
    text = "\n".join(_effects(card))
    if slots:
        slot_name = "攻击" if "攻击" in slots else "动作"
    elif (_REACTION_COST.search(cost) or "反应" in card_type
          or any(_REACTION_TAG.fullmatch(tag) for tag in tags)):
        slot_name = "反应"
    elif (_FREE_COST.search(cost)
          or ("主动" in card_type and "被动" not in card_type and (
              _FREE_ACTIVE_EFFECT.search(text + "\n" + cost)
              or re.fullmatch(r"(?:无|无消耗)", cost)))):
        slot_name = "免费"
    else:
        return None
    split = [(int(v), key.upper(), bool(percent)) for v, percent, key in
             re.findall(r"(\d+)\s*(%\s*(?:最大|上限)?\s*)?(HP|MP|SP)\b", cost, re.I)]
    if re.search(r"%[^。；]{0,14}(?:MP\s*与\s*SP|SP\s*与\s*MP)", cost, re.I) and split:
        number, resource, percent = split[0]
        split.append((number, "SP" if resource == "MP" else "MP", percent))
    area, shape, target = None, "圆", "enemy"
    target_count = None
    for tag in tags:
        if tag.startswith("范围"):
            if official and (count := re.fullmatch(r"范围\s*[:：]\s*([1-9]\d*)(?:[（(](敌方|友方|所有)[）)])?", tag)):
                target_count = int(count[1])
            else:
                area = _distance_tag(tag)
            if shape_match := re.search(r"\+\s*([圆扇线环锥])", tag):
                shape = shape_match[1]
            if re.search(r"友方|友军", tag):
                target = "ally"
            if re.search(r"全体|所有", tag):
                target = "all"
            if form and (override := re.search(rf"{re.escape(form)}(?:将范围标签替换为|覆盖)\s*([^，。；]+)", text)):
                change = _distance_tag(override[1])
                if change is not None:
                    area = change
            break
        if re.fullmatch(r"(?:目标\s*:\s*)?自身", tag) and not any("单体" in value for value in tags):
            target = "self"
        elif "友方" in tag:
            target = "ally"
    if "指定友方" in text and target == "enemy" and not any("单体" in tag for tag in tags):
        target = "ally"
    if "以自身为中心" in text and target == "enemy" and not any("单体" in tag for tag in tags) and area is None:
        target = "self"
    attack = "攻击" in slots
    power = _num(card.get("power"), _max_number(" ".join(tags), rf"威力\s*:\s*({_PLAIN_NUMBER})"))
    damage_text = " ".join(tags) + " " + (next(iter(_effects(card)), "") if power else "")
    damage = {}
    for before in (True, False):
        percentages = {}
        for dtype in ("物理", "能量", "精神", "真实"):
            pattern = (rf"({_PLAIN_NUMBER})\s*%[^，。%；与及\d]{{0,8}}?{dtype}" if before else
                       rf"{dtype}[^，。%；与及\d]{{0,8}}?({_PLAIN_NUMBER})\s*%")
            if match := re.search(pattern, damage_text):
                percentages[dtype] = float(match[1]) / 100
        if math.isclose(sum(percentages.values()), 1):
            damage = percentages
            break
    if not damage and (power > 0 or attack and re.search(r"伤害", " ".join(tags))):
        dtype = next((kind for kind in ("真实", "能量", "精神", "物理") if re.search(kind + r"(?:\s|伤害|创伤|灼裂|$)", damage_text)), None)
        damage[dtype or ("能量" if any(key == "MP" for _, key, _ in split) else "物理")] = 1
    if slot_name == "反应" and not damage and target == "enemy" and not any("单体" in tag for tag in tags):
        target = "self"
    attribute = next((ATTRIBUTES.index(tag) for tag in tags if tag in ATTRIBUTES), 3 if "能量" in damage else 0)
    reach = _reach(card)
    if reach is None:
        if official:
            # 官方世界书 uid=45 无 canDLC 距离层/贴脸 reach=0 强制阻断，非自身技能默认保留常规接战射程
            reach = 0 if target == "self" else max(weapon_reach, 5)
        else:
            reach = 0 if target == "self" else weapon_reach if (attack or slot_name in {"免费", "反应"}) and "物理" in damage else 5 if "能量" in damage else 2
    move = int(_max_number(" ".join(tags), r"位移\s*:\s*(\d+)"))
    first = next(iter(_effects(card)), "")
    if not move and re.search(r"疾突|冲锋|突进|转位|移动至多|移动总|瞬移|闪现", first):
        move = int(_max_number(first, r"位移\s*[:：]\s*(\d+)"))
    if move and re.search(r"击退|拉拽", first) and not re.search(r"突进|冲锋|移动|瞬移", first):
        move = 0
    default_duration = 1 if (slot_name == "反应" or (slot_name == "免费" and re.search(r"本回合|当回合", text))) else 0
    effects = _effects_model(card, target, default_duration=default_duration)
    if any(effect.push for effect in effects) and not re.search(r"疾突|冲锋|突进|转位|移动至多|移动总|瞬移|闪现", first):
        move = 0
    cooldown = int(_max_number(" ".join(tags), r"冷却\s*:\s*(\d+)"))
    segments = int(_max_number(" ".join(tags), r"(?:多段|连击)\s*[(（: ]\s*(\d+)"))
    relevant = "。".join(part for part in re.split(r"[。；]", first) if not re.search(r"每回合|若|如果|当.*时|处于|失败", part))
    scoped = "\n".join(part for part in _effects(card) if re.search(r"额外固定.*伤害", part)
                       and not re.search(r"每回合|仅|若|如果|当.*时", part.split("，", 1)[0]))
    weapon = not re.search(r"不计入.{0,12}(?:攻击力|武器)|不计.{0,12}武器", text) and ("物理" in damage or
             bool(re.search(r"武器|施术媒介|攻击力", first)))
    cost_ok = bool(split) or not re.search(r"\b(?:HP|MP|SP)\b", cost, re.I)
    if slot_name == "反应":
        modeled = bool(_REACTION_HIT_TRIGGER.search(text)) and bool(damage or effects) and cost_ok
        reason = "" if modeled else "反应触发条件或效果需叙事裁定，保留在技能池供查验"
    else:
        modeled = bool(damage or move or effects) and cost_ok
        reason = "" if modeled else "需要叙事裁定，自动演练会跳过"
    return Skill(card["name"], slot_name, power, cost, tuple(split), tuple(damage.items()),
                 attribute, reach, area, shape, target,
                 bool(re.search(r"以自身(?:为中心|为起点)|周身|自身周围|对周围|口中喷出", first)) and "或目标点" not in first,
                 bool(re.search(r"不含自身|排除自身|排除本人", text)), min(25, move),
                 bool(re.search(r"瞬移|传送|闪现", first)), cooldown, min(12, max(1, segments)), weapon,
                 effects, _modifiers(relevant + "\n" + scoped), len(slots) == 2,
                 modeled, reason, target_count)


@dataclass(frozen=True)
class Profile:
    name: str
    source_ref: str
    tier: int
    attributes: tuple
    resources: tuple
    initial_resources: tuple
    form: str | None
    forms: tuple
    mc: int
    skills: dict
    equipment: tuple
    attack: int
    weapon: str
    defense: int
    mods: tuple
    weapon_mods: tuple
    portrait_key: str | None
    portrait_url: str | None
    notes: tuple
    provenance: dict = field(default_factory=dict)
    damage_scale: float | None = None
    official: bool = False


def _estimated_attributes(values, level, tier):
    # Neutral baseline from official UID 42. Use 25 talent points and spread remaining level points evenly.
    assumed = tuple(5 + tier - 1 + (level - 1) // 5 + int(index < (level - 1) % 5) for index in range(5))
    return tuple(value if value is not None else assumed[index] for index, value in enumerate(values))


def tier_multipliers(tier, baseline=None):
    rules = baseline or {}
    resources = rules.get("resource_multipliers", {})
    key = str(tier)
    return (rules.get("tier_scales", {}).get(key, TIER_SCALE[tier]),
            resources.get("HP", {}).get(key, HP_SCALE[tier]),
            resources.get("MP/SP", {}).get(key, ENERGY_SCALE[tier]))


def resource_caps(tier, attributes, mc=1, baseline=None):
    _, hp_scale, energy_scale = tier_multipliers(tier, baseline)
    formulas = (baseline or {}).get("character_generation", {}).get("resource_formulas", {})
    if all(key in formulas for key in RESOURCES):
        stats = dict(zip("力敏体智精", attributes))
        return tuple(int(sum(stats[k] for k in formulas[key]["attributes"]) * formulas[key]["scale"]
                         * (hp_scale * mc if key == "HP" else energy_scale)
                         + (sum(attributes) if formulas[key]["add_attribute_total"] else 0)) for key in RESOURCES)
    strength, agility, body, mind, spirit = attributes
    return (int(body * 100 * hp_scale * mc + sum(attributes)),
            int((mind + spirit) * 50 * energy_scale), int((strength + agility) * 50 * energy_scale))


def build_profile(row, plan, *, tier, source_text="", form=None, source_label="世界书", forms=None, baseline=None):
    name = row["name"]
    if tier is None:
        raise ValueError(f"「{name}」缺少可核对的生命层级。")
    raw_attrs = plan.get("attributes") or {}
    values = tuple(_num(raw_attrs.get(short, raw_attrs.get(long)), None) for short, long in zip("力敏体智精", ATTRIBUTES))
    level = int(_num(plan.get("level"), (tier - 1) * 4 + 1))
    notes = [f"{name}取自{source_label}。"]
    if None in values:
        notes.append(f"{name}未给出完整五维。缺项按官方 UID 42 的 25 点天赋与等级点平均分配作演练估算。")
    attributes = tuple(int(value) for value in _estimated_attributes(values, level, tier))
    available, length = _profile_forms(plan, source_text)
    forms = tuple(forms or available)
    if form and form not in forms:
        raise ValueError(f"「{name}」没有形态「{form}」。")
    form = form or next(iter(forms), None)
    length = _num(plan.get("bodyLength"), None) or length
    authored_mc = _num(plan.get("beastCoefficient"), None)
    form_mc, form_length = _form_scale_override(form, source_text, forms)
    if form and _HUMANOID_FORM.search(form):
        if (form_mc is not None and form_mc > 1) or (form_length is not None and form_length >= 10):
            mc = _beast_mc(form_length or 0, form_mc)
        else:
            mc = 1
    else:
        mc = _beast_mc(form_length or length, form_mc or authored_mc)
    mc = max(1, min(100, mc))
    resources, initial_resources = [], []
    for label, expected in zip(RESOURCES, resource_caps(tier, attributes, mc, baseline)):
        value = (plan.get("resources") or {}).get(label)
        explicit = _num(value.get("max"), None) if isinstance(value, dict) else _num(value, None)
        previous_maximum = explicit
        if label == "HP" and forms and mc > 1:
            base = resource_caps(tier, attributes, baseline=baseline)[0]
            if explicit is not None and explicit < expected:
                explicit += expected - base
        maximum = max(int(label == "HP"), int(expected if explicit is None else explicit))
        old_current = _num(value.get("current"), None) if isinstance(value, dict) and source_label.startswith("当前存档") else None
        opening = maximum
        if old_current is not None and previous_maximum:
            opening = min(maximum, max(int(label == "HP" and old_current > 0), math.floor(maximum * old_current / previous_maximum)))
        resources.append(maximum)
        initial_resources.append(opening)
    equipment = [card for card in plan.get("equipment", ()) if _matches(card, form)]
    weapon = max((card for card in equipment if _num(card.get("attack")) > 0), default={}, key=lambda item: _num(item["attack"]))
    weapon_reach = _reach(weapon) or 0
    armor = [card for card in equipment if _num(card.get("defense")) > 0]
    torso = next((card for card in armor if card.get("slot") in {"胸前", "躯干", "胸部", "全身", "躯体"}), None)
    defense = _num((torso or max(armor, default={}, key=lambda x: _num(x.get("defense")))).get("defense"))
    essential = [card for card in plan.get("skills", ()) if _matches(card, form)]
    official = bool(
        baseline
        and (
            (baseline.get("active_protocol") or {}).get("mode") == "official"
            or (baseline.get("official_combat_active") and not baseline.get("sources", {}).get("candlc_path"))
        )
    )
    skills = {move.name: move for card in essential if (move := _skill(card, form, weapon_reach, official=official))}
    permanent = tuple(_modifiers(text) for card in [*essential, *equipment]
                      if card.get("name") not in skills and card is not weapon
                      for text in _effects(card)
                      if not _CONDITIONAL_MOD.search(text))
    permanent += tuple(mod for card in plan.get("ascensions", ()) if _matches(card, form)
                       for mod in _element_modifiers(card))
    weapon_mods = tuple(_modifiers(text) for text in _effects(weapon)
                        if not re.search(r"若|如果|每回合|每场|法则|符合|暴击|击碎", text))
    skills.update({
        "普攻": Skill("普攻", "攻击", (baseline or {}).get("basic_attack_power") or 20, "1 [攻击]", damage=(("物理", 1),),
                     reach=max(weapon_reach, 5) if official else weapon_reach),
        "拉近目标": Skill("拉近目标", "动作", cost_text="1 [动作]", move=1, target="self"),
        "拉开距离": Skill("拉开距离", "动作", cost_text="1 [动作]", move=1, target="self"),
        "待机回气": Skill("待机回气", "动作", cost_text="1 [动作]", target="self"),
    })
    provenance = dict(row.get("provenance") or {})
    if baseline and baseline.get("active_protocol"):
        provenance["protocol"] = baseline["active_protocol"]
    return Profile(name, row["sourceRef"], tier, attributes, tuple(resources), tuple(initial_resources), form, forms, mc, skills,
                   tuple(card["name"] for card in equipment), int(_num(weapon.get("attack"))),
                   weapon.get("name", "徒手"), int(defense), permanent, weapon_mods,
                   row.get("portraitKey"), row.get("portraitUrl"), tuple(notes), provenance,
                   tier_multipliers(tier, baseline)[0], official=official)


@dataclass(frozen=True)
class Gambit:
    id: str
    enabled: bool
    priority: int
    slot: str
    skillName: str
    condition1: str
    condition2: str


def _recommended(profile):
    skills = sorted((move for move in profile.skills.values() if move.name not in _BASE and move.modeled),
                    key=lambda move: (not any(effect.heal for effect in move.effects), move.area is None,
                                      not any(effect.bans for effect in move.effects), -move.power, move.name))
    rows = []
    for move in skills:
        if move.slot == "反应":
            conditions = ("always", "")
        elif any(effect.heal for effect in move.effects):
            conditions = ("self_hp_lt_50" if move.target == "self" else "ally_hp_lt_50", "target_in_range")
        elif (move.area is not None or move.target_count) and move.target in {"enemy", "all"}:
            conditions = ("enemies_clustered", "target_in_range")
            rows.append((move, *conditions))
            conditions = ("target_in_range", "target_nearest")
        elif any(effect.bans for effect in move.effects) and move.target == "enemy":
            conditions = ("target_uncontrolled", "target_in_range")
        elif move.move and move.target == "self":
            conditions = ("target_far", "")
        elif move.target in {"self", "ally"}:
            conditions = ("always", "") if move.slot == "免费" and (move.cooldown or any(e.duration == 1 for e in move.effects)) else ("round_1", "")
        else:
            conditions = ("target_in_range", "target_lowest_hp")
        rows.append((move, *conditions))
    for name in ("普攻", "拉近目标", "待机回气"):
        rows.append((profile.skills[name], "always", ""))
    return tuple(Gambit(f"g{index}", True, index, move.slot, move.name, first, second)
                 for index, (move, first, second) in enumerate(rows, 1))


def profile_data(profile):
    return {"sourceRef": profile.source_ref, "name": profile.name, "lifeTier": profile.tier,
            "portraitKey": profile.portrait_key, "portraitUrl": profile.portrait_url, "forms": list(profile.forms),
            "form": profile.form, "resources": dict(zip(RESOURCES, profile.resources)),
            "initialResources": dict(zip(RESOURCES, profile.initial_resources)),
            "equipment": list(profile.equipment), "notes": list(profile.notes), "provenance": profile.provenance,
            "skills": [{"name": move.name, "slot": move.slot, "power": move.power, "costText": move.cost_text,
                        "simulatable": move.modeled,
                        **({} if move.modeled else {"reason": move.unmodeled_reason or "需要叙事裁定，自动演练会跳过"})}
                       for move in profile.skills.values()],
            "gambits": [vars(row) for row in _recommended(profile)]}


@dataclass(frozen=True)
class Unit:
    identity: str
    profile: Profile
    team: int
    position: int
    facing: int | None = None
    version_id: str | None = None


@dataclass
class State:
    unit: Unit
    position: int
    pools: list
    recharge: dict = field(default_factory=dict)
    statuses: dict = field(default_factory=dict)
    bans: set = field(default_factory=set)
    facing: int = 1
    reaction_used: bool = False

    @property
    def profile(self):
        return self.unit.profile

    @property
    def hp(self):
        return self.pools[0]


@dataclass
class Status:
    effect: Effect
    remaining: int
    shield: int


def _maximum(values):
    positive, negative = 0, 0
    for value in values:
        positive = max(positive, value)
        negative = min(negative, value)
    return positive + negative


def _top_three(values):
    return sum(sorted((value for value in values if value > 0), reverse=True)[:3]) + min(*values, 0) if values else 0


def _mod_list(state, weapon=False):
    return (*state.profile.mods, *(state.profile.weapon_mods if weapon else ()),
            *(status.effect.mods for status in state.statuses.values()))


def _effect_bonus(mods, field):
    return _maximum(getattr(mod, field) for mod in mods)


def _attributes_check(mods, index):
    return _maximum(mod.checks[index] for mod in mods)


def _die(seed, number, actor, target=0, family=0, detail=0):
    """Dice depend on what is being rolled, independent of changes in control flow."""
    packed = (seed << 22) | (number << 17) | (actor << 14) | (target << 11) | (family << 7) | detail
    mask = (1 << 64) - 1
    value = (packed + 0x9E3779B97F4A7C15) & mask
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & mask
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & mask
    return 1 + (value ^ (value >> 31)) % 20


def hit_rating(die, attacker_tier, defender_tier, distance, reach, mc, accuracy=0, evasion=0, disabled=False, *, official=False):
    if official:
        # 官方世界书 uid=45 口径无 canDLC 距离/射程命中加减值
        distance_mod = 0
        reach_mod = 0
    else:
        distance_mod = 4 if distance == 0 else 0 if distance <= 2 else -2 if distance <= 5 else -4 if distance <= 10 else -6
        longest = max(distance, reach)
        reach_mod = 6 if longest == 0 else 2 if longest <= 2 else 0
    usable_evasion = 0 if disabled or attacker_tier > defender_tier + 1 else evasion
    total = die + distance_mod + reach_mod + 2 * (mc - 1) + accuracy - usable_evasion
    grade, scale = _rating(max(-100, total))
    if disabled and scale < .8:
        grade, scale = "勉强", .8
    return total, grade, scale


def damage_amount(seed_damage, damage_types, defense, defender_attrs, rating=1, *, damage_up=0, damage_down=0,
                  pierce=0, dr=0, fixed_hit=0, fixed_guard=0):
    strength, agility, body, mind, spirit = defender_attrs
    mitigation = {"物理": (body + strength + agility) * .0025, "能量": (mind + spirit) * .004,
                  "精神": spirit * .008, "真实": 0}
    effective_defense = defense * (1 - min(1, max(0, pierce)))
    armor_factor = 2000 / (2000 + effective_defense)
    adjusted = seed_damage * max(0, 1 + damage_up) * max(0, 1 - damage_down)
    amount = 0
    for kind, share in damage_types:
        part = adjusted * share
        if kind != "真实":
            part = part * armor_factor * (1 - mitigation[kind]) - fixed_guard
        amount += max(0, part)
    amount *= rating
    if amount > 0:
        amount += fixed_hit
    return max(0, math.floor(amount * (1 - min(1, max(0, dr)))))


def _bans(state):
    state.bans = {ban for status in state.statuses.values() for ban in status.effect.bans}


def _target_conditions(conditions, index, source, states, number):
    target = states[index]
    distance = abs(source.position - target.position)
    for condition in conditions:
        if condition in _ORDER_CONDITIONS or condition in {"", "always", "enemies_clustered", "target_in_range"}:
            continue
        if condition == "self_hp_lt_50":
            valid = source.hp * 2 < source.profile.resources[0]
        elif condition == "self_hp_lt_30":
            valid = source.hp * 10 < source.profile.resources[0] * 3
        elif condition == "self_mp_ge_50":
            valid = source.pools[1] * 2 >= source.profile.resources[1]
        elif condition == "self_sp_ge_50":
            valid = source.pools[2] * 2 >= source.profile.resources[2]
        elif condition == "self_has_debuff":
            valid = any(status.effect.hostile for status in source.statuses.values())
        elif condition == "target_melee":
            valid = target.unit.team != source.unit.team and distance == 0
        elif condition == "target_near_mid":
            valid = target.unit.team != source.unit.team and distance <= 5
        elif condition == "target_far":
            valid = target.unit.team != source.unit.team and distance > 5
        elif condition == "target_controlled":
            valid = target.unit.team != source.unit.team and bool(target.bans)
        elif condition == "target_uncontrolled":
            valid = target.unit.team != source.unit.team and not target.bans
        elif condition == "ally_hp_lt_50":
            if target.unit.team == source.unit.team:
                valid = target.hp * 2 < target.profile.resources[0]
            else:
                valid = any(state.hp and state.unit.team == source.unit.team and state.hp * 2 < state.profile.resources[0]
                            for state in states)
        elif condition == "round_1":
            valid = number == 1
        elif condition == "round_ge_2":
            valid = number >= 2
        elif condition == "round_even":
            valid = number % 2 == 0
        else:
            valid = number >= 5
        if not valid:
            return False
    return True


def _order_value(condition, target, distance):
    if condition == "target_lowest_hp":
        return target.hp
    if condition == "target_highest_hp":
        return -target.hp
    if condition == "target_farthest":
        return -distance
    return distance


def _targets(move, actor, anchor, source_pos, states):
    if move.target_count:
        team = states[actor].unit.team
        eligible = [i for i, unit in enumerate(states) if unit.hp and (
            move.target == "all" or (unit.unit.team == team) == (move.target in {"ally", "self"}))]
        eligible.sort(key=lambda i: (i != anchor, abs(states[i].position - states[anchor].position), i))
        return tuple(eligible[:move.target_count])
    if move.area is None:
        return (anchor,)
    source, locked = states[actor], states[anchor]
    center = source_pos if move.self_center else locked.position
    direction = source.facing if move.self_center else _sign(locked.position - source_pos) or source.facing
    result = []
    for index, target in enumerate(states):
        distance = target.position - center
        allied = target.unit.team == source.unit.team
        if not target.hp or abs(distance) > move.area or move.exclude_self and index == actor:
            continue
        if move.target == "enemy" and allied or move.target in {"ally", "self"} and not allied:
            continue
        if move.shape == "环" and not distance or move.shape in {"扇", "线", "锥"} and distance * direction < 0:
            continue
        result.append(index)
    return tuple(result)


def _sign(value):
    return 1 if value > 0 else -1 if value < 0 else 0


def _move_destination(source, target, move):
    gap = target.position - source.position
    if move.name == "拉开距离":
        return source.position + (-_sign(gap) or -source.facing)
    if move.move:
        return source.position + _sign(gap) * min(move.move, abs(gap))
    return source.position


def _costs(move, profile):
    totals = [0, 0, 0]
    for amount, key, percent in move.costs:
        index = RESOURCES.index(key)
        totals[index] += math.ceil(amount * profile.resources[index] / 100) if percent else amount
    return tuple(totals)


def _fit_move(move, conditions, actor, states, number, bounds):
    source = states[actor]
    needs_enemy = move.move or move.target in {"enemy", "all"}
    if needs_enemy:
        candidates = [index for index, target in enumerate(states) if target.hp and target.unit.team != source.unit.team]
    elif move.target == "ally":
        candidates = [index for index, target in enumerate(states) if target.hp and target.unit.team == source.unit.team]
    else:
        candidates = [actor]
    if not candidates:
        return None
    if not needs_enemy:
        enemy_conditions = tuple(condition for condition in conditions if condition in _ENEMY_CONDITIONS)
        if enemy_conditions and not any(target.hp and target.unit.team != source.unit.team and
                                        _target_conditions(enemy_conditions, index, source, states, number)
                                        for index, target in enumerate(states)):
            return None
        conditions = tuple(condition for condition in conditions if condition not in _ENEMY_CONDITIONS)
    reach = max(move.reach, source.profile.mc // 2)
    ordering = tuple(condition for condition in conditions if condition in _ORDER_CONDITIONS)
    def order(index):
        target = states[index]
        distance = abs(source.position - target.position)
        return (*(_order_value(condition, target, distance) for condition in ordering), distance, index)
    for anchor in sorted(candidates, key=order):
        target = states[anchor]
        if not _target_conditions(conditions, anchor, source, states, number):
            continue
        effective = min(bounds[1], max(bounds[0], _move_destination(source, target, move)))
        if move.move and effective == source.position:
            continue
        if not (move.self_center or move.target == "self") and not source.profile.official and abs(effective - target.position) > reach:
            continue
        affected = _targets(move, actor, anchor if move.target != "self" or move.area is not None else actor, effective, states)
        if not affected:
            continue
        if "enemies_clustered" in conditions and ((move.area is None and not move.target_count) or sum(states[index].unit.team != source.unit.team for index in affected) < 2):
            continue
        return anchor, affected, effective
    return None


def _choose(rows, slot, actor, states, number, bounds, other_ready=True):
    state = states[actor]
    if "all" in state.bans or slot in state.bans:
        return None
    for move, conditions, base_cost in rows.get(slot, ()):
        if not move.modeled or move.both and (not other_ready or "动作" in state.bans):
            continue
        if move.name in state.recharge or move.move and "move" in state.bans:
            continue
        if "cast" in state.bans and (any(key == "MP" for _, key, _ in move.costs) or move.slot == "动作" and move.name not in _BASE):
            continue
        if "basic" in state.bans and move.name == "普攻":
            continue
        if any(have < need for have, need in zip(state.pools, base_cost)):
            continue
        if fit := _fit_move(move, conditions, actor, states, number, bounds):
            return move, fit, base_cost
    return None


def _finish_round(states, trace):
    rows = []
    for state in states:
        for name in tuple(state.recharge):
            state.recharge[name] -= 1
            if not state.recharge[name]:
                del state.recharge[name]
        if state.statuses:
            for key, status in tuple(state.statuses.items()):
                status.remaining -= 1
                if trace:
                    rows.append(f"| [{state.profile.name}]: [{status.effect.name}] 持续回合数 - 1 → [{status.remaining}] |")
                if not status.remaining:
                    del state.statuses[key]
            _bans(state)
    return rows


def _pay(pools, base, span):
    cost = tuple(min(have, need + math.floor(need * span / 10)) for have, need in zip(pools, base))
    for index, spent in enumerate(cost):
        pools[index] -= spent
    return cost


def _apply_damage(target, amount):
    for status in target.statuses.values():
        if status.shield:
            absorbed = min(status.shield, amount)
            status.shield -= absorbed
            amount -= absorbed
    amount = min(target.hp, amount)
    target.pools[0] -= amount
    return amount


def _blocked(seed, number, actor, states, destination, slot):
    source = states[actor]
    step = _sign(destination - source.position)
    if step == 0:
        return destination
    for offset, position in enumerate(range(source.position, destination, step)):
        enemies = [(target.profile.attributes[1], index) for index, target in enumerate(states)
                   if target.hp and target.unit.team != source.unit.team and target.position == position]
        if not enemies:
            continue
        speed, index = max(enemies)
        family = 5 if slot == "动作" else 13 if slot == "免费" else 7
        attacking = source.profile.attributes[1] + _die(seed, number, actor, index, family, offset)
        defending = speed + _die(seed, number, actor, index, family + 1, offset)
        if attacking < defending:
            return position
    return destination


class _BattleHooks:
    """Trusted Python callbacks share per-fight memory, including on seeded replay."""
    def __init__(self, callbacks, states, seed, trace):
        self.callbacks = callbacks
        self.context = {"states": states, "seed": seed, "trace": trace, "round": 0, "memory": {}}

    def __call__(self, event, **values):
        callback = self.callbacks.get(event)
        if callback is not None:
            return callback({**self.context, **values})

    def amount(self, event, original, **values):
        result = self(event, amount=original, **values)
        if result is None:
            return original
        if type(result) not in (int, float) or not math.isfinite(result) or result < 0:
            raise ValueError(f"{event} 必须返回非负有限数值或 None。")
        return result


def _trigger_reaction(target_index, attacker_index, states, tables, number, rows, mp_actions=None, measure=None, hooks=None):
    if tables is None:
        return None
    target = states[target_index]
    attacker = states[attacker_index]
    if target.reaction_used or not target.hp or "all" in target.bans or "反应" in target.bans:
        return None
    for react, conditions, base_cost in tables[target_index].get("反应", ()):
        if not react.modeled or react.name in target.recharge:
            continue
        if "cast" in target.bans and any(key == "MP" for _, key, _ in react.costs):
            continue
        if any(have < need for have, need in zip(target.pools, base_cost)):
            continue
        if not _target_conditions(conditions, attacker_index, target, states, number):
            continue
        if react.damage and not react.effects and not target.profile.official and abs(attacker.position - target.position) > max(react.reach, target.profile.mc // 2):
            continue
        target.reaction_used = True
        before_mp = target.pools[1]
        spent = _pay(target.pools, base_cost, 0)
        if hooks:
            hooks("on_pay", actor=target_index, move=react, spent=spent)
        if mp_actions is not None and spent[1]:
            mp_actions.append({"actorId": target.unit.identity, "skill": react.name, "before": before_mp,
                               "spent": spent[1], "after": target.pools[1], "base": base_cost[1], "span": 0,
                               "targets": [target.unit.identity]})
        if react.cooldown:
            target.recharge[react.name] = react.cooldown + 1
        if measure is not None and measure.get("watch") == ("active", react.name):
            measure["hits"] += 1
        if rows is not None:
            cost_str = "／".join(f"{label} [{value}]" for label, value in zip(RESOURCES, spent) if value) or "无"
            rows.extend(["{反应动作}", f"| 反应者: [{target.profile.name}] | 技能: [{react.name}] | 消耗: {cost_str} |"])
        for effect in react.effects:
            if effect.hostile:
                continue
            for label, amount, percentage in effect.heal:
                idx = RESOURCES.index(label)
                maximum = target.profile.resources[idx]
                value = math.floor(maximum * amount / 100 if percentage else amount)
                applied = min(maximum - target.pools[idx], value)
                target.pools[idx] += applied
                if hooks and label == "HP" and applied:
                    hooks("on_heal", actor=target_index, target=target_index, move=react, amount=applied)
                if rows is not None:
                    rows.append(f"| [{target.profile.name}] 恢复: {label} [{applied}] |")
            if effect.cleanse:
                hostile = [key for key, status in target.statuses.items() if status.effect.hostile]
                for key in hostile[:effect.cleanse]:
                    del target.statuses[key]
                _bans(target)
            if effect.duration:
                target.statuses[(target_index, react.name, effect.name)] = Status(effect, effect.duration, effect.shield)
                target.bans.update(effect.bans)
                if measure is not None and measure.get("watch") == ("status", effect.name):
                    measure["hits"] += 1
                if rows is not None:
                    rows.append(f"| 状态效果: [{target.profile.name}] 获得 [{effect.name}]，持续 [{effect.duration}] 回合 |")
        return react
    return None


def _execute(chosen, actor, states, seed, number, bounds, rows, mp_actions=None, measure=None, hooks=None, *, tables=None):
    move, (anchor, affected, destination), base_cost = chosen
    source = states[actor]
    target_anchor = states[anchor]
    if measure is not None and measure.get("watch") == ("active", move.name):
        measure["hits"] += 1
    prior_position = source.position
    if move.move:
        source.position = destination if move.teleport else _blocked(seed, number, actor, states, destination, move.slot)
        destination = source.position
        if rows is not None:
            rows.extend(["{战术动作}", f"| 行动者: [{source.profile.name}] | 技能: [{move.name}] | 位置 [{prior_position}] → [{destination}] |"])
        if move.name in _BASE:
            source.facing = _sign(destination - prior_position) or source.facing
            return
        affected = _targets(move, actor, anchor if move.target != "self" or move.area is not None else actor, destination, states)
        if not (move.target == "self" or move.self_center) and not source.profile.official and abs(destination - target_anchor.position) > max(move.reach, source.profile.mc // 2):
            affected = ()
    if not move.self_center and source.position != target_anchor.position:
        source.facing = _sign(target_anchor.position - source.position)
    positions = [states[index].position for index in affected]
    span = 0
    if move.area is not None and positions:
        span = max(positions) - min(positions) + int(any(states[index].profile.mc > 1 for index in affected))
    before_mp = source.pools[1]
    spent = _pay(source.pools, base_cost, span)
    if hooks:
        hooks("on_pay", actor=actor, move=move, spent=spent)
    if mp_actions is not None and spent[1]:
        mp_actions.append({"actorId": source.unit.identity, "skill": move.name, "before": before_mp,
                           "spent": spent[1], "after": source.pools[1], "base": base_cost[1], "span": span,
                           "targets": [states[index].unit.identity for index in affected]})
    if move.cooldown:
        source.recharge[move.name] = move.cooldown + 1
    if rows is not None:
        cost = "／".join(f"{label} [{value}]" for label, value in zip(RESOURCES, spent) if value) or "无"
        stage = "{攻击行动}" if any(states[index].unit.team != source.unit.team for index in affected) else "{战术动作}"
        rows.extend([stage, f"| {'攻方' if stage == '{攻击行动}' else '行动者'}: [{source.profile.name}] | 技能: [{move.name}] | 所使武器: [{source.profile.weapon if move.use_weapon else '无'}] | 消耗: {cost} |"])
        if move.area is not None:
            covered = "、".join(states[index].profile.name for index in affected) or "无"
            rows.append(f"| 范围消耗计算: 目标跨度 ΔP [{span}] | 实际覆盖: [{covered}] | 总消耗: {cost} |")
        if not affected:
            rows.append("| 结果: [移动受阻或目标离开射程] |")
    attacking_mods = _mod_list(source, move.use_weapon)
    active_mods = (*attacking_mods, move.mods)
    accuracy = _effect_bonus(active_mods, "accuracy")
    damage_up = sum(mod.damage_up for mod in active_mods)
    pierce = _effect_bonus(active_mods, "pierce")
    fixed_hit = _top_three([mod.fixed_hit for mod in active_mods])
    raw_damage = (source.profile.attributes[move.attribute] * 10 * (source.profile.damage_scale or TIER_SCALE[source.profile.tier]) + move.power +
                  (source.profile.attack if move.use_weapon else 0))
    family = 1 if move.slot == "动作" else 9 if move.slot == "免费" else 2
    save_family = 3 if move.slot == "动作" else 11 if move.slot == "免费" else 4
    settled = []
    for target_index in affected:
        target = states[target_index]
        opposing = source.unit.team != target.unit.team
        reaction = None
        if opposing and (move.damage or any(effect.hostile for effect in move.effects)):
            reaction = _trigger_reaction(target_index, actor, states, tables, number, rows, mp_actions, measure, hooks)
        defending_mods = _mod_list(target)
        landed = not opposing
        if move.damage or opposing:
            distance = abs(source.position - target.position)
            total_damage = 0
            for segment in range(move.segments):
                die = _die(seed, number, actor, target_index, family, segment * 2)
                if source.profile.tier != target.profile.tier:
                    other = _die(seed, number, actor, target_index, family, segment * 2 + 1)
                    die = max(die, other) if source.profile.tier > target.profile.tier else min(die, other)
                total, grade, scale = hit_rating(die, source.profile.tier, target.profile.tier, distance, move.reach,
                    target.profile.mc, accuracy, _effect_bonus(defending_mods, "evasion"), "all" in target.bans,
                    official=source.profile.official)
                landed |= scale >= .8
                damage = 0
                if move.damage:
                    attack = raw_damage / move.segments
                    if hooks:
                        size_bonus = 2 * (target.profile.mc - 1)
                        ordinary_grade = _rating(max(-100, total - size_bonus))[0] if size_bonus else grade
                        if "all" in target.bans and ordinary_grade in ("失手", "擦伤"):
                            ordinary_grade = "勉强"
                        hit = dict(actor=actor, target=target_index, move=move, segment=segment, grade=grade,
                                   hit_total=total, size_bonus=size_bonus, grade_without_size=ordinary_grade)
                        attack = hooks.amount("modify_attack", attack, **hit)
                    damage = damage_amount(attack, move.damage, target.profile.defense, target.profile.attributes,
                        scale, damage_up=damage_up, damage_down=_top_three([mod.damage_down for mod in defending_mods]), pierce=pierce,
                        dr=_effect_bonus(defending_mods, "dr"), fixed_hit=fixed_hit,
                        fixed_guard=_top_three([mod.fixed_guard for mod in defending_mods]))
                    base_damage = damage
                    if move.area is not None and target.profile.mc > 1:
                        damage = math.floor(damage * target.profile.mc * SHAPE_SCALE[move.shape])
                    if hooks:
                        hit.update(base_damage=base_damage, geometry_damage=damage)
                        damage = math.floor(hooks.amount("modify_damage_taken", damage, **hit))
                        hit.update(hp_before=target.hp, shield_before=sum(status.shield for status in target.statuses.values()))
                    hp_loss = _apply_damage(target, damage)
                    total_damage += hp_loss
                    if hooks:
                        hooks("on_damage", **hit, amount=damage, hp_loss=hp_loss)
                if rows is not None:
                    base = f" 初始伤害: [{attack:g}] |" if move.damage else ""
                    damage_row = f" 结算伤害: [{damage}] |" if move.damage else ""
                    rows.extend([f"| 守方: [{target.profile.name}] | 距离: [{distance}] |{base}",
                                 f"| 检定结果: d20[{die}]，总值 [{total:g}] | 结果: [{grade}] |{damage_row}"])
                if not target.hp:
                    break
            if rows is not None and move.damage:
                settled.append(f"| [{target.profile.name}] 最终伤害: [{total_damage}] |")
        if reaction and reaction.damage and target.hp and source.hp and (target.profile.official or abs(source.position - target.position) <= max(reaction.reach, target.profile.mc // 2)):
            r_mods = (*_mod_list(target, reaction.use_weapon), reaction.mods)
            s_mods = _mod_list(source)
            r_die = _die(seed, number, target_index, actor, 10, 0)
            if target.profile.tier != source.profile.tier:
                r_other = _die(seed, number, target_index, actor, 10, 1)
                r_die = max(r_die, r_other) if target.profile.tier > source.profile.tier else min(r_die, r_other)
            r_dist = abs(source.position - target.position)
            r_total, r_grade, r_scale = hit_rating(
                r_die, target.profile.tier, source.profile.tier, r_dist, reaction.reach,
                source.profile.mc, _effect_bonus(r_mods, "accuracy"),
                _effect_bonus(s_mods, "evasion"), "all" in source.bans,
                official=target.profile.official,
            )
            r_raw = (target.profile.attributes[reaction.attribute] * 10 * (target.profile.damage_scale or TIER_SCALE[target.profile.tier])
                     + reaction.power + (target.profile.attack if reaction.use_weapon else 0))
            r_dmg = damage_amount(
                r_raw, reaction.damage, source.profile.defense, source.profile.attributes, r_scale,
                damage_up=sum(mod.damage_up for mod in r_mods),
                damage_down=_top_three([mod.damage_down for mod in s_mods]),
                pierce=_effect_bonus(r_mods, "pierce"),
                dr=_effect_bonus(s_mods, "dr"),
                fixed_hit=_top_three([mod.fixed_hit for mod in r_mods]),
                fixed_guard=_top_three([mod.fixed_guard for mod in s_mods]),
            )
            r_loss = _apply_damage(source, r_dmg)
            if rows is not None:
                rows.append(f"| 反应反击: [{target.profile.name}] [{reaction.name}] → [{source.profile.name}] | d20[{r_die}]，总值 [{r_total:g}] [{r_grade}] | 伤害: [{r_loss}] |")
        if not target.hp:
            continue
        for effect_number, effect in enumerate(move.effects):
            recipient, recipient_id = (target, target_index) if effect.hostile or move.target == "ally" else (source, actor)
            if effect.hostile:
                if not landed or not opposing:
                    continue
                guard, dc, attr, multiplier = effect.dc
                if attr is not None:
                    dc += source.profile.attributes[attr] * multiplier
                bonus = _effect_bonus(active_mods, "inflict")
                dc += bonus / (2 if effect.bans else 1)
                die = _die(seed, number, actor, target_index, save_family, effect_number)
                ac = recipient.profile.attributes[guard] + die + _attributes_check(defending_mods, guard) + _effect_bonus(defending_mods, "resist")
                if rows is not None:
                    rows.append(f"| [{recipient.profile.name}] 豁免 [{effect.name}]: {ATTRIBUTES[guard]}与 d20[{die}] → AC [{ac:g}]／DC [{dc:g}] | 结果: [{'抵抗' if ac >= dc else '失败'}] |")
                if ac >= dc:
                    continue
            elif recipient_id == actor and target_index != affected[0]:
                continue
            if effect.push:
                direction = _sign(recipient.position - source.position) or source.facing
                prior = recipient.position
                recipient.position = min(bounds[1], max(bounds[0], recipient.position + direction * effect.push))
                if rows is not None:
                    rows.append(f"| [{recipient.profile.name}] 被动位移: 位置 [{prior}] → [{recipient.position}] |")
            for label, amount, percentage in effect.heal:
                index = RESOURCES.index(label)
                maximum = recipient.profile.resources[index]
                amount = math.floor(maximum * amount / 100 if percentage else amount)
                applied = min(maximum - recipient.pools[index], amount)
                recipient.pools[index] += applied
                if hooks and label == "HP" and applied:
                    hooks("on_heal", actor=actor, target=recipient_id, move=move, amount=applied)
                if rows is not None:
                    rows.append(f"| [{recipient.profile.name}] 恢复: {label} [{applied}] |")
            if effect.cleanse:
                hostile = [key for key, status in recipient.statuses.items() if status.effect.hostile]
                for key in hostile[:effect.cleanse]:
                    del recipient.statuses[key]
                _bans(recipient)
            if effect.duration:
                recipient.statuses[(actor, move.name, effect.name)] = Status(effect, effect.duration, effect.shield)
                recipient.bans.update(effect.bans)
                if measure is not None and measure.get("watch") == ("status", effect.name):
                    measure["hits"] += 1
                if rows is not None:
                    rows.append(f"| 状态效果: [{recipient.profile.name}] 获得 [{effect.name}]，持续 [{effect.duration}] 回合 |")
    if rows is not None and move.name == "待机回气":
        rows.append("| 结算: [待机，本动作不提供额外资源回复] |")
    if settled:
        rows.extend(["{结算清单}", *settled])


def _axis(states):
    units = []
    for state in sorted(states, key=lambda state: state.position):
        name = state.profile.name + ("(MC=" + str(state.profile.mc) + ")" if state.profile.mc > 1 else "")
        label = "红方" if state.unit.team else "蓝方"
        facing = "正向" if state.facing > 0 else "负向"
        tags = [f"{status.effect.name}({status.remaining}回合)" for status in state.statuses.values()]
        if not state.hp:
            tags.append("击倒")
        stamps = "，".join(["面向" + facing, *tags[:8]])
        units.append(f"【{label}】{name}(位置[{state.position}]，{stamps})")
    return "| 位置轴: " + " — ".join(units) + " |"


def _snapshot(states):
    return {"states": {state.unit.identity: dict(zip(RESOURCES, state.pools)) for state in states},
            "positions": [{"id": state.unit.identity, "position": state.position,
                           "statuses": ([f"{status.effect.name}（{status.remaining}回合）" for status in state.statuses.values()]
                                        + (["击倒"] if not state.hp else []))[:16]}
                          for state in states]}


def _active_teams(states):
    sides = {state.unit.team for state in states if state.hp}
    return next(iter(sides)) if len(sides) == 1 else None, len(sides) < 2


def _fight(units, tables, seed, bounds, trace=False, measure=None, *, track_mp=False, hooks=None):
    states = [State(unit, unit.position, list(unit.profile.initial_resources), facing=unit.facing or (-1 if unit.team else 1))
              for unit in units]
    if hooks:
        hooks = _BattleHooks(hooks, states, seed, trace)
        hooks("on_battle_start")
    initial = _snapshot(states) if trace else None
    rounds = []
    core_count = attack_count = 0
    empty_mp = any(state.unit.team == 0 and state.profile.resources[1] > 0 and not state.pools[1] for state in states)
    empty_sp = any(state.unit.team == 0 and state.profile.resources[2] > 0 and not state.pools[2] for state in states)
    track_focus = track_mp and measure is not None
    if track_focus:
        focus = next(state for state in states if state.unit.identity == measure["focusId"])
        measure["mpEmpty"] = focus.profile.resources[1] > 0 and focus.pools[1] == 0
    winner = None
    for number in range(1, ROUND_LIMIT + 1):
        for state in states:
            state.reaction_used = False
        if hooks:
            hooks.context["round"] = number
            hooks("on_round_start")
        mp_actions = [] if track_mp else None
        rows = ["<action_info>", "{战况总览}", f"| 第 {number} 回合 |", "{站位与距离}",
                f"| 坐标范围: [{bounds[0]}~{bounds[1]}] |", _axis(states)] if trace else None
        clock_notes = []
        for target_index, state in enumerate(states):
            if not state.hp:
                continue
            for (actor, _, _), status in tuple(state.statuses.items()):
                effect = status.effect
                if not effect.hp_tick:
                    continue
                if effect.hp_tick < 0:
                    amount = damage_amount(-effect.hp_tick, ((effect.dot_type, 1),), 0, state.profile.attributes,
                                           damage_down=_top_three([mod.damage_down for mod in _mod_list(state)]),
                                           dr=_effect_bonus(_mod_list(state), "dr"))
                    hp_loss = _apply_damage(state, amount)
                    if hooks:
                        hooks("on_damage", actor=actor, target=target_index, move=None, segment=0, grade=None,
                              base_damage=amount, geometry_damage=amount, amount=amount, hp_loss=hp_loss)
                    amount = -hp_loss
                else:
                    amount = min(effect.hp_tick, state.profile.resources[0] - state.hp)
                    state.pools[0] += amount
                    if hooks and amount:
                        hooks("on_heal", actor=actor, target=target_index, move=None, amount=amount)
                if trace:
                    clock_notes.append(f"| [{state.profile.name}] [{effect.name}]: HP [{amount:+d}] |")
                if not state.hp:
                    break
        if clock_notes:
            rows.extend(["{回合结算}", *clock_notes])
        winner, finished = _active_teams(states)
        initiative = []
        if not finished:
            for index, state in enumerate(states):
                if not state.hp:
                    continue
                mods = _mod_list(state)
                die = _die(seed, number, index)
                attack = _choose(tables[index], "攻击", index, states, number, bounds)
                action = _choose(tables[index], "动作", index, states, number, bounds)
                move_attack = attack[0].mods.initiative if attack else 0
                move_action = action[0].mods.initiative if action else 0
                fixed = _effect_bonus(mods, "initiative")
                agility = state.profile.attributes[1] * (1 + _effect_bonus(mods, "initiative_pct"))
                value = agility + die + move_attack + move_action + fixed
                initiative.append((value, index, die, agility, move_attack, move_action, fixed))
            initiative.sort(key=lambda entry: (-entry[0], entry[1]))
            if trace:
                rows.extend(["{行动顺序}", f"| 序列: {' → '.join(states[record[1]].profile.name for record in initiative)} |"])
                for value, index, die, agility, attack, action, fixed in initiative:
                    rows.append(f"| [{states[index].profile.name}]: 敏捷 [{agility:g}] + 骰 [{die}] + 攻击先手 [{attack:g}] + 动作先手 [{action:g}] + 固定修正 [{fixed:g}] = [{value:g}] |")
            for _, index, *_ in initiative:
                state = states[index]
                if not state.hp:
                    continue
                if hooks and state.bans:
                    sources = tuple(dict.fromkeys(key[0] for key, status in state.statuses.items()
                                                  if state.bans.intersection(status.effect.bans)))
                    if sources:
                        hooks("on_control_turn", target=index, sources=sources)
                if "all" in state.bans:
                    if hooks:
                        sources = tuple(dict.fromkeys(key[0] for key, status in state.statuses.items()
                                                      if "all" in status.effect.bans))
                        hooks("on_control_skip", target=index, sources=sources)
                    if trace:
                        rows.extend(["{战术动作}", f"| 行动者: [{state.profile.name}] | 结果: [强控，跳过攻击和动作] |"])
                    continue
                free_chosen = _choose(tables[index], "免费", index, states, number, bounds, True)
                if free_chosen:
                    _execute(free_chosen, index, states, seed, number, bounds, rows, mp_actions, measure, hooks, tables=tables)
                    if hooks:
                        hooks("on_after_action", actor=index, move=free_chosen[0])
                    if state.unit.team == 0:
                        empty_mp |= state.profile.resources[1] > 0 and not state.pools[1]
                        empty_sp |= state.profile.resources[2] > 0 and not state.pools[2]
                    winner, finished = _active_teams(states)
                    if finished:
                        break
                    if not state.hp:
                        continue
                action_ready = True
                queued_attack = _choose(tables[index], "攻击", index, states, number, bounds)
                slots = ("攻击", "动作") if queued_attack and queued_attack[0].both else _SLOTS
                for slot in slots:
                    chosen = _choose(tables[index], slot, index, states, number, bounds, action_ready)
                    if not chosen:
                        continue
                    _execute(chosen, index, states, seed, number, bounds, rows, mp_actions, measure, hooks, tables=tables)
                    if hooks:
                        hooks("on_after_action", actor=index, move=chosen[0])
                    if state.unit.team == 0 and slot == "攻击":
                        attack_count += 1
                        core_count += int(chosen[0].name not in _BASE)
                    if state.unit.team == 0:
                        empty_mp |= state.profile.resources[1] > 0 and not state.pools[1]
                        empty_sp |= state.profile.resources[2] > 0 and not state.pools[2]
                    winner, finished = _active_teams(states)
                    action_ready = False
                    if chosen[0].both or finished or not state.hp:
                        break
                if finished:
                    break
        maintenance = _finish_round(states, trace)
        if track_focus:
            mine = [item for item in mp_actions if item["actorId"] == measure["focusId"]]
            measure["mpSpent"] += sum(item["spent"] for item in mine)
            measure["mpEmpty"] |= any(item["after"] == 0 for item in mine)
            for item in mine:
                uses = measure["skillUses"]
                uses[item["skill"]] = uses.get(item["skill"], 0) + 1
        if trace:
            if maintenance:
                rows.extend(["{状态维护}", *maintenance])
            rows.extend(["{回合结束}", _axis(states)])
            for state in states:
                pools = " | ".join(f"{label} [{value}/{maximum}]" for label, value, maximum in zip(RESOURCES, state.pools, state.profile.resources))
                rows.append(f"| [{state.profile.name}]: {pools} |")
            if finished or number == ROUND_LIMIT:
                rows.extend(["{战斗结算}", f"| 结果: [{_outcome(winner, units, number)}] |"])
            rows.append("</action_info>")
            snapshot = {"number": number, **_snapshot(states), "actionInfo": "\n".join(rows)}
            if track_mp:
                snapshot["mpActions"] = mp_actions
            rounds.append(snapshot)
        if finished:
            break
    if hooks:
        hooks("on_battle_end", winner=winner)
    return (winner, number, core_count, attack_count, empty_mp, empty_sp, initial, rounds)


def _outcome(winner, units, rounds):
    if winner is None:
        return "达回合上限，战局未决" if rounds == ROUND_LIMIT else "双方均已倒地，战局未决"
    return "、".join(unit.profile.name for unit in units if unit.team == winner) + " 获胜"


def _validate_table(rows, profile):
    rows = _items(rows, "战术指令", 0, 80)
    ids = set()
    prepared = []
    for row in rows:
        row = _object(row, "战术指令")
        line_id = exact_text(row.get("id"), "战术行标识", 80)
        if line_id in ids:
            raise ValueError("同一角色的战术行标识重复。")
        ids.add(line_id)
        enabled = row.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError("启用战术行须用布尔值。")
        priority = _count(row.get("priority"), "顺位", 0, 1000)
        name = exact_text(row.get("skillName"), "技能名", 120)
        slot = row.get("slot")
        move = profile.skills.get(name)
        if not move or slot != move.slot:
            raise ValueError(f"「{profile.name}」当前形态没有「{name}」的所选行动槽。")
        conditions = (row.get("condition1") or "", row.get("condition2") or "")
        if any(not isinstance(value, str) or value and value not in CONDITIONS for value in conditions):
            raise ValueError("请选择战术表支持的条件。")
        if enabled:
            prepared.append((priority, slot, move, conditions))
    return {slot: tuple((move, conditions, _costs(move, profile))
                        for _, actual, move, conditions in sorted(prepared, key=lambda row: row[0]) if actual == slot)
            for slot in _ALL_SLOTS}


def _default_table(profile, basic=False):
    rows = [vars(row) for row in _recommended(profile) if not basic or row.skillName in _BASE]
    return _validate_table(rows, profile)


def simulate(args, get_profile, *, hooks=None):
    """Run each strategy on the same seed sequence, rerunning only representative battles with tracing."""
    started = monotonic()
    args = _object(args, "战术演练")
    track_mp = report_metric(args) in RESOURCE_METRICS
    games = _count(args.get("games", 200), "每策略场次", min(GAME_COUNTS), max(GAME_COUNTS))
    if games not in GAME_COUNTS:
        raise ValueError("每策略场次请选择 1、50、100、200、400 或 800。")
    seed = _count(args.get("seed", 20261129), "起始骰运编号", 0, 1_000_000_001 - games)
    title = exact_text(args.get("title") or "战术演练", "演练标题", 160)
    teams = _object(args.get("teams"), "双方阵容")
    units = []
    team_order = ("ally", "enemy")
    identities = set()
    for team, label in enumerate(team_order):
        for raw in _items(teams.get(label), "每方队员", 1, 4):
            item = _object(raw, "参战者")
            identity = exact_text(item.get("id"), "队员标识", 80)
            if identity in identities:
                raise ValueError("参战者标识重复。")
            identities.add(identity)
            source = exact_text(item.get("sourceRef"), "来源标识", 400)
            form = exact_text(item["form"], "形态", 80) if item.get("form") else None
            position = _count(item.get("position"), "初始位置", -100, 100)
            version = exact_text(item["versionId"], "参战版本标识", 120) if item.get("versionId") else None
            profile = get_profile(source, form, version) if version else get_profile(source, form)
            facing = item.get("facing")
            if facing is not None and (type(facing) is not int or facing not in {-1, 1}):
                raise ValueError("面向须为正向 1 或负向 -1。")
            if not profile.initial_resources[0]:
                raise ValueError(f"「{profile.name}」在当前存档中已倒地，无法入阵。")
            units.append(Unit(identity, profile, team, position, facing, version))
    focus_id = args.get("focusId", units[0].identity)
    if not isinstance(focus_id, str) or focus_id not in {unit.identity for unit in units if unit.team == 0}:
        raise ValueError("比较对象须为策略方阵容中的角色 ID。")
    bounds = min(-10, min(unit.position for unit in units) - 5), max(10, max(unit.position for unit in units) + 5)
    default_tables = [_default_table(unit.profile) for unit in units]
    comparisons = _items(args.get("strategies"), "对比策略", 1, 12)
    configs = []
    for index, raw in enumerate(comparisons, 1):
        strategy = _object(raw, "对比策略")
        name = exact_text(strategy.get("name"), "策略名称", 120)
        gambits = _object(strategy.get("gambits", {}), "角色战术表")
        if gambits.keys() - identities:
            raise ValueError("战术表包含未参战的队员标识。")
        tables = [_validate_table(gambits[unit.identity], unit.profile) if unit.identity in gambits else default_tables[i]
                  for i, unit in enumerate(units)]
        configs.append((f"strategy-{index}", name, tables))
    single = args.get("singleStrategy", False)
    if type(single) is not bool or single and len(configs) != 1:
        raise ValueError("单案演练须恰好保留一套策略。")
    if len(configs) == 1 and not single:
        configs.append(("strategy-2", "默认保底", [_default_table(unit.profile, basic=True) if unit.team == 0 else default_tables[i]
                                                   for i, unit in enumerate(units)]))
    outcomes = []
    strategies = []
    groups = []
    mechanism = args.get("mechanism") if isinstance(args.get("mechanism"), dict) else {}
    watch = (mechanism.get("kind"), mechanism.get("name") or mechanism.get("label"))
    modeled = {("active", move.name) for unit in units for move in unit.profile.skills.values() if move.modeled}
    modeled.update(("status", effect.name) for unit in units for move in unit.profile.skills.values()
                   for effect in move.effects if move.modeled and effect.duration)
    watch = watch if isinstance(watch[1], str) and isinstance(watch[0], str) and watch in modeled else None
    mechanism_counts = {}
    for identity, name, tables in configs:
        trials = []
        mp_spent = empty_mp = hits = 0
        skill_uses = {}
        for game in range(games):
            if game % 16 == 0 and monotonic() - started > 28:
                raise ValueError("演练达到 28 秒计算时限，请减少场次或对照策略后重试。")
            measure = {"focusId": focus_id, "mpSpent": 0, "mpEmpty": False, "skillUses": skill_uses, "watch": watch, "hits": 0}
            trials.append(_fight(units, tables, seed + game, bounds, measure=measure, track_mp=track_mp, hooks=hooks))
            mp_spent += measure["mpSpent"]
            empty_mp += measure["mpEmpty"]
            hits += measure["hits"]
        if watch:
            mechanism_counts[identity] = hits
        outcomes.extend(trials)
        groups.append(trials)
        wins = sum(result[0] == 0 for result in trials)
        strategies.append({"id": identity, "name": name, "battles": games, "wins": wins, "knockouts": wins,
                           "unresolved": sum(result[0] is None for result in trials),
                           "averageRounds": round(sum(result[1] for result in trials) / games, 2),
                           "endedWithinTen": sum(result[0] is not None and result[1] <= 10 for result in trials),
                           "coreUses": sum(result[2] for result in trials), "attackUses": sum(result[3] for result in trials),
                           "emptyMpBattles": sum(result[4] for result in trials), "emptySpBattles": sum(result[5] for result in trials),
                           "roundLimitBattles": sum(result[0] is None and result[1] == ROUND_LIMIT for result in trials)})
        if track_mp:
            strategies[-1]["focusMP"] = {"spent": mp_spent, "averageSpent": round(mp_spent / games, 2),
                                         "emptyBattles": empty_mp, "skillUses": skill_uses}
    paired_index = min(range(games), key=lambda index: (
        len({trials[index][0] for trials in groups}) == 1, groups[0][index][0] is None,
        groups[0][index][0] != 0, groups[0][index][1], index))
    picks = [(0, paired_index, "代表战局")] if single else [(0, paired_index, "同骰运"), (1, paired_index, "同骰运")]
    fastest = min(range(games), key=lambda index: (groups[0][index][0] != 0, groups[0][index][1], index))
    if fastest != paired_index and groups[0][fastest][0] == 0:
        picks.append((0, fastest, "最快胜局"))
    if len(configs) > 2:
        picks.append((2, paired_index, "同骰运"))
    examples = []
    for counter, (group, index, label) in enumerate(picks, 1):
        identity, name, tables = configs[group]
        winner, number, _, _, _, _, initial, rounds = _fight(units, tables, seed + index, bounds, trace=True,
                                                             track_mp=track_mp, hooks=hooks)
        examples.append({"id": f"case-{counter}", "title": f"{name[:106]} · {label}", "strategyId": identity,
                         "seed": seed + index, "initial": initial, "rounds": rounds,
                         "outcome": _outcome(winner, units, number)})
    attacks = sum(result[3] for result in outcomes)
    total = len(outcomes)
    active = units[0].profile.provenance.get("protocol") or {}
    protocol_name = active.get("version")
    provenance = f"本次面板使用的战斗协议为{protocol_name}。" if protocol_name else _PROVENANCE
    notes = [provenance, "世界书面板按资源上限开局，当前存档面板沿用各项资源现值的百分比，临时状态省略。普通打击取躯干防御，缺少躯干标记时取最高的单件防御。",
             "同一骰运编号按全局回合、双方固定阵位槽、判定种类和连击段映射 d20。技能改选、受控与空过不挪用其他行动的骰子。每单位先动作后攻击，合用技能消耗两槽。",
             "仅自动结算可静态辨认的数值和行为约束。复杂联动、规则改写、叙事免疫、死亡豁免、战意、区域延迟、集群与召唤物须按原件另行裁定。技能自带的独有机制可能只模拟其基础伤害。待机只结束动作槽，自然回复须有明确条款。",
             "技能先手取轮首可选指令，移动或受控可能改变实际出手；范围以单轴几何、可达中心和指定阵营结算。攻击命中的附加效果从勉强起触发，敌方状态须有可辨认的豁免公式。"]
    notes.extend(dict.fromkeys(note for unit in units for note in unit.profile.notes))
    default_proto_label = "官方战斗协议" if any(unit.profile.official for unit in units) else "1.7.8 · canDLC"
    simulation = {"protocolVersion": protocol_name or default_proto_label, "assumptions": notes[:16], "blocks": list(DEFAULT_BLOCKS),
                  "focusId": focus_id, "roundLimit": ROUND_LIMIT, "mechanismCounts": mechanism_counts,
                  "seedRange": {"start": seed, "end": seed + games - 1}, "pairedRolls": not single, "totalBattles": total,
                  "participants": [{"id": unit.identity, "name": unit.profile.name, "sourceRef": unit.profile.source_ref,
                                    "tier": unit.profile.tier, "form": unit.profile.form,
                                    "versionId": unit.profile.provenance.get("versionId", unit.version_id),
                                    "provenance": unit.profile.provenance,
                                    "maxResources": dict(zip(RESOURCES, unit.profile.resources)),
                                    **({"mc": unit.profile.mc} if unit.profile.mc > 1 else {}),
                                    **({"portraitUrl": unit.profile.portrait_url} if unit.profile.portrait_url else {})}
                                   for unit in units],
                  "strategySides": {label: [unit.identity for unit in units if unit.team == team]
                                    for team, label in enumerate(("protagonist", "opponent"))},
                  "strategies": strategies, "representatives": examples,
                  "kpis": [
                      {"label": "10 回合内终结率", "value": f"{sum(row['endedWithinTen'] for row in strategies) / total:.1%}",
                       "detail": "双方任一阵营在第 10 回合结束前被击倒，按全部策略的场次合计。"},
                      {"label": "平均回合数", "value": round(sum(result[1] for result in outcomes) / total, 2),
                       "detail": f"包含达到 {ROUND_LIMIT} 回合上限的未决场次。"},
                      {"label": "核心技能触发占比", "value": f"{sum(result[2] for result in outcomes) / (attacks or 1):.1%}",
                       "detail": "我方实际执行的非普攻攻击技能，占全部已执行攻击槽指令的比例。"},
                  ]}
    if track_mp:
        mp_empty = sum(result[4] for result in outcomes)
        sp_empty = sum(result[5] for result in outcomes)
        simulation["kpis"].append({"label": "资源续航／空蓝空体率", "value": f"MP {mp_empty / total:.1%} · SP {sp_empty / total:.1%}",
                                   "detail": "我方任一角色至少一次用空 MP 或 SP 的场次比例，分别统计。"})
    validate_simulation(simulation)
    return title, simulation
