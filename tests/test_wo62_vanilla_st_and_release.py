"""WO-62 支线 7：原版 SillyTavern 一等公民自动发现（ST1–ST5 + D2/D3/D5/D6）+ AGPL-3.0 洁净发版门禁测试。

全部写入均在临时隔离目录执行，绝不触碰真实 data/、config 目录中的 sources.toml 或只读酒馆原件。
"""

from __future__ import annotations

import base64
import json
import shutil
import struct
import subprocess
import sys
import tomllib
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.core import live_tavern_history, portrait_cache, safety, studio_backup, worldbook_discovery
from src.domain.character import character_panel, character_relations, rehearsal_library
from src.domain.protagonist import tavern_saves
from src.interface.studio_service import StudioService
from src.protocol import rules_baseline

ROOT = safety.PROJECT_ROOT
PUBLISH_SCRIPT = ROOT / "scripts" / "publish_github_clean.py"


def _minimal_png(width: int = 8, height: int = 8) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    rows = (b"\x00" + b"\x40\x80\xc0" * width) * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def _write_card_png(
    path: Path,
    *,
    name: str = "命定之诗与黄昏之歌v4.3",
    world: str = "命定之诗与黄昏之歌v4.3",
    version: str = "V4.3.4",
    entries: list[dict] | None = None,
) -> Path:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    if entries is None:
        entries = [
            {
                "id": 42,
                "comment": "[本体][额外设定]角色生成",
                "keys": ["角色生成"],
                "enabled": True,
                "content": (
                    "<角色生成>\n"
                    "- ATTR=[天赋模板→基础B:每项0-6,总和0-25；分配D总和=Lv-1；五维逐项=B+(T-1)+D=数值]\n"
                    "- HP=CALC(体×100×HP乘数+五维总和)\n"
                    "- MP=CALC((智+精)×50×MP/SP乘数)\n"
                    "- SP=CALC((力+敏)×50×MP/SP乘数)\n"
                    "- ASCEND=[要素/权能/法则互斥；Lv1-12:NONE；13-16:要素1-3；17-20:权能1；21-24:法则1]\n"
                    "- GOD=[Lv25:法则2+神位；IF明确新晋:法则1+神位；IF巅峰:法则≥3(无上限)+神位+神国]\n"
                    "</角色生成>"
                ),
            },
            {
                "id": 45,
                "comment": "[本体][额外设定]战斗协议",
                "keys": ["战斗协议"],
                "enabled": True,
                "content": "<战斗协议>\n每单位每回合默认拥有 1[攻击] 与 1[动作]。\n</战斗协议>",
            },
            {
                "id": 49,
                "comment": "[本体][额外设定]核心数值表",
                "keys": ["核心数值表"],
                "enabled": True,
                "content": (
                    "<核心数值总表>\n# 装备值\n普:50-100 | 优:120-200 | 稀:250-600 | 史:800-1500 | 传:2000-4000 | 神:5000-8000\n"
                    "# 技能威力\n普攻:20 | 普:50-100 | 优:120-200 | 稀:250-600 | 史:800-1500 | 传:2000-4000 | 神:5000-8000\n"
                    "# 技能消耗\n普:50-100 | 优:120-200 | 稀:250-600 | 史:800-1500 | 传:2000-4000 | 神:5000-8000\n"
                    "# 层级乘数表\n基础HP乘数: 一:1 | 二:2 | 三:4 | 四:10 | 五:20 | 六:40 | 七:100\n"
                    "基础MP/SP乘数: 一:1 | 二:2 | 三:4 | 四:10 | 五:20 | 六:40 | 七:100\n</核心数值总表>"
                ),
            },
            {
                "id": 101,
                "comment": "[角色]星港引路人",
                "keys": ["星港引路人"],
                "enabled": True,
                "content": "星港引路人：\n种族：人类\n身份：港口领航员\n生命层级：第一层级（Lv.3）\n力量：5 敏捷：6 体质：5 智力：5 精神：5",
            },
            {
                "id": 201,
                "comment": "[事件]初临星港",
                "keys": ["初临星港"],
                "enabled": True,
                "content": "<event>\n星港引路人在石堤灯塔前迎候旅人。\n<checkPoint>听取海路简报</checkPoint>\n</event>",
            },
        ]
    doc = {
        "spec": "chara_card_v3",
        "spec_version": "3.0",
        "data": {
            "name": name,
            "character_version": version,
            "extensions": {"world": world},
            "character_book": {"name": world, "entries": entries},
        },
    }
    raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"tEXt", b"ccv3\0" + base64.b64encode(raw))
        + chunk(b"IDAT", zlib.compress(bytes(4)))
        + chunk(b"IEND", b"")
    )
    return path


def _write_sample_preset(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "prompts": [
            {"identifier": "style_core", "name": "文风核心", "role": "system", "content": "保持克制而富有画面感的西幻叙事。"},
            {"identifier": "dialogue_tone", "name": "对话节奏", "role": "system", "content": "对白短促凝练，避免空洞感叹。"},
        ],
        "prompt_order": [
            {
                "character_id": 100001,
                "order": [
                    {"identifier": "style_core", "enabled": True},
                    {"identifier": "dialogue_tone", "enabled": True},
                ],
            }
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _find_official_reference_card() -> Path | None:
    ref_dir = ROOT / "references" / "官方原卡参考"
    for name in ("v4.3.4.png", "命定之诗与黄昏之歌v4.3.4.png"):
        cand = ref_dir / name
        if cand.is_file():
            return cand
    return None


def _find_official_reference_preset() -> Path | None:
    cand = ROOT / "references" / "官方原卡参考" / "Prime-2.4.json"
    return cand if cand.is_file() else None


class VanillaSillyTavernDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory(dir=ROOT / "tests", prefix="wo62-st-")))
        self.live = self.temp / "SillyTavern" / "data" / "default-user"
        self.live.mkdir(parents=True)

    def test_st1_d2_auto_detects_settings_and_openai_presets_without_settings_file(self):
        (self.live / "worlds").mkdir()
        (self.live / "worlds" / "全局补充.json").write_text(
            json.dumps({"entries": {"1": {"uid": 1, "comment": "[角色]林间守望者", "content": "林间守望者巡视北境。"}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        preset_path = self.live / "OpenAI Settings" / "Prime-2.4.json"
        _write_sample_preset(preset_path)
        (self.live / "settings.json").write_text(
            json.dumps(
                {
                    "oai_settings": {"preset_settings_openai": "Prime-2.4"},
                    "world_info": {"globalSelect": ["全局补充"], "charLore": []},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        # 仅配置 live_data_root（不填 settings_file）
        config = {"tavern": {"live_data_root": str(self.live), "mode": "readonly"}, "sources": {}}
        self.assertEqual(worldbook_discovery.resolve_settings_file(config), self.live / "settings.json")
        active = worldbook_discovery.active_tavern_worldbooks(config)
        self.assertTrue(active["settings_available"])
        self.assertIn("全局补充.json", active["active_names"])

        cfg_file = self.temp / "sources.toml"
        cfg_file.write_text(f"[tavern]\nlive_data_root = {json.dumps(str(self.live))}\nmode = 'readonly'\n", encoding="utf-8")
        service = StudioService(
            dossiers_dir=self.temp / "dossiers",
            db_path=self.temp / "index.sqlite",
            patches_dir=self.temp / "patches",
            dist_dir=self.temp / "dist",
        )
        with patch.object(safety, "CONFIG_PATH", cfg_file):
            res = rehearsal_library.preset_action(service, {"action": "preset_selection"})
        self.assertEqual(len(res["choices"]), 1)
        self.assertEqual(res["choices"][0]["name"], "Prime-2.4")
        self.assertEqual(res["choices"][0]["source"], "酒馆当前预设")
        self.assertIsNotNone(res["selection"])
        self.assertEqual(res["selection"]["name"], "Prime-2.4")

    def test_st2_portrait_cache_supports_vanilla_st_and_tauritavern_personas(self):
        avatars = self.live / "User Avatars"
        avatars.mkdir()
        (avatars / "traveler.png").write_bytes(_minimal_png())
        (avatars / "backup_hero.png").write_bytes(_minimal_png())

        # 1. 原版 SillyTavern settings.json（user_avatar + power_user.personas + persona_descriptions）
        (self.live / "settings.json").write_text(
            json.dumps(
                {
                    "user_avatar": "traveler.png",
                    "name1": "旧昵称",
                    "power_user": {
                        "default_persona": "backup_hero.png",
                        "personas": {"traveler.png": "星海旅人", "backup_hero.png": "候补剑士"},
                        "persona_descriptions": {
                            "traveler.png": {"description": "身披旧风衣的流浪星图绘制者。", "position": 0},
                            "backup_hero.png": {"description": "持长剑的北境骑士。", "position": 0},
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        persona = portrait_cache.local_persona_portrait(self.live)
        self.assertIsNotNone(persona)
        self.assertEqual(persona.path.name, "traveler.png")
        self.assertEqual(persona.username, "星海旅人")
        self.assertEqual(persona.description, "身披旧风衣的流浪星图绘制者。")

        # 2. 原版 ST 当 user_avatar 指向默认占位图（不在 User Avatars/）时，自动回落 power_user.default_persona
        (self.live / "settings.json").write_text(
            json.dumps(
                {
                    "user_avatar": "user-default.png",
                    "name1": "备用玩家",
                    "power_user": {
                        "default_persona": "backup_hero.png",
                        "personas": {"backup_hero.png": "候补剑士"},
                        "persona_descriptions": {"backup_hero.png": {"description": "持长剑的北境骑士。"}},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        fallback = portrait_cache.local_persona_portrait(self.live)
        self.assertIsNotNone(fallback)
        self.assertEqual(fallback.path.name, "backup_hero.png")
        self.assertEqual(fallback.username, "候补剑士")
        self.assertEqual(fallback.description, "持长剑的北境骑士。")

        # 3. 向下兼容 TauriTavern settings/persona-state.json（优先级高于 settings.json）
        (self.live / "settings").mkdir()
        (self.live / "settings" / "persona-state.json").write_text(
            json.dumps({"username": "工坊旅者", "user_avatar": "traveler.png"}, ensure_ascii=False),
            encoding="utf-8",
        )
        tt = portrait_cache.local_persona_portrait(self.live)
        self.assertIsNotNone(tt)
        self.assertEqual(tt.path.name, "traveler.png")
        self.assertEqual(tt.username, "工坊旅者")

    def test_st3_charlore_matches_card_stem_and_reverse_looks_up_character_card(self):
        card = _write_card_png(
            self.live / "characters" / "v4.3.4.png",
            name="命定之诗与黄昏之歌v4.3",
            world="命定之诗与黄昏之歌v4.3",
        )
        worlds = self.live / "worlds"
        worlds.mkdir()
        (worlds / "命定之诗与黄昏之歌v4.3.json").write_text(
            json.dumps({"entries": {"42": {"uid": 42, "comment": "[本体]角色生成", "content": "<角色生成>"}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (worlds / "港城扩展.json").write_text(
            json.dumps({"entries": {"9": {"uid": 9, "comment": "[角色]雾港书吏", "content": "雾港书吏整理星图。"}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        # 原版 SillyTavern charLore 用 card.stem ("v4.3.4") 绑定附加书
        (self.live / "settings.json").write_text(
            json.dumps({"world_info": {"globalSelect": [], "charLore": [{"name": "v4.3.4", "extraBooks": ["港城扩展"]}]}}, ensure_ascii=False),
            encoding="utf-8",
        )

        # 即使配置里只指向 worlds/命定之诗与黄昏之歌v4.3.json，也能反查 characters/v4.3.4.png 并命中 card.stem
        cfg_via_world = {
            "tavern": {"live_data_root": str(self.live)},
            "sources": {"official_worldbook": "worlds/命定之诗与黄昏之歌v4.3.json"},
        }
        found_card, found_name, found_main = worldbook_discovery.discover_official_character_card(cfg_via_world)
        self.assertEqual(found_card, card)
        self.assertEqual(found_name, "命定之诗与黄昏之歌v4.3")
        self.assertEqual(found_main, "命定之诗与黄昏之歌v4.3")
        state = worldbook_discovery.active_tavern_worldbooks(cfg_via_world)
        self.assertIn("港城扩展.json", state["active_names"])

        # 仅填 live_data_root 零配置同样命中
        cfg_minimal = {"tavern": {"live_data_root": str(self.live)}}
        state_min = worldbook_discovery.active_tavern_worldbooks(cfg_minimal)
        self.assertIn("港城扩展.json", state_min["active_names"])

    def test_st4_d3_tavern_section_auto_chats_dir_and_chat_metadata_stat_data(self):
        _write_card_png(
            self.live / "characters" / "v4.3.4.png",
            name="命定之诗与黄昏之歌v4.3",
            world="命定之诗与黄昏之歌v4.3",
        )
        chats_dir = self.live / "chats" / "命定之诗与黄昏之歌v4.3"
        chats_dir.mkdir(parents=True)
        save_file = chats_dir / "星港初旅.jsonl"
        header = {
            "user_name": "星旅人",
            "character_name": "命定之诗与黄昏之歌v4.3",
            "chat_metadata": {
                "integrity": "st-vanilla-meta-01",
                "variables": {
                    "stat_data": {
                        "世界": {"时间": "星历412年秋", "地点": "星港石堤"},
                        "命运点数": 120,
                        "主角": {
                            "姓名": "艾琳·潮汐",
                            "种族": "人类",
                            "身份": "星港见习领航员",
                            "等级": 4,
                            "生命层级": "第一层级",
                            "属性": {"力量": 5, "敏捷": 7, "体质": 5, "智力": 6, "精神": 6},
                            "生命值": {"当前": 529, "上限": 529},
                            "法力值": {"当前": 600, "上限": 600},
                            "体力值": {"当前": 600, "上限": 600},
                            "金钱": 88,
                        },
                        "关系列表": {
                            "星港引路人": {"生命层级": "第一层级", "等级": 3, "好感度": 40, "命定契约": False}
                        },
                    }
                },
            },
        }
        msg_user = {"is_user": True, "name": "艾琳·潮汐", "mes": "姓名：艾琳·潮汐\n身份：星港见习领航员\n起始地点：星港石堤"}
        msg_ai = {"is_user": False, "name": "命定之诗与黄昏之歌v4.3", "mes": "<gametxt>秋风吹过石堤灯塔。</gametxt>"}
        save_file.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in (header, msg_user, msg_ai)) + "\n",
            encoding="utf-8",
        )

        # ST4：仅配置 [tavern] 且未填 chats_dir，无 KeyError 且自动定位 chats/命定之诗与黄昏之歌v4.3
        cfg_only_tavern = {"tavern": {"live_data_root": str(self.live)}}
        with patch.object(live_tavern_history, "load_config", return_value=cfg_only_tavern):
            detected_dir = live_tavern_history.configured_chat_dir()
        self.assertEqual(detected_dir, safety.resolve_local_path(chats_dir))

        # D3：tavern_saves 与 character_panel 兜底读取 chat_metadata.variables.stat_data
        saves = tavern_saves.discover_tavern_save_protagonists(cfg_only_tavern)
        self.assertEqual(len(saves), 1)
        self.assertTrue(saves[0]["has_stat_data"])
        self.assertEqual(saves[0]["name"], "艾琳·潮汐")
        self.assertEqual(saves[0]["level"], 4)
        self.assertEqual(saves[0]["destiny_points"], 120)
        self.assertEqual(saves[0]["current_location"], "星港石堤")

        rels, protag_name, _ = character_panel.primary_chat_identity(save_file)
        self.assertEqual(protag_name, "艾琳·潮汐")
        self.assertIn("星港引路人", rels)

    def test_st5_d5_database_worldbook_compat_and_clean_templates(self):
        # 1. sources.example.toml 极简原版 ST 一等公民模板校验
        example_text = (ROOT / "config" / "sources.example.toml").read_text(encoding="utf-8-sig")
        parsed = tomllib.loads(example_text)
        self.assertIn("tavern", parsed)
        self.assertTrue(parsed["tavern"]["live_data_root"])
        self.assertEqual(parsed["tavern"]["mode"], "readonly")
        self.assertIn("database_worldbook", example_text)
        self.assertNotIn("haewood_db", example_text)
        self.assertNotRegex(example_text, r"[A-Za-z]:[/\\]+Users[/\\]+(?!<)")

        # 2. official_custom_start_catalog.json 已清理 v4.31.png 旧注
        catalog_text = (ROOT / "src" / "fixtures" / "official_custom_start_catalog.json").read_text(encoding="utf-8-sig")
        self.assertNotIn("v4.31.png", catalog_text)

        # 3. database_worldbook 主键与旧键 haewood_db 只读向下兼容
        db_file = self.live / "worlds" / "通用数据库.json"
        db_file.parent.mkdir(parents=True, exist_ok=True)
        db_file.write_text(
            json.dumps(
                {
                    "entries": {
                        "297": {
                            "uid": 297,
                            "comment": "主角信息",
                            "content": (
                                "# 主角信息\n"
                                "| 人物名称 | 性别/年龄 | 外貌特征 | 声誉 |\n"
                                "| --- | --- | --- | --- |\n"
                                "| 艾琳·潮汐 | 女/21岁 | 银灰短发 | 星港新锐领航员 |\n"
                            ),
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        chats_dir = self.live / "chats" / "测试卡"
        chats_dir.mkdir(parents=True)
        (chats_dir / "测试档.jsonl").write_text(
            json.dumps(
                {
                    "user_name": "艾琳·潮汐",
                    "chat_metadata": {"variables": {"stat_data": {"主角": {"姓名": "艾琳·潮汐", "等级": 2}}}},
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        for key_name in ("database_worldbook", "haewood_db"):
            with self.subTest(config_key=key_name):
                cfg = {
                    "tavern": {"live_data_root": str(self.live)},
                    "sources": {"chats_dir": "chats/测试卡", key_name: "worlds/通用数据库.json"},
                }
                paths = safety.get_source_paths(cfg)
                self.assertEqual(safety.get_database_worldbook_path(paths), safety.resolve_local_path(db_file))
                saves = tavern_saves.discover_tavern_save_protagonists(cfg)
                self.assertEqual(saves[0]["appearance"], "银灰短发")
                self.assertEqual(saves[0]["external_db_source"], "通用数据库")
        self.assertEqual(character_relations._classify_evidence_kind({"sourceRef": "database_worldbook:uid:297"}), "database_entry")
        self.assertEqual(character_relations._classify_evidence_kind({"sourceRef": "haewood_db:uid:297"}), "database_entry")
        self.assertIn("LICENSE", studio_backup._PROGRAM_FILES)

    def test_d6_pure_two_asset_vanilla_st_zero_config_end_to_end_gate(self):
        """纯净双件（官方卡 v4.3.4.png + Prime-2.4.json）+ 0 DLC / 0 数据库 / 0 存档 / 仅 1 行 live_data_root 开箱全链路 CI 门禁。"""
        card_dest = self.live / "characters" / "v4.3.4.png"
        card_dest.parent.mkdir(parents=True, exist_ok=True)
        real_card = _find_official_reference_card()
        if real_card is not None:
            shutil.copyfile(real_card, card_dest)
        else:
            _write_card_png(card_dest)

        preset_dest = self.live / "OpenAI Settings" / "Prime-2.4.json"
        preset_dest.parent.mkdir(parents=True, exist_ok=True)
        real_preset = _find_official_reference_preset()
        if real_preset is not None:
            shutil.copyfile(real_preset, preset_dest)
        else:
            _write_sample_preset(preset_dest)

        (self.live / "worlds").mkdir(exist_ok=True)
        (self.live / "chats").mkdir(exist_ok=True)
        (self.live / "User Avatars").mkdir(exist_ok=True)
        (self.live / "User Avatars" / "starter.png").write_bytes(_minimal_png())
        (self.live / "settings.json").write_text(
            json.dumps(
                {
                    "user_avatar": "starter.png",
                    "name1": "初临旅者",
                    "oai_settings": {"preset_settings_openai": "Prime-2.4"},
                    "power_user": {
                        "default_persona": "starter.png",
                        "personas": {"starter.png": "初临旅者"},
                        "persona_descriptions": {"starter.png": {"description": "首次踏入阿斯塔利亚的旅人。"}},
                    },
                    "world_info": {"globalSelect": [], "charLore": []},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 只有 1 行 live_data_root（零手填 official_worldbook / settings_file / chats_dir / DLC / DB）
        cfg_file = self.temp / "only_live_root.toml"
        cfg_file.write_text(
            f"[tavern]\nlive_data_root = {json.dumps(str(self.live))}\nmode = 'readonly'\n",
            encoding="utf-8",
        )
        service = StudioService(
            dossiers_dir=self.temp / "dossiers",
            db_path=self.temp / "index.sqlite",
            patches_dir=self.temp / "patches",
            dist_dir=self.temp / "dist",
        )
        with (
            patch.object(safety, "CONFIG_PATH", cfg_file),
            patch.object(rules_baseline, "BASELINE_SNAPSHOT_PATH", self.temp / "baseline.json"),
        ):
            paths = safety.get_source_paths()
            self.assertEqual(paths["official_worldbook"], safety.resolve_local_path(card_dest))
            self.assertNotIn("primary_dlc", paths)
            self.assertNotIn("database_worldbook", paths)

            chars = service.tavern_characters(include_build=False)["characters"]
            self.assertGreater(len(chars), 0)
            baseline = service.dossiers.protocol_baseline()
            self.assertIn("active_protocol", baseline)

            preset_view = rehearsal_library.preset_action(service, {"action": "preset_selection"})
            self.assertEqual(preset_view["selection"]["name"], "Prime-2.4")
            self.assertEqual(preset_view["selection"]["source"], "酒馆当前预设")

            persona = service.protagonist_tavern_persona()
            self.assertIsNotNone(persona)
            self.assertEqual(persona["username"], "初临旅者")
            self.assertTrue(persona["portraitKey"])

            self.assertEqual(tavern_saves.discover_tavern_save_protagonists(), [])
            self.assertIsNone(live_tavern_history.configured_chat_dir())


class AgplReleaseAndPublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory(dir=ROOT / "tests", prefix="wo62-rel-")))

    def test_license_is_full_gnu_agpl_v3(self):
        lic_path = ROOT / "LICENSE"
        self.assertTrue(lic_path.is_file())
        text = lic_path.read_text(encoding="utf-8")
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", text)
        self.assertIn("Version 3, 19 November 2007", text)
        self.assertIn("13. Remote Network Interaction", text)
        self.assertGreater(len(text), 30_000)

    def test_readme_contains_attribution_agpl_and_agent_one_liners(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in (
            "AGPL-3.0",
            "SillyTavern",
            "TauriTavern",
            "全程只读",
            "一句话安装指令",
            "一句话无损同步更新指令",
            "git pull --ff-only",
            "live_data_root",
            "sources.toml",
            "skills/mingding-dlc-studio",
        ):
            self.assertIn(needle, readme)
        # 同步确保 README 通过公开仓零泄露门禁（不依赖未公开工具脚本）
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import publish_github_clean as pub
        finally:
            if str(ROOT / "scripts") in sys.path:
                sys.path.remove(str(ROOT / "scripts"))

        readme_audit = pub.audit_entries(ROOT, [("README.md", ROOT / "README.md")])
        leak_violations = [v for v in readme_audit["violations"] if v["kind"].startswith("leak:")]
        self.assertEqual(leak_violations, [], leak_violations)

    def test_publish_script_dry_run_passes_with_zero_leaks(self):
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(PUBLISH_SCRIPT), "--dry-run", "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"], report.get("violations"))
        self.assertEqual(report["violations"], [])
        self.assertFalse(report["pushed"])
        self.assertGreater(report["file_count"], 50)

    def test_publish_script_exports_clean_orphan_repo_and_blocks_leaks(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import publish_github_clean as pub
        finally:
            if str(ROOT / "scripts") in sys.path:
                sys.path.remove(str(ROOT / "scripts"))

        # 1. 构造含私有目录/私有配置的合成源仓库，验证白名单干净导出 + 孤儿提交（1 commit）+ 绝不 push
        fake_src = self.temp / "fake_src"
        for rel, content in {
            "VERSION": "1.0.0\n",
            "LICENSE": (ROOT / "LICENSE").read_text(encoding="utf-8"),
            "README.md": "# 命定织谱\nAGPL-3.0\n",
            ".gitignore": "/data/\n",
            "config/sources.example.toml": "[tavern]\nlive_data_root = 'D:\\SillyTavern\\data\\default-user'\n",
            "config/" + "sources.toml": "[tavern]\nlive_data_root = 'C:\\" + "Users\\SampleUser\\secret'\n",
            "src/launcher.py": "print('ok')\n",
            "src/core/self_update.py": "# stub\n",
            "src/interface/routes/self_update_routes.py": "# stub\n",
            "tools/update_worker.py": "# stub\n",
            "web/studio.html": "<!doctype html><title>ok</title>\n",
            "node_helper/parse_ejs.mjs": "export {};\n",
            "node_helper/vendor/acorn.mjs": "export {};\n",
            "skills/mingding-dlc-studio/SKILL.md": "# skill\n",
            "skills/mingding-dlc-studio/agents/openai.yaml": "interface:\n  display_name: \"命定织谱\"\n",
            "skills/mingding-dlc-studio/references/characters-and-lineage.md": "# ref\n",
            "skills/mingding-dlc-studio/references/combat-and-reports.md": "# ref\n",
            "skills/mingding-dlc-studio/references/events-and-expansions.md": "# ref\n",
            "skills/mingding-dlc-studio/references/protagonist.md": "# ref\n",
            "skills/mingding-dlc-studio/references/workshop-and-lorebook-sim.md": "# ref\n",
            "scripts/publish_github_clean.py": "# stub\n",
            "tools/package_demo.py": "# private demo packager should never be exported\n",
            "references/官方原卡参考/secret.txt": "should never be exported\n",
            "data/dossiers/dos_private.json": '{"secret": true}\n',
            "dist/out.json": "{}\n",
            "docs/reviews/WO-62/01.jpg": "fakeimg",
        }.items():
            target = fake_src / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        out_dir = self.temp / "clean_export"
        res = pub.export_clean_release(
            source_root=fake_src,
            output_dir=out_dir,
            dry_run=False,
            init_git=True,
            branch="main",
            commit_message="Clean AGPL-3.0 release test",
        )
        self.assertTrue(res["ok"], res.get("violations"))
        self.assertFalse(res["pushed"])
        self.assertEqual(res["git"]["commit_count"], 1)
        self.assertTrue((out_dir / "LICENSE").is_file())
        self.assertTrue((out_dir / "config" / "sources.example.toml").is_file())
        self.assertTrue((out_dir / "skills" / "mingding-dlc-studio" / "agents" / "openai.yaml").is_file())
        for forbidden in (
            out_dir / "config" / "sources.toml",
            out_dir / "tools" / "package_demo.py",
            out_dir / "references",
            out_dir / "data",
            out_dir / "dist",
            out_dir / "docs",
        ):
            self.assertFalse(forbidden.exists(), f"不应导出私有路径：{forbidden}")

        # 2. 物理禁止 git push 护栏
        with self.assertRaisesRegex(RuntimeError, "禁止"):
            pub._run_git(out_dir, "push", "origin", "main")

        # 3. 逐类泄露拦截负测（通用绝对路径 / API Key / 自定义本地私词 / 私有配置路径）
        leak_samples = (
            ("local_user_path", "path = r'C:\\" + "Users\\AliceDemo\\AppData'", None),
            ("local_user_path", "path = '/" + "Users/alicedemo/projects'", None),
            ("local_user_path", "path = '/" + "home/bobdemo/workspace'", None),
            ("openai_or_api_key", "token = 'sk-" + "AbCdEf1234567890XyZwVu99'", None),
            ("local_privacy_term", "note = 'synthetic-private-token-9981'", ("synthetic-private-token-9981",)),
            ("private_config_ref", "open('config/" + "sources.toml')", None),
        )
        for rule_name, payload, extra_terms in leak_samples:
            with self.subTest(rule=rule_name, payload=payload):
                (fake_src / "src" / "launcher.py").write_text(f"# {payload}\n", encoding="utf-8")
                bad = pub.export_clean_release(source_root=fake_src, dry_run=True, extra_terms=extra_terms)
                self.assertFalse(bad["ok"])
                self.assertTrue(any(rule_name in v["kind"] for v in bad["violations"]), bad["violations"])


if __name__ == "__main__":
    unittest.main()
