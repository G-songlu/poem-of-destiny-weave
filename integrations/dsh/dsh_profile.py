"""Print a desktop profile patch for DeepSeek Harness."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def profile_patch(deployment: Path, python: Path, port: int | None = None) -> str:
    entry = deployment.resolve() / "tools" / "chat_integration.py"
    if not entry.is_file():
        raise FileNotFoundError("找不到命定织谱的 tools/chat_integration.py。请指定命定织谱安装目录。")
    if not python.is_file():
        raise FileNotFoundError("找不到 Python 解释器。请用安装命定织谱时使用的 Python 运行。")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("--port 必须在 1 到 65535 之间。")

    command = json.dumps(str(python.absolute()), ensure_ascii=False)
    args = ["-I", "-X", "utf8", str(entry), "serve"]
    if port is not None:
        args.extend(["--port", str(port)])
    return (
        "- insert:\n"
        "    - id: mcp-mingding-dlc-studio\n"
        "      name: '@deepseek-ai/dsh-mcp-client'\n"
        "      config:\n"
        "        serverName: mingding-dlc-studio\n"
        "        transport: stdio\n"
        f"        command: {command}\n"
        f"        args: {json.dumps(args, ensure_ascii=False)}\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="显示可添加到 DeepSeek Harness 档案的命定织谱 MCP 配置片段。")
    parser.add_argument("--deployment", type=Path, default=Path(__file__).resolve().parents[2], help="命定织谱安装目录。")
    parser.add_argument("--port", type=int, help="命定织谱网页版正在使用的本机端口。")
    args = parser.parse_args()
    try:
        sys.stdout.write(profile_patch(args.deployment, Path(sys.executable), args.port))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
