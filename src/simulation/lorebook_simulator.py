"""Offline World Info simulation. All state, including the random draw, belongs to one run."""

from __future__ import annotations

import bisect
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import random
import re
import subprocess
import sys
import tempfile
import threading


@lru_cache(maxsize=1)
def _tokenizer():
    # get_encoding may fetch missing vocabulary. Only open a verified local cache.
    try:
        import tiktoken
        from tiktoken import registry
    except ImportError:
        return None
    if "cl100k_base" in registry.ENCODINGS:
        return registry.ENCODINGS["cl100k_base"]
    cache = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get(
        "DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")))
    url = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
    name = hashlib.sha1(url.encode("ascii")).hexdigest()
    if cache:
        try:
            digest = hashlib.sha256((Path(cache) / name).read_bytes()).hexdigest()
            if digest == "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7":
                return tiktoken.get_encoding("cl100k_base")
        except (OSError, ValueError, ImportError):
            pass
    return None


_TOKEN_RUNS = re.compile(r"[A-Za-z]+|[0-9]+|[\u3400-\u9fff\uf900-\ufaff]+|[^\S\n]+|\n+|[^\w\s]+|.", re.S)


def count_tokens(text: str) -> int:
    """Count body text as supplied, without adding a separator or fetching a tokenizer."""
    if not text:
        return 0
    enc = _tokenizer()
    if enc is not None:
        return len(enc.encode_ordinary(text))
    total = 0.0
    for run in _TOKEN_RUNS.finditer(text):
        word = run.group()
        first = word[0]
        if first.isascii() and first.isalpha():
            total += max(1, len(word) / 4.1)
        elif first.isascii() and first.isdigit():
            total += math.ceil(len(word) / 3)
        elif first == "\n":
            total += max(1, len(word) / 2)
        elif first.isspace():
            total += len(word) / 10
        elif "\u3400" <= first <= "\u9fff" or "\uf900" <= first <= "\ufaff":
            total += 1.18 * len(word)
        else:
            total += sum(2.4 if ord(c) > 0xFFFF else .8 if c.isascii() else 1.1 for c in word)
    return math.ceil(total)


def _int(value, default=0):
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError, OverflowError):
        return default


def _keys(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return ()
    return tuple(dict.fromkeys(k.strip() for k in value if isinstance(k, str) and k.strip()))


_JS_REGEX_FLAGS = frozenset("dgimsuy")
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_EJS_TAG_RE = re.compile(r"(<%[\s\S]*?%>)")
_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_EJS_GATE_RE = re.compile(
    r"\b(?:if|else\s+if|switch)\s*\(|\b(?:getMessageVar|getvar|getVar|getLocalVar|getwi|hasVar)\b"
)
_EJS_MODES = ("static_estimate", "raw", "exclude_budget")
_REGEX_PREV_KEYWORDS = frozenset((
    "return", "case", "throw", "in", "of", "typeof", "void", "delete", "new", "else", "do",
))
_REGEX_PREV_PUNCT = frozenset("([{,;:=?!&|+-*%^~<>")


def _literal_parts(key, raw):
    if key.startswith("/") and "/" in key[1:]:
        pattern, flags = key[1:].rsplit("/", 1)
        if raw:
            return pattern, flags
        if pattern and len(set(flags)) == len(flags) and set(flags) <= _JS_REGEX_FLAGS:
            return pattern, flags
        return None
    return (key, "") if raw else None


def _is_cjk_spaceless_literal(key, raw):
    return (
        _literal_parts(key, raw) is None
        and not any(c.isspace() for c in key)
        and bool(_CJK_RE.search(key))
    )


def _skip_js_string(code, pos, quote):
    n = len(code)
    pos += 1
    while pos < n:
        ch = code[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == quote:
            return pos + 1
        pos += 1
    return n


def _skip_js_template(code, pos):
    n = len(code)
    pos += 1
    while pos < n:
        ch = code[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == "`":
            return pos + 1
        if ch == "$" and pos + 1 < n and code[pos + 1] == "{":
            pos += 2
            depth = 1
            while pos < n and depth > 0:
                c = code[pos]
                if c in ("'", '"'):
                    pos = _skip_js_string(code, pos, c)
                    continue
                if c == "`":
                    pos = _skip_js_template(code, pos)
                    continue
                if c == "/" and pos + 1 < n and code[pos + 1] == "/":
                    nl = code.find("\n", pos + 2)
                    pos = n if nl < 0 else nl + 1
                    continue
                if c == "/" and pos + 1 < n and code[pos + 1] == "*":
                    end = code.find("*/", pos + 2)
                    pos = n if end < 0 else end + 2
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                pos += 1
            continue
        pos += 1
    return n


def _skip_js_regex(code, pos):
    n = len(code)
    pos += 1
    in_class = False
    while pos < n:
        ch = code[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            return pos + 1
        elif ch == "\n":
            return pos + 1
        pos += 1
    return n


def _scan_js_braces(code, stack):
    """Static JS brace tracker for EJS control-flow blocks (zero execution)."""
    n = len(code)
    pos = 0
    pending = None
    paren_depth = 0
    prev_tok = None
    while pos < n:
        ch = code[pos]
        if ch.isspace():
            pos += 1
            continue
        if ch == "/" and pos + 1 < n and code[pos + 1] == "/":
            nl = code.find("\n", pos + 2)
            pos = n if nl < 0 else nl + 1
            continue
        if ch == "/" and pos + 1 < n and code[pos + 1] == "*":
            end = code.find("*/", pos + 2)
            pos = n if end < 0 else end + 2
            continue
        if ch in ("'", '"'):
            pos = _skip_js_string(code, pos, ch)
            if pending in ("await_brace", "else"):
                pending = None
            prev_tok = "STR"
            continue
        if ch == "`":
            pos = _skip_js_template(code, pos)
            if pending in ("await_brace", "else"):
                pending = None
            prev_tok = "STR"
            continue
        if ch == "/" and (prev_tok is None or prev_tok in _REGEX_PREV_KEYWORDS or prev_tok in _REGEX_PREV_PUNCT):
            pos = _skip_js_regex(code, pos)
            if pending in ("await_brace", "else"):
                pending = None
            prev_tok = "REGEX"
            continue
        if ch.isalpha() or ch in ("_", "$"):
            end = pos + 1
            while end < n and (code[end].isalnum() or code[end] in ("_", "$")):
                end += 1
            word = code[pos:end]
            pos = end
            if pending == "await_paren" and paren_depth > 0:
                prev_tok = word
                continue
            if pending == "else":
                if word == "if":
                    pending = "await_paren"
                    paren_depth = 0
                else:
                    pending = None
            elif pending == "await_brace":
                pending = None
                if word in ("if", "switch"):
                    pending = "await_paren"
                    paren_depth = 0
                elif word == "else":
                    pending = "else"
            elif word in ("if", "switch"):
                pending = "await_paren"
                paren_depth = 0
            elif word == "else":
                pending = "else"
            prev_tok = word
            continue
        if ch.isdigit():
            end = pos + 1
            while end < n and (code[end].isalnum() or code[end] in (".", "_")):
                end += 1
            pos = end
            if pending in ("await_brace", "else"):
                pending = None
            prev_tok = "NUM"
            continue
        pos += 1
        if ch == "(":
            if pending == "await_paren":
                paren_depth += 1
            elif pending in ("await_brace", "else"):
                pending = None
        elif ch == ")":
            if pending == "await_paren" and paren_depth > 0:
                paren_depth -= 1
                if paren_depth == 0:
                    pending = "await_brace"
        elif ch == "{":
            if pending in ("await_brace", "else"):
                stack.append("cond")
                pending = None
            else:
                stack.append("scope")
        elif ch == "}":
            if stack:
                stack.pop()
            pending = None
        elif ch == ";":
            if pending != "await_paren":
                pending = None
        prev_tok = ch


def _analyze_ejs(body: str):
    """Statically inspect EJS blocks and estimate non-gated visible text tokens without executing JS."""
    raw_tokens = count_tokens(body + "\n") if body else 0
    if not body or "<%" not in body or "%>" not in body:
        return {
            "hasEjs": False,
            "ejsGated": False,
            "rawTokens": raw_tokens,
            "staticTokens": raw_tokens,
        }
    parts = _EJS_TAG_RE.split(body)
    stack = []
    has_ejs = False
    ejs_gated = False
    uncond_chunks = []
    stripped_chunks = []
    for part in parts:
        if not part:
            continue
        if part.startswith("<%") and part.endswith("%>"):
            inner = part[2:-2]
            if inner.startswith("#"):
                continue  # Pure EJS comment (e.g. workshop metadata)
            has_ejs = True
            if inner.startswith("=") or inner.startswith("-"):
                expr = inner[1:].rstrip("_-")
                if _EJS_GATE_RE.search(expr):
                    ejs_gated = True
                continue
            code = inner.lstrip("_-").rstrip("_-")
            if _EJS_GATE_RE.search(code):
                ejs_gated = True
            _scan_js_braces(code, stack)
        else:
            cleaned = _HTML_COMMENT_RE.sub("", part)
            stripped_chunks.append(cleaned)
            if "cond" not in stack:
                uncond_chunks.append(cleaned)
    if not has_ejs:
        # Only <%# ... %> comments exist; treat as regular static entry (keep exact rawTokens).
        return {
            "hasEjs": False,
            "ejsGated": False,
            "rawTokens": raw_tokens,
            "staticTokens": raw_tokens,
        }
    visible_text = "".join(uncond_chunks if ejs_gated else stripped_chunks).strip()
    static_tokens = count_tokens(visible_text + "\n") if visible_text else 0
    return {
        "hasEjs": True,
        "ejsGated": ejs_gated,
        "rawTokens": raw_tokens,
        "staticTokens": min(raw_tokens, static_tokens),
    }


def _regex_worker():
    """The parent imposes a hard deadline on each untrusted expression."""
    text = ""
    for line in sys.stdin.buffer:
        try:
            job = json.loads(line)
            if "text" in job:
                text = job["text"]
            flags = job["flags"]
            pattern = job["pattern"]
            if len(set(flags)) != len(flags) or set(flags) - set("dgimsuy"):
                raise ValueError("标志不受支持或重复")
            if "(?P" in pattern or re.search(r"\(\?[aimsx-]+[:)]", pattern):
                raise ValueError("请使用酒馆的 /表达式/标志 写法")
            pattern = re.sub(r"\(\?<([A-Za-z_]\w*)>", r"(?P<\1>", pattern)
            pattern = re.sub(r"\\k<([A-Za-z_]\w*)>", r"(?P=\1)", pattern)
            mode = re.ASCII if re.search(r"\\[wWdDbB]", pattern) else 0
            for flag, bit in (("i", re.I), ("m", re.M), ("s", re.S)):
                if flag in flags:
                    mode |= bit
            if _complex_pattern(re._parser.parse(pattern, mode)):
                raise ValueError("重复或分支过于复杂，已跳过")
            rx = re.compile(pattern, mode)
            hit = rx.match(text) if "y" in flags else rx.search(text)
            result = {"span": hit.span() if hit else None}
        except (ValueError, re.error, RecursionError, OverflowError) as exc:
            result = {"error": "正则语法无效或本机不支持此写法（" + str(exc)[:100] + "）"}
        sys.stdout.buffer.write(json.dumps(result).encode("ascii") + b"\n")
        sys.stdout.buffer.flush()


def _complex_pattern(tree, unbounded=False, depth=0):
    """Conservative early rejection, supplemented by the process deadline."""
    if depth > 20:
        return True
    for op, value in tree:
        if op in (re._constants.MAX_REPEAT, re._constants.MIN_REPEAT):
            _, maximum, child = value
            infinite = maximum == re._constants.MAXREPEAT
            if (unbounded and infinite) or (not infinite and maximum > 65536):
                return True
            if _complex_pattern(child, unbounded or infinite, depth + 1):
                return True
        elif op == re._constants.SUBPATTERN and _complex_pattern(value[-1], unbounded, depth + 1):
            return True
        elif op == re._constants.BRANCH:
            if len(value[1]) > 60 or any(_complex_pattern(t, unbounded, depth + 1) for t in value[1]):
                return True
    return False


class _RegexSession:
    def __init__(self):
        self.process = None
        self.current = None
        self.errors = {}
        self.timeouts = 0

    def close(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None
            self.current = None

    def search(self, parts, corpus):
        if parts in self.errors:
            return None, self.errors[parts]
        pattern, flags = parts
        if len(pattern) > 512 or len(flags) > 8:
            return None, "正则过长，已跳过（表达式最多 512 个字符）"
        if self.timeouts >= 3:
            return None, "本次已有多条正则超时，后续正则已停止检查"
        if self.process is None:
            self.process = subprocess.Popen(
                [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--regex-worker"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.responses = queue.Queue()
            def read_responses(stream, responses):
                for line in stream:
                    responses.put(line)
            threading.Thread(target=read_responses, args=(self.process.stdout, self.responses),
                             daemon=True).start()
        job = {"pattern": pattern, "flags": flags}
        if self.current is not corpus:
            job["text"] = corpus.text
            self.current = corpus
        try:
            self.process.stdin.write(json.dumps(job, ensure_ascii=True).encode("ascii") + b"\n")
            self.process.stdin.flush()
            result = json.loads(self.responses.get(timeout=.65))
        except (OSError, ValueError, queue.Empty):
            self.timeouts += 1
            self.close()
            result = {"error": "正则未在限时内完成，已跳过"}
        if "error" in result:
            self.errors[parts] = result["error"]
        return result.get("span"), result.get("error")


class _Corpus:
    """A single scan window, with source spans preserved across message boundaries."""
    def __init__(self, pieces, regex):
        self.regex = regex
        self.origins = []
        self.starts = []
        self.source_order = {}
        self.memo = {}
        chunks = []
        offset = 0
        last_round = None
        for piece in pieces:
            body, floor, parent = piece[:3]
            round_no = piece[3] if len(piece) > 3 else None
            if chunks and round_no is not None and round_no == last_round:
                prefix = "\n"
            elif chunks:
                prefix = "\n\x01\n"
            else:
                prefix = ""
            last_round = round_no
            offset += len(prefix)
            self.starts.append(offset)
            self.origins.append((floor, parent))
            self.source_order.setdefault(parent, len(self.origins))
            chunks.extend((prefix, body))
            offset += len(body)
        self.text = "".join(chunks)
        self.lower = self.text.lower()
        self.expansions = []
        if len(self.lower) != len(self.text):
            # Unicode lowercase can expand a code point; recover original display offsets.
            for i, ch in enumerate(self.text):
                for _ in range(len(ch.lower()) - 1):
                    self.expansions.append(i + 1 + len(self.expansions))

    def lookup(self, key, case, whole, raw):
        config = (key, case, whole, raw)
        if config in self.memo:
            return self.memo[config]
        parts = _literal_parts(key, raw)
        error = None
        span = None
        if parts is not None:
            span, error = self.regex.search(parts, self)
        elif self.text:
            needle = key if case else key.lower()
            hay = self.text if case else self.lower
            if whole and not any(c.isspace() for c in needle):
                pat = re.compile(r"\b" + re.escape(needle) + r"\b", re.ASCII)
                found = pat.search(hay)
                if found:
                    span = found.span()
            else:
                index = hay.find(needle)
                if index >= 0:
                    span = (index, index + len(needle))
            if span and not case and self.expansions:
                span = tuple(i - bisect.bisect_left(self.expansions, i) for i in span)
        hit = None
        if span and self.origins:
            start, end = span
            index = max(0, bisect.bisect_right(self.starts, start) - 1)
            floor, parent = self.origins[index]
            hit = {"key": key, "text": self.text[start:end].replace("\x01", ""),
                   "floor": floor, "fromId": parent}
            # Cross-floor expressions can be satisfied by more than one earlier entry.
            last = max(index, bisect.bisect_right(self.starts, max(start, end - 1)) - 1)
            if last > index:
                hit["throughFloor"], hit["throughId"] = self.origins[last]
                hit["fromIds"] = [p for _, p in self.origins[index:last + 1] if p is not None]
        self.memo[config] = (hit, error)
        return hit, error


_LOGICS = ("AND_ANY", "NOT_ALL", "NOT_ANY", "AND_ALL")
_RULES = ("至少命中一个次词", "至少有一个次词未出现", "所有次词都未出现", "全部次词都命中")


def _get(setting, entry, options):
    value = entry.get(setting)
    return options.get(setting, False) if value is None else value


def _scan(entry, corpus, options, *, whole_override=None):
    primary = _keys(entry.get("key"))
    secondary = _keys(entry.get("keysecondary"))
    raw = bool(entry.get("use_regex"))
    case = _get("caseSensitive", entry, options)
    whole = _get("matchWholeWords", entry, options) if whole_override is None else whole_override
    errors = []

    def find(keys):
        hits = []
        for key in keys:
            hit, error = corpus.lookup(key, case, whole, raw)
            if hit:
                hits.append(hit)
            if error:
                errors.append(f"「{key[:60]}」{error}")
        return hits

    first = find(primary)
    code = "keyword"
    passed = False
    matches = first.copy()
    def earliest(hits):
        # Prefer an existing chat hit over an optional word found only in a later
        # entry. Otherwise the chain could mistakenly credit a redundant parent.
        return sorted(hits, key=lambda m: (m["fromId"] is not None,
                      corpus.source_order.get(m["fromId"], 0)))[:1]

    causes = earliest(first)
    score = len(first)
    if not primary:
        code, reason = "noKey", "没有设置主关键词"
    elif not first:
        code, reason = "noMatch", "扫描范围内未找到主词「" + " / ".join(primary[:5]) + "」"
        if errors:
            code, reason = "regex", errors[0]
    elif entry.get("selective") and secondary:
        before = len(errors)
        other = find(secondary)
        matches.extend(other)
        logic = _int(entry.get("selectiveLogic"))
        logic = logic if 0 <= logic < len(_LOGICS) else 0
        absent = len(secondary) - len(other)
        invalid = len(errors) - before
        passed = (bool(other), absent > invalid, not other and not invalid, not absent)[logic]
        reason = f"主词命中「{first[0]['key']}」，次词规则 {_LOGICS[logic]} 要求{_RULES[logic]}。"
        reason += "次词「" + " / ".join(secondary) + f"」命中 {len(other)}/{len(secondary)} 个"
        if passed and logic in (0, 3):
            causes.extend(earliest(other) if logic == 0 else other)
            score += len(other)
        if not passed:
            code = "regex" if invalid else "secondary"
    else:
        passed = True
        reason = f"命中主词「{first[0]['key']}」"
    if not passed and whole and whole_override is None and corpus.text:
        check_keys = primary if not first else (secondary if entry.get("selective") else ())
        if any(_is_cjk_spaceless_literal(k, raw) for k in check_keys):
            retry = _scan(entry, corpus, options, whole_override=False)
            seen = {m["key"] for m in matches}
            cjk_hits = [m for m in retry["matches"]
                        if _is_cjk_spaceless_literal(m["key"], raw) and m["key"] not in seen]
            if retry["passed"] and cjk_hits:
                code = "matchWholeWords"
                reason = (f"本条开启了全词匹配（matchWholeWords），酒馆对无空格中文词不生效；"
                          f"关闭该项后即可在当前对话中命中「{cjk_hits[0]['key']}」")
            elif not first and cjk_hits:
                code = "matchWholeWords"
                reason = (f"本条开启了全词匹配（matchWholeWords），酒馆对无空格中文词不生效；"
                          f"关闭该项后主词可命中「{cjk_hits[0]['key']}」（但次词条件仍未满足：{retry['reason']}）")
    return {"passed": passed, "reason": reason, "reasonCode": code, "matches": matches,
            "causes": causes, "score": score, "errors": list(dict.fromkeys(errors))}


def _groups(entry):
    value = entry.get("group") or entry.get("inclusionGroup") or ""
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _choose_groups(candidates, entries, rows, occupied, sticky, options, rng):
    groups = defaultdict(list)
    for i in candidates:
        for group in _groups(entries[i]):
            groups[group].append(i)
    lost = set()
    for group, indexes in groups.items():
        members = [i for i in indexes if i not in lost]
        if not members:
            continue
        anchored = [i for i in members if i in sticky]
        if anchored:
            winners = anchored
        elif group in occupied:
            winners = []
        else:
            scored = [i for i in members if _get("useGroupScoring", entries[i], options)]
            best = max(candidates[i]["score"] for i in members)
            finalists = [i for i in members if i not in scored or candidates[i]["score"] == best]
            override = [i for i in finalists if entries[i].get("groupOverride")]
            if override:
                winners = [max(override, key=lambda i: _int(entries[i].get("order"), 100))]
            elif len(finalists) == 1:
                winners = finalists
            else:
                weights = [max(0, _int(entries[i].get("groupWeight"), 100)) for i in finalists]
                winners = rng.choices(finalists, weights=weights, k=1) if any(weights) else finalists[:1]
        title = rows[(winners or [occupied[group]])[0]]["title"]
        for i in members:
            if i not in winners:
                rows[i].update(reasonCode="group", reason=f"互斥组「{group}」本轮选中「{title}」")
                lost.add(i)
    return [i for i in candidates if i not in lost]


def _timers(entry, history, length):
    active = set()
    notes = []
    key = f"{entry.get('world', '')}.{entry.get('uid', '')}"
    def record_for(field):
        state = history.get(field) if isinstance(history, dict) else None
        record = state.get(key) if isinstance(state, dict) else None
        return record if isinstance(record, dict) else {}

    for field, label in (("sticky", "持续"), ("cooldown", "冷却")):
        duration = _int(entry.get(field))
        if duration <= 0:
            continue
        if history is None:
            notes.append(f"设有{label} {duration} 楼；本次未带入以往的激活记录")
            continue
        record = record_for(field)
        start, end = _int(record.get("start")), _int(record.get("end"))
        if record and length < end and (length > start or record.get("protected")):
            active.add(field)
            notes.append(f"存档{label}区间为第 {start} 至 {end} 楼（第 {end} 楼结束）")
    # A completed sticky interval starts the configured cooldown on the current turn.
    if history and entry.get("sticky") and _int(entry.get("cooldown")) > 0:
        previous = record_for("sticky")
        if previous and length >= _int(previous.get("end")) and "cooldown" not in active:
            active.add("cooldown")
            notes.append("存档中的持续已经结束，本轮进入冷却")
    return active, notes


_POSITIONS = {0: "角色卡前 before_char", 1: "角色卡后 after_char", 2: "作者注前",
              3: "作者注后", 5: "示例对话前", 6: "示例对话后", 7: "命名出口"}
_STACK = (0, 1, 5, 6, 2, 3, 4, 7)


def _layers(accepted, entries, rows):
    layers = {}
    for i in reversed(accepted):
        e, row = entries[i], rows[i]
        if not row["content"]:
            continue
        position = e.get("position", 0)
        pos = 1 if position == "after_char" else _int(position, 0)
        depth = _int(e.get("depth"), 4) if pos == 4 else 0
        role = _int(e.get("role")) if pos == 4 else 0
        outlet = str(e.get("outletName") or "") if pos == 7 else ""
        if pos == 7 and not outlet:
            continue
        key = (_STACK.index(pos) if pos in _STACK else len(_STACK), -depth, role, outlet)
        if pos == 4:
            label = f"深度 @D{depth} · " + {0: "系统", 1: "用户", 2: "助手"}.get(role, "其他")
        else:
            label = _POSITIONS.get(pos, f"注入位置 {pos}") + (" · " + outlet if outlet else "")
        layer = layers.setdefault(key, {"label": label, "position": pos, "depth": depth,
                                        "role": role, "tokens": 0, "entries": []})
        layer["tokens"] += row["tokens"]
        layer["entries"].append({k: row[k] for k in ("id", "title", "tokens", "order")})
    for layer in layers.values():
        layer["entries"].sort(key=lambda item: item["order"])
    return [layers[k] for k in sorted(layers)]


def simulate(entries, messages, options=None):
    """Simulate one prospective send. Messages are ordered from oldest to newest."""
    options = options or {}
    runner = _Simulation(list(entries), list(messages), options)
    try:
        return runner.run()
    finally:
        runner.regex.close()


class _Simulation:
    def __init__(self, entries, messages, options):
        self.entries = entries
        self.options = options
        self.depth = _int(options.get("scanDepth"), 2)
        self.max_steps = max(0, _int(options.get("recursionDepth"), 3))
        self.limit = options.get("budget")
        if self.limit is not None:
            self.limit = max(0, _int(self.limit))
        mode = options.get("ejsConstantMode") or "static_estimate"
        self.ejs_constant_mode = mode if mode in _EJS_MODES else "static_estimate"
        self.rng = random.Random(options.get("seed", 0))
        self.regex = _RegexSession()
        self.chat = []
        for index, message in reversed(list(enumerate(messages, 1))):
            body = str(message.get("text", "")).strip()
            if message.get("name") and options.get("includeNames", True):
                body = str(message["name"]) + ": " + body
            self.chat.append((body, message.get("floor", index), None))
        self.length = _int(options.get("chatLength"), len(messages))
        self.rows = []
        self.deferred = []
        self.terminal = set()
        self.sticky = set()
        self.accepted = []
        self.dropped = []
        self.recursion = []
        self.withheld = []
        self.occupied = {}
        self.edges = []
        self.warnings = []
        self.used = 0
        self.forwarded_tokens = 0
        self.ignored_tokens = 0
        self.ejs_excluded_tokens = 0
        self.cutoff = None
        self.overflow = False
        self.rank = 0
        self.by_id = {}
        for i, e in enumerate(entries):
            body = e.get("content") or ""
            uid = e.get("id", f"{e.get('sourceId', '')}:{e.get('uid', i)}")
            ejs = _analyze_ejs(body)
            is_const_ejs = bool(e.get("constant")) and ejs["hasEjs"]
            if is_const_ejs and self.ejs_constant_mode in ("static_estimate", "exclude_budget"):
                effective_tokens = ejs["staticTokens"]
            else:
                effective_tokens = ejs["rawTokens"]
            row = {"id": uid, "title": str(e.get("title") or e.get("comment") or uid),
                   "sourceName": e.get("sourceName", ""), "sourceId": e.get("sourceId", ""),
                   "tokens": effective_tokens, "rawTokens": ejs["rawTokens"],
                   "staticTokens": ejs["staticTokens"], "hasEjs": ejs["hasEjs"],
                   "ejsGated": ejs["ejsGated"],
                   "order": _int(e.get("order"), 100), "kind": "inactive", "reason": "",
                   "reasonCode": "", "matches": [], "round": None, "notes": []}
            self.rows.append(row)
            self.by_id[uid] = i
            effects, row["notes"] = _timers(e, options.get("timedWorldInfo"), self.length)
            if is_const_ejs:
                raw_t, st_t = ejs["rawTokens"], ejs["staticTokens"]
                if self.ejs_constant_mode == "static_estimate":
                    if ejs["ejsGated"]:
                        row["notes"].append(
                            f"含 EJS 条件脚本：源码 {raw_t} Token，离线按静态正文估算 {st_t} Token（实际注入长度视酒馆当下存档变量而定）"
                        )
                    else:
                        row["notes"].append(
                            f"含 EJS 脚本：源码 {raw_t} Token，离线按静态正文估算 {st_t} Token（实际注入长度视酒馆渲染结果而定）"
                        )
                elif self.ejs_constant_mode == "exclude_budget":
                    label = "条件脚本" if ejs["ejsGated"] else "脚本"
                    row["notes"].append(
                        f"含 EJS {label}（本轮仅列账、不占普通预算）：源码 {raw_t} Token，离线按静态正文估算 {st_t} Token"
                    )
                else:
                    label = "条件脚本" if ejs["ejsGated"] else "脚本"
                    row["notes"].append(
                        f"含 EJS {label}（本轮按源码全文计费）：源码 {raw_t} Token，离线按静态正文约 {st_t} Token"
                    )
            if "sticky" in effects:
                self.sticky.add(i)
            if e.get("replacementBy"):
                self.block(i, "replaced", "被扩展停用，替换来自「" + str(e["replacementBy"]) + "」")
            elif e.get("disable"):
                self.block(i, "disabled", "条目已停用（disable=true）")
            elif self.length < _int(e.get("delay")):
                self.block(i, "delay", f"设有延迟，至少需要 {e['delay']} 楼，当前共有 {self.length} 楼")
            elif "cooldown" in effects and i not in self.sticky:
                self.block(i, "cooldown", "存档记录显示本条仍在冷却")
            elif _int(e.get("delayUntilRecursion")):
                self.deferred.append(_int(e.get("delayUntilRecursion")))
        self.delays = sorted(set(self.deferred))
        self.delay_level = self.delays.pop(0) if self.delays else 0

    def block(self, i, code, reason):
        self.rows[i].update(reasonCode=code, reason=reason)
        self.terminal.add(i)

    def corpus(self, i, cache, *, extra=()):
        n = max(0, min(1000, _int(self.entries[i].get("scanDepth"), self.depth)))
        depth = min(n, len(self.chat)) if n else 0
        key = depth
        if key not in cache:
            chat_part = self.chat[:depth] if depth else []
            pieces = chat_part + self.recursion + list(extra)
            cache[key] = _Corpus(pieces, self.regex)
        return cache[key]

    def candidates(self, step):
        candidates = {}
        cache = {}
        for i, e in enumerate(self.entries):
            if i in self.terminal:
                continue
            row = self.rows[i]
            delayed = _int(e.get("delayUntilRecursion"))
            if i not in self.sticky and delayed and (step == 1 or delayed > self.delay_level):
                row.update(reasonCode="delayUntilRecursion", reason=f"仅在递归阶段参与，等待递归等级 {delayed}")
                continue
            if step > 1 and e.get("excludeRecursion") and i not in self.sticky:
                # Only blame exclusion if this step would actually have qualified.
                continue
            if e.get("constant") or i in self.sticky:
                kind = "constant" if e.get("constant") else "keyword"
                sticky_only = i in self.sticky and not e.get("constant")
                reason = "存档的持续效果仍在生效" if sticky_only else "常驻蓝灯，直接参与本轮注入"
                result = {"passed": True, "reasonCode": "sticky" if sticky_only else "constant",
                          "reason": reason, "matches": [], "causes": [], "score": 0, "errors": []}
                if _groups(e) and e.get("key"):
                    result["score"] = _scan(e, self.corpus(i, cache), self.options)["score"]
            else:
                result = _scan(e, self.corpus(i, cache), self.options)
                kind = "recursive" if step > 1 else "keyword"
            row.update(reason=result["reason"], reasonCode=result["reasonCode"], matches=result["matches"])
            for message in result["errors"]:
                if message not in row["notes"]:
                    row["notes"].append(message)
            if result["passed"]:
                result["kind"] = kind
                candidates[i] = result
            elif result["reasonCode"] == "noKey":
                self.terminal.add(i)
        return dict(sorted(candidates.items(), key=lambda pair: (
            pair[0] not in self.sticky, _int(self.entries[pair[0]].get("sourceRank")),
            -self.rows[pair[0]]["order"])))

    def allocate(self, candidates, step):
        selected = _choose_groups(candidates, self.entries, self.rows, self.occupied,
                                  self.sticky, self.options, self.rng)
        next_sources = []
        # The next scan starts with the token cost of the earlier recursion buffer.
        # Non-forwarding entries still appear in the final injected-token bill.
        charged = self.forwarded_tokens
        for i in selected:
            e, row, result = self.entries[i], self.rows[i], candidates[i]
            row["round"] = step
            ignore_budget = bool(e.get("ignoreBudget"))
            ejs_excluded = (
                bool(e.get("constant"))
                and row["hasEjs"]
                and self.ejs_constant_mode == "exclude_budget"
            )
            bypass_budget = ignore_budget or ejs_excluded
            chance = max(0, min(100, _int(e.get("probability"), 100)))
            if (not self.overflow or bypass_budget) and i not in self.sticky:
                if chance < 100 and e.get("useProbability", True):
                    if self.rng.random() * 100 >= chance:
                        self.block(i, "probability", f"已符合激活条件，但本轮没有抽中 {chance}% 的激活概率")
                        continue
                    row["notes"].append(f"本轮抽中 {chance}% 的激活概率")
            self.rank += 1
            row.update(rank=self.rank, content=str(e.get("content") or ""))
            self.terminal.add(i)
            if self.limit is not None and not bypass_budget and (
                    self.overflow or charged + row["tokens"] > self.limit):
                if self.overflow:
                    detail = f"「{self.cutoff}」已先超出预算 {self.limit}，后续普通条目均被截断"
                else:
                    detail = f"本轮已计 {charged}，加上本条 {row['tokens']} Token 超出预算 {self.limit}"
                    self.cutoff = row["title"]
                self.overflow = True
                row.update(kind="budget", reasonCode="budget", triggerKind=result["kind"],
                           reason=f"已符合激活条件，预算队列第 {self.rank} 位。{detail}")
                self.dropped.append(i)
                continue
            self.accepted.append(i)
            self.used += row["tokens"]
            if not bypass_budget:
                charged += row["tokens"]
            row["kind"] = result["kind"]
            if row["kind"] == "recursive":
                row["reasonCode"] = "recursive"
                row["reason"] = f"第 {step} 轮递归：" + row["reason"]
                self.add_edges(i, result["causes"], step)
            if ignore_budget:
                row["notes"].append("本条设置为忽略预算")
                self.ignored_tokens += row["tokens"]
            elif ejs_excluded:
                self.ejs_excluded_tokens += row["tokens"]
            for group in _groups(e):
                self.occupied[group] = i
            piece = (row["content"], None, row["id"], step)
            if e.get("preventRecursion"):
                if row["content"]:
                    self.withheld.append(piece)
            else:
                next_sources.append(piece)
                if not bypass_budget:
                    self.forwarded_tokens += row["tokens"]
        return next_sources

    def add_edges(self, i, causes, step):
        row = self.rows[i]
        linked = set()
        for match in causes:
            for source_id in match.get("fromIds", [match["fromId"]]):
                if source_id is None or (source_id, match["key"]) in linked:
                    continue
                linked.add((source_id, match["key"]))
                parent = self.rows[self.by_id[source_id]]
                self.edges.append({"fromId": source_id, "fromTitle": parent["title"],
                                   "toId": row["id"], "toTitle": row["title"],
                                   "key": match["key"], "round": step})

    def diagnose(self, last_step):
        older, current, blocked = {}, {}, {}
        for i, e in enumerate(self.entries):
            row = self.rows[i]
            if i in self.terminal or row["reasonCode"] in ("group", "delayUntilRecursion", "matchWholeWords"):
                continue
            if self.recursion and (e.get("excludeRecursion") or last_step >= self.max_steps + 1 or self.overflow):
                possible = _scan(e, self.corpus(i, current), self.options)
                if possible["passed"]:
                    if e.get("excludeRecursion"):
                        code, reason = "excludeRecursion", "本条排除递归，只在聊天文字中检查"
                    elif self.overflow:
                        code, reason = "budgetStoppedRecursion", "预算已截断，本轮之后停止递归"
                    else:
                        code, reason = "recursionDepth", f"已达到 {self.max_steps} 次递归上限"
                    row.update(reasonCode=code, reason=reason, matches=possible["matches"])
                    continue
            if self.withheld and not e.get("excludeRecursion"):
                possible = _scan(e, self.corpus(i, blocked, extra=self.withheld), self.options)
                parent = next((m["fromId"] for m in possible["causes"]
                               if m["fromId"] in self.withheld_ids), None)
                if possible["passed"] and parent is not None:
                    title = self.rows[self.by_id[parent]]["title"]
                    row.update(reasonCode="preventRecursion", matches=possible["matches"],
                               reason=f"「{title}」的正文含触发词，但该条禁止其正文参与递归")
                    continue
            depth = max(0, min(1000, _int(e.get("scanDepth"), self.depth)))
            if depth >= len(self.chat):
                continue
            # Test the full window, so a visible primary key and an older secondary key
            # can together explain a near miss as well.
            if "full" not in older:
                older["full"] = _Corpus(self.chat + self.recursion, self.regex)
            result = _scan(e, older["full"], self.options)
            allowed = {floor for _, floor, _ in self.chat[:depth]}
            outside = next((m for m in result["causes"] if m["floor"] is not None
                            and m["floor"] not in allowed), None)
            if result["passed"] and outside:
                row.update(reasonCode="scanDepth", matches=result["matches"],
                           reason=f"仅扫描最近 {depth} 楼（scanDepth={depth}），"
                                  f"「{outside['key']}」出现在范围外的第 {outside['floor']} 楼")

    def run(self):
        for step in range(1, self.max_steps + 2):
            candidates = self.candidates(step)
            additions = self.allocate(candidates, step)
            self.recursion.extend(piece for piece in additions if piece[0])
            if self.overflow:
                break
            if not additions:
                if not self.delays:
                    break
                self.delay_level = self.delays.pop(0)
        self.withheld_ids = {p[2] for p in self.withheld}
        self.diagnose(step)
        active = [self.rows[i] for i in self.accepted]
        inactive = [row for row in self.rows if row["kind"] == "inactive"]
        constants = sorted((row for row in active if row["kind"] == "constant" and row["tokens"] > 0),
                           key=lambda row: -row["tokens"])
        for row in constants[:5]:
            self.warnings.append(f"常驻蓝灯「{row['title']}」占用 {row['tokens']} Token")
        summary = {kind: sum(row["kind"] == kind for row in active)
                   for kind in ("constant", "keyword", "recursive")}
        if summary["recursive"] >= max(5, len(active) // 2):
            self.warnings.append(f"递归连带激活了 {summary['recursive']} 条，请留意触发词是否过宽")
        if any(row["reasonCode"] == "recursionDepth" for row in inactive):
            self.warnings.append("仍有条目可被正文带出，已到本次设定的递归上限")
        if self.limit is not None and self.used > self.limit:
            if self.ignored_tokens:
                self.warnings.append(f"入选条目中有 {self.ignored_tokens} Token 设为忽略预算，总量可超过上限")
            elif self.ejs_excluded_tokens:
                self.warnings.append(f"入选条目中有 {self.ejs_excluded_tokens} Token 为不占普通预算的 EJS 常驻条，总量可超过上限")
            else:
                self.warnings.append("酒馆分轮检查预算，禁止正文递归的条目仍计入最终注入总量")
        ejs_constants = [row for row in active if row["kind"] == "constant" and row["hasEjs"]]
        budget_used = max(0, self.used - self.ignored_tokens - self.ejs_excluded_tokens)
        method = ("tiktoken cl100k_base（逐条含换行）" if _tokenizer()
                  else "中英文字与符号估算（逐条含换行）")
        return {"summary": dict(summary, total=len(self.rows), active=len(active), inactive=len(inactive),
                                dropped=len(self.dropped)),
                "budget": {"used": self.used, "budgetUsed": budget_used, "limit": self.limit,
                           "method": method, "ignoredTokens": self.ignored_tokens,
                           "ejsExcludedTokens": self.ejs_excluded_tokens,
                           "ejsConstantCount": len(ejs_constants),
                           "ejsRawTokens": sum(row["rawTokens"] for row in ejs_constants),
                           "ejsEstimatedTokens": sum(row["staticTokens"] for row in ejs_constants),
                           "ejsConstantMode": self.ejs_constant_mode},
                "activated": active, "droppedByBudget": [self.rows[i] for i in self.dropped],
                "inactiveSample": inactive, "recursionEdges": self.edges,
                "promptLayers": _layers(self.accepted, self.entries, self.rows),
                "bloatWarnings": self.warnings}


if __name__ == "__main__" and sys.argv[1:] == ["--regex-worker"]:
    _regex_worker()
