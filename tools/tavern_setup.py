"""首次接入玩家明确选择的本机酒馆，只创建命定织谱自己的来源配置。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.core.safety import ALLOWED_WRITE_ROOTS, CONFIG_PATH, PROJECT_ROOT, filesystem_path, resolve_local_path
from src.core.worldbook_discovery import character_card, read_worldbook

from .chat_integration import quoted


def _filename(value: str, suffix: str) -> str:
    forbidden = '<>:"/\\|?*'
    if (not value or value.startswith(".") or value != value.strip() or value.endswith(".")
            or any(char in forbidden or ord(char) < 32 for char in value)):
        raise ValueError(f"请输入对应目录下的文件名。收到：{value!r}")
    return value if value.lower().endswith(suffix) else value + suffix


def _local_file(root: Path, folder: Path, name: str) -> str:
    relative = folder / name
    path = resolve_local_path(root / relative)
    if not path.is_relative_to(root) or not filesystem_path(path).is_file():
        raise ValueError(f"所选酒馆目录内找不到这个文件：{relative}")
    return relative.as_posix()


def _write_new_config(target: Path, content: str) -> None:
    target = filesystem_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
        pending = filesystem_path(Path(stream.name))
    try:
        pending.write_text(content, encoding="utf-8")
        if os.name == "nt":
            pending.rename(target)
        else:
            os.link(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def _configured_sources(root: Path, card: str, books: dict[str, str], save: str | None) -> dict[str, str]:
    card_file = _filename(card, ".json" if card.lower().endswith(".json") else ".png")
    card_path = _local_file(root, Path("characters"), card_file)
    chats = Path("chats", Path(card_file).stem)
    document = character_card(filesystem_path(root / card_path).read_bytes())
    data = document.get("data") or {}
    if not (root / chats).is_dir() and isinstance(data.get("name"), str):
        try:
            card_name = _filename(data["name"], "")
        except ValueError:
            pass
        else:
            chats = Path("chats", card_name)
    sources = {"chats_dir": chats.as_posix()}
    if filesystem_path(root / "settings.json").is_file():
        sources["settings_file"] = _local_file(root, Path(), "settings.json")
    for role, value in books.items():
        sources[role] = _local_file(root, Path("worlds"), _filename(value, ".json"))
    if "official_worldbook" not in sources:
        world = (data.get("extensions") or {}).get("world")
        if isinstance(world, str) and world:
            try:
                selected = _local_file(root, Path("worlds"), _filename(world, ".json"))
                if read_worldbook(root / selected).get("entries"):
                    sources["official_worldbook"] = selected
            except (ValueError, OSError):
                pass
        if "official_worldbook" not in sources and data.get("character_book"):
            if read_worldbook(root / card_path)["entries"]:
                sources["official_worldbook"] = card_path
    if not (sources.get("official_worldbook") or sources.get("primary_dlc")):
        raise ValueError("这张卡未附世界书。请选择官方世界书或已安装的 DLC 合集。")
    if save is not None:
        sources["primary_chat"] = _local_file(root, chats, _filename(save, ".jsonl"))
    dlc = sources.get("primary_dlc")
    if not dlc:
        return sources
    payload = json.loads(filesystem_path(root / dlc).read_bytes())
    entries = payload.get("entries") if isinstance(payload, dict) else None
    if not isinstance(entries, dict) or not entries or any(
        not isinstance(entry, dict) or str(entry.get("uid")) != key for key, entry in entries.items()
    ):
        raise ValueError(f"{dlc} 缺少完整的现装合集条目。请选酒馆 worlds 里的实际合集。")
    return sources


def detect_data_roots():
    home = Path.home()
    candidates = []
    if roaming := os.environ.get("APPDATA"):
        candidates.append(Path(roaming) / "com.tauritavern.client/data/default-user")
    if xdg_data := os.environ.get("XDG_DATA_HOME"):
        candidates.append(Path(xdg_data) / "com.tauritavern.client/data/default-user")
    candidates.extend((
        home / "Library/Application Support/com.tauritavern.client/data/default-user",
        home / ".local/share/com.tauritavern.client/data/default-user",
    ))
    for base in (Path.cwd(), Path.cwd().parent, home, home / "Documents"):
        candidates.extend((base / "data/default-user", base / "SillyTavern/data/default-user",
                           base / "SillyTavern/public"))
    return list(dict.fromkeys(resolve_local_path(p) for p in candidates if (p / "characters").is_dir()))


def _check_parser():
    try:
        subprocess.run(["node", "--input-type=module", "-e", "import './vendor/acorn.mjs'"],
                       cwd=PROJECT_ROOT / "node_helper", capture_output=True, check=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        print("扫描技能需要 Node.js，请安装 Node.js LTS 后重新打开命定织谱。", file=sys.stderr)
    except (OSError, subprocess.SubprocessError):
        print("内置解析器未能启动。请检查 Node.js，或重新解压完整的命定织谱。", file=sys.stderr)


def create_config(data_root: Path, card: str, books: dict[str, str], save: str | None = None) -> None:
    directory = resolve_local_path(CONFIG_PATH.parent)
    root = resolve_local_path(data_root)
    if (directory != CONFIG_PATH.parent or directory.is_relative_to(root)
            or any(root.is_relative_to(path) for path in (*ALLOWED_WRITE_ROOTS, directory))):
        raise ValueError("请把命定织谱放在与酒馆用户数据分开的目录，再接入来源。")
    if filesystem_path(CONFIG_PATH).exists():
        raise FileExistsError("此命定织谱已有来源配置。")
    sources = _configured_sources(root, card, books, save)
    _check_parser()
    content = ["[tauritavern]", f"live_data_root = {quoted(root.as_posix())}", 'mode = "readonly"',
               "", "[sources]", *(f"{role} = {quoted(path)}" for role, path in sources.items()),
               "", "[protected_oc]", "lock_local_native = true", "protected_names = []", ""]
    _write_new_config(CONFIG_PATH, "\n".join(content))


def select_sources() -> bool:
    """双击首次启动时从磁盘选取原件。取消任一步均不写配置。"""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except ImportError as exc:
        raise RuntimeError("当前 Python 缺少文件选择窗口。可用 tools.tavern_setup 的命令行入口连接酒馆。") from exc

    window = tk.Tk()
    window.withdraw()
    try:
        roots = detect_data_roots()
        card_path = filedialog.askopenfilename(parent=window, title="首次连接酒馆 · 选择 characters 里的命定之诗角色卡",
                                               initialdir=str(roots[0] / "characters") if roots else None,
                                               filetypes=[("酒馆角色卡", "*.png *.json")])
        if not card_path:
            return False
        card = resolve_local_path(card_path)
        if card.parent.name.casefold() != "characters":
            messagebox.showerror("未连接酒馆", "请在酒馆用户目录的 characters 文件夹里选择已安装的角色卡。", parent=window)
            return False
        root = card.parent.parent
        while True:
            book_path = filedialog.askopenfilename(parent=window, initialdir=str(root / "worlds" if (root / "worlds").is_dir() else root),
                                                   title="选择现装 DLC 合集（纯官方安装请点取消跳过）",
                                                   filetypes=[("酒馆世界书", "*.json")])
            if not book_path:
                try:
                    create_config(root, card.name, {})
                except ValueError as exc:
                    messagebox.showerror("未连接酒馆", str(exc), parent=window)
                    return False
                return True
            book = resolve_local_path(book_path)
            try:
                if book.parent != root / "worlds":
                    raise ValueError("请选择同一酒馆用户目录 worlds 里的现装 DLC 合集。")
                create_config(root, card.name, {"primary_dlc": book.name})
            except ValueError as exc:
                messagebox.showerror("未连接酒馆", str(exc), parent=window)
                continue
            return True
    finally:
        window.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="命定织谱接入本机酒馆，建立 config 目录中的 sources.toml。酒馆来源只读。")
    parser.add_argument("--data-root", type=Path,
                        help="当前酒馆用户的完整数据目录。它直接包含 characters 和 worlds。")
    parser.add_argument("--card", required=True, help="characters 中游戏卡的 PNG 文件名。")
    parser.add_argument("--dlc", help="worlds 中现装 DLC 合集的 JSON 文件名（可选）。")
    parser.add_argument("--official", help="worlds 中官方世界书的 JSON 文件名。")
    parser.add_argument("--rules", help="worlds 中 canDLC 协议的 JSON 文件名。")
    parser.add_argument("--archive", help="worlds 中角色档案的 JSON 文件名。")
    parser.add_argument("--database", help="可选，已安装的扩展数据库世界书 JSON 文件名。")
    parser.add_argument("--summary", help="剧情总结世界书的 JSON 文件名。")
    parser.add_argument("--save", help="该卡的 chats 文件夹中，作为当前存档的 JSONL 文件名。")
    args = parser.parse_args()
    try:
        books = {"primary_dlc": args.dlc, "official_worldbook": args.official, "candlc_framework": args.rules,
                 "char_archive_book": args.archive, "database_worldbook": args.database, "summary_worldbook": args.summary}
        root = args.data_root
        if root is None:
            roots = detect_data_roots()
            if len(roots) != 1:
                raise ValueError("请用 --data-root 指定包含 characters 的目标酒馆目录。")
            root = roots[0]
        create_config(root, args.card, {role: value for role, value in books.items() if value is not None}, args.save)
    except FileExistsError:
        parser.exit(1, "已存在 config 目录中的 sources.toml。请在该文件中调整已有来源。\n")
    except (OSError, ValueError, RecursionError) as exc:
        parser.exit(1, f"酒馆接入失败。{exc}\n")
    print("已建立 config 目录中的 sources.toml。现在可以打开命定织谱，或生成普通聊天的接入文件。")


if __name__ == "__main__":
    main()
