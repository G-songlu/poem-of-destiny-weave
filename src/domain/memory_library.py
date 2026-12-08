"""Read-only original-character index and local creative preference cards."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import urlsplit
from uuid import uuid4

from src.domain.character.build_fields import battle_style, clean_text
from src.domain.character.character_panel import _authored_traits, _LABEL, primary_chat_identity
from src.protocol.combat_guardrail import _effects, _panel_tier, _revision_inputs, _tags
from src.protocol.dossier_guardrail import _combat_fields
from src.domain.asset_index import iter_dossiers
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock
from src.domain.dossier.dossier_workflow import _catalog_kind, exact_text, view_url
from src.domain.entry_reader import _FENCE, _NON_READING, _EJS, reading_view
from src.domain.knowledge_base import installed_character_shortcuts, worldbook_entry
from src.domain.preferences_store import _compact, _enabled, _id
from src.core.safety import assert_writable_path, filesystem_path, get_source_paths, sha256_text
from src.core.scanner import extract_life_tier_and_race, parse_life_tier


_ORDINALS = '一二三四五六七'
_TIER_ROW = re.compile(r'第([一二三四五六七])层级_([^\s(（]+)\s*\(Lv\.(\d+)(?:-(\d+))?\)')
_KEYWORD_SEPARATORS = re.compile(r'[、，,；;／/|\s]+')
_SHORT_TIER = re.compile(r'(?:第\s*)?([一二三四五六七1-7])\s*(?:阶|层级?)?')
_IDENTITY_FIELDS = {'种族', '身份', '当前身份', '职业', '职业定位'}
_TACTICAL_SECTION = re.compile(r'战斗|战术|登神|技能|装备|资产|力量与日常')
_TACTICAL_FIELD = re.compile(r'^\s*(?:战斗风格(?:与战术)?|主场作战|战术取舍|职业定位)\s*[:：]\s*(.+)$', re.M)
_WRITING_SECTION = re.compile(r'履历|背景故事|人物背景|故事背景|生平传记|出身|关键经历|目标动机|核心驱动|长[期线](?:目标|动机)|人物设定')

# canDLC《技能装备道具生成规则》列出的通用标签；角色自创标签只在原卡展示。
_PROTOCOL_TAGS = set('伤害 治疗 控制 增益 减益 功能 陷阱 防护 符文 连击/多段 持续 召唤 战阵 锻造 炼金 烹饪 裁缝'.split())
OC_ACTIONS = {'oc_library', 'oc_compare', 'upsert_motif', 'delete_motif', 'tag_character_motifs'}


def _key(text: str) -> str:
    return re.sub(r'[^\w]+', '', unicodedata.normalize('NFKC', text).casefold())


def _parse_iso_dt(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith(('Z', 'z')):
        raw = raw[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _tier_label(tier: int) -> str:
    return f'第{_ORDINALS[tier - 1]}层级'


@lru_cache(maxsize=8)
def _tier_rows(content: str) -> tuple[tuple[int, str, int, int], ...]:
    return tuple((_ORDINALS.index(ordinal) + 1, name, int(lo), int(hi or lo))
                 for ordinal, name, lo, hi in _TIER_ROW.findall(content))


def _local_url(url: str) -> str:
    # A phone follows the same route on the gateway instead of its own loopback address.
    path = urlsplit(url)
    return (path.path or '/') + ('?' + path.query if path.query else '')


def _identity_fields(name: str, prose: str, sections: list[dict], draft: dict) -> tuple[str, str, str]:
    identity, _ = _authored_traits(sections, name)
    headers = defaultdict(set)
    for line in prose.splitlines():
        if (match := _LABEL.fullmatch(line)) and (label := match[1].strip()) in _IDENTITY_FIELDS:
            headers[label].add(match[2].strip())
    fields = {label: next(iter(values)) for label, values in headers.items() if len(values) == 1}
    fields.update(identity)
    profile = draft.get('viewerProfile')
    panel = draft.get('panel') or draft.get('面板') or {}
    for source in (panel, profile, draft):
        if isinstance(source, dict):
            for label, keys in {'种族': ('race', '种族'), '职业': ('profession', '职业', '职业定位'),
                                '身份': ('identity', '身份')}.items():
                if value := next((clean_text(source.get(key)) for key in keys if clean_text(source.get(key))), ''):
                    fields[label] = value
    race = clean_text(fields.get('种族'))
    profession = clean_text(fields.get('职业') or fields.get('职业定位')).split('；', 1)[0]
    identity = clean_text(fields.get('身份') or fields.get('当前身份'))
    return race[:120], profession[:120], identity[:120]


@lru_cache(maxsize=96)
def _profile(name: str, title: str, content: str, draft_json: str, tagline: str = '', narrative_notes: tuple = ()) -> dict:
    draft = json.loads(draft_json)
    source = _NON_READING.sub('\n', _FENCE.sub('\n', content))
    prose = _EJS.sub('\n', source)
    sections = reading_view(title, source)['sections']
    race, profession, identity = _identity_fields(name, prose, sections, draft)
    panel, level, tier, cards, _, authored = _revision_inputs(source, {}, {}, draft)
    explicit_tier, explicit_level, _, _, authored_race = extract_life_tier_and_race(source)
    skills, snippets, tags = {}, [battle_style(authored), profession, identity], []
    snippets.extend(match[0].strip() for match in _TACTICAL_FIELD.finditer(prose))
    snippets.extend(section['text'] for section in sections
                    if not section.get('conditional') and _TACTICAL_SECTION.search(section['heading']))
    for kind, card, scopeable in cards:
        if not scopeable:
            continue
        card_tags = _tags(card).splitlines()
        snippets.extend((card['name'], clean_text(card.get('description')), *card_tags))
        for effect, value in _effects(card).items():
            snippets.extend((effect, value))
        if kind == 'skill':
            tags.extend(part for tag in card_tags for part in (re.findall(r'\[([^\[\]]+)\]', tag) or [tag.strip()]))
            skills[card['name']] = {'name': card['name'], 'tags': card_tags}
    combined = '\n'.join(filter(None, snippets))
    narrative = '\n'.join([tagline, identity, *narrative_notes, *(
        section['text'] for section in sections
        if not section.get('conditional') and _WRITING_SECTION.search(section['heading'])
    )])
    themes = list(dict.fromkeys(tag for tag in tags if tag in _PROTOCOL_TAGS))
    prose_stripped = prose.strip()
    return {
        'race': race or clean_text(authored_race)[:120], 'profession': profession or identity,
        'lifeTier': tier or parse_life_tier(panel.get('lifeTier')) or explicit_tier, 'level': level or explicit_level,
        'styles': [], 'themes': themes, 'writingThemes': [],
        'skills': list(skills.values()),
        'hasTextProse': bool(prose_stripped),
        'hasStaticSkills': bool(skills),
        'hasEjsScript': '<%' in content,
        '_proseLen': len(prose_stripped),
        '_proseDigest': sha256_text(prose_stripped + '\n' + narrative)[:16],
        '_evidence': '\n'.join(_key(line) for line in (combined + '\n' + narrative).splitlines()),
    }


def _profile_state(row: dict) -> str:
    """基于条目实际正文、动态脚本与静态技能卡状态，诚实标注档案完整度。"""
    has_prose = bool(row.get('hasTextProse'))
    has_skills = bool(row.get('hasStaticSkills'))
    has_ejs = bool(row.get('hasEjsScript'))
    prose_len = int(row.get('_proseLen') or 0)
    race = row.get('race') or ''
    profession = row.get('profession') or ''
    if not has_prose and not has_skills and not race and not profession:
        if row.get('sourceRef') or has_ejs:
            return 'portrait_only'
        return 'minimal_draft'
    if not row.get('sourceRef') and prose_len < 120 and not race and not has_skills:
        return 'minimal_draft'
    if has_prose and has_ejs and not has_skills:
        return 'dynamic_build'
    return 'complete'


def _related(first: str, second: str) -> bool:
    return first == second or (min(len(first), len(second)) >= 2 and (first in second or second in first))


def _keyword_match(word: str, labels: dict[str, str], evidence: str) -> str | None:
    key = _key(word)
    if not key:
        return None
    if key in labels:
        return labels[key]
    return word if len(key) >= 2 and key in evidence else None


def _suggestion(race_matches: str, tier_matches: bool, matched_keywords: list[str], writing: list[str]) -> str:
    if matched_keywords:
        shared = matched_keywords[0]
        if shared in writing:
            return f'如果保留「{shared}」，可以换一个人物动机、关系冲突或故事结局。'
        return f'如果保留「{shared}」，可以换一种触发时机、作用对象或反制方式。'
    if race_matches and tier_matches:
        return '可以保留种族和层级，从职业职责或战斗取舍拉开距离。'
    if race_matches:
        return '可以从这一种族的另一种生存环境、职业或战斗职责切入。'
    return '可以在这一层级尝试不同的职业职责或主要战斗手段。'


def read_preference_pool(path) -> tuple[bool, list[dict]]:
    try:
        stored = json.loads(filesystem_path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return True, []
    except (UnicodeError, ValueError) as exc:
        raise ValueError('长期创作偏好文件无法读取。') from exc
    pool_enabled, rows = (stored.get('poolEnabled', True), stored.get('items')) if isinstance(stored, dict) else (True, stored)
    pool_enabled = _enabled(pool_enabled)
    if not isinstance(rows, list):
        raise ValueError('长期创作偏好文件格式有误。')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not {'id', 'title', 'content'} <= row.keys() <= {'id', 'title', 'content', 'enabled'}:
            raise ValueError('长期创作偏好文件格式有误。')
        key = _id(row['id'], '偏好')
        if key in seen:
            raise ValueError('长期创作偏好有重复标识。')
        seen.add(key)
        exact_text(row['title'], '偏好名称', 120)
        exact_text(row['content'], '偏好内容', 4000)
        row['enabled'] = _enabled(row.get('enabled', True))
    return pool_enabled, rows

_FINALIZED_DOSSIER_STATUSES = {'archived', 'finalized', 'published', 'done'}


def _is_finalized_dossier(dossier: dict) -> bool:
    if not isinstance(dossier, dict):
        return False
    if dossier.get('include_in_collection') is True:
        return True
    if str(dossier.get('status') or '').strip().lower() in _FINALIZED_DOSSIER_STATUSES:
        return True
    branches = dossier.get('branches')
    if isinstance(branches, dict):
        main_branch = branches.get('main')
        if isinstance(main_branch, dict):
            if main_branch.get('include_in_collection') is True:
                return True
            if str(main_branch.get('status') or '').strip().lower() in _FINALIZED_DOSSIER_STATUSES:
                return True
    return False


class MemoryLibrary:
    def __init__(self, service):
        self.service = service
        self.preference_path = service.dossiers.dossiers_dir.parent / 'wo30_preferences.json'

    def _rules(self) -> tuple[tuple[int, str, int, int], ...]:
        paths = get_source_paths(getattr(self.service.dossiers, 'protocol_config', None))
        try:
            _, _, _, entry = worldbook_entry('official_worldbook:uid:62', source_paths=paths)
        except (OSError, ValueError):
            return ()
        return _tier_rows(entry.get('content') or '')

    def _characters(self, rules: tuple[tuple[int, str, int, int], ...]) -> list[dict]:
        service = self.service
        paths = get_source_paths(getattr(service.dossiers, 'protocol_config', None))
        if service.source_dlc_path is not None:
            paths['primary_dlc'] = service.source_dlc_path
        baseline = {'tier_levels': {tier: (lo, hi) for tier, _, lo, hi in rules}}
        config, books = service.character_books()
        relations = {}
        if service.source_dlc_path is None:
            chat_path = paths.get('primary_chat')
            if chat_path is not None:
                try:
                    relations, _, _ = primary_chat_identity(chat_path)
                except (OSError, ValueError):
                    relations = {}
        installed = installed_character_shortcuts(config, books, include_build=True,
                                                  save_relations=relations,
                                                  tier_for_level=lambda level: _panel_tier(level, baseline))
        foreign_refs = {row['sourceRef'] for row in installed if row['ownership'] != 'original'}
        result = []
        for row in installed:
            if row['ownership'] != 'original':
                continue
            name, ref = row['name'], row['sourceRef']
            try:
                _, _, _, entry = worldbook_entry(ref, source_paths=paths)
            except (OSError, ValueError):
                continue
            data = _profile(name, entry.get('comment') or name, entry.get('content') or '', '{}')
            result.append({**data, 'name': name, 'sourceRef': ref, 'dossierId': None,
                           '_dossierUpdatedAt': '', '_isMotifEligible': True,
                           'lifeTier': data['lifeTier'] or row.get('lifeTier'), 'level': data['level'] or row.get('panelLevel'),
                           'url': _local_url(view_url(port=service.port, sourceRef=ref, panelFrom='entry'))})

        refs = {row['sourceRef']: row for row in result}
        for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
            name, dossier_id = clean_text(dossier.get('name')), dossier['dossier_id']
            if not name or _catalog_kind(dossier) != 'character':
                continue
            binding = (dossier.get('tavern_binding') or {}).get('ref')
            origin_ref = dossier.get('origin_source_ref')
            if binding in foreign_refs or (not binding and origin_ref in foreign_refs):
                continue
            original = refs.get(binding)
            content, draft = _combat_fields(dossier)
            draft_narrative = []
            if isinstance(draft, dict):
                profile_obj = draft.get('viewerProfile') if isinstance(draft.get('viewerProfile'), dict) else {}
                for val in (
                    draft.get('backgroundInfo'),
                    draft.get('personality'),
                    draft.get('mainContent'),
                    draft.get('foldedContent'),
                    profile_obj.get('entranceQuote'),
                ):
                    cleaned = clean_text(val)
                    if cleaned and cleaned not in content:
                        draft_narrative.append(cleaned)
            data = _profile(name, name, content, json.dumps(draft, ensure_ascii=False),
                            clean_text(dossier.get('tagline')), tuple(draft_narrative))
            dossier_updated_at = str(dossier.get('updated_at') or '')
            finalized = _is_finalized_dossier(dossier)
            data = {**data, 'name': name, 'sourceRef': None, 'dossierId': dossier_id,
                    '_dossierUpdatedAt': dossier_updated_at, '_isMotifEligible': finalized,
                    'url': _local_url(view_url(dossier_id, port=service.port))}
            if original is not None and original['dossierId'] is None:
                original.update(dossierId=dossier_id, dossierUrl=data['url'], _dossierUpdatedAt=dossier_updated_at)
                for field in ('lifeTier', 'level', 'race', 'profession'):
                    original[field] = original[field] or data[field]
                for field in ('styles', 'themes', 'writingThemes'):
                    original[field] = list(dict.fromkeys([*original[field], *data[field]]))
                names = {card['name'] for card in original['skills']}
                original['skills'] = original['skills'] + [card for card in data['skills'] if card['name'] not in names]
                original['hasTextProse'] = original['hasTextProse'] or data['hasTextProse']
                original['hasStaticSkills'] = bool(original['skills'])
                original['hasEjsScript'] = original['hasEjsScript'] or data['hasEjsScript']
                original['_proseLen'] = max(original['_proseLen'], data['_proseLen'])
                original['_proseDigest'] = sha256_text(original['_proseDigest'] + '\n' + data['_proseDigest'])[:16]
                original['_evidence'] += ' ' + data['_evidence']
            else:
                result.append(data)
        for row in result:
            row['lifeTier'] = row['lifeTier'] or _panel_tier(row['level'], baseline)
            row['hasStaticSkills'] = bool(row['skills'])
            row['profileState'] = _profile_state(row)
        return result

    def _motif_state(self):
        path = filesystem_path(self.preference_path.with_name('wo36_motifs.json'))
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'motifs': [], 'characterMotifs': {}}
        if not isinstance(data, dict):
            return {'motifs': [], 'characterMotifs': {}}
        data.setdefault('motifs', [])
        data.setdefault('characterMotifs', {})
        return data

    @staticmethod
    def _refs(row):
        return [key for key in (row['sourceRef'], row['dossierId']) if key]

    def _tagged_characters(self, rules, state):
        rows = self._characters(rules)
        for row in rows:
            row['writingThemes'] = list(dict.fromkeys(name for key in self._refs(row)
                                                      for name in state['characterMotifs'].get(key, [])))
        return rows

    def _motif_freshness(self, rows: list[dict], state: dict) -> dict:
        raw_updated = state.get('updatedAt')
        last_updated_at = raw_updated.strip() if isinstance(raw_updated, str) and raw_updated.strip() else ''
        if not last_updated_at:
            candidates = [
                m['updatedAt'].strip()
                for m in (state.get('motifs') or [])
                if isinstance(m, dict) and isinstance(m.get('updatedAt'), str) and m['updatedAt'].strip()
            ]
            if candidates:
                last_updated_at = max(
                    candidates,
                    key=lambda ts: (_parse_iso_dt(ts) or datetime.min.replace(tzinfo=timezone.utc), ts),
                )
        last_dt = _parse_iso_dt(last_updated_at)
        digests = state.get('characterDigests') if isinstance(state.get('characterDigests'), dict) else {}

        untagged: list[dict] = []
        changed: list[dict] = []
        tagged_count = 0
        prose_count = 0
        skipped_portrait_only = 0
        skipped_drafts = 0

        for row in rows:
            if not row.get('_isMotifEligible', True):
                skipped_drafts += 1
                continue
            if row.get('profileState') == 'portrait_only':
                skipped_portrait_only += 1
                continue
            prose_count += 1
            refs = self._refs(row)
            primary_ref = refs[0] if refs else ''
            if not row.get('writingThemes'):
                untagged.append({'name': row['name'], 'ref': primary_ref})
                continue
            tagged_count += 1
            recorded_digest = next((digests[key] for key in refs if isinstance(digests.get(key), str) and digests[key]), None)
            if recorded_digest is not None:
                if row.get('_proseDigest') != recorded_digest:
                    changed.append({'name': row['name'], 'ref': primary_ref, 'reason': '正文设定已更新'})
            elif row.get('dossierId') and last_dt is not None:
                dossier_dt = _parse_iso_dt(row.get('_dossierUpdatedAt'))
                if dossier_dt is not None and dossier_dt > last_dt:
                    changed.append({'name': row['name'], 'ref': primary_ref, 'reason': '本地档案在最近一次归纳后已更新'})

        return {
            'lastUpdatedAt': last_updated_at,
            'isStale': bool(untagged or changed),
            'untaggedCharacters': untagged,
            'changedCharacters': changed,
            'taggedCount': tagged_count,
            'proseCharacterCount': prose_count,
            'skippedPortraitOnlyCount': skipped_portrait_only,
            'skippedDraftCount': skipped_drafts,
        }

    def dispatch(self, action, args, *, created_by):
        if action == 'oc_library':
            return self.matrix()
        if action == 'oc_compare':
            return self.compare(args)
        path = assert_writable_path(self.preference_path.with_name('wo36_motifs.json'))
        if action == 'tag_character_motifs':
            ref = args.get('characterRef')
            row = next((r for r in self._characters(self._rules()) if ref in self._refs(r)), None)
            if row is None:
                raise ValueError('请选择已收录的原创角色。')
        with _dossier_write_lock(path.parent):
            state = self._motif_state()
            motifs, mapping = state['motifs'], state['characterMotifs']
            now_iso = datetime.now(timezone.utc).isoformat()
            if action == 'tag_character_motifs':
                mode, names = args.get('mode', 'replace'), args.get('motifs')
                known = {m['name'] for m in motifs}
                if mode not in ('replace', 'add') or not isinstance(names, list) or any(
                        not isinstance(n, str) or n not in known for n in names):
                    raise ValueError('请选择已有的写作母题，以及追加或替换标签。')
                refs = self._refs(row)
                previous = [n for key in refs for n in mapping.pop(key, [])]
                names = list(dict.fromkeys((previous if mode == 'add' else []) + names))
                digests = state.setdefault('characterDigests', {})
                if not isinstance(digests, dict):
                    digests = {}
                    state['characterDigests'] = digests
                for old_ref in refs:
                    digests.pop(old_ref, None)
                if names:
                    mapping[ref] = names
                    if row.get('_proseDigest'):
                        digests[ref] = row['_proseDigest']
            elif action in ('upsert_motif', 'delete_motif'):
                key = args.get('motifId')
                motif = next((m for m in motifs if m['id'] == key), None)
                if (key or action == 'delete_motif') and motif is None:
                    raise ValueError('找不到这个写作母题。')
                old = motif['name'] if motif else None
                if action == 'delete_motif':
                    motifs.remove(motif)
                    name = None
                else:
                    name = exact_text(args.get('name'), '母题名称', 120).strip()
                    if not name or any(m['name'] == name and m is not motif for m in motifs):
                        raise ValueError('母题名称须填写且不能重复。')
                    description = args.get('description', motif['description'] if motif else '')
                    if not isinstance(description, str) or len(description) > 4000:
                        raise ValueError('母题说明须为 4000 字以内的文本。')
                    if motif is None:
                        motif = {'id': 'motif_' + uuid4().hex, 'createdBy': created_by}
                        motifs.append(motif)
                    motif.update(name=name, description=description.strip(), updatedAt=now_iso)
                if old and old != name:
                    digests = state.get('characterDigests') if isinstance(state.get('characterDigests'), dict) else None
                    for char_ref, names in list(mapping.items()):
                        changed = [name if n == old else n for n in names if n != old or name]
                        if changed:
                            mapping[char_ref] = changed
                        else:
                            del mapping[char_ref]
                            if digests is not None:
                                digests.pop(char_ref, None)
            else:
                raise ValueError('没有这项灵感库操作。')
            state['updatedAt'] = now_iso
            _atomic_write(path, (json.dumps(state, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        return state

    def matrix(self) -> dict:
        rules = self._rules()
        labels = {tier: label for tier, label, _, _ in rules}
        state = self._motif_state()
        rows = self._tagged_characters(rules, state)
        motif_freshness = self._motif_freshness(rows, state)
        tiers = Counter(row['lifeTier'] for row in rows)
        levels = Counter(row['level'] for row in rows if row['level'] is not None)
        tier_levels: dict[int, Counter] = defaultdict(Counter)
        tier_unleveled: Counter = Counter()
        for row in rows:
            tier = row.get('lifeTier')
            if tier in range(1, 8):
                if row.get('level') is not None:
                    tier_levels[tier][row['level']] += 1
                else:
                    tier_unleveled[tier] += 1
        themes = Counter(theme for row in rows for theme in row['themes'])
        static_skill_count = sum(1 for row in rows if row.get('hasStaticSkills') and row.get('themes'))
        return {**state,
                'motifFreshness': motif_freshness,
                'staticSkillCharacterCount': static_skill_count,
                'characters': [{key: value for key, value in row.items() if not key.startswith('_')} for row in rows],
                'tierDistribution': [
                    {
                        'tier': tier,
                        'label': labels.get(tier, _tier_label(tier)),
                        'count': tiers[tier],
                        'levels': [{'level': level, 'count': count} for level, count in sorted(tier_levels[tier].items())],
                        'unleveledCount': tier_unleveled[tier],
                    }
                    for tier in range(1, 8)
                ],
                'levelDistribution': [{'level': level, 'count': count} for level, count in sorted(levels.items())],
                'themes': [{'name': theme, 'count': count} for theme, count in sorted(themes.items(), key=lambda pair: (-pair[1], pair[0]))]}

    def compare(self, query: dict) -> dict:
        concept = query.get('concept', '')
        if not isinstance(concept, str) or len(concept) > 500:
            raise ValueError('一句话角色构思须为 500 字以内的文本。')
        race = query.get('race', '')
        if not isinstance(race, str) or len(race) > 120:
            raise ValueError('种族须为 120 字以内的文本。')
        value = query.get('lifeTier')
        tier = parse_life_tier(value)
        if tier is None and isinstance(value, str) and (short := _SHORT_TIER.fullmatch(value.strip())):
            tier = parse_life_tier(short[1])
        if tier is None and value not in (None, ''):
            raise ValueError('请选择第 1 至第 7 层级。')
        state = self._motif_state()
        keywords = query.get('keywords', '')
        if isinstance(keywords, str):
            if len(keywords) > 500:
                raise ValueError('关键词总长须在 500 字以内。')
            # 用户自建母题的名称本身可以含空格或顿号，先保留整词再拆分普通关键词。
            named = []
            for name in sorted((m['name'] for m in state['motifs']), key=len, reverse=True):
                if name in keywords:
                    named.append(name)
                    keywords = keywords.replace(name, ' ')
            keywords = named + _KEYWORD_SEPARATORS.split(keywords)
        if (not isinstance(keywords, list) or any(not isinstance(word, str) for word in keywords)
                or sum(map(len, keywords)) > 500):
            raise ValueError('关键词总长须在 500 字以内。')
        words = {_key(word): word.strip() for word in keywords if _key(word)}
        race_key = _key(race)
        concept_key = _key(concept)
        if not (race_key or tier or words or concept_key):
            return {'matches': []}

        matches = []
        rows = self._tagged_characters(self._rules(), state)
        for row in rows:
            for label in [*row['styles'], *row['themes'], *row['writingThemes'], row['profession'],
                          *(skill['name'] for skill in row['skills'])]:
                key = _key(label)
                if len(key) >= 2 and key in concept_key:
                    words.setdefault(key, label)
        for row in rows:
            values = [*row['styles'], *row['themes'], *row['writingThemes'], row['profession']]
            values.extend(value for skill in row['skills'] for value in (skill['name'], *skill['tags']))
            labels = {_key(value): value for value in values if value}
            matched = [label for word in words.values() if (label := _keyword_match(word, labels, row['_evidence']))]
            overlap = list(dict.fromkeys(matched))
            candidate_race = _key(row['race'])
            race_match = row['race'] if race_key and candidate_race and _related(race_key, candidate_race) else ''
            if not race_key and candidate_race and candidate_race in concept_key:
                race_match = row['race']
            same_tier = tier is not None and tier == row['lifeTier']
            score = (25 if race_match and race_key == candidate_race else 19 if race_match else 0) + (20 if same_tier else 0)
            if words:
                score += round(55 * len(matched) / len(words))
            if score:
                dimensions = {}
                if race_match:
                    dimensions['种族'] = [race_match]
                if same_tier:
                    dimensions['层级'] = [_tier_label(tier)]
                for label in overlap:
                    dimension = '母题' if label in row['writingThemes'] else '机制'
                    dimensions.setdefault(dimension, []).append(label)
                highlights = ([race_match] if race_match else []) + ([_tier_label(tier)] if same_tier else []) + overlap
                matches.append({'name': row['name'], 'url': row['url'], 'sourceRef': row['sourceRef'], 'dossierId': row['dossierId'],
                                'score': score, 'dimensions': dimensions, 'highlights': highlights,
                                'suggestion': _suggestion(race_match, same_tier, overlap, row['writingThemes'])})
        matches.sort(key=lambda row: (-row['score'], -len(row['highlights']), row['name']))
        return {'matches': matches[:5]}

    def _write_preferences(self, path, pool_enabled: bool, rows: list[dict]) -> None:
        payload = {'poolEnabled': pool_enabled, 'items': rows}
        _atomic_write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))

    @staticmethod
    def _active_text(pool_enabled: bool, rows: list[dict], overrides=None) -> str:
        if not pool_enabled or not rows:
            return ''
        overrides = overrides or {}
        lines = []
        for row in rows:
            title = _compact(row["title"], 120)
            if row["id"] in overrides:
                reason = _compact(overrides[row["id"]], 4000)
                lines.append(f'- 本项目豁免：{title}' + (f'（{reason}）' if reason else ''))
            else:
                lines.append(f'- {title}：{_compact(row["content"], 4000)}')
        return '\n'.join(['【个人长期偏好与避雷池 · 优先于系统内置通用准则，仅次于单项目豁免】', *lines])

    def _preference_view(self, pool_enabled: bool, rows: list[dict]) -> dict:
        rules = {rule['id'] for rule in self.service.preferences.read()['global_custom']['rules']}
        rows = [{**row, 'promotedRuleId': row['id'] if row['id'] in rules else None} for row in rows]
        return {'poolEnabled': pool_enabled, 'preferences': rows, 'summary': self._active_text(pool_enabled, rows)}

    def preferences(self) -> dict:
        return self._preference_view(*read_preference_pool(self.preference_path))

    def context_summary(self, overrides=None) -> str:
        return self._active_text(*read_preference_pool(self.preference_path), overrides=overrides)

    def set_pool_enabled(self, enabled: bool) -> dict:
        enabled = _enabled(enabled)
        path = assert_writable_path(self.preference_path)
        with _dossier_write_lock(path.parent):
            _, rows = read_preference_pool(self.preference_path)
            self._write_preferences(path, enabled, rows)
        return self._preference_view(enabled, rows)

    def update_preference(self, change: dict) -> dict:
        action = change.get('action')
        if action not in ('create', 'update', 'delete') or set(change) - {'action', 'id', 'title', 'content', 'enabled'}:
            raise ValueError('请选择新增、编辑或删除长期创作偏好。')
        path = assert_writable_path(self.preference_path)
        with _dossier_write_lock(path.parent):
            pool_enabled, rows = read_preference_pool(self.preference_path)
            if action == 'create':
                row = {'id': f'pref_{uuid4().hex}', 'enabled': True}
                rows.append(row)
            else:
                key = _id(change.get('id'), '偏好')
                row = next((item for item in rows if item['id'] == key), None)
                if row is None:
                    raise FileNotFoundError('找不到这条长期创作偏好。')
            if action == 'delete':
                rows.remove(row)
            else:
                for field, label, limit in [('title', '偏好名称', 120), ('content', '偏好内容', 4000)]:
                    row[field] = exact_text(change.get(field, row.get(field)), label, limit).strip()
                row['enabled'] = _enabled(change.get('enabled', row['enabled']))
            self._write_preferences(path, pool_enabled, rows)
        return self._preference_view(pool_enabled, rows)


def list_preference_inbox(service) -> dict:
    return MemoryLibrary(service).preferences()


def set_preference_pool_enabled(service, enabled: bool) -> dict:
    return MemoryLibrary(service).set_pool_enabled(enabled)


def upsert_preference_inbox(service, change: dict) -> dict:
    return MemoryLibrary(service).update_preference({**change, 'action': 'update' if change.get('id') else 'create'})


def delete_preference_inbox(service, preference_id: str) -> dict:
    return MemoryLibrary(service).update_preference({'id': preference_id, 'action': 'delete'})


def promote_preference_to_rule(service, preference_id: str, expected_revision: str | None = None) -> dict:
    library = MemoryLibrary(service)
    key = _id(preference_id, '偏好')
    with _dossier_write_lock(assert_writable_path(library.preference_path).parent):
        pool_enabled, rows = read_preference_pool(library.preference_path)
        row = next((item for item in rows if item['id'] == key), None)
        if row is None:
            raise FileNotFoundError('找不到这条长期创作偏好。')
        formal = service.preferences.append_inbox_rule(dict(row), expected_revision)
        return {**library._preference_view(pool_enabled, rows), 'ruleId': key, 'formal': formal}
