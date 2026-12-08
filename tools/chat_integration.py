"""生成本机聊天接入文件，或用标准输入输出启动已安装的命定织谱。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path

SERVER_NAME = "mingding-dlc-studio"
SKILL_ROOT = Path("skills") / SERVER_NAME
SKILL_REFERENCE_DIR = SKILL_ROOT / "references"
SKILL_REFERENCE_FILES = (
    SKILL_REFERENCE_DIR / "characters-and-lineage.md",
    SKILL_REFERENCE_DIR / "combat-and-reports.md",
    SKILL_REFERENCE_DIR / "protagonist.md",
    SKILL_REFERENCE_DIR / "events-and-expansions.md",
    SKILL_REFERENCE_DIR / "workshop-and-lorebook-sim.md",
)
SKILL_FILES = (
    SKILL_ROOT / "SKILL.md",
    SKILL_ROOT / "agents" / "openai.yaml",
    *SKILL_REFERENCE_FILES,
)


def collect_skill_files(project_root: Path) -> tuple[Path, ...]:
    """返回需要打包的技能文件列表（含全部必需核心文件与 references/*.md）。"""
    ordered = list(SKILL_FILES)
    seen = set(ordered)
    ref_dir = project_root / SKILL_REFERENCE_DIR
    if ref_dir.is_dir() and ref_dir.resolve() == ref_dir:
        for path in sorted(ref_dir.glob("*.md")):
            relative = SKILL_REFERENCE_DIR / path.name
            if relative not in seen and path.is_file() and path.resolve() == path:
                ordered.append(relative)
                seen.add(relative)
    return tuple(ordered)


def deployment_entry() -> Path:
    entry = Path(__file__).resolve(strict=True)
    src = entry.parents[1] / "src"
    if not (src / "__init__.py").is_file() or not (
        (src / "interface" / "mcp_server.py").is_file() or (src / "mcp_server.py").is_file()
    ):
        raise FileNotFoundError("找不到同一套命定织谱程序。请使用已部署命定织谱的 tools/chat_integration.py。")
    return entry


def quoted(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def generate(destination: Path, port: int | None = None) -> tuple[Path, list[str]]:
    entry = deployment_entry()
    if not sys.executable or not Path(sys.executable).is_file():
        raise FileNotFoundError("找不到当前 Python 解释器。请用这台机器可用的 Python 启动生成器。")
    command = str(Path(sys.executable).absolute())
    args = ["-I", "-X", "utf8", str(entry), "serve"]
    if port is not None:
        args.extend(["--port", str(port)])
    toml_args = ", ".join(quoted(part) for part in args)
    codex = f"[mcp_servers.{SERVER_NAME}]\ncommand = {quoted(command)}\nargs = [{toml_args}]\n"
    agy = json.dumps({"mcpServers": {SERVER_NAME: {"command": command, "args": args}}},
                     ensure_ascii=False, indent=2) + "\n"
    files = {Path("codex-mcp.toml"): codex.encode("utf-8"), Path("agy-mcp.json"): agy.encode("utf-8")}
    project_root = entry.parents[1]
    for relative in collect_skill_files(project_root):
        source = project_root / relative
        if source.resolve() != source or not source.is_file():
            raise FileNotFoundError(f"缺少可直接打包的技能文件 {relative.as_posix()}。")
        files[relative] = source.read_bytes()

    target = destination.expanduser().absolute()
    with ExitStack() as rollback:
        for folder in (
            target,
            target / SKILL_ROOT.parent,
            target / SKILL_ROOT,
            target / SKILL_ROOT / "agents",
            target / SKILL_REFERENCE_DIR,
        ):
            folder.mkdir()
            rollback.callback(folder.rmdir)
        for relative, data in files.items():
            path = target / relative
            with path.open("xb") as stream:
                rollback.callback(path.unlink)
                stream.write(data)
        rollback.pop_all()
    return target, [file.as_posix() for file in files]


def serve(parser: argparse.ArgumentParser) -> None:
    if not sys.flags.isolated:
        parser.error("聊天入口需要 Python 的 -I 隔离模式。请使用生成的配置片段。")
    try:
        root = deployment_entry().parents[1]
        os.chdir(root)
    except OSError as exc:
        parser.exit(1, f"{exc}\n")
    sys.path.insert(0, str(root))
    del sys.argv[1]
    from src.mcp_server import main as mcp_main

    mcp_main()


def main() -> None:
    parser = argparse.ArgumentParser(description="为命定织谱生成 Codex 与 AGY 的本地接入片段。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="按生成的配置启动本地 MCP。")
    build = commands.add_parser("generate", help="把配置片段与共享技能写入一个新目录。")
    build.add_argument("destination", type=Path, help="现有父目录下的新目录。")
    build.add_argument("--port", type=int, help="命定织谱网页当前使用的端口。")
    if sys.argv[1:2] == ["serve"]:
        serve(parser)
        return
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port 必须在 1 到 65535 之间。")
    try:
        destination, files = generate(args.destination, args.port)
    except FileExistsError:
        parser.exit(1, "目标目录已经存在。请选一个新目录。\n")
    except OSError as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps({"directory": str(destination), "files": files}))


if __name__ == "__main__":
    main()
