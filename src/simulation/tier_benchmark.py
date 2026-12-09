"""同阶试金石、本机体系参照与分定位对标。"""

from __future__ import annotations

import json
import re
from dataclasses import replace

from src.core.safety import assert_writable_path, filesystem_path, sha256_text
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock
from src.protocol.combat_guardrail import _panel_tier, check_board, revision_board
from src.simulation import gambit_engine as ge


_BENCHMARK_ROLES = {
    "baseline": ("均势物理骑士", "物理骑士", "以稳定的单体攻防和连续出手检验常规交锋。", "striker"),
    "burst": ("高压范围元素法师", "元素法师", "以远程能量法术和范围爆发检验前三回合承压、能量防御与巨兽范围承伤。", "striker"),
    "warden": ("重防控场守卫", "圣盾卫士", "以重甲、恢复与控场检验破防能力和久战消耗。", "tank"),
}
_ROLE_NAMES = {"striker": "常规输出", "tank": "坦克前排", "support": "辅助控场", "beast": "巨兽与双形态", "summon": "召唤"}


def _benchmark_tier(value):
    if type(value) is int and 1 <= value <= 6:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-6]", value):
        return int(value)
    raise ValueError("试金石阶位须为 1 至 6。")


def _upper(bounds, fraction=.85):
    low, high = bounds
    return round(low + (high - low) * fraction)


def _affix(name, text):
    return {"name": name, "text": text}


def _benchmark_stats(tier, level, role, baseline):
    rules = baseline["character_generation"]
    cap = (rules.get("npc_attribute_max") or {}).get(str(tier))
    allocation = level - rules["attributes"]["level_offset"]
    # 每种模板共 25 点天赋，每项不超过 6。按角色专长分配等级点。
    talents, order = {
        "baseline": ((6, 6, 6, 3, 4), (0, 2, 1, 4, 3)),
        "burst": ((3, 5, 5, 6, 6), (3, 4, 2, 1, 0)),
        "warden": ((6, 4, 6, 3, 6), (2, 4, 0, 1, 3)),
    }[role]
    step = tier - rules["attributes"]["tier_offset"]
    points = [0] * 5
    priorities = (order[0], order[0], order[1], *order)
    while allocation:
        available = False
        for i in priorities:
            if (cap is None or talents[i] + step + points[i] < cap) and allocation:
                points[i] += 1
                allocation -= 1
                available = True
        if not available:
            raise ValueError("现行 NPC 单项上限无法容纳该等级的五维分配。")
    values = [base + step + point for base, point in zip(talents, points)]
    details = {key: f"{base}+{step}+{point}={value}" for key, base, point, value in zip("力敏体智精", talents, points, values)}
    return dict(zip("力敏体智精", values)), details


# Each column follows one school from an apprentice's kit to its sixth-tier relics.
_KITS = {
    "baseline": {
        "weapon": "卫兵短剑 骑兵佩剑 十字长剑 银翼大剑 狮鹫誓剑 黎明圣剑",
        "armor": "皮革剑士衫 锁环短甲 钢鳞胸甲 银翼半身甲 狮心板甲 晨星圣铠",
        "attack": "短剑直刺 马镫斩击 十字分斩 银翼突击 狮鹫俯斩 黎明裁决",
        "passive": "剑术步法 骑手平衡 决斗警觉 银翼军纪 誓约勇气 晨星意志",
    },
    "burst": {
        "weapon": "榛木短杖 余烬魔杖 蓝晶法杖 风暴棱镜 白焰权杖 群星天球杖",
        "armor": "学徒斗篷 隔热法衣 秘银织袍 风眼披肩 白焰星纹袍 天球仪式袍",
        "attack": "电弧 火矢 冰晶棱枪 连锁闪雷 白焰射线 星核流束",
        "area": "火花爆裂 霜环喷涌 灰烬之锥 雷云降临 日珥喷发 星群坍缩",
        "passive": "法术聚焦 余烬亲和 霜晶折射 雷云共鸣 白焰导流 星盘演算",
    },
    "warden": {
        "weapon": "卫戍铁锤 城门钉锤 礼拜堂战锤 钟楼圣锤 磐石权锤 圣城奠基锤",
        "armor": "铆钉胸甲 城卫链甲 堡垒重甲 钟楼板甲 教团壁垒铠 圣城门卫甲",
        "attack": "盾缘撞击 塔盾重击 铁壁锤击 钟摆横击 圣门破击 磐石震击",
        "control": "盾面推拒 城门驱逐 盾墙推进 钟声禁足 誓印拘束 圣域封锁",
        "heal": "急救包扎 战地救护 圣泉敷治 礼拜堂祷词 守夜者祷言 圣坛赐福",
        "shield": "木盾遮护 钢盾掩护 壁龛屏障 钟楼庇护 教团圣障 圣城穹顶",
        "passive": "沉重脚步 城门值守 盾墙纪律 石像守护 壁垒信条 圣城誓约",
    },
}


def _ascension_cost(baseline, noun):
    cost = baseline["ascension_tiers"][noun]["active_cost"]
    parts = [f"{percent:g}%最大{resource}" for resource, percent in cost["resource_percent"].items()]
    parts.extend(f"[{act}]" for act in cost["actions"])
    if cost["per_battle"]:
        parts.append(f"每场战斗限用{cost['per_battle']}次")
    return " + ".join(parts)


def _official_plan(tier, role, baseline, level, quality, limits, stats, details, names):
    """官书没有多行动扩展的射程、穿透、位移和控制时长表。使用官书的攻击及资源机制。"""
    mage, guard = role == "burst", role == "warden"
    label, _, purpose, _ = _BENCHMARK_ROLES[role]
    resource = "MP" if mage else "SP"
    dtype = "能量" if mage else "物理"
    attr = "智力" if mage else "力量"
    lo, hi = limits["skill_power"]
    power = max(lo, min(_upper((lo, hi), .85 if mage else .76), (hi * 9 - 1) // 10))
    cost = _upper(limits["skill_cost"], .48)
    gear_stat = _upper(limits["gear_stat"], .79)
    skills = [{"name": names["attack"], "type": "主动", "kind": "skill", "quality": quality,
               "tags": [attr, "范围:2(敌方)" if mage else "单体", "伤害", dtype, f"威力: {power}"],
               "costText": f"[攻击: {cost} {resource}]", "power": power,
               "effects": [_affix("元素投射" if mage else "盾击" if guard else "剑击", f"造成100%{dtype}伤害。")]}]
    equipment = [{"name": names["weapon"], "type": "武器", "slot": "右手", "quality": quality,
                  "attack": gear_stat, "tags": [f"攻击: {gear_stat}"], "effects": []},
                 {"name": names["armor"], "type": "防具", "slot": "胸前", "quality": quality,
                  "defense": _upper(limits["gear_stat"], .85 if guard else .72), "effects": []}]
    equipment[1]["tags"] = [f"防御: {equipment[1]['defense']}"]

    if limits.get("pct_mod"):
        pct = _upper(limits["pct_mod"], .75)
        skills.append({"name": names["passive"], "kind": "skill", "type": "被动", "quality": quality,
                       "tags": ["被动", "自身"], "effects": [_affix("守势" if guard else "蓄势",
                             f"减伤增幅+{pct}%。" if guard else f"伤害增幅+{pct}%。")]})
        equipment[0]["effects"].append(_affix("聚力", f"伤害增幅+{pct}%。"))
        equipment[1]["effects"].append(_affix("护身", f"减伤增幅+{pct}%。"))
    if guard and limits.get("resource_base"):
        heal = _upper(limits["resource_base"], .78)
        skills.append({"name": names["heal"], "kind": "skill", "type": "主动", "quality": quality,
                       "costText": f"[动作: {cost} MP]", "tags": ["精神", "自身", "治疗"],
                       "effects": [_affix("战地救护", f"恢复自身{heal}点HP。")]})
    if tier >= 4:
        # 高阶 NPC 的实际技能数包含层级追加；三个定位均可用防护动作。
        pool = _upper(limits["resource_base"]) if limits.get("resource_base") else gear_stat
        skills.append({"name": {"baseline": "誓剑护身", "burst": "星辉屏障", "warden": "卫城屏障"}[role],
                       "type": "主动", "kind": "skill", "quality": quality,
                       "costText": f"[动作: {cost} MP]", "tags": ["精神", "自身", "防护"],
                       "effects": [_affix("屏障", f"自身获得{pool:g}点护盾。")]})
    # 只安装三条协议主核时仍可依据核心表生成备用攻击。
    if tier >= 6 and len(skills) < 3:
        skills.append({**skills[0], "name": names.get("area") or names["attack"] + "·连式"})
    if "affix_max" in limits and tier >= 2:
        pct = _upper(limits["pct_mod"], .62)
        rank = {4: "微弱要素", 5: "微弱权能", 6: "微弱法则"}.get(tier)
        accuracy = _upper(limits["hit_dodge_mod"]) if limits.get("hit_dodge_mod") else None
        for card in [*skills, *equipment]:
            active = card.get("type") == "主动"
            added = [("护阵", f"减伤增幅+{pct}%"), ("定心", f"命中+{accuracy}" if accuracy else f"伤害增幅+{pct}%")]
            if card is equipment[1] or card.get("type") == "被动" and guard:
                added[0] = ("反震", f"额外固定物理伤害+{_upper(limits['flat_dmg'])}")
            for name, modifier in added:
                if len(card["effects"]) >= limits["affix_max"]:
                    break
                text = f"自身获得[{name}]，{modifier}，持续1回合。" if active else modifier + "。"
                if rank and len(card["effects"]) + 1 == limits["affix_max"]:
                    name = rank + "[" + name + "]"
                card["effects"].append(_affix(name, text))
    stairs = []
    if tier >= 4:
        noun = {4: "要素", 5: "权能", 6: "法则"}[tier]
        kind = {4: "element", 5: "power", 6: "law"}[tier]
        theme = {"baseline": "剑誓", "burst": "星轨", "warden": "城壁"}[role]
        passive = _affix("被动·庇护" if tier == 6 else "庇护", f"固定减伤+{gear_stat}。")
        action = _affix("主动·封锁" if tier == 6 else "封锁", "目标进行精神属性检定，初始DC="
                        f"{_upper(limits['save_base_dc']) if limits.get('save_base_dc') else 10}"
                        "，失败则获得[封锁]，禁止[攻击]，持续1回合。")
        stairs.append({"name": theme + noun, "kind": kind, "type": "被动" if tier == 4 else noun,
                       "costText": "无" if tier == 4 else _ascension_cost(baseline, noun),
                       "description": theme + ("常驻强化防御。" if tier == 4 else "扭曲局部现实，使目标暂时无法攻击。"),
                       "effects": [passive] if tier == 4 else [action] if tier == 5 else [passive, action]})
    resources = dict(zip(ge.RESOURCES, ge.resource_caps(tier, tuple(stats.values()), baseline=baseline)))
    return {"name": label, "description": purpose, "lifeTier": tier, "level": level, "completeLoadout": True, "attributes": stats,
            "attributeDetails": details, "resources": resources, "skills": skills, "equipment": equipment,
            "ascensions": stairs, "battleStyle": purpose}


def _benchmark_plan(tier, role, baseline):
    label, _, use, _ = _BENCHMARK_ROLES[role]
    level = baseline["tier_levels"][str(tier)][1]
    quality = baseline["tier_qualities"][str(tier)]
    limits = baseline["quality_limits"][quality]
    stats, details = _benchmark_stats(tier, level, role, baseline)
    names = {key: line.split()[tier - 1] for key, line in _KITS[role].items()}
    if not baseline.get("sources", {}).get("candlc_path"):
        return _official_plan(tier, role, baseline, level, quality, limits, stats, details, names)
    mage, warden = role == "burst", role == "warden"
    distance = ("中程(5)" if tier <= 2 else "远程(6)") if mage else "近程(2)"
    rounds = _upper(limits["buff_debuff_rounds"], .5) if tier > 1 else 0

    def number(key, fraction=.52):
        return _upper(limits[key], fraction)

    def strength(key, fraction):
        # Use the lower end of the strong band when the reviewer's near-cap light would fire.
        return min(number(key, fraction), max(number(key, .75), int((limits[key][1] * 9 - 1) // 10)))

    def stance(name, modifier):
        return _affix(name, f"自身获得[{name}]，{modifier}，持续{rounds}回合。")

    def restoration(resource):
        return f"恢复自身{round(number('resource_base') * 1.5)}点{resource}。"

    def barrier():
        timer = f"，持续{rounds}回合" if rounds else ""
        return f"自身获得{number('resource_base')}点护盾{timer}。"

    def action(name, slot, resource, tags, effects, cost_fraction=.5, **fields):
        return {"name": name, "kind": "skill", "type": "主动", "quality": quality,
                "costText": f"[{slot}: {number('skill_cost', cost_fraction)} {resource}]",
                "tags": tags, "effects": effects, **fields}

    resources = {}
    for key, formula in baseline["character_generation"]["resource_formulas"].items():
        scale = baseline["resource_multipliers"]["HP" if key == "HP" else "MP/SP"][str(tier)]
        base = sum(stats[a] for a in formula["attributes"]) * formula["scale"] * scale
        resources[key] = int(base + (sum(stats.values()) if formula["add_attribute_total"] else 0))

    dc = number("save_base_dc")

    def restriction(state, guard, attribute, ban):
        return (f"目标进行{guard}属性检定，初始DC={dc}+5+0.5×施加者{attribute}，失败则获得[{state}]，"
                f"禁止{ban}，持续{number('weak_ctrl_rounds')}回合。")

    def attack(area=False):
        power = strength("skill_power", .85 if area else .78)
        dtype = "能量" if mage else "物理"
        form = ("范围: 中程(3)+圆(敌方)" if tier in (1, 2, 4, 6) else "范围: 中程(3)+锥(敌方)") if area else "单体"
        if mage:
            text = "通过施术媒介造成100%能量伤害。"
            fx = [_affix("元素扩散" if area else "聚能投射", text)]
            if tier >= 2:
                fx.append(stance("环流屏障", f"固定减伤+{number('flat_dr')}") if area
                          else stance("元素护幕", f"减伤增幅+{number('pct_mod')}%"))
            if tier >= 4:
                fx.append(stance("风眼校准", f"命中+{number('hit_dodge_mod')}") if area
                          else _affix("晶格囚笼", restriction("晶格囚笼", "精神", "智力", "移动")))
        elif warden:
            fx = [_affix("铁盾撞角", "造成100%物理伤害。")]
            if tier >= 2:
                fx.append(stance("盾面倾斜", f"减伤增幅+{number('pct_mod')}%"))
            if tier >= 4:
                fx.append(stance("重锤压制", f"状态施加+{number('generic_status_mod')}"))
        else:
            fx = [_affix("剑尖贯刺", "造成100%物理伤害。")]
            if tier >= 2:
                fx.append(stance("侧身格挡", f"固定减伤+{number('flat_dr')}"))
            if tier >= 4:
                fx.append(_affix("锁步交锋", restriction("锁步交锋", "敏捷", "力量", "移动")))
        return action(names["area" if area else "attack"], "攻击", "MP" if mage else "SP",
                      ["智力" if mage else "力量", form, f"有效距离: {distance}", "伤害", f"威力: {power}", dtype],
                      fx, .58 if area else .48, power=power)

    skills = [attack()]
    if mage:
        skills.append(attack(area=True))
    if warden:
        if tier < 4:
            push = number("move_max")
            control = f"[位移: {push}] 目标进行体质属性检定，初始DC={dc}+10+施加者体质，失败则击退{push}格。"
        else:
            control = restriction("禁足", "体质", "体质", "移动")
        ctl = [_affix("封锁通道", control)]
        heal = [_affix("战地照护", restoration("HP"))]
        shield = [_affix("盾下庇护", barrier())]
        if tier >= 2:
            ctl.append(stance("架盾支撑", f"固定减伤+{number('flat_dr')}"))
            heal.append(stance("救护掩体", f"减伤增幅+{number('pct_mod')}%"))
            shield.append(stance("驻守掩体", f"固定减伤+{number('flat_dr')}"))
        if tier >= 4:
            ctl.append(stance("哨卫戒备", f"状态抵抗+{number('generic_status_mod')}"))
            heal.append(stance("紧急集结", f"先手+{number('init_mod')}"))
            shield.append(stance("壁垒支点", f"体质检定+{number('attr_check_mod')}"))
        if tier == 1:
            skills[0]["effects"][0]["text"] += control
            skills[0]["tags"].append("控制")
        else:
            skills.append(action(names["control"], "动作", "SP", ["体质", "单体", "有效距离: 近程(2)", "控制"], ctl))
        skills.extend((action(names["heal"], "动作", "MP", ["精神", "自身", "有效距离: 贴身(0)", "治疗"], heal, .55),
                       action(names["shield"], "动作", "MP", ["精神", "自身", "有效距离: 贴身(0)", "增益", "防护"], shield, .45)))
    if role == "baseline" and tier >= 4:
        salute = ("银翼决斗礼", "狮鹫挑战", "黎明誓言")[tier - 4]
        skills.append(action(salute, "动作", "SP", ["精神", "自身", "有效距离: 贴身(0)", "增益"], [
            stance("守住剑围", f"闪避+{number('hit_dodge_mod')}"),
            stance("抢占剑线", f"先手+{number('init_mod')}"),
            stance("剑士定力", f"状态抵抗+{number('generic_status_mod')}")]))

    if mage:
        passive = [_affix("法术共振", f"伤害增幅+{number('pct_mod')}%。")]
        weapon_fx = [_affix("导能刻槽", f"额外固定能量伤害+{number('flat_dmg')}。")]
        armor_fx = [_affix("隔热内衬", f"固定减伤+{number('flat_dr')}。")]
    elif warden:
        passive = [_affix("盾墙支架", f"固定减伤+{number('flat_dr')}。")]
        weapon_fx = [_affix("配重锤头", f"额外固定物理伤害+{number('flat_dmg')}。")]
        armor_fx = [_affix("交叠钢板", f"减伤增幅+{number('pct_mod')}%。")]
    else:
        passive = [_affix("决斗架势", f"减伤增幅+{number('pct_mod')}%。")]
        weapon_fx = [_affix("开刃", f"伤害增幅+{number('pct_mod')}%。")]
        armor_fx = [_affix("衬甲", f"固定减伤+{number('flat_dr')}。")]
    if tier == 2:
        passive.append(_affix(("火种护身" if mage else "盾侧掩体" if warden else "厚革护腕"),
                              f"{'减伤增幅+' + str(number('pct_mod')) + '%' if warden else '固定减伤+' + str(number('flat_dr'))}。"))
        weapon_fx.append(_affix("施法焦距" if mage else "锤柄长度" if warden else "剑身长度", f"有效距离：{distance}。"))
        armor_fx.append(_affix("织纹结界" if mage else "棉甲夹层" if warden else "交错钢环",
                               f"固定减伤+{number('flat_dr')}。" if warden else f"减伤增幅+{number('pct_mod')}%。"))
    if tier >= 3:
        passive.append(_affix("法术稳定" if mage else "神龛祝福" if warden else "骑士纪律",
                              f"状态抵抗+{number('generic_status_mod')}。"))
        weapon_fx.append(_affix("聚焦镜片" if mage else "盾缘引导" if warden else "剑镡平衡", f"命中+{number('hit_dodge_mod')}。"))
        armor_fx.append(_affix("折光织纹" if mage else "甲叶偏转" if warden else "活动护胁", f"闪避+{number('hit_dodge_mod')}。"))
    if tier >= 4:
        passive.append(_affix("观星定时" if mage else "岗哨号角" if warden else "决斗先机", f"先手+{number('init_mod')}。"))
        weapon_fx.append(_affix("相位透镜" if mage else "锥形锤喙" if warden else "破甲刃线", f"穿透+{number('pen_pct')}%。"))
        armor_fx.append(_affix("偏光结界" if mage else "圣坛铭板" if warden else "银鳞夹层", f"DR+{number('dr_pct')}%。"))
    skills.append({"name": names["passive"], "kind": "skill", "type": "被动", "quality": quality, "costText": "无",
                   "tags": ["被动", "自身"], "effects": passive})
    offense = strength("gear_stat", .85 if mage else .8)
    defense = strength("gear_stat", .85 if warden else .75)
    gear = [{"name": names["weapon"], "type": "武器", "slot": "右手", "quality": quality, "attack": offense,
             "tags": [f"攻击: {offense}", f"有效距离: {distance}"], "effects": weapon_fx},
            {"name": names["armor"], "type": "防具", "slot": "胸前", "quality": quality, "defense": defense,
             "tags": [f"防御: {defense}"], "effects": armor_fx}]

    stairs = []
    if tier == 4:
        name, effect, mod = {
            "baseline": ("不屈战意", "剑锋意志", f"命中+{number('hit_dodge_mod') + 2}。"),
            "burst": ("奥术贯通", "透射", f"穿透+{number('pen_pct') + 4}%。"),
            "warden": ("磐石壁垒", "石肤", f"固定减伤+{limits['flat_dr'][1] + 25}。"),
        }[role]
        stairs.append({"name": name, "kind": "element", "type": "被动", "costText": "无", "effects": [_affix(effect, mod)]})
    if tier in (5, 6):
        law = tier == 6
        inscriptions = {
            ("baseline", 5): ("狮鹫折翼之地仍有誓剑守望", "狮心未停此甲便不卸下"),
            ("baseline", 6): ("此刃曾从长夜取回黎明", "愿晨星照见甲下未愈的伤"),
            ("burst", 5): ("杖首白焰取自不熄的灯塔", "群星的银线曾缚住白焰"),
            ("burst", 6): ("七重星轨在杖尖重逢", "织袍之人将夜空披在肩头"),
            ("warden", 5): ("举锤者曾在断桥独守七夜", "守夜人的名字刻在甲里"),
            ("warden", 6): ("第一声锤响唤醒了圣城", "城门倒下时此甲仍在门前"),
        }[role, tier]
        for piece, line in zip(gear, inscriptions):
            piece["tags"].append("铭文: " + line)
        kind, noun = ("law", "法则") if law else ("power", "权能")
        theme, name, offense_name, stat, ban, passive_name, constant = {
            "baseline": ("令对手的武器失去攻击的轨迹", ("决斗誓约", "锋刃主宰"), "缴械之誓",
                         "力量", "[攻击]", "无缺剑路", f"命中+{number('hit_dodge_mod') + 2}。"),
            "burst": ("使施法区域内的时间停在两次动作之间", ("弧光断时", "静止星刻"), "停摆",
                      "智力", "[动作]", "永恒折射", f"穿透+{number('pen_pct') + 4}%。"),
            "warden": ("使指定敌人的手臂如城门基石一般沉重", ("不动城门", "圣城基石"), "封门",
                       "体质", "[攻击]", "不可撼动", f"固定减伤+{limits['flat_dr'][1] + 50:g}。"),
        }[role]
        turns = int(limits["weak_ctrl_rounds"][1])
        control = (f"目标进行精神属性检定，初始DC={dc}+5+0.5×施加者{stat}，失败则获得[{offense_name}]，"
                   f"禁止{ban}，持续{turns}回合。")
        entry = {"name": name[int(law)] + noun, "kind": kind, "type": noun, "costText": _ascension_cost(baseline, noun),
                 "description": f"{'改写交锋规则' if law else '短时扭曲局部现实'}，{theme}。"
                                f"可选{distance}内一名敌人，豁免失败则暂时剥夺其{ban}行动资源。",
                 "effects": ([_affix("被动·" + passive_name, constant)] if law else [])
                            + [_affix(("主动·" if law else "") + offense_name, control)]}
        stairs.append(entry)
    return {"name": label, "description": use, "lifeTier": tier, "level": level, "completeLoadout": True, "strictCover": True,
            "attributes": stats, "attributeDetails": details, "resources": resources, "skills": skills, "equipment": gear,
            "ascensions": stairs, "battleStyle": use}



def _benchmark_profile(row, plan, baseline, enable_ascension=False):
    profile = ge.build_profile(row, plan, tier=row["tier"], source_label="常规协议标尺", baseline=baseline)
    compiled = []
    for stair in plan["ascensions"]:
        if not enable_ascension or stair["kind"] not in {"power", "law"}:
            continue
        effects = stair["effects"]
        law = stair["kind"] == "law"
        tags = ["单体", *(tag for tag in plan["equipment"][0]["tags"] if tag.startswith("有效距离"))]
        if law:
            tags.append(f"冷却: {ge.ROUND_LIMIT}")
        # 双槽与百分比资源由原引擎结算，冷却覆盖整场（法则仅一次）。
        active = {"name": stair["name"], "costText": stair["costText"], "tags": tags,
                  "effects": [effect for effect in effects if not effect["name"].startswith("被动")]}
        move = ge._skill(active, None, 0)
        if not (move and move.modeled and move.both and len(move.costs) == 2 and any(e.dc and e.bans for e in move.effects)):
            raise ValueError("当前协议的登神行动或消耗无法完整结算。")
        passive = tuple(ge._modifiers(e["text"]) for e in effects if e["name"].startswith("被动"))
        profile = replace(profile, skills={**profile.skills, move.name: move}, mods=profile.mods + passive)
        compiled.append(stair["name"])
    return replace(profile, provenance={**profile.provenance, "standardAscensions": compiled,
                                        "protocol": baseline.get("active_protocol", {})})

# 完整建模只承认可逐项核对的原语。能算一次攻击，不等于同卡的叠层与联动都能算。
_MOD_CLAUSE = re.compile(
    r"(?:常驻[：:]?)?(?:(?:命中|闪避|先手|先攻)(?:检定)?|(?:攻击|最终)?伤害增幅|(?:通用)?减伤增幅|百分比减伤|伤害减免"
    r"|穿透|DR|(?:额外)?固定(?:物理|能量|精神|真实)?伤害|(?:受击时?)?固定减伤|(?:通用)?状态(?:施加|抵抗)"
    r"|(?:力量|体质|智力|敏捷|精神)(?:属性)?检定)\s*(?:[+＋-]|提高|提升|增加|降低|减少)\s*\d+(?:\.\d+)?%?"
)
_DAMAGE_CLAUSE = re.compile(r"(?:通过施术媒介|对(?:目标|敌方单体|范围内敌人)?(?:各)?|本次攻击)?造成(?:纯)?(?:\d+(?:\.\d+)?%\s*)?(?:物理|能量|精神|真实)伤害")
_HEAL_CLAUSE = re.compile(r"(?:为(?:目标|自身)|立即)?恢复(?:自身|目标|其)?\d+(?:%最大)?点?(?:HP|MP|SP)", re.I)
_SHIELD_CLAUSE = re.compile(r"(?:自身|目标|为目标)?(?:获得|生成|赋予|展开|构筑|附加)\s*\d+\s*点(?:通用|临时|物理|能量|精神|魔法|生命|神圣)?护盾(?:[，,]\s*持续\d+回合)?")
_CONTROL_CLAUSE = re.compile(r"(?:\[位移:\s*\d+\]\s*)?(?:令)?目标进行(?:一次)?(?:力量|敏捷|体质|智力|精神)(?:属性)?(?:检定|豁免)[，,；;]\s*(?:初始)?DC\s*[=＝]\s*\d+(?:\s*\+\s*\d+)?\s*\+\s*(?:0\.5[×*])?施加者(?:力量|敏捷|体质|智力|精神)[，,]\s*失败则(?:击退\d+格|获得\[[^\]]+\][，,]\s*(?:禁止移动|禁止\[(?:攻击|动作)\]|无法行动)[，,]\s*持续\d+回合)")
_STANCE = re.compile(r"自身获得\[([^\]]+)\][，,]([^，,]+)[，,]持续(\d+)回合")
_COMPLEX_EFFECT = re.compile(r"叠层|叠加层|层数|标记|印记|回响|叠至|阈值|引爆|形态切换|共享|转化|每(?:场|次)|若|如果|触发|回收|联动|消耗一层")
_UNMODELED_MECHANIC = re.compile(
    r"每层|最大\d+层|上限\d+层"
    r"|每回合(?:开始|结束|初|末|限|[^，。；]{0,12}(?:恢复|回复)[^，。；]{0,10}(?:MP|SP)|失去)"
    r"|下(?:一)?次(?:攻击|行动|伤害|受到|施放|使用|技能)"
    r"|被(?:击杀|击败|命中|攻击)时|受到(?:致命|攻击|近战|物理|能量|精神|真实|元素|魔法)?伤害时(?!固定减伤)"
    r"|生命值(?:降至|低于|高于)|降至\d+%"
    r"|持续性?区域|领域(?:内|存续)|庇护区|地形|残留[^，。；]{0,12}(?:残烬|区域|雾|火焰)"
    r"|复活|免死|保留1点?HP|不死不灭|生命(?:偷取|汲取|吸取)|吸取目标|斩杀|剥离|转移[^，。；]{0,12}增益"
    r"|返还[^，。；]{0,16}伤害|反噬|反击|伤害转移|代为承受|蒸发[^，。；]{0,8}法力"
    r"|无视(?:目标)?(?:一切|所有|部分|\d+%|护盾|减伤|防御|免疫|等级)|忽略[^，。；]{0,12}(?:固定减伤|防御|护盾)"
    r"|治疗(?:量|效率|恢复)?(?:提升|提高|降低|减少|减半|归零)|无法恢复生命|禁疗"
    r"|技能消耗(?:增加|降低|减少)|法力负担|移动(?:速度|距离)(?:提升|提高|降低|减少|[+＋])|行动速度|位置值翻倍"
    r"|攻击(?:范围|次数)[+＋]|有效范围层次[+＋]|范围[+＋]\d"
    r"|命中评级最低|绝对(?:命中|闪避|免疫)"
    r"|免疫[^，。；]{0,16}(?:恐惧|控制|位移|击退|伤害|毒素|即死|异常|跌落)|可抵御|抵御[^，。；]{0,12}(?:攻击|伤害)"
    r"|(?:力量|敏捷|体质|智力|精神)对抗|对抗成功|无法被驱散|难以(?:闪避|格挡|偏转)|常规偏转"
    r"|(?<!初始)DC\s*[=＝]\s*基础DC"
    r"|消耗\d*个?\[动作\][^，。；]{0,12}(?:解除|挣脱|移除)|震碎[^，。；]{0,8}解除"
    r"|重新施放|自动修复|常驻威压|背刺|隐身|潜行|镜像|分身|傀儡"
    r"|只吸收(?:物理|能量|精神|真实)伤害|仅吸收(?:物理|能量|精神|真实)伤害"
    r"|仅对[^，。；]{0,14}(?:生效|有效)|额外(?:造成|附加)[^，。；]{0,8}\d+点(?!固定)"
    r"|造成\s*\d+\s*点(?:物理|能量|精神|真实|魔法|火焰|冰霜|雷电)"
    r"|(?:施放|释放|持杖进行|辨识)[^，。；]{0,18}时"
    r"|目标处于|处于[^，。；]{0,12}时"
    r"|敌方全体|所有敌(?:人|方)[^，。；]{0,10}(?:先攻|先手|命中|闪避|防御|抵抗|减伤)|战斗时敌方"
    r"|持续[一二三四五六七八九十]+回合|牵引至|干扰[^，。；]{0,12}(?:视线|视野|判断|感知|锁定)"
    r"|无法再次|穿透伤害"
)
_BOUNDARY_NOTE = re.compile(
    r"^(?:且|并|也|亦|但)?(?:"
    r"不(?:附带|额外|会|自动|提高|赋予|获得|穿透|因|直接|另行|将|拆分|抵扣|突破|预知|叠加|作为|影响|产生|改变|剥夺|强制|封印|用于|免除|以此|取消|移除|修复|阻止|再生|复活|抹除|制造|扩展|读取|判定|知晓|发现|降低|撤销|追加|计入|是).*"
    r"|不能(?:叠加|作用于|宣告).*"
    r"|不可叠加.*|无法叠加.*|无额外.*|同源刷新不叠加.*|重复施放刷新.*|两效果同次豁免.*"
    r"|被动位移不触发阻挡检定.*|受常规阻挡检定约束.*|按常规阻挡检定结算.*"
    r"|按(?:实际|常规)?(?:战斗)?协议.*"
    r"|按(?:同类|状态|巨兽)(?:固定)?(?:修正|抵抗|协议).*"
    r"|与同一状态的最高特定施加修正相加.*|控制效果的施加修正减半.*|与[^，。；]{0,14}取高.*"
    r"|仅[\u4e00-\u9fff]{1,6}(?:形态)?生效|两种形态(?:均可|有效)|入战常驻"
    r"|全套[^，。；]{0,12}计为一件防具.*|[^，。；]{0,16}计为同一件装备.*|装备参与技能伤害的方式依.*"
    r"|技能沿用其自身威力与有效距离.*"
    r")$"
)
_FLAVOR_FORBIDDEN = re.compile(
    r"护盾|恢复|回复|治疗|驱散|净化|解除|击退|拉拽|牵引|眩晕|冻结|沉默|禁锢|致盲|麻痹|中毒|灼烧|流血"
    r"|免疫|无视|忽略|必中|偷取|吸取|复活|斩杀|剥离|削减|反击|反噬|召唤|地形|领域|庇护|隐匿"
    r"|移速|速度(?:提升|降低)|抵抗(?:提升|微弱|表现)|检定(?:获得|提升|降低|加值|修正)"
    r"|命中(?:率|修正|提升|降低)|闪避(?:提升|降低)|伤害(?:提升|提高|降低|减少|加深)"
    r"|毒素|隔绝|弱点|破绽|减益|负面状态|无法(?:行动|移动|攻击|施法|离体|使用|进行)"
    r"|多段|数道|陷入[^，。；]{0,12}状态"
)
_SUMMON_EFFECT = re.compile(r"(?:召唤(?:出|一|两|三|\d|物|单位|目标)|生成[^。；，]{0,10}召唤物)")


def _clean_clauses(card):
    return [sentence.strip("。；; \n") for text in ge._effects(card)
            for sentence in re.split(r"[。；;\n](?!\s*(?:初始)?DC)", text) if sentence.strip("。；; \n")]


def _mods_covered(parsed, pool):
    empty = ge.Mods()
    for attr in vars(parsed):
        val = getattr(parsed, attr)
        if val == getattr(empty, attr):
            continue
        if attr == "checks":
            for i, v in enumerate(val):
                if v and not any(mod.checks[i] == v for mod in pool):
                    return False
        elif not any(getattr(mod, attr) == val for mod in pool):
            return False
    return True


def _strip_settled_tokens(clause, move, profile, kind, settled_mods):
    """Remove verified numeric primitives from a subclause; return remaining text."""
    rest = clause
    # 1. Remove modifiers already confirmed in settled_mods
    if (parsed := ge._modifiers(rest)) != ge.Mods():
        if not _mods_covered(parsed, settled_mods):
            return None
        rest = re.sub(
            r"(?:(?:命中|闪避|先手|先攻)(?:检定)?|(?:攻击|最终)?伤害增幅|(?:攻击|最终)伤害(?:加成)?"
            r"|造成(?:的)?(?:(?:所有|全部|全)(?:类型)?|(?:物理|能量|精神|真实))?伤害"
            r"|(?:通用)?减伤增幅|百分比减伤|伤害减免"
            r"|(?:(?:受到|承受)(?:的)?|受击(?:时)?(?:所受)?)(?:(?:所有|全部|全|后续全|最终)(?:类型)?|(?:物理|能量|精神|真实)(?:伤害[与和及](?:物理|能量|精神|真实))?)?伤害"
            r"|易伤|穿透|(?<![A-Za-z])DR(?![A-Za-z])|(?:额外)?固定(?:物理|能量|精神|真实)?伤害|(?:受击时?)?固定减伤"
            r"|(?:通用)?状态(?:施加|抵抗)|(?:力量|敏捷|体质|智力|精神)(?:属性)?检定)"
            r"\s*(?:[+＋\-－−]|提高|提升|增加|加深|降低|减少|削减|[:：])?\s*\d+(?:\.\d+)?\s*(?:%|点)?",
            "", rest, flags=re.I,
        )
        rest = re.sub(r"附加\s*\d+(?:\.\d+)?\s*点固定(?:物理|能量|精神|真实)?伤害", "", rest)
        rest = re.sub(r"\d+(?:\.\d+)?\s*%\s*(?:的)?易伤", "", rest)
    # 2. Remove verified DC formula
    if re.search(r"(?:初始)?DC\s*[=＝]", rest, re.I):
        if not (move and any(e.dc for e in move.effects)):
            return None
        rest = re.sub(
            r"(?:初始)?DC\s*[=＝]\s*\d+(?:\s*\+\s*\d+)?(?:\s*\+\s*(?:\d+(?:\.\d+)?\s*[×x*]\s*)?"
            r"(?:施加者|施放者|施术者|使用者|攻击者|本人)(?:力量|敏捷|体质|智力|精神))?",
            "", rest, flags=re.I,
        )
    # 3. Remove verified duration
    for m in list(re.finditer(r"(?:持续\s*)?(\d+)\s*回合", rest)):
        if not (move and any(e.duration == int(m[1]) for e in move.effects)):
            return None
    rest = re.sub(r"(?:持续\s*)?\d+\s*回合", "", rest)
    # 4. Remove verified shield
    for m in list(re.finditer(r"(\d+)\s*点(?:的)?(?:物理|能量|精神|魔法|通用|临时|生命|神圣)?护盾", rest)):
        if not (move and any(e.shield == int(m[1]) for e in move.effects)):
            return None
    rest = re.sub(r"\d+\s*点(?:的)?(?:物理|能量|精神|魔法|通用|临时|生命|神圣)?护盾", "", rest)
    # 5. Remove verified heal
    for m in list(re.finditer(r"恢复\s*(?:自身|目标|其)?\s*(\d+(?:\.\d+)?)\s*(%\s*(?:当前|最大)*)?\s*点?\s*(HP|MP|SP)", rest, re.I)):
        amt, pct, res = float(m[1]), bool(m[2]), m[3].upper()
        if not (move and any((res, amt, pct) in e.heal for e in move.effects)):
            return None
    rest = re.sub(r"恢复\s*(?:自身|目标|其)?\s*\d+(?:\.\d+)?\s*(?:%\s*(?:当前|最大)*)?\s*点?\s*(?:HP|MP|SP)", "", rest, flags=re.I)
    # 6. Remove verified cleanse
    for m in list(re.finditer(r"(?:驱散|移除)(?:自身|目标|其)?[^，。；]{0,10}?(?:最多)?\s*(\d+)\s*(?:条|项)(?:减益|负面状态)", rest)):
        if not (move and any(e.cleanse == int(m[1]) for e in move.effects)):
            return None
    rest = re.sub(r"(?:驱散|移除)(?:自身|目标|其)?[^，。；]{0,10}?(?:最多)?\s*\d+\s*(?:条|项)(?:减益|负面状态)", "", rest)
    # 7. Remove verified DoT/HoT
    for m in list(re.finditer(r"每回合(?:开始|初)?[^，。；]{0,16}?受到\s*(\d+)\s*点", rest)):
        if not (move and any(e.hp_tick == -int(m[1]) for e in move.effects)):
            return None
    rest = re.sub(r"每回合(?:开始|初)?[^，。；]{0,16}?受到\s*\d+\s*点[^，。；]{0,8}伤害", "", rest)
    for m in list(re.finditer(r"每回合(?:开始|初)?[^，。；]{0,16}?恢复\s*(\d+)\s*点?\s*HP", rest, re.I)):
        if not (move and any(e.hp_tick == int(m[1]) for e in move.effects)):
            return None
    rest = re.sub(r"每回合(?:开始|初)?[^，。；]{0,16}?恢复\s*\d+\s*点?\s*HP", "", rest, flags=re.I)
    # 8. Remove verified displacement
    max_disp = max((move.move if move else 0), *(e.push for e in (move.effects if move else ())), 0)
    for m in list(re.finditer(r"\[位移\s*[:：]\s*(\d+)\]", rest)):
        if not (move and max_disp >= int(m[1])):
            return None
    rest = re.sub(r"\[位移\s*[:：]\s*\d+\]", "", rest)
    if move and max_disp:
        for m in list(re.finditer(r"(?:移动|撤出|疾移|疾滑|侧移|后撤|突进|冲锋|瞬移|闪现|击退|拉拽)[^，。；\d]{0,8}(\d+)\s*(?:格|个?位置单位)", rest)):
            if int(m[1]) > max_disp:
                return None
        rest = re.sub(r"((?:移动|撤出|疾移|疾滑|侧移|后撤|突进|冲锋|瞬移|闪现|击退|拉拽)[^，。；\d]{0,8})\d+\s*(?:格|个?位置单位)", r"\1", rest)
    # 9. Remove verified damage power / share / area / range
    if move and move.damage:
        for m in list(re.finditer(r"威力\s*[:：]?\s*(\d+(?:\.\d+)?)", rest)):
            if float(m[1]) != float(move.power):
                return None
        rest = re.sub(r"威力\s*[:：]?\s*\d+(?:\.\d+)?", "", rest)
        rest = re.sub(r"\d+(?:\.\d+)?\s*%\s*(?:物理|能量|精神|真实|火焰|冰霜|雷电|风属性|暗属性)?(?:伤害|灼裂)", "", rest)
        rest = re.sub(r"(?:物理|能量|精神|真实|火焰|冰霜|雷电)(?:能量)?(?:伤害|灼裂)?\s*\d+(?:\.\d+)?\s*%", "", rest)
        if move.segments > 1:
            rest = re.sub(rf"(?:连续射出|连击|多段)\s*{move.segments}\s*[支发段次枚道]?", "", rest)
    if move:
        for m in list(re.finditer(r"(?:贴身|近程|中程|远程|超距|层次)\s*[(（]\s*(\d+)\s*[)）]", rest)):
            if int(m[1]) not in {move.reach, move.area}:
                return None
        rest = re.sub(r"(?:贴身|近程|中程|远程|超距|层次)\s*[(（]\s*\d+\s*[)）]", "", rest)
    # 10. Equipment main attack/defense restatement
    if kind == "equipment":
        for m in list(re.finditer(r"防御\s*[:：]?\s*(\d+)", rest)):
            if int(m[1]) != profile.defense or profile.defense <= 0:
                return None
        rest = re.sub(r"防御\s*[:：]?\s*\d+", "", rest)
        for m in list(re.finditer(r"攻击\s*[:：]?\s*(\d+)", rest)):
            if int(m[1]) != profile.attack or profile.attack <= 0:
                return None
        rest = re.sub(r"攻击\s*[:：]?\s*\d+", "", rest)
    # 11. Benign singular count words like "1次", "1名"
    rest = re.sub(r"(?<![\d.])1\s*(?:次|名|个目标)", "", rest)
    return rest


def _simple_reason(card, profile, kind):
    name = card["name"]
    move = profile.skills.get(name) if kind == "active" else None
    sentences = _clean_clauses(card)
    if not sentences and card.get("kind") in {"element", "要素"}:
        sentences = _clean_clauses({"effects": card.get("description") or card.get("描述")})
    joined = "。".join(sentences)
    if "召唤" in ge._tags(card) or _SUMMON_EFFECT.search(joined):
        return "召唤单位的生成与行动需另行推演。"
    if _COMPLEX_EFFECT.search(joined):
        return "含条件、叠层或额外触发；常规攻防只结算其中可确认的部分。"
    if kind == "active" and not (move and move.modeled):
        return "通用引擎未能完整读取此行动的目标、效果或消耗。"
    if kind == "equipment":
        if card.get("attack") and name != profile.weapon:
            return "本次使用其他武器，此件装备的攻击与词条未全部生效。"
        if card.get("defense") and int(ge._num(card.get("defense"))) != profile.defense:
            return "本次防御使用所穿主防具，此件的防御值未单独叠加。"
    if not sentences:
        if kind == "equipment" and (card.get("attack") or card.get("defense")):
            return ""
        return "卡面缺少可确认的效果说明。"
    mods = (move.mods, *(e.mods for e in move.effects)) if move else profile.mods + profile.weapon_mods
    for sentence in sentences:
        if kind == "equipment" and sentence.replace("：", ":").startswith("有效距离:"):
            if ge._distance_tag(sentence) is not None and ge._distance_tag(sentence) == ge._reach(card):
                continue
        if move:
            stance = _STANCE.fullmatch(sentence)
            if stance and _MOD_CLAUSE.fullmatch(stance[2]) and any(e.name == stance[1] and e.mods == ge._modifiers(stance[2])
                    and e.duration == int(stance[3]) for e in move.effects):
                continue
            if _CONTROL_CLAUSE.fullmatch(sentence) and any(e.dc and (e.bans or e.push) for e in move.effects):
                continue
            if _SHIELD_CLAUSE.fullmatch(sentence) and any(e.shield for e in move.effects):
                continue
        raw_subclauses = [part.strip() for part in re.split(r"[，,；;]", sentence) if part.strip()]
        active_subclauses = [part for part in raw_subclauses if not _BOUNDARY_NOTE.fullmatch(part)]
        if not active_subclauses:
            continue
        effective_sentence = "，".join(active_subclauses)
        if _UNMODELED_MECHANIC.search(effective_sentence):
            return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
        sent_parsed = ge._modifiers(effective_sentence)
        if sent_parsed != ge.Mods() and not _mods_covered(sent_parsed, mods):
            return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
        if re.search(r"豁免|检定|DC", effective_sentence) and re.search(r"失败", effective_sentence):
            if not (move and any(e.dc for e in move.effects)):
                return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
            after_fail = effective_sentence.split("失败", 1)[-1]
            if re.search(r"禁止|不能|无法|不可|不得|禁用", after_fail) and not any(e.bans for e in move.effects):
                return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
            if re.search(r"击退|拉拽", after_fail) and not any(e.push for e in move.effects):
                return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
        for clause in active_subclauses:
            if move and ((_DAMAGE_CLAUSE.fullmatch(clause) and move.damage)
                         or (_HEAL_CLAUSE.fullmatch(clause) and any(e.heal for e in move.effects))):
                continue
            if _MOD_CLAUSE.fullmatch(clause):
                parsed = ge._modifiers(clause)
                if parsed != ge.Mods() and _mods_covered(parsed, mods):
                    continue
            rest = _strip_settled_tokens(clause, move, profile, kind, mods)
            if rest is None or re.search(r"\d", rest):
                return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
            # Reject unmodeled mechanical prose in leftover text
            if move and any(e.bans for e in move.effects):
                rest = re.sub(r"(?:禁止|不能|无法|不可|不得|禁用)[^，。；]*", "", rest)
            if move and move.effects:
                rest = re.sub(r"(?:自身|目标|失败则)?(?:立即)?(?:获得|陷入|进入)\s*[\[【][^\]】]+[\]】](?:状态)?", "", rest)
            if move and any(e.push for e in move.effects):
                rest = re.sub(r"(?:强制)?(?:击退|拉拽)", "", rest)
            if _FLAVOR_FORBIDDEN.search(rest):
                return "部分卡面效果缺少对应的完整结算，已保留可计算的基础攻防。"
    return ""


def _settled_parts(move):
    if not move or not move.modeled:
        return []
    parts = []
    if move.damage:
        parts.append("范围伤害" if move.area is not None else "单体伤害")
    if move.move or any(effect.push for effect in move.effects):
        parts.append("位移")
    for label, field in (("控制检定", "dc"), ("回复", "heal"), ("护盾", "shield"),
                         ("驱散减益", "cleanse"), ("逐回合生命变化", "hp_tick")):
        if any(getattr(effect, field) for effect in move.effects):
            parts.append(label)
    if move.mods != ge.Mods() or any(effect.mods != ge.Mods() for effect in move.effects):
        parts.append("数值修正")
    return parts


def _equipped_bases(equipment):
    """Follow the engine's one-weapon and one-armour choice, including ties."""
    weapon = max((card for card in equipment if ge._num(card.get("attack")) > 0),
                 key=lambda card: ge._num(card["attack"]), default=None)
    armor = [card for card in equipment if ge._num(card.get("defense")) > 0]
    torso = next((card for card in armor if card.get("slot") in {"胸前", "躯干", "胸部", "全身", "躯体"}), None)
    return weapon, torso or max(armor, key=lambda card: ge._num(card["defense"]), default=None)


def _ordinary_coverage(card, profile, kind, weapon, armor):
    move = profile.skills.get(card["name"]) if kind == "active" else None
    parts = _settled_parts(move)
    missing = []
    if kind == "equipment":
        for field, chosen, label in (("attack", weapon, "主武器攻击"), ("defense", armor, "主防具防御")):
            if ge._num(card.get(field)) > 0:
                if card is chosen:
                    parts.append(label)
                else:
                    missing.append("本场未采用此件装备的" + ("攻击值" if field == "attack" else "防御值"))
    if kind == "ascension":
        own_mods = ge._element_modifiers(card)
    elif kind in {"passive", "equipment"} and card["name"] not in profile.skills:
        excluded = (re.compile(r"若|如果|每回合|每场|法则|符合|暴击|击碎")
                    if card is weapon else ge._CONDITIONAL_MOD)
        own_mods = tuple(mod for text in ge._effects(card) if not excluded.search(text)
                         and (mod := ge._modifiers(text)) != ge.Mods())
    else:
        own_mods = ()
    if own_mods:
        parts.append("武器攻击修正" if card is weapon else "常驻数值修正")
    # A different card can grant the same bonus. Only this card's own compiled
    # modifiers can establish that its effect was covered.
    scoped = replace(profile, mods=own_mods, weapon_mods=())
    tested_kind = "passive" if kind == "ascension" else kind
    texts = ge._effects(card)
    if not texts and kind == "ascension":
        texts = (card.get("description") or card.get("描述") or "",)
    effect_rows = card.get("effects") or card.get("效果")
    names = [row.get("name") for row in effect_rows if isinstance(row, dict) and isinstance(row.get("text"), str)] if isinstance(effect_rows, list) else []
    for index, text in enumerate(texts):
        # Test each affix independently so the reader can identify missing mechanics.
        entry = {**card, "effects": [dict(text=text)], "attack": None, "defense": None}
        if _simple_reason(entry, scoped, tested_kind):
            missing.append((names[index] if index < len(names) else None) or text.strip() or "效果说明")
    if not parts and not missing:
        missing.append("卡面缺少可进入本场结算的效果")
    return parts, missing


def modeling_audit(plan, profile, archetype=None, custom_modeled=()):
    named = set(custom_modeled or ())
    standard = profile.provenance.get("standardAscensions", ())
    groups = {"active": "主动", "passive": "被动", "equipment": "装备", "ascension": "登神"}
    stairs = {"element": "要素", "power": "权能", "law": "法则", "divinity": "神位", "domain": "神国"}
    result = {key: [] for key in ("modeledItems", "unmodeledItems", "partialItems", "skippedItems", "agentCustomModeled")}
    result.update({key: 0 for key in ("full", "partial", "skipped", "total")})
    for group in groups:
        result.update({group + suffix: 0 for suffix in ("Full", "Partial", "Skipped", "Total", "Modeled")})
    equipped = [card for card in plan.get("equipment") or () if ge._matches(card, profile.form)]
    weapon, armor = _equipped_bases(equipped)
    core_missing = []
    for section in ("skills", "equipment", "ascensions"):
        for card in plan.get(section) or ():
            if not ge._matches(card, profile.form):
                continue
            name = card["name"]
            if section == "ascensions":
                kind = "ascension"
            elif section == "equipment":
                kind = "equipment"
            else:
                passive = "被动" in str(card.get("type", "")) or ("被动" in ge._tags(card) and name not in profile.skills)
                kind = "passive" if passive else "active"
            label = stairs.get(card.get("kind"), card.get("kind") or card.get("type") or "登神") if kind == "ascension" else groups[kind]
            if name in named:
                parts, missing = ["专项脚本结算"], []
                result["agentCustomModeled"].append(name)
            elif kind == "ascension" and name in standard:
                parts, missing = _settled_parts(profile.skills.get(name)), []
                if label == "法则":
                    parts.append("法则被动")
            elif kind == "ascension" and label != "要素":
                parts, missing = [], [f"{label}的主动与被动效果" if label == "法则" else f"{label}效果"]
            else:
                parts, missing = _ordinary_coverage(card, profile, kind, weapon, armor)
            status = "skipped" if not parts else "partial" if missing else "full"
            reason = "、".join(missing) if missing else "、".join(parts)
            item = {"name": name, "kind": label, "status": status, "modeledParts": parts,
                    "unmodeledParts": missing, "reason": reason}
            result[kind + status.title()] += 1
            result[kind + "Total"] += 1
            result[status] += 1
            result["total"] += 1
            if status == "full":
                result[kind + "Modeled"] += 1
                result["modeledItems"].append(item)
            else:
                result[status + "Items"].append(item)
                result["unmodeledItems"].append(item)
                if status == "skipped" and (label in {"权能", "法则"} or "召唤" in ge._tags(card)
                                             or _SUMMON_EFFECT.search("。".join(ge._effects(card)))):
                    core_missing.append(name)
    total, full, partial = result["total"], result["full"], result["partial"]
    result["fullRatio"] = result["overallRatio"] = full / total if total else 0.
    result["effectiveRatio"] = (full + .5 * partial) / total if total else 0.
    result["lowCoverage"] = bool(core_missing or result["fullRatio"] < .5 or archetype == "summon" and not named)
    result["coverageNotice"] = ""
    if result["lowCoverage"]:
        counts = " · ".join(f"{label} {result[g+'Full']+result[g+'Partial']}/{result[g+'Total']}"
                            for g, label in groups.items() if result[g+"Total"])
        why = "、".join(core_missing) + "未入模" if core_missing else "部分机制仍需单独推演"
        result["coverageNotice"] = f"已参与底盘结算：{counts}｜完整覆盖 {full}/{total}。{why}，需聊天助手补齐评估。"
    return result


def _infer_role(plan, profile):
    if profile.mc > 1 or len(profile.forms) > 1:
        return "beast"
    skills = plan.get("skills", [])
    texts = ["。".join([*ge._tags(card), *ge._effects(card)]) for card in skills]
    style = str(plan.get("battleStyle", ""))
    if any("召唤" in ge._tags(c) for c in skills) or (any(_SUMMON_EFFECT.search(t) for t in texts) and
            (re.search("召唤", style) or sum(bool(_SUMMON_EFFECT.search(t)) for t in texts) >= 2)):
        return "summon"
    aid = sum(bool(re.search(r"治疗|疗愈|净化|友方|庇护|解除[^。]{0,9}减益|禁止移动|禁止施法", t)) for t in texts)
    if aid >= 2 and (aid * 2 >= len(skills) or re.search("辅助|疗愈|救援|治疗|控场", style)):
        return "support"
    if re.search(r"坦克|前排|重装|承伤|抗线", style) and not re.search(r"后排|指挥", style):
        return "tank"
    return "striker"


def _roster_row(row, board, review, profile, *, role=None):
    plan = board["plans"][0]
    archetype = role or _infer_role(plan, profile)
    counts = review["counts"]
    board["compliance"] = review
    attributes = plan.get("attributes") or {}
    exact = all(any(ge._num(attributes.get(key), None) is not None for key in (a, b))
                for a, b in zip("力敏体智精", ge.ATTRIBUTES))
    return {**row, "id": row["sourceRef"], "tier": profile.tier, "lifeTier": profile.tier, "archetype": archetype,
            "roleLabel": row.get("roleLabel") or _ROLE_NAMES[archetype], "tags": [row.get("roleLabel") or _ROLE_NAMES[archetype]],
            "description": row.get("description") or plan.get("battleStyle") or "",
            "profile": profile, "form": profile.form, "forms": list(profile.forms), "dualForm": len(profile.forms) > 1,
            "beast": profile.mc > 1 or len(profile.forms) > 1, "mc": profile.mc,
            "attributes": dict(zip("力敏体智精", profile.attributes)), "exactAttributes": exact,
            "resources": dict(zip(ge.RESOURCES, profile.resources)), "attack": profile.attack, "defense": profile.defense,
            "buildBoard": board, "compliance": dict(counts), "modelingAudit": modeling_audit(plan, profile, archetype),
            "mechanismNote": "", "pressureNotice": "含协议红灯 · 仅作高压参照" if counts["red"] else ""}


def _standard_row(tier, role, baseline, enable_ascension=False):
    label, title, purpose, archetype = _BENCHMARK_ROLES[role]
    name = f"{'一二三四五六'[tier-1]}阶{title}"
    row = {"sourceRef": f"T{tier}-{role}", "tier": tier, "name": name, "roleLabel": label, "description": purpose,
           "sourceLabel": "常规协议标尺（通用机制代）"}
    plan = _benchmark_plan(tier, role, baseline)
    board = {"title": name, "lifeTier": tier, "plans": [plan]}
    review = check_board(board, baseline)
    if review["counts"]["red"]:
        raise ValueError(f"{name}未通过现行协议预检：{review['red_cards']}")
    profile = _benchmark_profile(row, plan, baseline, enable_ascension)
    record = _roster_row(row, board, review, profile, role=archetype)
    disabled = {card["name"] for card in plan["ascensions"]
                if not enable_ascension and card["kind"] in {"power", "law"}}
    if any(item["name"] not in disabled for item in record["modelingAudit"]["unmodeledItems"]):
        raise ValueError(f"{name}的卡面未完整进入本次结算：{record['modelingAudit']['unmodeledItems']}")
    return record

def _resolve_ownership(row: dict, tavern_ownership: dict[str, str] | None = None) -> str:
    existing = row.get("ownership")
    if existing in ("original", "dlc"):
        return existing
    ref = str(row.get("sourceRef") or "")
    if ref.startswith("dossier:"):
        return "original"
    if tavern_ownership and ref in tavern_ownership:
        return tavern_ownership[ref]
    return "dlc"


def _actor_accepted_exceptions(service, source_ref: str) -> list[dict]:
    if not service or not isinstance(source_ref, str) or not source_ref:
        return []
    if source_ref.startswith("dossier:"):
        parts = source_ref.split(":")
        if len(parts) >= 2 and parts[1]:
            did = parts[1]
            branch = parts[2] if len(parts) >= 3 and parts[2] else "main"
            try:
                _, direction = service.dossiers.load_direction({"dossierId": did, "branchId": branch})
                records = direction.get("accepted_exceptions")
                if isinstance(records, list):
                    return list(records)
            except Exception:
                return []
        return []
    if hasattr(service, "source_project_state"):
        try:
            state = service.source_project_state(source_ref)
            records = state.get("accepted_exceptions") if isinstance(state, dict) else None
            if isinstance(records, list):
                return list(records)
        except Exception:
            return []
    return []


def _local_row(source, baseline, form=None, *, tavern_ownership: dict[str, str] | None = None,
               accepted_exceptions: list[dict] | None = None):
    row, content, draft, label = source
    dossier_ctx = {"lifeTier": row["lifeTier"]}
    if accepted_exceptions:
        dossier_ctx["accepted_exceptions"] = list(accepted_exceptions)
    board, review = revision_board(row["name"], label, "" if label.startswith("当前存档") else content,
                                   baseline, dossier_ctx, draft)
    if not board.get("plans"):
        return None
    plan = board["plans"][0]
    level = plan.get("level")
    if level is None and (match := re.search(r"生命层级\s*[:：][^\n]{0,85}?\bLv\.?\s*(\d+)", content, re.I)):
        plan["level"] = level = int(match[1])
    tier = row["lifeTier"]
    if tier not in range(1, 7) or (level and _panel_tier(level, baseline) != tier) or not plan.get("skills"):
        return None
    # 存档面板可带绝对层级或完整等级；不以目录标签覆盖已经升级的实际面板。
    panel_tier = board.get("lifeTier")
    if panel_tier and panel_tier != tier:
        return None
    provenance = {key: row[key] for key in ("sourceFile", "baseSourceFile", "saveLine", "versionId", "version")
                  if row.get(key) is not None}
    provenance.update(label=label, contentSHA256=sha256_text(content),
                      panelSHA256=sha256_text(json.dumps({"content": content, "data": draft}, ensure_ascii=False, sort_keys=True)))
    profile = ge.build_profile({**row, "provenance": provenance}, plan, tier=tier, form=form, source_text=content, source_label=label, baseline=baseline)
    if profile.resources[0] <= 1 or profile.initial_resources[0] <= 1:
        return None
    resolved_label = label or row.get("sourceLabel") or ("本地编辑稿" if str(row.get("sourceRef") or "").startswith("dossier:") else "本机角色")
    ownership = _resolve_ownership(row, tavern_ownership)
    return _roster_row({**row, "sourceLabel": resolved_label, "ownership": ownership}, board, review, profile)


def _pin_path(service):
    return filesystem_path(assert_writable_path(service.dossiers.dossiers_dir.parent / "benchmark" / "pins.json"))


def _read_pins(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or any(not isinstance(item, dict) for item in data.values()):
        raise ValueError("钉选清单格式无法读取，请检查 pins.json。")
    return data


def load_benchmark_roster(service, tier=None):
    tier = _benchmark_tier(tier) if tier is not None else None
    baseline = service.dossiers.protocol_baseline()
    if baseline.get("active_protocol", {}).get("status") not in {"current", "active"} or not baseline.get("quality_table_complete"):
        raise ValueError("当前协议品质表未能核实，暂时无法生成常规协议标尺。")
    standards = [_standard_row(n, role, baseline) for n in ([tier] if tier else range(1, 7)) for role in _BENCHMARK_ROLES]
    candidates = []
    catalog = service.tactics_actors()["actors"]
    sources = service._tactics_sources()
    tavern_ownership = {
        row["sourceRef"]: row.get("ownership")
        for row in service.tavern_characters(include_build=False)["characters"]
        if row.get("ownership") in ("original", "dlc")
    }
    for row in catalog:
        ref = row["sourceRef"]
        if ref not in sources or (tier and row["lifeTier"] != tier):
            continue
        exceptions = _actor_accepted_exceptions(service, ref)
        item = _local_row(sources[ref], baseline, tavern_ownership=tavern_ownership, accepted_exceptions=exceptions)
        if item:
            candidates.append(item)
    candidates.sort(key=lambda r: (r["tier"], bool(r["compliance"]["red"]), not r["exactAttributes"],
                                    -len(r["buildBoard"]["plans"][0]["skills"]), r["name"], r["sourceRef"]))
    recommendations = []
    for n in ([tier] if tier else range(1, 7)):
        clean = [item for item in candidates if item["tier"] == n and item["exactAttributes"] and not item["compliance"]["red"]]
        # 展示所有满足优选依据的异构参照，保持同阶跨流派的选择自由。
        recommendations.extend(clean)
    lookup = {r["sourceRef"]: r for r in candidates}
    pinned = [{**lookup[ref], **annotation} for ref, annotation in _read_pins(_pin_path(service)).items() if ref in lookup]
    return {"builtins": standards, "candidates": candidates, "recommended": recommendations, "pins": pinned,
            "layers": {"standard": "常规协议标尺（通用机制代）", "local": "本机体系参照（现代机制与高压对手）"}}


def _public_row(row):
    return {key: value for key, value in row.items() if key != "profile"}


def roster_payload(service, tier=None):
    roster = load_benchmark_roster(service, tier)
    return {key: [_public_row(row) for row in rows] if isinstance(rows, list) else rows for key, rows in roster.items()}


def benchmark_actor(service, source_ref, form=None, *, roster=None):
    if not isinstance(source_ref, str) or not source_ref.strip():
        raise ValueError("请指定有效的角色来源。")
    if roster is not None:
        row = next((item for group in ("builtins", "candidates", "pins") for item in roster.get(group, [])
                    if item["sourceRef"] == source_ref), None)
        if row and (not form or row["form"] == form):
            return row
    baseline = service.dossiers.protocol_baseline()
    if match := re.fullmatch(r"T([1-6])-(baseline|burst|warden)", source_ref):
        if form:
            raise ValueError("常规协议标尺只有一个形态。")
        return _standard_row(int(match[1]), match[2], baseline)
    source = service._tactics_sources().get(source_ref)
    if source and (row := _local_row(source, baseline, form, accepted_exceptions=_actor_accepted_exceptions(service, source_ref))):
        return row
    raise ValueError("角色未进入体系参照库，请核对来源、实际等级、生命与技能面板。")


def pin_reference(service, args):
    ref = args.get("sourceRef")
    row = benchmark_actor(service, ref)
    if re.fullmatch(r"T[1-6]-(?:baseline|burst|warden)", ref):
        raise ValueError("请从本机角色或编辑中的档案中选择体系参照。")
    if args.get("tier") is not None and _benchmark_tier(args["tier"]) != row["tier"]:
        raise ValueError("钉选阶位须与实际角色面板相符。")
    patch = {}
    for key in ("label", "mechanismNote"):
        if key in args:
            if not isinstance(args[key], str):
                raise ValueError("参照名称与核心机制摘要须填写文字。")
            patch[key] = args[key].strip()
    path = _pin_path(service)
    with _dossier_write_lock(path.parent):
        pins = _read_pins(path)
        annotation = {**pins.get(ref, {"label": row["name"], "mechanismNote": ""}), **patch}
        pins[ref] = annotation
        _atomic_write(path, json.dumps(pins, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"pin": {**_public_row(row), **annotation}}


def unpin_reference(service, args):
    ref = args.get("sourceRef")
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("请指定要取消钉选的角色来源。")
    path = _pin_path(service)
    with _dossier_write_lock(path.parent):
        pins = _read_pins(path)
        removed = ref in pins
        if removed:
            del pins[ref]
            _atomic_write(path, json.dumps(pins, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"sourceRef": ref, "removed": removed}


# Match scheduling and reporting. Each comparison keeps the same slot-indexed dice.

from collections import Counter
from math import floor
from functools import cache
from src.domain.dossier.dossier_workflow import exact_text
from src.simulation import gambit_engine as engine
from src.simulation.battle_simulation import DEFAULT_BLOCKS, RESOURCES, validate_simulation
from src.domain.studio_showcase import present_tactics
from src.simulation.tactical_report import protocol_stamp


_EXAMS = {"striker": "常规输出 · 三靶单挑", "tank": "坦克前排 · 抗压与续航",
          "support": "辅助控场 · 双人搭档增量", "beast": "巨兽双镜 · 单体与范围",
          "summon": "召唤预算 · 本体抗压"}
_HOOK_NAMES = {"on_battle_start", "on_round_start", "on_battle_end", "modify_attack",
               "modify_damage_taken", "on_damage", "on_heal", "on_control_skip",
               "on_after_action", "on_pay", "on_control_turn"}


def _hook_config(custom, subject_ref):
    if custom is None:
        return {}, subject_ref, (), None
    if not isinstance(custom, dict):
        raise ValueError("专项脚本请按事件名传入 Python 函数。")
    unknown = custom.keys() - _HOOK_NAMES - {"agentCustomModeled", "custom_modeled", "sourceRef", "form"}
    if unknown:
        raise ValueError("无法识别的专项事件：" + "、".join(map(str, unknown)))
    callbacks = {key: fn for key, fn in custom.items() if key in _HOOK_NAMES}
    if not all(callable(fn) for fn in callbacks.values()):
        raise ValueError("专项事件必须使用可调用的 Python 函数。")
    if "agentCustomModeled" in custom and "custom_modeled" in custom and custom["agentCustomModeled"] != custom["custom_modeled"]:
        raise ValueError("两份专项建模清单的卡名不一致。")
    names = custom.get("agentCustomModeled", custom.get("custom_modeled", []))
    if not isinstance(names, (list, tuple)) or not all(isinstance(n, str) and n.strip() for n in names):
        raise ValueError("专项建模清单请列出本次实现的原件卡名。")
    if names and not callbacks:
        raise ValueError("申报专项建模须同时提供实际结算函数。")
    return callbacks, custom.get("sourceRef", subject_ref), names, custom.get("form")


def _scoped_hooks(config, units):
    callbacks, source_ref, _, form = config
    if not callbacks:
        return {}
    indices = tuple(i for i, u in enumerate(units) if u.profile.source_ref == source_ref
                    and (not form or u.profile.form == form))
    if not indices:
        return {}

    def scope(event, fn):
        def invoke(ctx):
            if event == "modify_attack" and ctx["actor"] not in indices:
                return None
            if event == "modify_damage_taken" and ctx["target"] not in indices:
                return None
            return fn({**ctx, "sourceIndices": indices})
        return invoke
    return {event: scope(event, fn) for event, fn in callbacks.items()}


_COUNT_FIELDS = ("battles", "wins", "unresolved", "unresolved25", "rounds", "endedWithinTen",
                 "emptyMpBattles", "emptySpBattles", "earlyEmptyMp", "survivalRounds",
                 "survivedFive", "damageTaken", "partnerSurvived", "incomingSegments",
                 "criticalSegments", "strongCriticalSegments", "superCriticalSegments", "aoeBaseDamage",
                 "aoeGeometryDamage", "sizeCriticalSegments", "sizeStrongCriticalSegments",
                 "controlledRounds", "controlSkips", "healingRounds", "effectiveHealing")


class _TrialObserver:
    """Count events at settlement, including shield absorption and short battles."""
    def __init__(self, focus, partner):
        self.focus = focus
        self.partner = partner
        self.totals = Counter(dict.fromkeys(_COUNT_FIELDS, 0))

    def on_battle_start(self, ctx):
        self.death_round = None
        self.control = set()
        self.heals = set()
        self.empty = [None, None]
        self._resources(ctx)

    def _resources(self, ctx):
        state = ctx["states"][self.focus]
        for i in (1, 2):
            if state.profile.resources[i] > 0 and state.pools[i] == 0 and self.empty[i - 1] is None:
                self.empty[i - 1] = ctx["round"]
        if not state.hp and self.death_round is None:
            self.death_round = ctx["round"]

    def on_pay(self, ctx):
        if ctx["actor"] == self.focus:
            self._resources(ctx)

    def on_damage(self, ctx):
        if ctx["target"] != self.focus:
            return
        self._resources(ctx)
        source = ctx.get("actor")
        if source is None or ctx["states"][source].unit.team == ctx["states"][self.focus].unit.team:
            return
        counts = self.totals
        counts["damageTaken"] += ctx["hp_loss"]
        move = ctx["move"]
        if move is None:  # Periodic HP loss has no attack roll.
            return
        grade = ctx["grade"]
        counts["incomingSegments"] += 1
        counts["criticalSegments"] += grade in {"平暴击", "强暴击", "超暴击"}
        counts["strongCriticalSegments"] += grade in {"强暴击", "超暴击"}
        counts["superCriticalSegments"] += grade == "超暴击"
        plain = ctx["grade_without_size"]
        counts["sizeCriticalSegments"] += grade.endswith("暴击") and not plain.endswith("暴击")
        counts["sizeStrongCriticalSegments"] += grade in {"强暴击", "超暴击"} and plain not in {"强暴击", "超暴击"}
        if move.area is not None:
            counts["aoeBaseDamage"] += ctx["base_damage"]
            counts["aoeGeometryDamage"] += ctx["geometry_damage"]

    def on_control_turn(self, ctx):
        if self.focus in ctx["sources"] and ctx["states"][ctx["target"]].unit.team != 0:
            self.control.add(ctx["round"])

    def on_control_skip(self, ctx):
        if self.focus in ctx["sources"] and ctx["states"][ctx["target"]].unit.team != 0:
            self.totals["controlSkips"] += 1

    def on_heal(self, ctx):
        if (ctx["actor"] == self.focus and ctx["target"] != self.focus
                and ctx["states"][ctx["target"]].unit.team == 0 and ctx["amount"] > 0):
            self.heals.add(ctx["round"])
            self.totals["effectiveHealing"] += ctx["amount"]

    def on_battle_end(self, ctx):
        self._resources(ctx)
        number, winner = ctx["round"], ctx["winner"]
        self.totals.update(battles=1, wins=int(winner == 0), unresolved=int(winner is None),
                           unresolved25=int(winner is None and number == engine.ROUND_LIMIT),
                           rounds=number, endedWithinTen=int(winner is not None and number <= 10),
                           survivalRounds=self.death_round if self.death_round is not None else number,
                           survivedFive=int(self.death_round is None or self.death_round > 5),
                           emptyMpBattles=int(self.empty[0] is not None), emptySpBattles=int(self.empty[1] is not None),
                           earlyEmptyMp=int(self.empty[0] is not None and self.empty[0] <= 2),
                           controlledRounds=len(self.control), healingRounds=len(self.heals))
        if self.partner is not None:
            self.totals["partnerSurvived"] += int(ctx["states"][self.partner].hp > 0)

    def hooks(self, custom):
        result = dict(custom)
        def observe(registered, counter):
            def callback(ctx):
                registered(ctx)
                counter(ctx)
            return callback
        for event in ("on_battle_start", "on_pay", "on_damage", "on_control_turn", "on_control_skip", "on_heal", "on_battle_end"):
            counter = getattr(self, event)
            result[event] = observe(custom[event], counter) if event in custom else counter
        return result


def _measure(counts, archetype):
    def share(top, bottom="battles"):
        return counts[top] / counts[bottom] if counts[bottom] else None
    geometry = counts["aoeGeometryDamage"]
    return {"winRate": None if archetype == "summon" else share("wins"),
            "tenRoundRate": share("endedWithinTen"), "averageRounds": share("rounds"),
            "emptyMpRate": share("emptyMpBattles"), "emptySpRate": share("emptySpBattles"),
            "earlyEmptyMpRate": share("earlyEmptyMp"), "averageSurvivalRounds": share("survivalRounds"),
            "surviveFiveRate": share("survivedFive"), "averageDamageTaken": share("damageTaken"),
            "unresolved25Rate": share("unresolved25"), "criticalRate": share("criticalSegments", "incomingSegments"),
            "strongCriticalRate": share("strongCriticalSegments", "incomingSegments"),
            "superCriticalRate": share("superCriticalSegments", "incomingSegments"),
            "sizeCriticalRate": share("sizeCriticalSegments", "incomingSegments"),
            "sizeStrongCriticalRate": share("sizeStrongCriticalSegments", "incomingSegments"),
            "aoeExtraDamageShare": (geometry - counts["aoeBaseDamage"]) / geometry if geometry else None,
            "partnerSurvivalRate": share("partnerSurvived") if archetype == "support" else None,
            "controlCoverage": share("controlledRounds", "rounds"), "healingCoverage": share("healingRounds", "rounds"),
            "winRateLift": None, "partnerSurvivalLift": None}


def _audit_for(row, archetype, config):
    _, source, names, form = config
    profile = row["profile"]
    return modeling_audit(row["buildBoard"]["plans"][0], profile, archetype,
                          names if source == profile.source_ref and (not form or form == profile.form) else ())


def _audit_entry(row, role, config):
    p = row["profile"]
    return {"sourceRef": p.source_ref, "name": p.name, "form": p.form or "常态",
            "modelingAudit": _audit_for(row, role, config)}


def _blank_partner(row):
    profile = row["profile"]
    p = replace(profile, name="同阶白板搭档", source_ref=f"T{profile.tier}-partner",
                skills={k: v for k, v in profile.skills.items() if k in engine._BASE},
                attack=0, defense=0, mods=(), weapon_mods=(), equipment=(), weapon="徒手")
    return {"profile": p, "buildBoard": {"plans": [{"skills": []}]}}


def _participant(unit):
    p = unit.profile
    return {"id": unit.identity, "name": p.name, "tier": p.tier, "sourceRef": p.source_ref,
            "mc": p.mc, "form": p.form, "provenance": p.provenance,
            "maxResources": dict(zip(RESOURCES, p.resources)),
            **({"portraitUrl": p.portrait_url} if p.portrait_url else {})}


def _glossary(rows):
    from src.simulation.battle_skill_glossary import _card
    fields = {"name", "characterName", "source", "quality", "type", "power", "costText", "description", "tags", "effects"}
    seen, result = set(), []
    for row in rows:
        profile = row["profile"]
        plan = row["buildBoard"]["plans"][0]
        for raw in (*plan.get("skills", ()), *plan.get("ascensions", ())):
            if raw.get("name") not in profile.skills or (profile.name, raw["name"]) in seen:
                continue
            seen.add((profile.name, raw["name"]))
            card = _card(raw, profile.name, profile.source_ref)
            record = {k: v for k, v in card.items() if k in fields and (not isinstance(v, str) or v.strip())}
            record["effects"] = [{"name": (e.get("name") or "效果")[:120], "text": e["text"][:6000]}
                                 for e in record.get("effects", [])[:24]]
            record["tags"] = [t[:160] for t in record.get("tags", [])[:24] if isinstance(t, str) and t.strip()]
            result.append(record)
    return result


def _resolve_opponents(resolve, raw, tier, role):
    defaults = {"beast": ("baseline", "burst"), "support": ("baseline", "burst"), "summon": ("burst",)}
    refs = [f"T{tier}-{suffix}" for suffix in defaults.get(role, ("baseline", "burst", "warden"))] if raw is None else raw
    if not isinstance(refs, list) or not 1 <= len(refs) <= 3 or not all(isinstance(ref, str) and ref for ref in refs):
        raise ValueError("请选择一至三个标尺或角色来源。")
    if len(set(refs)) != len(refs):
        raise ValueError("对手不能重复。")
    if role == "support" and len(refs) != 2:
        raise ValueError("双人搭档试炼需要两名对手。")
    return [resolve(ref) for ref in refs]


def _trial_table(profile):
    table = engine._default_table(profile)
    if "standardAscensions" not in profile.provenance:
        return table
    # A ranged area attack normally outranks control. In an ascension duel the
    # declared power/law needs a turn as soon as a legal target is available.
    stairs = profile.provenance["standardAscensions"]
    table["攻击"] = tuple(sorted(table["攻击"], key=lambda row: row[0].name not in stairs))
    # The defender opens with its shield, then uses the existing healing and
    # control conditions. Otherwise a nearby target starves the opening shield.
    table["动作"] = tuple(sorted(table["动作"], key=lambda row: not (
        "round_1" in row[1] and any(effect.shield for effect in row[0].effects))))
    return table


def _match(role, allies, enemies, form, index, group, mirror, seed, games, config):
    rows = allies + enemies
    focus = len(allies) - 1
    units = [engine.Unit(("subject" if i == focus else "partner") if i <= focus else f"enemy-{i-focus}",
                         row["profile"], int(i > focus), (-i if i <= focus else 2 + i - focus - 1))
             for i, row in enumerate(rows)]
    if any(unit.profile.initial_resources[0] <= 0 for unit in units):
        raise ValueError("当前生命值为零的角色无法参加试炼。")
    tables = [_trial_table(unit.profile) for unit in units]
    observer = _TrialObserver(focus, 0 if role == "support" else None)
    hooks = observer.hooks(_scoped_hooks(config, units))
    label = "、".join(row["profile"].name for row in enemies)
    source = " + ".join(row["profile"].source_ref for row in enemies)
    name = (("白板搭档" if group == "baseline" else form) + " · " + label)[:120]
    identity = f"match-{index}"
    for offset in range(games):
        outcome = engine._fight(units, tables, seed + offset, (-10, 10), trace=offset == 0, hooks=hooks)
        if offset == 0:
            winner, number, _, _, _, _, initial, rounds = outcome
            case = {"id": f"case-{index}", "strategyId": identity, "title": name,
                    "seed": seed, "outcome": engine._outcome(winner, units, number), "initial": initial, "rounds": rounds,
                    "participants": [_participant(u) for u in units], "skillGlossary": _glossary(rows)}
    counts = dict(observer.totals)
    metrics = _measure(counts, role)
    result = {"opponentId": source, "opponentName": label, "form": form, "mc": units[focus].profile.mc,
              "group": group, "mirror": mirror, "metrics": metrics, "counts": counts}
    strategy = {"id": identity, "name": name, "battles": games, "wins": counts["wins"],
                "knockouts": counts["wins"], "unresolved": counts["unresolved"], "averageRounds": metrics["averageRounds"],
                "endedWithinTen": counts["endedWithinTen"], "emptyMpBattles": counts["emptyMpBattles"],
                "emptySpBattles": counts["emptySpBattles"], "roundLimitBattles": counts["unresolved25"]}
    return result, strategy, case

def _budget_number(value, field, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field}须为 {minimum}–{maximum} 的整数。")
    return value


def _summon_checks(subject, args, baseline=None):
    """Compare one summoning event. N_s is the initial count over ALL its species."""
    p = subject["profile"]
    plan = subject["buildBoard"]["plans"][0]
    summon_count = re.compile(r"(?:召唤|唤醒|唤来|唤出|召来)\s*([1-9]\d*)\s*[名个位只具头匹]\s*"
                              r"第([一二三四五六七1-7])(?:生命)?层级")
    cards = [card for group in ("skills", "equipment", "items") for card in plan.get(group, ())
             if "召唤" in engine._tags(card) or any(summon_count.search(t) for t in engine._effects(card))]
    checks = []
    def add(label, detail, status="待核对"):
        checks.append({"label": label, "detail": detail, "status": status})

    def limit(card, stated=None):
        assoc = next((tag for tag in engine._tags(card) if tag in engine.ATTRIBUTES), None)
        if stated is not None:
            if stated not in engine.ATTRIBUTES or assoc and assoc != stated:
                raise ValueError("召唤关联属性应与所选卡片的五维标签一致。")
            assoc = stated
        maximum = p.attributes[engine.ATTRIBUTES.index(assoc)] if assoc else max(p.attributes[3:5])
        return max(p.tier * 5, maximum * 5 - 30), maximum, assoc or "智力、精神中较高者"

    groups = args.get("summons")
    if baseline and not baseline.get("sources", {}).get("candlc_path"):
        # 官书只要求注明召唤等级，不规定多行动扩展的整批数量除数。
        supplied = groups if groups is not None else []
        if not isinstance(supplied, list) or any(not isinstance(group, dict) for group in supplied):
            raise ValueError("召唤物请按同一次施放的种类提供。")
        count = sum(_budget_number(g.get("count", 1), "初始数量", 1) for g in supplied)
        for card in cards:
            add(card["name"], "按原卡的召唤等级与持续时间核对；召唤物另列面板时沿用其面板。")
        if not checks:
            add("召唤物", "请对照技能中的召唤等级与独立面板。")
        return {"checks": checks, "unitCount": count if supplied else None, "sources": []}
    if groups is None:
        initial_count = None
        for card in cards or [{}]:
            cap, one, assoc = limit(card)
            label = card.get("name") or "本体"
            add(label + " · 五维", f"按{assoc} {one} 计算，常规五维总和应为 {cap}，单项至多 {one}。原卡另列召唤物面板时依原卡。")
            # Only settle a single, explicit, unconditional count and tier. Alternatives
            # and mixed species require the caller to supply the complete initial batch.
            effect_text = "。".join(engine._effects(card))
            matches = list(summon_count.finditer(effect_text))
            if (len(matches) == 1 and not re.search(r"若|如果|最多|至少|至多|随机|额外召唤|(?:另|再)(?:召唤|唤醒)|或召唤", effect_text)
                    and not re.search(r"[与和及、][另再]?\s*\d+\s*[名个位只具头匹]", effect_text)):
                count, rank = matches[0].groups()
                count = int(count)
                tier = int(rank) if rank.isdigit() else "一二三四五六七".index(rank) + 1
                if len(cards) == 1:
                    initial_count = count
                _, hp, energy = engine.tier_multipliers(tier, baseline)
                add(label + " · 初始数量与资源乘数",
                    f"原文「{matches[0][0]}」，本次 N_s = {count}。生命乘数 {hp:g} × MC ÷ {count}；"
                    f"魔力、体力乘数 {energy:g} ÷ {count} = {energy / count:g}。减员后沿用初始总数。", "已核对")
            else:
                add(label + " · 初始数量与资源", "请核对同一次召唤的全部单位数 N_s。生命基础乘数 × MC ÷ N_s，魔力与体力基础乘数 ÷ N_s，减员后沿用初始总数。")
        role_uids = (baseline or {}).get("protocol_entry_uids") or {}
        summon_sources = [role_uids[k] for k in ("role_guide", "core_table") if role_uids.get(k) is not None] or [
            "角色辅助指导",
            "核心数值表",
        ]
        return {"checks": checks, "unitCount": initial_count, "sources": summon_sources}

    if not isinstance(groups, list) or not 1 <= len(groups) <= 32 or not all(isinstance(group, dict) for group in groups):
        raise ValueError("召唤物请按同一次施放的种类提供一至三十二组。")
    total = sum(_budget_number(g.get("count", 1), "初始数量", 1) for g in groups)
    for g in groups:
        label = str(g.get("name") or "召唤物")
        matched = [card for card in cards if card.get("name") == g.get("skill")] if g.get("skill") else cards
        if g.get("skill") and not matched:
            raise ValueError("召唤技能未在受测角色面板找到。")
        if len(matched) > 1:
            raise ValueError("角色有多张召唤卡，请用 skill 指明本次施放的卡名。")
        cap, single, assoc = limit(matched[0] if matched else {}, g.get("attribute"))
        raw = g.get("attributes")
        attrs = None
        if raw is not None:
            if not isinstance(raw, dict) or not all(k in raw for k in engine.ATTRIBUTES):
                raise ValueError("请为召唤物提供完整五维。")
            attrs = tuple(_budget_number(raw[k], k) for k in engine.ATTRIBUTES)
        if g.get("explicitRule"):
            add(label + " · 五维", "卡片另有明确规格，依原件核对：" + str(g["explicitRule"]), "原件另定")
        else:
            good = attrs is not None and sum(attrs) == cap and max(attrs) <= single
            detail = f"关联{assoc}，五维总和应为 {cap}，单项至多 {single}。"
            if attrs is not None:
                detail += f"本次总和 {sum(attrs)}，最高单项 {max(attrs)}。"
            add(label + " · 五维", detail, "待核对" if attrs is None else "已核对" if good else "超出预算")
        tier = g.get("tier")
        if tier is None:
            add(label + " · 资源", f"本次初始总数 {total}。请补齐召唤物层级以核对资源乘数。")
            continue
        tier = _budget_number(tier, "召唤物层级", 1, 7)
        mc = _budget_number(g.get("mc", 1), "巨兽系数", 1, 100)
        _, hp, energy = engine.tier_multipliers(tier, baseline)
        hp_scale = hp * mc / total
        energy_scale = energy / total
        detail = f"本次初始总数 {total}，生命乘数 {hp_scale:g}，魔力与体力乘数 {energy_scale:g}。"
        actual = g.get("resources")
        if attrs is None or actual is None:
            add(label + " · 资源", detail + " 待给出五维及资源面板，再逐项核对。")
            continue
        if not isinstance(actual, dict):
            raise ValueError("召唤物资源须提供 HP、MP、SP。")
        expected = (floor(attrs[2] * 100 * hp_scale + sum(attrs)),
                    floor(sum(attrs[3:]) * 50 * energy_scale), floor(sum(attrs[:2]) * 50 * energy_scale))
        actual = tuple(_budget_number(actual.get(k), k, maximum=1_000_000_000) for k in RESOURCES)
        add(label + " · 资源", detail + " 应为 " + " / ".join(map(str, expected)) + "；面板 " + " / ".join(map(str, actual)) + "。",
            "已核对" if expected == actual else "超出预算")
    role_uids = (baseline or {}).get("protocol_entry_uids") or {}
    summon_sources = [role_uids[k] for k in ("role_guide", "core_table") if role_uids.get(k) is not None] or [
        "角色辅助指导",
        "核心数值表",
    ]
    return {"checks": checks, "unitCount": total, "sources": summon_sources}


def _exam_alerts(results, low, role):
    alerts = []
    def add(msg):
        alerts.append({"level": "info" if low else "warn", "message": msg})
    for row in results:
        if row["group"] == "baseline":
            continue
        m = row["metrics"]
        who = row["form"] + "对" + row["opponentName"]
        if m["tenRoundRate"] < .5:
            add(f"{who}：10 回合内终结率 {m['tenRoundRate']:.0%}。")
        if m["earlyEmptyMpRate"] >= .5:
            add(f"{who}：{m['earlyEmptyMpRate']:.0%} 的对局在第 2 回合结束前用空魔力。")
        if role == "beast" and row["mc"] > 1 and row["mirror"] == "aoe" and (m["strongCriticalRate"] or 0) >= .6:
            add(f"{who}：强暴击与超暴击占受击段数的 {m['strongCriticalRate']:.0%}。")
        if not low and role in {"tank", "striker"} and m["winRate"] >= .9:
            add(f"{who}：本次对局胜率 {m['winRate']:.0%}。")
    return alerts


def _simulation(baseline, strategies, examples, seed, samples, results):
    # The standard archive validates a fixed set of slot IDs across all cases.
    # The envelope bounds their resources; each case retains its true roster and caps.
    participants = []
    for index, first in enumerate(examples[0]["participants"]):
        members = [case["participants"][index] for case in examples]
        limits = {key: max(p["maxResources"][key] for p in members) for key in RESOURCES}
        same = all((p["sourceRef"], p["form"]) == (first["sourceRef"], first["form"]) for p in members)
        if same:
            participants.append(dict(first))
        else:
            names = list(dict.fromkeys(p["name"] for p in members))
            participants.append({"id": first["id"], "name": "／".join(names)[:120], "tier": first["tier"],
                                 "maxResources": limits})
    ids = [p["id"] for p in participants]
    battles = samples * len(strategies)
    turns = sum(row["counts"]["rounds"] for row in results)
    closed = sum(row["counts"]["endedWithinTen"] for row in results)
    return {"protocolVersion": baseline["protocol_version"], "assumptions": [
                "所有组按相同起始骰运顺序演练。骰值按回合、阵位、判定种类和攻击段分别取用。",
                "每组代表局为该组第一局。参战者、形态与资源上限随代表局标注，生命、魔力与体力来自实际结算。",
                "有效承伤取受测者实际损失的生命，扣除护盾和溢出伤害。开战后五回合内提前获胜并存活亦计为存活。",
                "暴击比例按敌方对受测者发动的直接攻击段数计算，包含失手。范围额外承伤占比按几何结算值相对单体基准的增量除以几何结算值计算。",
                "控制覆盖按敌人获得行动机会时仍受受测者强控或弱控限制的回合计，同回合去重。治疗覆盖按受测者为队友实际恢复生命的回合计，分母均为全组总回合。",
                "未进入结算的联动、登神或召唤机制见逐卡清单。"],
            "blocks": list(DEFAULT_BLOCKS), "pairedRolls": len(strategies) > 1, "totalBattles": battles,
            "focusId": "subject", "roundLimit": engine.ROUND_LIMIT, "seedRange": {"start": seed, "end": seed + samples - 1},
            "strategySides": {"protagonist": [id_ for id_ in ids if not id_.startswith("enemy-")],
                              "opponent": [id_ for id_ in ids if id_.startswith("enemy-")]},
            "participants": participants, "strategies": strategies, "representatives": examples[:12],
            "kpis": [{"label": "10 回合内终结率", "value": f"{closed / battles:.1%}"},
                     {"label": "平均回合数", "value": round(turns / battles, 2)}]}


def run_tier_benchmark(service, args, *, custom_hooks=None):
    """Run a deterministic benchmark in memory. Publish with save_benchmark_report."""
    if not isinstance(args, dict) or not isinstance(args.get("sourceRef"), str) or not args["sourceRef"]:
        raise ValueError("请指定受测角色的来源 sourceRef。")
    samples = args.get("samples", args.get("rounds", args.get("games", 100)))
    if type(samples) is not int or samples not in (50, 100, 200):
        raise ValueError("每组对局数可选 50、100 或 200。")
    seed = _budget_number(args.get("seed", 20261203), "起始骰运", maximum=1_000_000_001 - samples)
    ref = args["sourceRef"]
    config = _hook_config(custom_hooks, ref)
    enabled = args.get("enableBenchmarkAscension", False)
    if type(enabled) is not bool:
        raise ValueError("登神对撞开关须为布尔值。")
    baseline = service.dossiers.protocol_baseline()
    if baseline.get("active_protocol", {}).get("status") not in {"current", "active"} or not baseline.get("quality_table_complete"):
        raise ValueError("当前协议品质表未能核实，暂时无法生成常规协议标尺。")
    sources = cache(service._tactics_sources)
    @cache
    def resolve(source_ref, form=None):
        if match := re.fullmatch(r"T([1-6])-(baseline|burst|warden)", source_ref):
            if form:
                raise ValueError("常规协议标尺只有一个形态。")
            return _standard_row(int(match[1]), match[2], baseline, enabled)
        source = sources().get(source_ref)
        if source and (row := _local_row(source, baseline, form)):
            return row
        raise ValueError("角色未进入体系参照库，请核对来源、实际等级、生命与技能面板。")
    requested_form = args.get("form")
    if requested_form is not None:
        requested_form = exact_text(requested_form, "受测形态", 80)
    subject = resolve(ref, requested_form)
    profile = subject["profile"]
    tier = _budget_number(args.get("tier", profile.tier), "标尺层级", 1, 6)
    role = args.get("archetype", "auto")
    if role == "auto":
        role = "beast" if profile.mc > 1 or len(profile.forms) > 1 else subject["archetype"]
    if not isinstance(role, str) or role not in _EXAMS:
        raise ValueError("定位可选 auto、striker、tank、support、beast 或 summon。")
    forms = [subject]
    if role == "beast" and not args.get("form") and len(profile.forms) > 1:
        forms = [resolve(ref, form) for form in profile.forms]
    opponents = _resolve_opponents(resolve, args.get("opponents"), tier, role)
    # A generic Hook may model ordinary skills even with ascension disabled. A Hook
    # that declares a power/law is indivisible, so reject mismatched modes up front.
    subject_has_stairs = False
    for is_subject, row in [*((True, item) for item in forms), *((False, item) for item in opponents)]:
        current = row["profile"]
        stairs = {card["name"] for card in row["buildBoard"]["plans"][0].get("ascensions", ())
                  if card.get("kind") in {"power", "law", "权能", "法则"} and ge._matches(card, current.form)}
        if is_subject and stairs:
            subject_has_stairs = True
        declared = set(config[2]) if (config[1] == current.source_ref and
                                      (not config[3] or config[3] == current.form)) else set()
        if not enabled and declared & stairs:
            raise ValueError("专项脚本申报了权能或法则，请显式开启登神对撞。")
        if enabled and stairs:
            available = set(current.provenance.get("standardAscensions", ())) | declared
            if not stairs.issubset(available):
                raise ValueError(f"开启登神对撞前，请为{current.name}本次形态的权能或法则挂载专项脚本并申报卡名。")
    if enabled and not subject_has_stairs:
        raise ValueError("受测角色本次形态没有权能或法则，无需开启登神对撞。")
    opponent_audits = [_audit_entry(o, o["archetype"], config) for o in opponents]
    form_audits = [_audit_entry(f, role, config) for f in forms]
    results, strategies, cases = [], [], []

    def schedule(allies, enemies, candidate, group, mirror=None):
        form = candidate["profile"].form or "常态"
        result, strategy, case = _match(role, allies, enemies, form, len(results) + 1,
                                        group, mirror, seed, samples, config)
        results.append(result)
        strategies.append(strategy)
        cases.append(case)

    if role == "support":
        partner = resolve(f"T{tier}-baseline")
        white = _blank_partner(partner)
        schedule([partner, white], opponents, subject, "baseline")
        schedule([partner, subject], opponents, subject, "subject")
        before, after = [row["metrics"] for row in results]
        after["winRateLift"] = after["winRate"] - before["winRate"]
        after["partnerSurvivalLift"] = after["partnerSurvivalRate"] - before["partnerSurvivalRate"]
    else:
        for candidate in forms:
            for foe in opponents:
                mirror = None
                if role == "beast":
                    has_area = any(m.modeled and m.area is not None and m.damage for m in foe["profile"].skills.values())
                    mirror = "aoe" if has_area else "single"
                schedule([candidate], [foe], candidate, "subject", mirror)

    notice = ("已开启登神对撞，双方按本场已建模的权能与法则交锋。" if enabled else
              "通用底盘对标：双方结算常规技能、装备与四阶要素，五至六阶权能、法则及法则被动均关闭。")
    bench = {"enableBenchmarkAscension": enabled, "ascensionNotice": notice, "subject": {"sourceRef": ref, "name": profile.name, "tier": profile.tier}, "tier": tier,
             "archetype": role, "archetypeLabel": _EXAMS[role], "samples": samples, "seed": seed,
             "forms": [f["form"] for f in form_audits], "modelingAudit": form_audits[0]["modelingAudit"],
             "formAudits": form_audits, "opponentAudits": opponent_audits, "results": results,
             "summonBudget": _summon_checks(subject, args, baseline) if role == "summon" else None,
             "alerts": _exam_alerts(results, any(f["modelingAudit"]["lowCoverage"] for f in form_audits), role)}
    has_reference = any(not re.fullmatch(r"T[1-6]-(baseline|burst|warden)", o["profile"].source_ref) for o in opponents)
    bench["rulerLabel"] = (("体系参照（含专项机制建模）" if config[0] else "体系参照（通用结算）") if has_reference
                           else ("常规协议标尺（含专项机制建模）" if config[0] else "常规协议标尺（通用机制代）"))
    if role == "summon":
        bench["summonBudget"]["notice"] = "本次只记录召唤者本体的抗压底线。请结合实际召唤单位补充推演。"
    simulation = _simulation(baseline, strategies, cases, seed, samples, results)
    simulation["assumptions"].append(notice)
    validate_simulation(simulation)
    title = exact_text(args.get("title") or f"{profile.name} · {_EXAMS[role]}", "战报标题", 160)
    return {"title": title, "origin": "benchmark",
            "badge": {"label": f"强度对标 · {tier}阶", "icon": "compare"},
            "protocol": protocol_stamp(baseline), "simulation": simulation, "benchmark": bench}


def save_benchmark_report(service, result):
    """Validate and atomically publish the benchmark to this service's report cabinet."""
    if not isinstance(result, dict) or not isinstance(result.get("benchmark"), dict):
        raise ValueError("请选择已完成的试金石对标战报。")
    validate_simulation(result.get("simulation"))
    return present_tactics(result, port=service.port, cache=service.showcase_cache)
