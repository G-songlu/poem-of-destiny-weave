"""Reproducible example of an agent-run rehearsal, with a deliberately small model."""

from copy import deepcopy
from functools import lru_cache
from random import Random
from typing import NamedTuple


START_SEED = 20261129
SEEDS_PER_STRATEGY = 800
ROUND_LIMIT = 6
ACTORS = {
    "arna": {"name": "阿尔娜·阿卡托斯", "tier": 5, "attributes": (16, 12, 15, 10, 11),
             "defense": 1000, "accuracy": 4, "evasion": 3, "position": 0,
             "sourceRef": "primary_dlc:uid:118483"},
    "pes": {"name": "佩丝缇娅", "tier": 6, "attributes": (15, 13, 18, 16, 10),
            "defense": 1800, "accuracy": 6, "evasion": 5, "position": 7, "mc": 6,
            "sourceRef": "primary_dlc:uid:682957"},
}
STRATEGIES = (
    ("breath", "贴身吐息", "贴身进攻 · 渊雷之龙息"),
    ("water", "潮流牵制", "保持距离 2 · 渊潮击退"),
    ("guard", "雨域防守", "瞄准距离 6 · 轻击省 MP"),
    ("mixed", "雷潮轮替", "奇数回合吐息 · 偶数回合渊潮"),
)
ASSUMPTIONS = (
    "角色取自 现装 DLC 的阿尔娜（UID 118483，1.0.14，Lv.20）和佩丝缇娅（UID 682957，1.0.2，Lv.23）。参考 canDLC 1.3.42 的战斗协议、核心数值表与战前资源推演（UID 182309、741753、567034）。",
    "五维为演练假设，按力／敏／体／智／精分别为阿尔娜 16／12／15／10／11（天赋 25 + 升阶 20 + 等级 19），佩丝缇娅 15／13／18／16／10（25 + 25 + 22）。按协议推演 HP/MP/SP 上限。龙形体长 293 米，MC=6，带入先前受伤的情境，仅以 8% HP 开局。阿尔娜满 HP，双方 MP/SP 全满。",
    f"四个策略只更换佩丝缇娅的行动与走位。阿尔娜固定抢进后用封印锁链，初始站位和场地相同。结果以佩丝缇娅为准，击倒对手算胜，被对手击倒算负。满 {ROUND_LIMIT} 回合仍无击倒记作未决。",
    "保留距离、体型、命中评级、装备和属性减免。命中／闪避和装备防御使用示例定值，每轮每方最多进攻一次。阿尔娜的沸血狂澜按行动时 HP 从 100% 到 50% 线性增幅，并保留吸血，封印锁链控制、魔气、法则、龙姬轰雷及部位规则省略。渊潮命中按体质豁免决定击退，简化的麻痹层数只计入该豁免，狂雷电闪按简化范围单独结算能量伤害。",
)


class Move(NamedTuple):
    name: str
    resource: str
    cost: int
    power: int
    attack: int
    attribute: int
    reach: int
    damage_type: str
    bonus: float = 1


class AttackResult(NamedTuple):
    direct: int
    indirect: int
    grade: str
    spent: int
    scale: float
    recovery: int = 0


CHAIN = Move("封印锁链", "SP", 3000, 3000, 2000, 0, 6, "物理")
SWORD = Move("灾厄咆哮 · 普攻", "SP", 0, 20, 2000, 0, 5, "物理")
BREATH = Move("渊雷之龙息", "MP", 30000, 7700, 1500, 3, 4, "雷电能量", 1.6)
WATER = Move("渊潮奔涌", "MP", 24000, 6000, 0, 2, 4, "水能量", 1.2)
LIGHT = Move("招雷环 · 演练轻击", "MP", 7200, 5000, 1500, 3, 6, "雷电能量", 1.6)
CONTACT = Move("爪击 · 普攻", "SP", 0, 20, 0, 0, 2, "物理")
AFTERSHOCK = Move("狂雷电闪", "MP", 0, 1800, 0, 3, 10, "雷电能量", 1.6)


def _caps(actor):
    strength, agility, body, mind, spirit = actor["attributes"]
    hp, energy = (20, 35) if actor["tier"] == 5 else (40, 80)
    return {"HP": body * 100 * hp * actor.get("mc", 1) + sum(actor["attributes"]),
            "MP": (mind + spirit) * 50 * energy, "SP": (strength + agility) * 50 * energy}


CAPS = {identity: _caps(actor) for identity, actor in ACTORS.items()}


def _rating(total):
    return next((grade, scale) for minimum, grade, scale in (
        (30, "超暴击", 2), (25, "强暴击", 1.6), (20, "平暴击", 1.3), (11, "有效", 1),
        (8, "勉强", .8), (4, "擦伤", .3), (-100, "失手", 0)) if total >= minimum)


def _damage(move, attacker, target, scale):
    strength, agility, body, mind, spirit = target["attributes"]
    physical = move.damage_type == "物理"
    reduction = (strength + agility + body) * .0025 if physical else (mind + spirit) * .004
    armor = target["defense"] * (.75 if move in (CHAIN, SWORD) else 1)
    tier_factor = 15 if attacker["tier"] == 5 else 35
    base = attacker["attributes"][move.attribute] * 10 * tier_factor + move.power + move.attack
    return round(base * scale * move.bonus * 2000 / (armor + 2000) * (1 - reduction))


def _attack(move, source, target, states, distance, die):
    active, defending = states[source], states[target]
    attacker, defender = ACTORS[source], ACTORS[target]
    if distance > move.reach or active[move.resource] < move.cost:
        return AttackResult(0, 0, "距离或资源不足", 0, 0)
    spent = move.cost - (move.cost // 5 if source == "pes" else 0)
    active[move.resource] -= spent
    distance_modifier = 4 if not distance else 0 if distance <= 2 else -2 if distance <= 5 else -4
    total = die + distance_modifier + 2 * (defender.get("mc", 1) - 1) + attacker["accuracy"] - defender["evasion"]
    grade, scale = _rating(total)
    arna_hp = states["arna"]["HP"] / CAPS["arna"]["HP"]
    blood = min(1, 2 * (1 - arna_hp))
    frenzy = 1.5 + .5 * blood if source == "arna" else .8 - .2 * blood
    direct = min(defending["HP"], _damage(move, attacker, defender, scale * frenzy))
    defending["HP"] -= direct
    indirect = 0
    if source == "pes" and move.damage_type == "雷电能量" and distance <= min(10, move.reach + 2):
        indirect = min(defending["HP"], _damage(AFTERSHOCK, attacker, defender, frenzy))
        defending["HP"] -= indirect
    recovery = min(CAPS[source]["HP"] - active["HP"], round(direct * (.2 + .2 * blood))) if source == "arna" else 0
    active["HP"] += recovery
    return AttackResult(direct, indirect, f"{grade}（D20={die}，总值 {total}）", spent, scale, recovery)


def _positions(positions, states, paralysis=0, pushed=False):
    notes = {"arna": ["潮湿", "沸血狂澜"], "pes": ["古龙形态"]}
    if paralysis:
        notes["arna"].append(f"麻痹×{paralysis}")
    if pushed:
        notes["arna"].append("被击退")
    for identity in states:
        if states[identity]["HP"] == 0:
            notes[identity].append("击倒")
    return [{"id": identity, "position": position, "statuses": notes[identity]} for identity, position in positions.items()]


def _axis_row(units):
    parts = []
    for unit in sorted(units, key=lambda entry: entry["position"]):
        identity = unit["id"]
        actor = ACTORS[identity]
        name = actor["name"] + (f"(MC={actor['mc']})" if "mc" in actor else "")
        faction, facing = ("蓝方", "负向") if identity == "pes" else ("红方", "正向")
        details = "，".join([f"面向{facing}", *unit["statuses"]])
        parts.append(f"【{faction}】{name}(位置[{unit['position']}]，{details})")
    return "| 位置轴: " + " — ".join(parts) + " |"


def _action(move, source, target, result):
    direct, indirect, grade, spent, _, recovery = result
    rows = ["{攻击行动}", f"| 攻方: [{ACTORS[source]['name']}] | 守方: [{ACTORS[target]['name']}] | 技能: [{move.name}] | 消耗: {move.resource} [{spent}] |",
            "{结算清单}", f"| 检定结果: [{grade}] | 最终伤害: [{direct + indirect}] |", f"| 直接伤害: [{direct}] |"]
    if indirect:
        rows.append(f"| 狂雷电闪: [{indirect}] |")
    if recovery:
        rows.append(f"| 沸血狂澜吸血: HP [{recovery}] |")
    return rows


def _fight(strategy, seed, *, trace=False):
    rng = Random(seed)
    states = deepcopy(CAPS)
    states["pes"]["HP"] = round(states["pes"]["HP"] * .08)
    positions = {identity: actor["position"] for identity, actor in ACTORS.items()}
    initial = {"states": deepcopy(states), "positions": _positions(positions, states)} if trace else None
    rounds = []
    paralysis = direct = indirect = spend = hit = attempted = 0
    for number in range(1, ROUND_LIMIT + 1):
        dragon_die, arna_die, resist_die = (rng.randint(1, 20) for _ in range(3))
        before = _positions(positions, states, paralysis) if trace else None
        arna_start, dragon_start = positions["arna"], positions["pes"]
        distance = abs(dragon_start - arna_start)
        sign = 1 if dragon_start >= arna_start else -1
        arna = arna_start + sign * min(2, distance)
        mode = ("breath" if number % 2 else "water") if strategy == "mixed" else strategy
        target_gap = {"breath": 0, "water": 2, "guard": 6}[mode]
        ideal = arna + sign * target_gap
        dragon = max(dragon_start - 4, min(dragon_start + 4, ideal))
        dragon = max(0, min(8, dragon))
        positions = {"arna": arna, "pes": dragon}
        distance = abs(dragon - arna)
        move = {"breath": BREATH, "water": WATER, "guard": LIGHT}[mode]
        if states["pes"][move.resource] < move.cost:
            move = LIGHT if states["pes"]["MP"] >= LIGHT.cost else CONTACT
        dragon_result = _attack(move, "pes", "arna", states, distance, dragon_die)
        direct += dragon_result.direct
        indirect += dragon_result.indirect
        spend += dragon_result.spent
        attempted += int(distance <= move.reach)
        hit += int(dragon_result.scale > 0)
        if move.damage_type == "雷电能量" and dragon_result.scale > 0:
            paralysis = min(6, paralysis + (2 if move == BREATH else 1))
        pushed = False
        if move == WATER and dragon_result.scale > 0 and states["arna"]["HP"]:
            pushed = ACTORS["arna"]["attributes"][2] + resist_die - 2 * paralysis < 26 + ACTORS["pes"]["attributes"][2] // 2
            if pushed:
                direction = -1 if arna <= dragon else 1
                positions["arna"] = max(0, min(8, dragon + direction * 8))
        enemy = CHAIN if states["arna"]["SP"] >= CHAIN.cost else SWORD
        enemy_result = _attack(enemy, "arna", "pes", states, abs(dragon - positions["arna"]), arna_die) if states["arna"]["HP"] else None
        if trace:
            after = _positions(positions, states, paralysis, pushed)
            rows = ["<action_info>", "{战况总览}", "| 环境: 雨天石庭 | 坐标范围: [0, 8] |", "{站位与距离}", _axis_row(before),
                    "{战术动作 — 移动}", f"| 阿尔娜: 位置 {arna_start} → {arna} | 佩丝缇娅: 位置 {dragon_start} → {dragon} | 出招距离: {distance} |",
                    *_action(move, "pes", "arna", dragon_result)]
            if pushed:
                rows.extend(["{战术动作 — 击退}", f"| 体质豁免: D20={resist_die} | 结果: [击退，受场地边界限制] |"])
            if enemy_result is not None:
                rows.extend(_action(enemy, "arna", "pes", enemy_result))
            rows.extend(["{回合结束}", _axis_row(after), "</action_info>"])
            rounds.append({"number": number, "states": deepcopy(states), "positions": after, "actionInfo": "\n".join(rows)})
        if any(resources["HP"] == 0 for resources in states.values()):
            break
    winner = "pes" if not states["arna"]["HP"] else "arna" if not states["pes"]["HP"] else None
    return {"winner": winner, "roundCount": number, "direct": direct, "indirect": indirect,
            "spend": spend, "hit": hit, "attempted": attempted, "initial": initial, "rounds": rounds}


@lru_cache(maxsize=1)
def _build_demo():
    protagonist, opponent = "pes", "arna"
    seeds = range(START_SEED, START_SEED + SEEDS_PER_STRATEGY)
    groups = {key: [_fight(key, seed) for seed in seeds] for key, _, _ in STRATEGIES}
    strategies = []
    all_trials = []
    for key, name, description in STRATEGIES:
        trials = groups[key]
        wins = sum(trial["winner"] == protagonist for trial in trials)
        strategies.append({"id": key, "name": name, "description": description, "battles": len(trials),
                           "wins": wins, "knockouts": wins, "unresolved": sum(trial["winner"] is None for trial in trials),
                           "averageRounds": round(sum(trial["roundCount"] for trial in trials) / len(trials), 2)})
        all_trials.extend(trials)
    pair_index = min(range(len(seeds)), key=lambda i: (
        groups["breath"][i]["winner"] == groups["water"][i]["winner"],
        abs(groups["breath"][i]["roundCount"] - 6) + abs(groups["water"][i]["roundCount"] - 6), i))
    seed = seeds[pair_index]
    examples = []
    for key, name, _ in STRATEGIES[:2]:
        battle = _fight(key, seed, trace=True)
        winner = battle["winner"]
        outcome = f"{ACTORS[winner]['name']}击倒对手" if winner else f"达到 {ROUND_LIMIT} 回合上限，双方仍站立"
        examples.append({"id": key, "title": name, "strategyId": key, "seed": seed,
                         "initial": battle["initial"], "rounds": battle["rounds"], "outcome": outcome})
    n = len(all_trials)
    hit = sum(trial["hit"] for trial in all_trials)
    attempts = sum(trial["attempted"] for trial in all_trials)
    kpis = [{"label": label, "value": f"{sum(trial[key] for trial in all_trials) / n:,.0f}", "detail": detail}
            for key, label, detail in (("direct", "场均直接伤害", "龙姬主动攻击实际扣除的 HP，超杀部分省略。"),
                                       ("indirect", "场均间接能量伤害", "狂雷电闪实际扣除的 HP，单列统计。"),
                                       ("spend", "场均 MP 净消耗", "佩丝缇娅消耗扣去法则共鸣的 20% 返还。"))]
    kpis.append({"label": "进攻命中率", "value": f"{hit / attempts:.1%}",
                 "detail": f"佩丝缇娅有效范围内发动的进攻，按擦伤及以上计。{hit:,} / {attempts:,} 次。"})
    participants = [{"id": identity, "name": actor["name"], "tier": actor["tier"], "sourceRef": actor["sourceRef"],
                     "maxResources": CAPS[identity], **({"mc": actor["mc"]} if "mc" in actor else {})}
                    for identity, actor in ACTORS.items()]
    return {"title": "龙姬演练 · 佩丝缇娅对阵阿尔娜", "simulation": {
        "protocolVersion": "canDLC 1.3.42", "participants": participants, "assumptions": list(ASSUMPTIONS),
        "strategySides": {"protagonist": [protagonist], "opponent": [opponent]},
        "seedRange": {"start": seeds.start, "end": seeds.stop - 1}, "pairedRolls": True, "totalBattles": n,
        "strategies": strategies, "kpis": kpis, "representatives": examples}}


def demo_report():
    return deepcopy(_build_demo())
