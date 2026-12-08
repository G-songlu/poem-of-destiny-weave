"""Read-only retrieval from the local archive and current Tavern saves."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote

from src.core.live_tavern_history import LIVE_SOURCE_ID, configured_chat_dir, read_live_chats


DEFAULT_HISTORY_DIR = Path(__file__).resolve().parents[2] / "data" / "history_archive"
HISTORY_SOURCES = ("tavern_discussion", "tavern_story", "oc_design")
OC_PROJECT = os.environ.get("MINGDING_OC_PROJECT_ID", "").strip()
_LOCAL_TZ = timezone(timedelta(hours=8))
_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)
_PAGE_SIZE = 3200
_USER_ROLES = {"player", "userMessage", "user"}
_ASSISTANT_ROLES = {"tavern", "agentMessage", "assistant"}
_HIDDEN = re.compile(r"<!--.*?-->|<(style|script|inner_voice)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_GAME = re.compile(r"<gametxt\b[^>]*>(.*?)</gametxt\s*>", re.I | re.S)
_SCENE = re.compile(r"<tp\b[^>]*>.*?</tp\s*>", re.I | re.S)
_RECORDER = re.compile(r"<recorder_body\b[^>]*>(.*?)</recorder_body\s*>", re.I | re.S)
_DISCUSSION = re.compile(r"<discussion_record\b[^>]*>.*?</discussion_record\s*>", re.I | re.S)
_OOC_SECTION = re.compile(r"^[ \t]*【场外[^】\n]*】.*?(?=^[ \t]*【[^】\n]*】|\Z)", re.M | re.S)
_OOC_START = re.compile(r"(?:本轮|当前回合)[^。\n]{0,40}(?:[为是]场外|[不未]推进剧情)")
_DECISION_ASIDE = re.compile(r"^\s*\{([^\n{}]+)\}")
_OOC_ASIDE = re.compile(r"^(?:OOC\b|(?:本轮|当前回合).{0,25}(?:讨论|场外)|(?:采纳|批准|拒绝|暂缓|延期))", re.I)
_LIVE_APPENDIX = re.compile(r"<(?:recorder_after_format|updatevariable|jsonpatch|analysis|thinking|tool_call)\b", re.I)
_LIVE_TAG = re.compile(r"</?[a-z_][\w-]*(?:\s|/?>)", re.I)
_LIVE_CODE_EXAMPLES = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*(?P=fence)[ \t]*\r?$|\Z)|`[^`\n]+`",
                                 re.M | re.S)
_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")
_SEARCH_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_QUERY_PREFIX = re.compile(r"^(?:请问|接着|继续|回顾|查找|查一下|看一下)+")
_QUERY_SUFFIX = re.compile(r"(?:上次|当时)?(?:定了什么|讨论了什么|说了什么|怎么定的|该怎么做|还要等什么)$")
_RECALL_TOPIC = re.compile(
    r"^\s*(?:请(?:问)?[，,\s]*)?(?:(?:回到|回顾|接着|回想)\s*)?(?:我们)?"
    r"(?:上次|之前|此前|当时)\s*(?:我们)?\s*"
    r"(?:谈到|谈起|聊到|聊起|讨论|说到|提到|谈|聊)\s*"
    r"(?P<topic>[^，。！？,!?\n]+?)(?:的时候|那会儿|时)(?=$|[，。；！？,;!?\s])"
)
_CONDITION_QUESTION = re.compile(r"等(?:到)?什么|(?:什么|哪些)(?:条件|前提)|(?:条件|前提)(?:是什么|有哪些)")


def _message_time(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(value)):
            return datetime.fromtimestamp(float(value), timezone.utc)
        parsed = datetime.fromisoformat(str(value))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def _cutoff(value: str | None) -> datetime | None:
    if value is None:
        return None
    value = value.strip()
    try:
        if _DATE_ONLY.fullmatch(value):
            return datetime.combine(date.fromisoformat(value), time.max, _LOCAL_TZ).astimezone(timezone.utc)
        parsed = datetime.fromisoformat(value)
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=_LOCAL_TZ)).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("历史时间请用 YYYY-MM-DD 或 ISO 8601 日期时间。") from exc


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


@dataclass(frozen=True)
class _Message:
    locator: str
    role: str
    at: datetime | None
    visible_at: datetime | None
    body: str
    parent: str = ""
    turn: str = ""
    truncated: bool = False

    def visible(self, ceiling: datetime | None) -> bool:
        return ceiling is None or (self.visible_at is not None and self.visible_at <= ceiling)


@dataclass(frozen=True)
class _Source:
    id: str
    kind: str
    title: str
    origin: str
    sha256: str
    live: bool = False
    incomplete_tail: bool = False

    def payload(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "origin": self.origin, "sha256": self.sha256,
                **({"live": True, "incompleteTail": self.incomplete_tail} if self.live else {})}


@dataclass(frozen=True)
class _Conversation:
    source: _Source
    messages: dict[str, _Message]
    group: tuple
    latest: datetime
    live_identity: str = ""


@dataclass(frozen=True)
class _Projection:
    category: str
    text: str
    unclassified: bool = False


@dataclass(frozen=True)
class _View:
    conversation: _Conversation
    ceiling: datetime | None
    earlier: _Conversation | None = None
    suffix_only: bool = False

    def visible(self, message: _Message) -> bool:
        if not message.visible(self.ceiling):
            return False
        if not self.earlier:
            return True
        previous = self.earlier.messages.get(message.locator)
        if previous:
            return previous == message and previous.visible(self.ceiling)
        return message.visible_at is not None and message.visible_at > self.earlier.latest

    def candidates(self):
        for message in self.conversation.messages.values():
            if self.suffix_only and message.locator in self.earlier.messages:
                continue
            if self.visible(message):
                yield message


def _tavern_message(locator: str, row: dict) -> _Message:
    role = "system" if row.get("is_system") else "player" if row.get("is_user") else "tavern"
    swipe_id, swipes = row.get("swipe_id"), row.get("swipe_info") or []
    swipe = swipes[swipe_id] if isinstance(swipe_id, int) and 0 <= swipe_id < len(swipes) else {}
    at = _message_time(row.get("send_date"))
    timestamps = (at, _message_time(row.get("gen_finished")), _message_time(row.get("edited_at")),
                  _message_time(swipe.get("send_date")), _message_time(swipe.get("gen_finished")))
    return _Message(locator, role, at, max(filter(None, timestamps), default=None), row["mes"])


def _stringify(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _cloud_messages(doc: dict):
    for page in reversed(doc["pages"]):
        for turn in reversed(page["turns"]):
            start = _message_time(turn.get("startedAt"))
            for item in turn["items"]:
                role = item["type"]
                if role == "userMessage":
                    body = "\n".join(_stringify(part.get("text", part)) for part in item["content"])
                    visible = start
                elif role == "agentMessage":
                    body = _stringify(item.get("text", ""))
                    visible = _message_time(turn.get("completedAt"))
                else:
                    continue
                yield _Message(item["id"], role, start, visible, body, turn=turn["id"])


def _oc_messages(source: _Source, doc: dict, known_oc: frozenset[str], selected_project: bool):
    if source.kind == "cloud":
        yield from _cloud_messages(doc)
    elif source.kind in ("browser", "agy"):
        if source.kind == "agy" and doc.get("format") != "agy-selected-oc-v1":
            return
        for turn in doc["turns"]:
            for index, row in enumerate(turn["messages"]):
                at = _message_time(row.get("time"))
                locator = row.get("locator") or f'{turn["turn"]}/{index}'
                visible = _message_time(row.get("visibleBy", row.get("time")))
                yield _Message(locator, row["role"], at, visible, row["text"],
                               turn=str(turn["turn"]), truncated=bool(row.get("truncated")))
    else:
        project = doc.get("gizmo_id") or doc.get("project_id")
        conversation_id = doc.get("conversation_id") or doc.get("id")
        if not selected_project and not (OC_PROJECT and project == OC_PROJECT) and (project or conversation_id not in known_oc):
            return
        for locator, node in doc["mapping"].items():
            row = node.get("message") or {}
            role = row.get("author", {}).get("role", "")
            content = row.get("content", {})
            body = "\n".join(map(_stringify, content.get("parts", []))) if role in _USER_ROLES | _ASSISTANT_ROLES else ""
            at = _message_time(row.get("create_time"))
            visible = max(filter(None, (at, _message_time(row.get("update_time")))), default=None)
            yield _Message(locator, role, at, visible, body, parent=node.get("parent") or "")


@lru_cache(maxsize=24)
def _read_conversation(source: _Source, path: Path, mtime_ns: int, size: int,
                       known_oc: frozenset[str], selected_project: bool) -> _Conversation:
    checksum = hashlib.sha256()
    integrity = ""
    with path.open("rb") as stream:
        if source.kind == "tavern":
            rows = []
            for index, line in enumerate(stream, 1):
                checksum.update(line)
                if not line.strip():
                    continue
                row = json.loads(line)
                if "mes" in row:
                    rows.append(_tavern_message(f"L{index}", row))
                elif index == 1:
                    integrity = row.get("chat_metadata", {}).get("integrity", "")
        else:
            data = stream.read()
            checksum.update(data)
            rows = list(_oc_messages(source, json.loads(data), known_oc, selected_project))
    if checksum.hexdigest() != source.sha256:
        raise ValueError(f"历史原件校验失败（{source.id}）。")
    group = (source.kind, source.id)
    if source.kind == "tavern":
        opening = next(((row.at, row.body) for row in rows if row.role == "player" and row.at), None)
        if opening:
            group = ("tavern", integrity, opening)
    return _Conversation(source, {row.locator: row for row in rows}, group,
                         max((row.visible_at for row in rows if row.visible_at), default=_EARLIEST))


def _snapshot_order(conversation: _Conversation) -> tuple:
    return conversation.latest, len(conversation.messages), conversation.source.id


def _snapshot(group: list[_Conversation], ceiling: datetime | None) -> _Conversation:
    if ceiling is None:
        return max(group, key=_snapshot_order)
    original = [item for item in group if _EARLIEST < item.latest <= ceiling]
    return max(original, key=_snapshot_order) if original else min(group, key=_snapshot_order)


def _json_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _projection(conversation: _Conversation, message: _Message, indexed: bool) -> _Projection | None:
    body = message.body
    if conversation.source.kind != "tavern":
        return _Projection("oc_design", body) if body and message.role in _USER_ROLES | _ASSISTANT_ROLES else None
    live = conversation.source.live
    if live:
        body = _HIDDEN.sub("", body)
        if message.role == "tavern":
            body = _LIVE_APPENDIX.split(body, maxsplit=1)[0]
    if message.role == "player":
        named_discussion = _DISCUSSION.search(body) or _OOC_SECTION.search(body)
        if named_discussion:
            return _Projection("tavern_discussion", named_discussion[0].strip())
        aside = _DECISION_ASIDE.match(body)
        if indexed or (aside and _OOC_ASIDE.match(aside[1].lstrip())):
            return _Projection("tavern_discussion", aside[0].strip() if aside else body)
    elif message.role == "tavern":
        visible = _LIVE_CODE_EXAMPLES.sub("", body) if live else _HIDDEN.sub("", body)
        if live and (explicit := _DISCUSSION.search(visible) or _OOC_SECTION.search(visible)):
            return _Projection("tavern_discussion", explicit[0].strip())
        story = "\n\n".join(part.strip() for part in _GAME.findall(visible) if part.strip())
        out_of_character = _OOC_START.search(story[:300]) or (live and _OOC_START.search(visible[:300]))
        if story and not out_of_character:
            scene = _SCENE.search(visible)
            return _Projection("tavern_story", f"{scene[0]}\n\n{story}" if scene else story)
        discussion = _RECORDER.search(visible)
        if discussion and discussion[1].strip():
            return _Projection("tavern_discussion", discussion[1].strip())
        if live and story:
            return _Projection("tavern_discussion", story)
    if live and body.strip() and (message.role == "player" or (message.role == "tavern" and not _LIVE_TAG.search(body))):
        return _Projection("tavern_discussion", body.strip(), unclassified=True)
    return None


def _role_label(category: str, role: str) -> str:
    if category == "tavern_story":
        return "场内叙事"
    return "玩家发言" if role in _USER_ROLES else "助手发言"


def _ref_id(source_id: str, locator: str, category: str, ceiling: datetime | None) -> str:
    base = f"history:{source_id}:{category}:{quote(locator, safe='')}"
    return f"{base}@{_iso(ceiling)}" if ceiling else base


def _reference_locator(conversation: _Conversation, message: _Message) -> str:
    if not conversation.source.live:
        return message.locator
    identity = json.dumps([conversation.live_identity, message.locator, message.role, _iso(message.at),
                           _iso(message.visible_at), message.body], ensure_ascii=True)
    checksum = hashlib.sha256(identity.encode("ascii")).hexdigest()[:24]
    return f"{message.locator}~{checksum}"


def _summary(conversation: _Conversation, message: _Message, projected: _Projection, ceiling: datetime | None) -> dict:
    label = _role_label(projected.category, message.role)
    return {"refId": _ref_id(conversation.source.id, _reference_locator(conversation, message), projected.category, ceiling),
            "source": conversation.source.payload(), "locator": message.locator, "category": projected.category,
            "role": message.role, "evidenceRole": f"{label}（用途未标记）" if projected.unclassified else label,
            "at": _iso(message.at), "visibleAt": _iso(message.visible_at),
            **({"truncated": True} if message.truncated else {})}


def _message_key(conversation: _Conversation, message: _Message) -> tuple:
    return conversation.group, message.role, message.at, message.body


def _valid_record(record: dict, message: _Message | None) -> bool:
    return bool(message and record.get("quote") and record["quote"] in message.body
                and record.get("role") == message.role and _message_time(record.get("time")) == message.at)


class _Evidence:
    def __init__(self, root: Path, conversations: dict[str, _Conversation]):
        self.discussion = {(event["source"], event["player"])
                           for row in _json_lines(root / "酒馆讨论索引.jsonl") for event in row["occurrences"]}
        self.records = defaultdict(list)
        decisions = _json_lines(root / "决策证据.jsonl") + _json_lines(root / "决策明细.jsonl")
        for record in decisions:
            conversation = conversations.get(record["source"])
            if not conversation:
                continue
            message = conversation.messages.get(record["message"])
            if _valid_record(record, message):
                self.records[_message_key(conversation, message)].append(record)

    def project(self, conversation: _Conversation, message: _Message) -> _Projection | None:
        indexed = ((conversation.source.id, message.locator) in self.discussion
                   or _message_key(conversation, message) in self.records)
        return _projection(conversation, message, indexed)

    def decisions(self, view: _View, message: _Message) -> list[dict]:
        records = self.records.get(_message_key(view.conversation, message), ())
        verified = []
        refined = set()
        for record in records:
            item = {key: record[key] for key in ("id", "status", "scope", "meaning", "quote")}
            if "conditions" in record:
                item["conditions"] = record["conditions"]
            if "context" in record:
                context = self._link(record["context"], view)
                if not context:
                    continue
                item["context"] = context
            if "laterEvidence" in record:
                follow_ups = [self._link(link, view) for link in record["laterEvidence"]]
                if any(follow_ups):
                    item["laterEvidence"] = [link for link in follow_ups if link]
            if "supersededBy" in record and (replacement := self._link(record["supersededBy"], view)):
                item["supersededBy"] = replacement
            verified.append(item)
            if "refines" in record:
                refined.add(record["refines"])
        return [item for item in verified if item["id"] not in refined]

    def _link(self, link: dict, view: _View) -> dict | None:
        conversation = view.conversation
        message = conversation.messages.get(link["message"])
        if not message or not view.visible(message):
            return None
        projected = self.project(conversation, message)
        if projected and link["quote"] in projected.text:
            return {"refId": _ref_id(conversation.source.id, _reference_locator(conversation, message),
                                    projected.category, view.ceiling),
                    "locator": message.locator, "category": projected.category, "quote": link["quote"],
                    **({"appliesTo": link["appliesTo"]} if "appliesTo" in link else {})}
        return None


def _terms(query: str) -> list[str]:
    normalized = _QUERY_SUFFIX.sub("", _QUERY_PREFIX.sub("", query.strip(" ？?！!。")))
    return list(dict.fromkeys(_SEARCH_WORDS.findall(normalized.casefold())))


def _score(terms: list[str], text: str, decisions: list[dict], title: str) -> int:
    body = text.casefold()
    labels = " ".join(f'{record["scope"]} {record["meaning"]} {record["quote"]}' for record in decisions).casefold()
    exact = sum(8 * (term in body) + 12 * (term in labels) + 2 * (term in title) for term in terms)
    if exact:
        return exact + 3 * bool(decisions)
    fragments = {term[index:index + 3] for term in terms for index in range(len(term) - 2)}
    return sum(fragment in body or fragment in labels for fragment in fragments)


def _fragments(text: str, width: int) -> set[str]:
    return {token[index:index + width] for token in _SEARCH_WORDS.findall(text)
            for index in range(len(token) - width + 1)}


@dataclass(frozen=True)
class _ScopedRecall:
    topic: str
    topic_fragments: set[str]
    question_fragments: set[str]
    asks_conditions: bool

    @classmethod
    def from_query(cls, query: str) -> _ScopedRecall | None:
        match = _RECALL_TOPIC.match(query)
        if not match:
            return None
        topic = match["topic"].strip("《》「」『』“” \t").casefold()
        topic_fragments = _fragments(topic, 2)
        if not topic_fragments:
            return None
        question = query[match.end():].casefold()
        return cls(topic, topic_fragments, _fragments(question, 4) - _fragments(topic, 4),
                   bool(_CONDITION_QUESTION.search(question)))

    def score(self, body: str, decisions: list[dict]) -> int:
        score = 4 if self.topic in body.casefold() else 0
        for record in decisions:
            previous = record.get("context", {}).get("quote", "")
            original = f'{record["quote"]}\n{previous}'.casefold()
            if self.topic in original:
                evidence_score = 12
            # A paraphrase needs an independent clue in the question as well as the topic.
            elif (any(fragment in original for fragment in self.topic_fragments)
                  and any(fragment in original for fragment in self.question_fragments)):
                evidence_score = 8
            else:
                continue
            if self.asks_conditions and record.get("conditions"):
                evidence_score += 4
            score = max(score, evidence_score)
        return score


def _excerpt(text: str, terms: list[str], width: int = 250) -> str:
    match = re.search("|".join(map(re.escape, terms)), text, re.I) if terms else None
    start = max(0, match.start() - 64) if match else 0
    return text[start:start + width]


def _context_messages(conversation: _Conversation, message: _Message):
    if conversation.source.kind == "export":
        parent = message.parent
        seen = {message.locator}
        while parent in conversation.messages and parent not in seen:
            row = conversation.messages[parent]
            if row.body:
                yield "previous", row
                break
            seen.add(parent)
            parent = row.parent
    elif conversation.source.kind == "tavern":
        position = int(message.locator[1:])
        for relation, neighbor in (("previous", position - 1), ("next", position + 1)):
            if row := conversation.messages.get(f"L{neighbor}"):
                yield relation, row
    elif message.turn:
        for row in conversation.messages.values():
            if row.turn == message.turn and row.role != message.role:
                yield "same_turn", row


class HistorySearch:
    """Expose archived decisions and original lines from current Tavern saves."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root is not None else DEFAULT_HISTORY_DIR

    def _conversations(self) -> dict[str, _Conversation]:
        catalog = self.root / "catalog.sqlite"
        if not catalog.is_file():
            return {}
        with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            sources = [_Source(*row) for row in db.execute("""
                SELECT id, kind, title, origin, sha256 FROM sources
                WHERE kind IN ('cloud', 'browser', 'agy', 'tavern', 'export')
            """)]
            selected = {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='oc_imports'").fetchone():
                selected = dict(db.execute("SELECT source, project FROM oc_imports"))
        prefix = f"chatgpt:{OC_PROJECT}/"
        known_oc = frozenset(source.origin.removeprefix(prefix) for source in sources
                             if OC_PROJECT and source.kind == "cloud" and source.origin.startswith(prefix))
        conversations = {}
        raw = (self.root / "raw").resolve()
        for source in sources:
            if source.kind == "cloud" and (not OC_PROJECT or not source.origin.startswith(prefix)):
                continue
            if not re.fullmatch(r"[0-9a-f]{64}", source.sha256):
                continue
            path = (raw / source.sha256[:2] / source.sha256).resolve()
            if not path.is_relative_to(raw) or not path.is_file():
                continue
            stat = path.stat()
            imported = source.id in selected and (not OC_PROJECT or selected[source.id] == OC_PROJECT)
            parsed = _read_conversation(source, path, stat.st_mtime_ns, stat.st_size, known_oc, imported)
            if parsed.messages:
                conversations[source.id] = parsed
        return conversations

    def _live_conversations(self, source_id: str | None) -> dict[str, _Conversation]:
        # An explicitly separate archive never reads the configured live files.
        directory = configured_chat_dir() if self.root.resolve() == DEFAULT_HISTORY_DIR else None
        conversations = {}
        if directory is not None:
            for chat in read_live_chats(directory, source_id):
                if not chat.rows:
                    continue
                source = _Source(chat.id, "tavern", chat.path.name, str(chat.path), chat.sha256,
                                 live=True, incomplete_tail=chat.incomplete_tail)
                messages = {f"L{number}": _tavern_message(f"L{number}", row) for number, row in chat.rows}
                latest = max((row.visible_at for row in messages.values() if row.visible_at), default=_EARLIEST)
                conversations[chat.id] = _Conversation(source, messages, ("live", chat.id), latest, chat.identity)
        return conversations

    @staticmethod
    def _select(conversations: dict[str, _Conversation], ceiling: datetime | None,
                source_id: str | None, *, include_timed_suffix: bool = False) -> list[_View]:
        if source_id is not None and source_id not in conversations:
            raise ValueError("没有找到这个本地历史来源。")
        groups = defaultdict(list)
        for conversation in conversations.values():
            groups[conversation.group].append(conversation)
        if source_id is not None:
            selected = conversations[source_id]
            baseline = _snapshot(groups[selected.group], ceiling)
            earlier = baseline if ceiling and selected.latest > ceiling and baseline != selected else None
            return [_View(selected, ceiling, earlier)]
        views = []
        for group in groups.values():
            baseline = _snapshot(group, ceiling)
            views.append(_View(baseline, ceiling))
            # A precise time may fall between copies. Accept timely new lines from the
            # next copy without replacing any lines already present in the older one.
            if ceiling and include_timed_suffix and baseline.latest <= ceiling:
                successors = [item for item in group if item.latest > ceiling]
                if successors:
                    views.append(_View(min(successors, key=_snapshot_order), ceiling, baseline, suffix_only=True))
        return views

    def search(self, query: str, *, sources: list[str] | None = None, as_of: str | None = None,
               source_id: str | None = None, limit: int = 8) -> dict:
        terms = _terms(query)
        if not terms or len(query) > 200:
            raise ValueError("请提供 1–200 字的历史检索词。")
        categories = list(HISTORY_SOURCES) if sources is None else list(dict.fromkeys(sources))
        if not categories or any(category not in HISTORY_SOURCES for category in categories):
            raise ValueError("请选酒馆场外、酒馆场内或云端 OC 历史。")
        if not 1 <= limit <= 30:
            raise ValueError("历史结果数须在 1–30 条之间。")
        ceiling = _cutoff(as_of)
        live_source = source_id is not None and LIVE_SOURCE_ID.fullmatch(source_id) is not None
        if live_source and ceiling is not None:
            raise ValueError("现用存档只能读取当前保存的内容。回到过去请使用已留存的历史快照。")
        # This ranking uses the supplied save and cutoff, never one guessed from the request.
        recall = (_ScopedRecall.from_query(query)
                  if source_id and ceiling and categories == ["tavern_discussion"] else None)
        conversations = {} if live_source else self._conversations()
        live = {}
        if ceiling is None and (live_source or (source_id is None and set(categories) & {"tavern_discussion", "tavern_story"})):
            live = self._live_conversations(source_id)
            conversations.update(live)
        evidence = _Evidence(self.root, conversations)
        matches = []
        visible_sources = set()
        precise = as_of is not None and not _DATE_ONLY.fullmatch(as_of.strip())
        for view in self._select(conversations, ceiling, source_id, include_timed_suffix=precise):
            conversation = view.conversation
            for message in view.candidates():
                projected = evidence.project(conversation, message)
                if not projected or projected.category not in categories:
                    continue
                visible_sources.add(conversation.source.id)
                decisions = evidence.decisions(view, message)
                score = (recall.score(projected.text, decisions) if recall
                         else _score(terms, projected.text, decisions, conversation.source.title.casefold()))
                if score:
                    matches.append((score, message.visible_at or _EARLIEST, bool(decisions), conversation.source.live,
                                    conversation, message, projected, decisions))
        matches.sort(key=lambda match: match[:4] if live else match[:2], reverse=True)
        live_paths = {os.path.normcase(chat.source.origin) for chat in live.values()}
        seen = set()
        results = []
        for _, _, _, _, conversation, message, projected, decisions in matches:
            if (path := os.path.normcase(conversation.source.origin)) in live_paths:
                key = (path, message, projected.category)
                if key in seen:
                    continue
                seen.add(key)
            results.append({**_summary(conversation, message, projected, ceiling),
                            "excerpt": _excerpt(projected.text, [recall.topic] if recall else terms),
                            "decisions": decisions})
            if len(results) == limit:
                break
        return {"query": query, "asOf": _iso(ceiling), "sources": categories,
                "archiveAvailable": (self.root / "catalog.sqlite").is_file(),
                "liveSources": len(live), "visibleSources": len(visible_sources), "results": results}

    def inspect(self, ref_id: str, *, as_of: str | None = None, offset: int = 0) -> dict:
        original, separator, embedded_time = ref_id.partition("@")
        parts = original.split(":", 3)
        if len(parts) != 4 or parts[0] != "history" or parts[2] not in HISTORY_SOURCES:
            raise ValueError("请使用历史检索返回的 refId。")
        _, source_id, category, encoded_locator = parts
        ceilings = (_cutoff(as_of), _cutoff(embedded_time) if separator else None)
        ceiling = min(filter(None, ceilings), default=None)
        live_source = LIVE_SOURCE_ID.fullmatch(source_id) is not None
        if live_source and ceiling is not None:
            raise ValueError("现用存档只能读取当前保存的内容。回到过去请使用已留存的历史快照。")
        conversations = {} if live_source else self._conversations()
        if live_source:
            conversations.update(self._live_conversations(source_id))
        view = self._select(conversations, ceiling, source_id)[0]
        conversation = view.conversation
        locator = unquote(encoded_locator)
        message = conversation.messages.get(locator.partition("~")[0] if live_source else locator)
        if live_source and (not message or _reference_locator(conversation, message) != locator):
            raise ValueError("这条现用存档原话已变更或移走。请按线索重新检索。")
        if not message or not view.visible(message):
            raise ValueError("所查截面里没有这条历史原文。")
        evidence = _Evidence(self.root, conversations)
        projected = evidence.project(conversation, message)
        if not projected or projected.category != category:
            raise ValueError("没有找到这一类历史原文。")
        player_discussion = category == "tavern_discussion" and message.role == "player"
        text = message.body if player_discussion and not live_source else projected.text
        if not 0 <= offset <= len(text):
            raise ValueError("历史原文偏移超出范围。")
        context = []
        for relation, row in _context_messages(conversation, message):
            if not view.visible(row):
                continue
            adjacent = evidence.project(conversation, row)
            if adjacent and adjacent.category == category:
                context.append({**_summary(conversation, row, adjacent, ceiling), "relation": relation,
                                "excerpt": _excerpt(adjacent.text, [])})
        next_offset = offset + _PAGE_SIZE
        return {**_summary(conversation, message, projected, ceiling), "asOf": _iso(ceiling), "text": text[offset:next_offset],
                "discussionExcerpt": projected.text[:_PAGE_SIZE] if player_discussion else None,
                "offset": offset, "nextOffset": next_offset if next_offset < len(text) else None,
                "decisions": evidence.decisions(view, message), "context": context}
