"""命定织谱 · 导入、检索与核验本机创作历史。"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.history_search import DEFAULT_HISTORY_DIR, HISTORY_SOURCES, OC_PROJECT, HistorySearch

ROOT = DEFAULT_HISTORY_DIR
KINDS = ("cloud", "browser", "agy", "tavern", "worldbook", "material", "brief", "export")
_AGY_REQUEST = re.compile(r"^\s*<USER_REQUEST>(?:\r?\n)?(.*?)(?:\r?\n)?</USER_REQUEST>", re.S)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stringify(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def rows(kind, data, suffix):
    """Each row has a source-local locator, parent, role, timestamp and searchable text."""
    if kind == "cloud":
        doc = json.loads(data)
        for page in reversed(doc["pages"]):
            for turn in reversed(page["turns"]):
                for item in turn["items"]:
                    role = item["type"]
                    if role == "userMessage":
                        body = "\n".join(p.get("text", stringify(p)) for p in item["content"])
                    else:
                        body = item.get("text", stringify(item))
                    yield item["id"], "", role, str(turn.get("startedAt") or ""), body
    elif kind in ("browser", "agy"):
        for turn in json.loads(data)["turns"]:
            for i, message in enumerate(turn["messages"]):
                locator = message.get("locator") or f'{turn["turn"]}/{i}'
                yield locator, "", message["role"], str(message.get("time") or ""), message["text"]
    elif kind == "export":
        conv = json.loads(data)
        for key, node in conv["mapping"].items():
            msg = node.get("message") or {}
            body = msg.get("content", {})
            yield key, node.get("parent") or "", msg.get("author", {}).get("role", ""), str(msg.get("create_time") or ""), "\n".join(map(stringify, body.get("parts", [body])))
    elif kind == "tavern":
        for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            if line.strip():
                msg = json.loads(line)
                if "mes" in msg:
                    yield f"L{i}", "", "player" if msg.get("is_user") else "tavern", str(msg.get("send_date") or ""), msg["mes"]
    elif kind == "worldbook":
        entries = json.loads(data)["entries"]
        for entry in entries.values() if isinstance(entries, dict) else entries:
            yield str(entry["uid"]), "", "entry", "", str(entry.get("comment") or "") + "\n" + str(entry.get("content") or "")
    elif suffix.lower() in (".txt", ".md", ".html", ".json", ".jsonl", ".diff"):
        for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            if line.strip():
                yield f"L{i}", "", "document", "", line


def database(root=None):
    root = ROOT if root is None else root
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "catalog.sqlite", timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, kind TEXT, title TEXT, origin TEXT,
          sha256 TEXT, raw_file TEXT, bytes INTEGER, captured TEXT);
        CREATE TABLE IF NOT EXISTS oc_imports(source TEXT PRIMARY KEY, project TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages(source TEXT, locator TEXT, parent TEXT, role TEXT,
          at TEXT, body TEXT, PRIMARY KEY(source,locator));
    """)
    return db


def ingest(db, kind, title, origin, data, suffix, *, root=None):
    root = ROOT if root is None else root
    sha = digest(data)
    sid = digest((kind + "\n" + origin + "\n" + sha).encode())[:24]
    path = root / "raw" / sha[:2] / sha
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
            tmpname = tmp.name
        try:
            try:
                os.link(tmpname, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmpname)
    if digest(path.read_bytes()) != sha:
        raise ValueError("归档原件校验失败：" + str(path))
    path.chmod(stat.S_IREAD)
    with db:
        added = db.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?,?,?)",
            (sid, kind, title, origin, sha, str(path.relative_to(root)), len(data),
             datetime.now(timezone.utc).isoformat())).rowcount
        if added:
            db.executemany("INSERT INTO messages VALUES(?,?,?,?,?,?)",
                           ((sid, *row) for row in rows(kind, data, suffix)))
    return sid


def conversations(path):
    def unpack(data):
        doc = json.loads(data)
        return doc if isinstance(doc, list) else [doc]
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                leaf = Path(name).name
                if leaf.startswith("conversations") and leaf.endswith(".json"):
                    for conv in unpack(archive.read(name)):
                        yield name, conv
    else:
        for conv in unpack(path.read_bytes()):
            yield path.name, conv


def import_oc(db, path, project_id):
    known = {origin.rsplit("/", 1)[-1] for (origin,) in db.execute(
        "SELECT origin FROM sources WHERE kind='cloud' AND instr(origin, ?) = 1", (f"chatgpt:{project_id}/",))}
    refs = {}
    matched = set()
    unresolved = []
    for member, conv in conversations(path):
        cid = conv.get("conversation_id") or conv.get("id")
        project = conv.get("gizmo_id") or conv.get("project_id")
        if not cid or not (project == project_id or (cid in known and not project)):
            continue
        if not isinstance(conv.get("mapping"), dict):
            raise ValueError("无法识别此会话的消息树 " + cid)
        origin = f"{path.resolve()}#{member}/{cid}"
        source_id = ingest(db, "export", conv.get("title") or cid, origin,
                           json.dumps(conv, ensure_ascii=False).encode(), ".json")
        with db:
            db.execute("INSERT OR REPLACE INTO oc_imports(source, project) VALUES (?, ?)", (source_id, project_id))
        print(source_id)
        matched.add(cid)
        for node_id, node in conv["mapping"].items():
            msg = node.get("message") or {}
            for attached in (msg.get("metadata") or {}).get("attachments") or []:
                if not isinstance(attached, dict):
                    continue
                fileid = attached.get("id") or attached.get("file_id")
                if fileid:
                    refs.setdefault(fileid, []).append([cid, node_id, attached.get("name")])
                else:
                    unresolved.append([cid, node_id, attached.get("name")])
            for part in (msg.get("content") or {}).get("parts") or []:
                pointer = part.get("asset_pointer", "") if isinstance(part, dict) else ""
                if pointer.startswith(("file-service://", "sediment://")):
                    refs.setdefault(pointer.split("://", 1)[1], []).append([cid, node_id, None])
    if not matched:
        raise ValueError("未匹配已核实的 OC 会话或项目 ID，未导入其他项目")
    linked = {}
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            files = [n for n in archive.namelist() if not n.endswith("/")]
            for fileid, owners in refs.items():
                if not re.fullmatch(r"[\w-]+", fileid):
                    continue
                candidates = [n for n in files if re.search(
                    r"(?:^|/)" + re.escape(fileid) + r"(?=[/_.-]|$)", n)
                    and Path(n).suffix.lower() not in (".js", ".html")]
                if len(candidates) == 1:
                    member = candidates[0]
                    title = next((name for _, _, name in owners if name), Path(member).name)
                    linked[fileid] = ingest(db, "material", title, f"{path.resolve()}#{member}",
                                            archive.read(member), Path(member).suffix)
    receipt = {"project": project_id, "matched": sorted(matched), "missing_known": sorted(known-matched),
               "attachment_references": refs, "linked_source_ids": linked,
               "unresolved_ids": sorted(set(refs)-set(linked)), "references_without_id": unresolved}
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


def select_agy_oc(path: Path, selections: list[str]) -> tuple[dict, str]:
    """Copy visible message fields from explicitly selected steps."""
    turns = {}
    assistants = {}
    for selection in selections:
        if not re.fullmatch(r"\d+(?::\d+)*", selection):
            raise ValueError("AGY 轮次请用 玩家步骤 或 玩家步骤:助手步骤。")
        player, *replies = map(int, selection.split(":"))
        if player in turns or len(set(replies)) != len(replies) or any(
            reply <= player or reply in assistants or reply in turns for reply in replies
        ):
            raise ValueError("AGY 步骤选择有重复或顺序错误。")
        turns[player] = {"turn": player, "messages": []}
        assistants.update({reply: player for reply in replies})
    if not turns or turns.keys() & assistants.keys():
        raise ValueError("请明确选择互不重复的 AGY 玩家与助手步骤。")
    checksum = hashlib.sha256()
    current_player = None
    found = set()
    with path.open("rb") as stream:
        for line in stream:
            checksum.update(line)
            if not line.strip():
                continue
            row = json.loads(line)
            index = row["step_index"]
            if (row.get("source"), row.get("type")) == ("USER_EXPLICIT", "USER_INPUT"):
                previous = turns.get(current_player)
                if previous and row.get("created_at"):
                    for message in previous["messages"][1:]:
                        # The log lacks a response-completion clock. The next
                        # player input proves the selected reply was available by then.
                        message["visibleBy"] = row["created_at"]
                current_player = index
                if index not in turns:
                    continue
                request = _AGY_REQUEST.match(row.get("content") or "")
                if not request or not request[1].strip() or row.get("status") != "DONE":
                    raise ValueError(f"没有可归档的 AGY 玩家正文（步骤 {index}）。")
                role, text = "user", request[1]
            elif index in assistants:
                if ((row.get("source"), row.get("type"), row.get("status")) != ("MODEL", "PLANNER_RESPONSE", "DONE")
                        or assistants[index] != current_player or not (row.get("content") or "").strip()):
                    raise ValueError(f"助手步骤 {index} 没有同轮可见答复。")
                role, text = "assistant", row["content"]
            else:
                continue
            if index in found:
                raise ValueError(f"AGY 日志中有重复步骤 {index}。")
            found.add(index)
            turns[current_player]["messages"].append({
                "locator": f"S{index}", "role": role, "time": row.get("created_at"), "text": text,
                "visibleBy": row.get("created_at") if role == "user" else None,
                "truncated": "content" in (row.get("truncated_fields") or ()),
            })
    missing = (turns.keys() | assistants.keys()) - found
    if missing:
        raise ValueError("找不到已选 AGY 步骤 " + ", ".join(map(str, sorted(missing))))
    return {"format": "agy-selected-oc-v1", "turns": [turns[turn] for turn in sorted(turns)]}, checksum.hexdigest()


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("kind", choices=[k for k in KINDS if k not in ("agy", "export")])
    add.add_argument("file", type=Path)
    add.add_argument("--title")
    oc = commands.add_parser("import-oc", help="只导入已核实的 OC 项目会话及能唯一对应的附件")
    oc.add_argument("file", type=Path)
    oc.add_argument("--project-id", default=OC_PROJECT, help="OC 所在 ChatGPT 项目 ID，也可设置 MINGDING_OC_PROJECT_ID。")
    agy = commands.add_parser("import-agy-oc", help="按明确的轮次选择导入 AGY 的 OC 可见聊天正文")
    agy.add_argument("file", type=Path)
    agy.add_argument("--turn", required=True, action="append", help="玩家步骤或玩家步骤:助手步骤")
    agy.add_argument("--title", required=True)
    agy.add_argument("--archive-dir", type=Path, default=ROOT)
    for action in ("inspect-export", "import-export"):
        cmd = commands.add_parser(action)
        cmd.add_argument("file", type=Path)
        if action == "import-export":
            cmd.add_argument("--id", required=True, action="append")
    commands.add_parser("list")
    commands.add_parser("verify")
    find = commands.add_parser("find")
    find.add_argument("text")
    find.add_argument("--kind", choices=KINDS)
    find.add_argument("--limit", type=int, default=10)
    show = commands.add_parser("show")
    show.add_argument("source")
    show.add_argument("locator")
    search = commands.add_parser("search", help="按来源及时间截面检索聊天原话")
    search.add_argument("text")
    search.add_argument("--source", action="append", choices=HISTORY_SOURCES)
    search.add_argument("--source-id")
    search.add_argument("--limit", type=int, default=8)
    inspect = commands.add_parser("inspect", help="打开检索返回的原话与相邻上下文")
    inspect.add_argument("ref_id")
    inspect.add_argument("--offset", type=int, default=0)
    for command in (search, inspect):
        command.add_argument("--as-of")
        command.add_argument("--archive-dir", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.command == "inspect-export":
        for _, conv in conversations(args.file):
            print(conv.get("conversation_id") or conv.get("id"), conv.get("title"))
        return
    if args.command in ("search", "inspect"):
        history = HistorySearch(args.archive_dir)
        try:
            if args.command == "search":
                result = history.search(args.text, sources=args.source, source_id=args.source_id,
                                        as_of=args.as_of, limit=args.limit)
            else:
                result = history.inspect(args.ref_id, as_of=args.as_of, offset=args.offset)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.command == "import-agy-oc":
        try:
            selected, original_sha = select_agy_oc(args.file, args.turn)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        messages = [message for turn in selected["turns"] for message in turn["messages"]]
        source = args.file.resolve()
        origin = f"{source}#steps=" + ",".join(message["locator"][1:] for message in messages)
        data = json.dumps(selected, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with closing(database(args.archive_dir)) as db:
            sid = ingest(db, "agy", args.title, origin, data, ".json", root=args.archive_dir)
        print(json.dumps({"sourceId": sid, "sourceFile": str(source), "sourceFileSHA256": original_sha,
                          "selectionSHA256": digest(data), "locators": [m["locator"] for m in messages],
                          "truncated": [m["locator"] for m in messages if m["truncated"]]},
                         ensure_ascii=False, indent=2))
        return
    if args.command == "import-oc" and not args.project_id.strip():
        parser.error("请用 --project-id 指定项目 ID，或设置 MINGDING_OC_PROJECT_ID。")
    with closing(database()) as db:
        if args.command == "import-oc":
            import_oc(db, args.file, args.project_id.strip())
        elif args.command == "import-export":
            wanted = set(args.id)
            for member, conv in conversations(args.file):
                cid = conv.get("conversation_id") or conv.get("id")
                if cid in wanted:
                    data = json.dumps(conv, ensure_ascii=False).encode()
                    origin = f"{args.file.resolve()}#{member}/{cid}"
                    print(ingest(db, "export", conv.get("title") or cid, origin, data, ".json"))
                    wanted.remove(cid)
            if wanted:
                raise SystemExit("未找到会话 " + ", ".join(sorted(wanted)))
        elif args.command == "add":
            p = args.file.resolve()
            print(ingest(db, args.kind, args.title or p.name, str(p), p.read_bytes(), p.suffix))
        elif args.command == "list":
            for row in db.execute("SELECT id,kind,title FROM sources ORDER BY kind,title"):
                print(*row, sep="  ")
        elif args.command == "verify":
            count = 0
            for sha, raw in db.execute("SELECT DISTINCT sha256, raw_file FROM sources"):
                if digest((ROOT / raw).read_bytes()) != sha:
                    raise SystemExit("原件不匹配 " + sha)
                count += 1
            print("SHA-256 OK", count)
        elif args.command == "show":
            row = db.execute("SELECT body FROM messages WHERE source=? AND locator=?", (args.source, args.locator)).fetchone()
            if not row:
                raise SystemExit("未找到指定消息")
            print(row[0])
        else:
            for sid, title, loc, role, at, body in db.execute("""
                SELECT s.id,s.title,m.locator,m.role,m.at,m.body FROM messages m JOIN sources s ON s.id=m.source
                WHERE (? IS NULL OR s.kind=?) AND instr(m.body,?)>0 ORDER BY s.kind,s.title,m.rowid LIMIT ?
            """, (args.kind, args.kind, args.text, max(1, args.limit))):
                start = max(0, body.index(args.text) - 20)
                print(sid, title, loc, role, at, body[start:start+128].replace("\n", " "))


if __name__ == "__main__":
    cli()
