"""依照官方 uid=62 和 uid=61 核对生命层级与叙事边界。"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from src.core.scanner import CHINESE_TIER_MAP, extract_life_tier_and_race, guess_entry_type

from .guardrail_sources import (
    _CACHE_MISSING,
    _SCALE_CACHE,
    _cache_get,
    _cache_set,
    _file_cache_key,
    _make_finding,
    _mask_ejs_preserve_lines,
    _read_book_entries,
    _resolve_default_source_paths,
)


_LEVEL_EXPLICIT_RE = re.compile(
    r"(?:^|\n)\s*(?:[-*+]\s*)?[\"']?(?:等级|Lv)[\"']?\s*[:：]\s*(?:Lv\.?\s*)?(\d{1,2})\b",
    re.I,
)
_LEVEL_INLINE_RE = re.compile(r"\bLv\.?\s*(\d{1,2})\b", re.I)

# ---------------------------------------------------------------------------
# 离线兜底基线：逐字对齐 官方世界书 uid=62 & uid=61
# ---------------------------------------------------------------------------
FALLBACK_SCALE_BASELINE: dict[str, Any] = {
    "source": "fallback:uid=62",
    "protagonist_exempt": True,
    "flight_min_level": 13,
    "harsh_env_min_level": 13,
    "void_survival_min_level": 17,
    "title_min_level": 13,
    "tiers": {
        1: {
            "tier": 1,
            "name": "第一层级_普通",
            "level_range": [1, 4],
            "lifespan_bonus": "常人基准",
            "lifespan_bonus_years": 0,
            "range_scale": "贴身/近身常规",
            "features": "普通人。仅会本能的挥砍，少数拥有攻击技能",
            "benchmark": "普遍且廉价 | Lv.4 是肉体不依赖能量加持下最高水平",
            "social_anchor": "平民/底层基础人口，无独立守护聚落或领地之战力",
        },
        2: {
            "tier": 2,
            "name": "第二层级_中坚",
            "level_range": [5, 8],
            "lifespan_bonus": "常人基准 +15年",
            "lifespan_bonus_years": 15,
            "range_scale": "体外数米",
            "features": "可将技能的影响延伸至体外数米。熟练掌握基础技，拥有个人战斗风格",
            "benchmark": "技能攻击可破开普通铠甲、摧毁大树 | 单人对抗猛兽",
            "social_anchor": "基层村庄需第二层级对抗荒野魔物，否则消亡",
        },
        3: {
            "tier": 3,
            "name": "第三层级_精英",
            "level_range": [9, 12],
            "lifespan_bonus": "常人基准 +30年",
            "lifespan_bonus_years": 30,
            "range_scale": "数十米",
            "features": "跨入超凡，可独战上百常人。技巧极为精湛，技能的防护或作用范围可达数十米，续航质变",
            "benchmark": "以肉身硬抗普通刀剑 | 单刷低层级小队",
            "social_anchor": "低级贵族（子爵/男爵/骑士）及小领地需 Lv.9+ 第三层级实力守护",
        },
        4: {
            "tier": 4,
            "name": "第四层级_史诗",
            "level_range": [13, 16],
            "lifespan_bonus": "常人基准 +80年",
            "lifespan_bonus_years": 80,
            "range_scale": "数百米",
            "features": "一人即军。掌握[要素](上限3)，无技能飞行。范围尺度数百米",
            "benchmark": "战略级威慑。夷平无附魔堡垒 | 截流改道 | 单人对抗数千常人 | 引发局部气候异变",
            "social_anchor": "大贵族（公爵/侯爵/伯爵）与大领地需 Lv.13+ 强者驻守；通常拥有社会称号或尊号",
        },
        5: {
            "tier": 5,
            "name": "第五层级_传说",
            "level_range": [17, 20],
            "lifespan_bonus": "常人基准 +200年",
            "lifespan_bonus_years": 200,
            "range_scale": "数十公里",
            "features": "行走传说，一人即军团。将3要素融合为[权能]，扭曲局部现实。撕裂空间屏障，短暂存活于虚海。范围尺度数十公里",
            "benchmark": "天灾具象化。一击抹除城镇版图 | 永久改写山谷气候生态",
            "social_anchor": "公国/小国需第五层级守护国家独立；通常拥有显赫尊号",
        },
        6: {
            "tier": 6,
            "name": "第六层级_神话",
            "level_range": [21, 24],
            "lifespan_bonus": "常人基准 +500年",
            "lifespan_bonus_years": 500,
            "range_scale": "数百公里",
            "features": "触及神性(半神)。通过[权能]与法则源质融合后执掌一道世界法则，篡改现实。可长时间留存于虚海。范围尺度数百公里",
            "benchmark": "移动的末日天灾。击沉大型岛屿 | 降下覆盖整个国家的诅咒瘟疫 | 单体抗衡强国全军 | 可无视世俗权力结构，随心所欲",
            "social_anchor": "帝国/大国需第六层级战略威慑保障主权",
        },
        7: {
            "tier": 7,
            "name": "第七层级_神祇",
            "level_range": [25, 25],
            "lifespan_bonus": "神祇（远超凡人纪年）",
            "lifespan_bonus_years": None,
            "range_scale": "无限",
            "features": "世界支柱，法则化身。始于神位，双法则后开辟神国，终至法则容纳无限。一言即可改写现实。范围尺度无限",
            "benchmark": "概念层面的能力。意志即真理",
            "social_anchor": "超然于世俗阶级之上的神明与神国之主",
        },
    },
    "social_anchors": {
        "帝国/大国": 6,
        "公国/小国": 5,
        "大领地": 4,
        "小领地": 3,
        "基层村庄": 2,
    },
    "universal_banned_terms": ["血气", "斗气", "以太"],
    "non_eastern_banned_categories": "古风、武侠、修仙类称呼",
}


# ---------------------------------------------------------------------------
# 基线动态解析：uid=62 生命层级标尺 & uid=61 西幻用词约定
# ---------------------------------------------------------------------------
def load_life_tier_scale_baseline(worldbook_path: str | Path | None = None) -> dict[str, Any]:
    """只读从官方世界书 uid=62 / uid=61 动态加载生命层级标尺；文件不可用时回退内置基线。"""
    resolved: Path | None = Path(worldbook_path) if worldbook_path is not None else _resolve_default_source_paths().get("official_worldbook")
    if resolved is None:
        return copy.deepcopy(FALLBACK_SCALE_BASELINE)

    cache_key = _file_cache_key(resolved)
    if cache_key is None:
        return copy.deepcopy(FALLBACK_SCALE_BASELINE)
    cached = _cache_get(_SCALE_CACHE, cache_key)
    if cached is not _CACHE_MISSING:
        return cached

    entries = _read_book_entries(resolved)
    e62 = next(
        (e for e in entries if str(e.get("uid")) == "62" or "生命层级与社会阶级" in str(e.get("comment", ""))),
        None,
    )
    e61 = next(
        (e for e in entries if str(e.get("uid")) == "61" or "世界主设定" in str(e.get("comment", ""))),
        None,
    )
    if e62 is None:
        return copy.deepcopy(FALLBACK_SCALE_BASELINE)

    baseline = copy.deepcopy(FALLBACK_SCALE_BASELINE)
    content62 = str(e62.get("content", ""))
    baseline["source"] = f"{resolved.name}#uid={e62.get('uid', 62)}"
    baseline["protagonist_exempt"] = "不适用于<user>" in content62

    if m := re.search(r"≥\s*(\d+)\s*级\s*[:：][^\n]*自由飞行", content62):
        baseline["flight_min_level"] = int(m.group(1))
    if m := re.search(r"≥\s*(\d+)\s*级\s*[:：][^\n]*严酷环境", content62):
        baseline["harsh_env_min_level"] = int(m.group(1))
    if m := re.search(r"≥\s*(\d+)\s*级\s*[:：][^\n]*虚海[^\n]*存活", content62):
        baseline["void_survival_min_level"] = int(m.group(1))
    if m := re.search(r"Lv\.?\s*(\d+)\s*及以上[^\n]*称号", content62, re.I):
        baseline["title_min_level"] = int(m.group(1))

    # 解析 1~7 层块
    tier_header_re = re.compile(
        r"^\s*第([一二三四五六七])层级_([^\s(（]+)\s*[（(]\s*Lv\.?\s*(\d+)(?:\s*[-~～]\s*(\d+))?\s*[）)]\s*[:：]\s*$",
        re.M,
    )
    matches = list(tier_header_re.finditer(content62))
    for idx, match in enumerate(matches):
        tier_num = CHINESE_TIER_MAP[match.group(1)]
        tier_title = f"第{match.group(1)}层级_{match.group(2)}"
        lo = int(match.group(3))
        hi = int(match.group(4) or lo)
        block_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content62)
        block = content62[match.end():block_end]
        info = dict(baseline["tiers"].get(tier_num, {}))
        info["tier"] = tier_num
        info["name"] = tier_title
        info["level_range"] = [lo, hi]
        if ml := re.search(r"寿命\s*[:：]\s*([^\r\n]+)", block):
            info["lifespan_bonus"] = ml.group(1).strip()
            if my := re.search(r"\+\s*(\d+)\s*年", info["lifespan_bonus"]):
                info["lifespan_bonus_years"] = int(my.group(1))
        if mf := re.search(r"特征\s*[:：]\s*([^\r\n]+)", block):
            info["features"] = mf.group(1).strip()
            if mr := re.search(r"范围尺度([^\s。；;，,]+)", info["features"]):
                info["range_scale"] = mr.group(1).strip()
        if mb := re.search(r"标尺\s*[:：]\s*([^\r\n]+)", block):
            info["benchmark"] = mb.group(1).strip()
        baseline["tiers"][tier_num] = info

    # 解析 uid=61 用词约定
    if e61 is not None:
        content61 = str(e61.get("content", ""))
        if mt := re.search(r"用词约定\s*[:：]\s*([^\r\n]+)", content61):
            quoted = re.findall(r"[“\"]([^”\"\r\n]{1,12})[”\"]", mt.group(1))
            if quoted:
                baseline["universal_banned_terms"] = list(dict.fromkeys(quoted))

    return _cache_set(_SCALE_CACHE, cache_key, baseline)


# ---------------------------------------------------------------------------
# 模块 A：官方 uid=62 生命层级叙事标尺校验器
# ---------------------------------------------------------------------------
_EASTERN_HINT_RE = re.compile(
    r"东方龙裔|东方大陆|东方种族|东方风|东方仙侠|东域|和风|古风设定|武侠设定|修仙设定|东方体系"
)
_NATURAL_FLIER_RE = re.compile(
    r"翼民|羽民|翼人|巨龙|古龙|亚龙|龙姬|半龙|光翅|妖精|精灵翼|鸟(?:人|族)|鹰身|鸦|鸮|天使|"
    r"恶魔|魅魔|魔族|灵体|幽灵|鬼魂|英灵|诗灵|构装|魔偶|悬空器|浮游|神明|圣灵|女妖|哈比|蝙蝠|吸血鬼|血族"
)
_LONGLIVED_RACE_RE = re.compile(
    r"神明|圣灵|古龙|巨龙|龙姬|亚龙|龙裔|半龙|精灵|血族|吸血鬼|半血魔|恶魔|魔族|魅魔|"
    r"亡灵|不死|骷髅|巫妖|构装|人偶|魔偶|遗物|魔法造物|魔物|史莱姆|英灵|诗灵|神造|奇美拉|"
    r"妖精|九尾狐|狐族|异域生物|泰坦|矮人|翼民|羽民|元素生命|星灵|魔神|龙族"
)
_SPECIAL_AGE_EXCUSE_RE = re.compile(
    r"时间停滞|时空停滞|冰封|沉睡(?:数|百|千|万)?年|封印(?:数|百|千|万)?年|转生|重生|复活|"
    r"神赐|神造|神明造物|传承灌顶|血脉觉醒|人造|实验体|躯体诞生|外貌定格|不老|延寿秘|返老还童|"
    r"特殊设定|天生|诞生于|与世界同寿|无法以年计|年龄未知|实际年龄未知|不可知|远超凡人|纪元"
)

# 飞行检测：区分角色自身无技能御空 vs 否定/投射物/技能装备载具
_FLIGHT_CLAIM_RE = re.compile(
    r"(?:(?:无需|不靠|不用|不借(?:助)?|不依赖|凭(?:借)?肉身|仅凭自身)[^。；;\n，,]{0,12}(?:自由)?(?:御空|凌空|悬空|腾空)?(?:飞行|飞翔|滞空|浮空))"
    r"|(?:(?:能够|可以|习惯|擅长|自如地?|自由地?|随意地?|轻松(?:地)?)(?:自由)?(?:御空(?:而行|飞行)?|凌空飞翔|凌空飞行|自由飞行|在空中自由飞翔|踏空而行|御风飞行))"
    r"|(?:(?:自由御空|御空飞行|踏空而行|凌空翱翔|自由飞翔|肉身飞行))"
)
_FLIGHT_NEGATION_RE = re.compile(
    r"(?:无法|不能|不可|不会|未(?:能)?|尚不能|不具备|禁止|严禁|并非|不是|不等于|失去)[^。；;\n]{0,14}(?:飞行|飞翔|御空|凌空|滞空)"
)
_FLIGHT_EXTERNAL_MEANS_RE = re.compile(
    r"飞行术|浮空术|御风术|风系?魔法|魔法阵|魔导翼|飞行装备|飞行道具|飞行药剂|飞行法器|飞行靴|飞行斗篷|"
    r"魔宠|飞艇|浮空艇|骑乘|坐骑|滑翔翼|借助[^。；;\n]{0,10}(?:法术|魔法|技能|装备|道具|风力|法器|阵法)|"
    r"凭(?:借)?[^。；;\n]{0,10}(?:技能|法术|魔法|装备|道具)|投射物|箭矢|弹道|飞行速度|飞行轨迹|炮弹|飞刀"
)

# 虚海存活检测
_VOID_SURVIVE_RE = re.compile(
    r"(?:(?:肉身|直接|独自|无保护|无需防护|长期|自由|能够|可以|常年|自在)[^。；;\n，,]{0,14}(?:于|在)?虚海(?:虚空)?(?:中)?(?:存活|生存|留存|穿行|漫游|横渡|驻留|生活))"
    r"|(?:(?:于|在)虚海(?:虚空)?中(?:长期|直接|无碍|自由|肉身|独自)?(?:存活|生存|留存|漫游|横渡|驻留))"
)
_VOID_NEGATION_RE = re.compile(
    r"(?:无法|不能|不可|难以|绝难|禁止|严禁|不足以|不可能|以下无法)[^。；;\n]{0,16}(?:虚海|存活|生存|留存)"
)
_VOID_EXTERNAL_PROTECT_RE = re.compile(
    r"空间通道|位面通道|位面交汇|传送门|方舟|神国(?:庇护)?|神明庇护|高位保护|结界保护|特殊载具|≥\s*17\s*级|第五层级(?:以上|才)"
)

# 跨阶战力检测
_HIGH_TIER_POWER_RE = re.compile(
    r"(?:一击|挥手|随手|抬手|轻描淡写|只手|单人|独自|单体)?[^。；;\n，,]{0,8}"
    r"(?:夷平(?:整座)?(?:城镇|城市|都城|城邦|要塞|堡垒)|抹除(?:整座)?(?:城镇|城市|版图)|摧毁(?:整座)?(?:城镇|城市|国家|王国|帝国)|"
    r"击沉(?:大型)?岛屿|抗衡(?:强国|帝国)?全军|单人对抗数千|独战千军|覆灭(?:王国|帝国|国家)|"
    r"撕裂空间屏障|扭曲(?:局部)?现实|改写现实|篡改现实|一言(?:即可)?改写)"
)
_TIER5_PLUS_POWER_RE = re.compile(
    r"(?:一击|挥手|随手|抬手|只手|单体)?[^。；;\n，,]{0,8}"
    r"(?:抹除(?:整座)?(?:城镇|城市|版图)|击沉(?:大型)?岛屿|抗衡(?:强国|帝国)?全军|覆盖整个国家|"
    r"覆灭(?:王国|帝国)|一言(?:即可)?改写现实)"
)
_POWER_CONTEXT_EXEMPT_RE = re.compile(
    r"无法|不能|并非|不是|不具备|无力|远不及|远非|梦想|幻想|传说中|传闻|曾目睹|面对|遭遇|恐惧|向往|终有一日|有朝一日|有能力.*但|并非.*级别"
)

# 社会地位锚定检测（仅抓极低层级被设定为独立大国/公国君主且无守护背景）
_HIGH_RULER_ROLE_RE = re.compile(
    r"(?:身份|职业|头衔|定位|设定|简介)\s*[:：][^\r\n]*(?:帝国(?:皇帝|女皇|君主|统治者)|大?公国(?:大公|统治者|国主|君主)|王国(?:国王|女王|君主)|最高统治者|教皇)"
    r"|(?:身为|是|担任|作为)[^\r\n。；;，,]{0,12}(?:独立(?:大)?公国(?:的)?(?:统治者|大公|国主)|帝国(?:的)?(?:皇帝|女皇|统治者)|王国(?:的)?(?:国王|女王))"
)
_RULER_BACKING_RE = re.compile(
    r"血脉|神权|强者驻守|高阶强者|禁卫|护卫|守护者|家族(?:强者|底蕴|传承)|傀儡|名义上|虚君|雇佣强者|后台|摄政|宗主|庇护|亲卫|骑士团|长老会|议会"
)

# 西幻用词约定（uid=61）
_UNIVERSAL_TERM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("血气", re.compile(r"(?<![源金龙圣魔真纯鲜])血气(?!息|味|方刚|上涌|翻涌|不足|两虚|亏)")),
    ("斗气", re.compile(r"斗气")),
    ("以太", re.compile(r"以太")),
]
_NON_EASTERN_TERM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("元婴", re.compile(r"元婴")),
    ("筑基", re.compile(r"(?<!建)筑基(?!座|础|石|坑)")),
    ("金丹", re.compile(r"金丹")),
    ("化神", re.compile(r"(?<![特强优进退变转异魔净圣])化神(?![术经圣秘谕像器力域职])")),
    ("渡劫", re.compile(r"渡劫")),
    ("炼气", re.compile(r"[炼练]气(?:期|境|层|士|功)?")),
    ("真气", re.compile(r"(?<![仿逼])真气")),
    ("内力", re.compile(r"(?<!回合)(?<!时间)(?<!范围)(?<!领域)(?<!区域)内力(?!量)")),
    ("丹田", re.compile(r"丹田")),
    ("经脉", re.compile(r"经脉")),
    ("修仙", re.compile(r"修仙|仙界|灵根|辟谷|金仙|渡劫期|结丹")),
    ("宗门", re.compile(r"宗门")),
    ("剑气", re.compile(r"剑气")),
    ("内功", re.compile(r"内功|轻功")),
    ("在下", re.compile(r"(?<![正垫埋坐写压藏落踩停留排挂放沉降跌住处位身脚手])在下(?![一面方降达注落午旬半游边层界坠沉跌滑坡列述文方游来去])")),
    ("令妹", re.compile(r"令妹|令尊|令堂|令爱")),
    ("贫道", re.compile(r"贫道|老夫|本座|道友")),
]
_META_PROHIBITION_RE = re.compile(r"严禁|禁止|禁用|不得使用|不可使用|不要使用|不要用|避免使用|禁止使用|切勿使用|严禁演绎|不许用|禁止出现")


def _parse_age_number(raw: str) -> int | None:
    if m := re.search(r"(\d{1,5})", raw):
        return int(m.group(1))
    # 简单中文年龄词，如「十几岁」「数百岁」「三百岁」「八十余岁」
    if re.search(r"十几岁|十余岁|十多岁", raw):
        return 15
    if re.search(r"数百岁|几百岁", raw):
        return 300
    cn_map = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if m2 := re.search(r"([一二两三四五六七八九])\s*百\s*(?:余|多)?岁", raw):
        return cn_map[m2.group(1)] * 100
    if m3 := re.search(r"([一二三四五六七八九])?十([一二三四五六七八九])?(?:余|多)?岁", raw):
        tens = cn_map.get(m3.group(1), 1) if m3.group(1) else 1
        ones = cn_map.get(m3.group(2), 0) if m3.group(2) else 0
        return tens * 10 + ones
    return None


def _extract_real_age(prose: str, explicit_age: int | str | None = None) -> tuple[int | None, int | None, str]:
    """提取角色真实年龄（严格排除纯外貌年龄），返回 (real_age, line, evidence)。"""
    if explicit_age is not None:
        if isinstance(explicit_age, int) and not isinstance(explicit_age, bool):
            return explicit_age, None, f"age={explicit_age}"
        if isinstance(explicit_age, str) and explicit_age.strip():
            s = explicit_age.strip()
            # 优先匹配「实际/实龄 XX」或「外表A / 实际B」中的实际值
            if m_real := re.search(r"(?:实际(?:年龄)?|实龄)\s*[:：约大概]?\s*([0-9一二两三四五六七八九十百余多]+岁?)", s):
                val = _parse_age_number(m_real.group(1))
                if val is not None:
                    return val, None, s
            if "/" in s or "／" in s:
                parts = re.split(r"[/／]", s)
                if len(parts) == 2 and not re.search(r"外[表貌观]", parts[1]):
                    val = _parse_age_number(parts[1])
                    if val is not None:
                        return val, None, s
            if not re.search(r"外[表貌观]|看起来", s):
                val = _parse_age_number(s)
                if val is not None:
                    return val, None, s

    # 从正文逐行提取
    for idx, line in enumerate(prose.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        # 1. 显式「实龄 / 真实年龄 / 实际年龄」
        if m_real := re.search(
            r"(?:真实年龄|实际年龄|实龄|实际)\s*[:：约为大概]?\s*([0-9]{1,5}\s*岁?|[一二两三四五六七八九十百余多几]+岁)",
            stripped,
        ):
            if not re.search(r"不详|未知|不可知|无法", m_real.group(0)):
                val = _parse_age_number(m_real.group(1))
                if val is not None:
                    return val, idx, stripped
        # 2. `年龄: XX` 行
        if m_age := re.match(r"^(?:[-*+]\s*)?[\"']?(?:年龄|真实年龄|实龄)[\"']?\s*[:：]\s*(.+)$", stripped):
            val_part = m_age.group(1).strip()
            # 先查「实际/实龄」段
            if m_sub := re.search(r"(?:实际(?:年龄)?|真实年龄|实龄)\s*[:：约为大概]?\s*([0-9]{1,5}|[一二两三四五六七八九十百余多几]+岁)", val_part):
                val = _parse_age_number(m_sub.group(1))
                if val is not None:
                    return val, idx, stripped
            # 格式如 `30 / 150`（前外表后实龄）
            if m_slash := re.match(r"^(?:外[表貌观]?\s*)?(\d{1,3})\s*[/／]\s*(?:实际\s*)?(\d{1,5})\+?$", val_part):
                return int(m_slash.group(2)), idx, stripped
            # 单纯数字且该行未标注为外表年龄
            if not re.search(r"外[表貌观]|视觉|看起来|定格|不详|未知|不可知|同寿", val_part):
                val = _parse_age_number(val_part)
                if val is not None:
                    return val, idx, stripped
    return None, None, ""


def _tier_from_level(level: int | None, baseline: dict[str, Any]) -> int | None:
    if level is None:
        return None
    for t, info in baseline["tiers"].items():
        lo, hi = info["level_range"]
        if lo <= level <= hi:
            return int(t)
    return None


def _build_scale_reference(
    tier: int | None,
    level: int | None,
    is_protagonist: bool,
    baseline: dict[str, Any],
) -> dict[str, Any] | None:
    if tier is None or tier not in baseline["tiers"]:
        return None
    info = baseline["tiers"][tier]
    eff_lv = level if level is not None else info["level_range"][0]
    return {
        "tier": tier,
        "tier_name": info["name"],
        "level": level,
        "level_range": list(info["level_range"]),
        "lifespan_bonus": info["lifespan_bonus"],
        "range_scale": info["range_scale"],
        "features": info["features"],
        "combat_benchmark": info["benchmark"],
        "social_anchor": info["social_anchor"],
        "special_abilities": {
            "free_flight": eff_lv >= baseline["flight_min_level"],
            "harsh_env_resistance": eff_lv >= baseline["harsh_env_min_level"],
            "void_survival": eff_lv >= baseline["void_survival_min_level"],
            "title_expected": eff_lv >= baseline["title_min_level"],
        },
        "protagonist_exempt": bool(is_protagonist and baseline.get("protagonist_exempt", True)),
        "source_ref": baseline["source"],
    }


def audit_narrative_scale(
    content: str,
    *,
    level: int | None = None,
    life_tier: int | None = None,
    race: str | None = None,
    age: int | str | None = None,
    is_protagonist: bool = False,
    entry_type: str | None = None,
    comment: str = "",
    worldbook_path: str | Path | None = None,
) -> dict[str, Any]:
    """模块 A：按官方世界书 uid=62 / uid=61 校验条目的生命层级叙事标尺与西幻用词边界。"""
    baseline = load_life_tier_scale_baseline(worldbook_path)
    text = str(content or "")
    prose = _mask_ejs_preserve_lines(text)

    # 1. 自动提取结构化信息（显式参数优先）
    ext_tier, ext_level, _, _, ext_race = extract_life_tier_and_race(text)
    if ext_level is None:
        if m_lv := _LEVEL_EXPLICIT_RE.search(prose):
            ext_level = int(m_lv.group(1))
        elif m_lv2 := _LEVEL_INLINE_RE.search(prose[:1200]):
            ext_level = int(m_lv2.group(1))

    eff_level = level if level is not None else ext_level
    eff_tier = life_tier if life_tier is not None else (ext_tier or _tier_from_level(eff_level, baseline))
    eff_race = (race or ext_race or "").strip() or None
    eff_entry_type = entry_type or (guess_entry_type(comment) if comment else "通用")
    real_age, age_line, age_evidence = _extract_real_age(prose, age)

    header_context = f"{comment}\n{eff_race or ''}\n{prose[:500]}"
    is_eastern = bool(_EASTERN_HINT_RE.search(header_context))
    is_natural_flier = bool(eff_race and _NATURAL_FLIER_RE.search(eff_race)) or bool(
        re.search(r"(?:背生|长有|展开|收拢)(?:一对)?(?:双翼|羽翼|龙翼|光翼|骨翼|蝠翼|蝉翼|翼膜)", prose)
    )
    is_longlived = bool(eff_race and _LONGLIVED_RACE_RE.search(eff_race))
    has_special_age_excuse = bool(_SPECIAL_AGE_EXCUSE_RE.search(prose))

    scale_ref = _build_scale_reference(eff_tier, eff_level, is_protagonist, baseline)
    findings: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int | None, str]] = set()

    def add(f: dict[str, Any]) -> None:
        key = (f["rule_id"], f["line"], f["evidence"][:40])
        if key not in seen_keys:
            seen_keys.add(key)
            findings.append(f)

    # 有效数值上限等级（用于保守判定：已知层级无具体等级时取该层上限，避免误杀边界）
    upper_level = eff_level
    if upper_level is None and eff_tier is not None and eff_tier in baseline["tiers"]:
        upper_level = baseline["tiers"][eff_tier]["level_range"][1]

    # 2. SCALE-FLIGHT：Lv.1–12（1–3 层）非天然飞行种族无技能自由飞行
    flight_min = int(baseline["flight_min_level"])
    if upper_level is not None and upper_level < flight_min and not is_natural_flier:
        for idx, line in enumerate(prose.splitlines(), 1):
            if not line.strip():
                continue
            for m in _FLIGHT_CLAIM_RE.finditer(line):
                span_ctx = line[max(0, m.start() - 28):min(len(line), m.end() + 28)]
                if _FLIGHT_NEGATION_RE.search(span_ctx) or _FLIGHT_EXTERNAL_MEANS_RE.search(line):
                    continue
                add(
                    _make_finding(
                        "SCALE-FLIGHT",
                        "warning",
                        "narrative_scale",
                        "低于 13 级角色出现无技能自由飞行描写",
                        f"当前层级/等级（第{eff_tier or '?'}层级{f' Lv.{eff_level}' if eff_level else ''}）低于飞行门槛，"
                        f"且种族（{eff_race or '未注明'}）非天然具翼/飞行种族，正文却描写「{m.group(0)}」。",
                        f"依据 {baseline['source']}：≥{flight_min}级（第四层级）才无需技能自由飞行。"
                        "请改为借助飞行法术/魔导装备/坐骑，或注明天然飞行种族特征。",
                        evidence=span_ctx,
                        line=idx,
                        source_ref=baseline["source"],
                    )
                )

    # 3. SCALE-VOID：Lv.1–16（1–4 层）肉身无保护留存虚海虚空
    void_min = int(baseline["void_survival_min_level"])
    if upper_level is not None and upper_level < void_min:
        for idx, line in enumerate(prose.splitlines(), 1):
            if "虚海" not in line:
                continue
            for m in _VOID_SURVIVE_RE.finditer(line):
                span_ctx = line[max(0, m.start() - 28):min(len(line), m.end() + 28)]
                if _VOID_NEGATION_RE.search(span_ctx) or _VOID_EXTERNAL_PROTECT_RE.search(line):
                    continue
                add(
                    _make_finding(
                        "SCALE-VOID",
                        "warning",
                        "narrative_scale",
                        "低于 17 级角色出现肉身存活虚海描写",
                        f"当前层级/等级（第{eff_tier or '?'}层级{f' Lv.{eff_level}' if eff_level else ''}）低于虚海存活门槛，"
                        f"正文却描写肉身无保护于虚海存活/漫游：「{m.group(0)}」。",
                        f"依据 {baseline['source']} 与 uid=61：≥{void_min}级（第五层级）才可在虚海虚空中存活。"
                        "请补充位面通道、神国/结界庇护或调整角色生命层级。",
                        evidence=span_ctx,
                        line=idx,
                        source_ref=baseline["source"],
                    )
                )

    # 4. SCALE-AGE-LIFESPAN：常规短生种 NPC 的岁月积累与寿元标尺（严格豁免 <user>）
    if (
        not is_protagonist
        and eff_tier is not None
        and real_age is not None
        and not is_longlived
        and not has_special_age_excuse
    ):
        if eff_tier >= 5 and real_age <= 25:
            add(
                _make_finding(
                    "SCALE-AGE-LIFESPAN",
                    "warning",
                    "narrative_scale",
                    f"第{eff_tier}层级短生种 NPC 实龄（{real_age}岁）偏低，缺少岁月积累说明",
                    f"常规短生种（{eff_race or '未注明'}）处于第{eff_tier}层级却明写实际年龄仅 {real_age} 岁且无特殊设定依据。",
                    f"依据 {baseline['source']}：非 <user> 的高层级提升受制于岁月积累（三层数十年、五层数百年），"
                    "因[延寿缓老]可保持年轻外貌但实龄通常较大；若确为奇遇/传承/神赐等特例，建议在设定中注明依据。",
                    evidence=age_evidence or f"实龄 {real_age} 岁",
                    line=age_line,
                    source_ref=baseline["source"],
                )
            )
        elif eff_tier == 4 and real_age <= 16:
            add(
                _make_finding(
                    "SCALE-AGE-LIFESPAN",
                    "info",
                    "narrative_scale",
                    f"第4层级短生种 NPC 实龄（{real_age}岁）较幼，建议核对成长依据",
                    f"常规短生种（{eff_race or '未注明'}）处于第4层级史诗位格，实龄 {real_age} 岁。",
                    f"依据 {baseline['source']}：非 <user> 生命层级通常随岁月积累提升（可用延寿缓老解释年轻外貌），"
                    "若系天才/传承等特殊背景，可补一句设定说明。",
                    evidence=age_evidence or f"实龄 {real_age} 岁",
                    line=age_line,
                    source_ref=baseline["source"],
                )
            )
        elif eff_tier <= 3 and real_age >= 180:
            bonus_text = baseline["tiers"][eff_tier]["lifespan_bonus"]
            add(
                _make_finding(
                    "SCALE-AGE-LIFESPAN",
                    "warning",
                    "narrative_scale",
                    f"第{eff_tier}层级常规短生种 NPC 实龄（{real_age}岁）远超常人基准寿元",
                    f"常规短生种（{eff_race or '人类/短生种'}）处于第{eff_tier}层级（寿命标尺：{bonus_text}），"
                    f"正文实龄达 {real_age} 岁且未交代长寿/封印/延寿秘法依据。",
                    f"依据 {baseline['source']}：低层级常规短生种仅获有限延寿（二层 +15年、三层 +30年）。"
                    "建议核对实龄、改成长生种族，或补足时间停滞/延寿秘宝等设定说明。",
                    evidence=age_evidence or f"实龄 {real_age} 岁",
                    line=age_line,
                    source_ref=baseline["source"],
                )
            )

    # 5. SCALE-POWER-STATUS：跨阶夸张战力 & 无守护背景的低层级高位统治者
    if eff_tier is not None and not is_protagonist:
        if eff_tier <= 2:
            for idx, line in enumerate(prose.splitlines(), 1):
                for m in _HIGH_TIER_POWER_RE.finditer(line):
                    ctx = line[max(0, m.start() - 24):min(len(line), m.end() + 24)]
                    if _POWER_CONTEXT_EXEMPT_RE.search(ctx):
                        continue
                    add(
                        _make_finding(
                            "SCALE-POWER-STATUS",
                            "warning",
                            "narrative_scale",
                            f"第{eff_tier}层级角色出现跨阶战力描写",
                            f"第{eff_tier}层级标尺为「{baseline['tiers'][eff_tier]['benchmark']}」，"
                            f"但正文出现高层级战略/天灾尺度描写：「{m.group(0)}」。",
                            f"依据 {baseline['source']}：夷平堡垒/独战数千属于第四层级，抹除城镇属于第五层级，"
                            "击沉岛屿/抗衡强国全军属于第六层级。请核对角色层级或收束战力表现。",
                            evidence=ctx,
                            line=idx,
                            source_ref=baseline["source"],
                        )
                    )
        elif eff_tier == 3:
            for idx, line in enumerate(prose.splitlines(), 1):
                for m in _TIER5_PLUS_POWER_RE.finditer(line):
                    ctx = line[max(0, m.start() - 24):min(len(line), m.end() + 24)]
                    if _POWER_CONTEXT_EXEMPT_RE.search(ctx):
                        continue
                    add(
                        _make_finding(
                            "SCALE-POWER-STATUS",
                            "warning",
                            "narrative_scale",
                            "第3层级角色出现五/六层天灾级战力描写",
                            f"第3层级标尺为「{baseline['tiers'][3]['benchmark']}」，"
                            f"正文却出现天灾/灭城级描写：「{m.group(0)}」。",
                            f"依据 {baseline['source']}：抹除城镇属第五层级、击沉岛屿/抗衡强国全军属第六层级，建议对齐层级标尺。",
                            evidence=ctx,
                            line=idx,
                            source_ref=baseline["source"],
                        )
                    )

        # 低层级独立大国/公国君主且未写实力守护背景
        if eff_tier <= 2 and not _RULER_BACKING_RE.search(prose):
            for idx, line in enumerate(prose.splitlines(), 1):
                if m_r := _HIGH_RULER_ROLE_RE.search(line):
                    add(
                        _make_finding(
                            "SCALE-POWER-STATUS",
                            "warning",
                            "narrative_scale",
                            f"第{eff_tier}层级角色担任高位统治者但缺少实力守护背景",
                            f"角色仅第{eff_tier}层级却被设为「{m_r.group(0).strip()}」，全文未说明高阶强者驻守、神权或血脉维系依据。",
                            f"依据 {baseline['source']} 实力-地位锚定法则：公国需第五层级守护、帝国需第六层级战略威慑；"
                            "若主角/NPC 本人层级低但居高位，请写清背后的守护强者、傀儡政体或家族底蕴。",
                            evidence=line.strip(),
                            line=idx,
                            source_ref=baseline["source"],
                        )
                    )
                    break

    # 6. SCALE-WORLD-TERMS：uid=61 西幻用词边界
    term_checks: list[tuple[str, re.Pattern[str], str]] = [
        (label, pat, "全设定禁用力量称呼（uid=61）") for label, pat in _UNIVERSAL_TERM_PATTERNS
    ]
    if not is_eastern:
        term_checks.extend(
            (label, pat, "非东方设定禁用古风/武侠/修仙词（uid=61）") for label, pat in _NON_EASTERN_TERM_PATTERNS
        )

    for idx, line in enumerate(prose.splitlines(), 1):
        if not line.strip():
            continue
        for label, pat, scope_desc in term_checks:
            for m in pat.finditer(line):
                ctx = line[max(0, m.start() - 28):min(len(line), m.end() + 28)]
                # 排除作者给 AI 写的「严禁使用“XX”」类规则提示
                if _META_PROHIBITION_RE.search(ctx):
                    continue
                add(
                    _make_finding(
                        "SCALE-WORLD-TERMS",
                        "warning",
                        "narrative_scale",
                        f"命中西幻世界观禁用词「{m.group(0)}」",
                        f"正文第 {idx} 行出现「{m.group(0)}」，属于{scope_desc}。",
                        "依据 官方世界书#uid=61 `<世界主设定>`：禁止使用「血气」「斗气」「以太」称呼（超凡源头统称源能/魔力/战技）；"
                        "非东方设定禁用古风、武侠、修仙类称呼。请替换为贴合西幻语境的表达。",
                        evidence=ctx,
                        line=idx,
                        source_ref="官方世界书#uid=61",
                    )
                )

    return {
        "meta": {
            "level": eff_level,
            "life_tier": eff_tier,
            "race": eff_race,
            "age": real_age,
            "is_protagonist": bool(is_protagonist),
            "is_eastern": is_eastern,
            "entry_type": eff_entry_type,
        },
        "scale_reference": scale_ref,
        "findings": findings,
        "source": baseline["source"],
    }
