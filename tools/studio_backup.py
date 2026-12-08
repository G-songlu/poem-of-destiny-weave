"""命定织谱工作区备份和恢复入口。"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile

from src.core.safety import PROJECT_ROOT, SecurityViolationError
from src.core.studio_backup import RESTORED_LAUNCHER, BackupChanged, create_backup, restore_backup, verify_backup


def main() -> None:
    parser = argparse.ArgumentParser(description="备份命定织谱，或在独立目录中核验并恢复。")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="备份本机的命定织谱工作资料")
    create.add_argument("--output", type=Path, help="一个新的 ZIP 路径，默认为 data/backups 下的时间戳文件")
    create.add_argument("--workspace", type=Path, default=PROJECT_ROOT, help="另一个命定织谱工作区的路径")
    create.add_argument("--with-program", action="store_true", help="将此版本程序和工作资料一起存入备份，供今后回退")
    inspect = commands.add_parser("inspect", help="逐个核验备份文件并查看来源指纹")
    inspect.add_argument("archive", type=Path, help="命定织谱备份 ZIP")
    restore = commands.add_parser("restore", help="核验并恢复到一个新的可启动目录")
    restore.add_argument("archive", type=Path, help="命定织谱备份 ZIP")
    restore.add_argument("--destination", type=Path, help="新的恢复目录，默认为 data/backups 下的时间戳目录")
    program = restore.add_mutually_exclusive_group()
    program.add_argument("--current-program", action="store_true", help="用当前程序打开备份资料，在新目录试用新版")
    program.add_argument("--program", type=Path, help="使用另存的旧程序 ZIP")
    restore.add_argument("--program-sha256", help="旧程序 ZIP 留档时记录的 SHA-256")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    try:
        if args.command == "create":
            path = (args.output or args.workspace / "data" / "backups" / f"studio-{stamp}.zip").resolve()
            manifest = create_backup(path, workspace=args.workspace, with_program=args.with_program)
            result = {"archive": str(path), "files_saved": len(manifest["files"]),
                      "program_files_saved": len(manifest.get("program", {})), "sources": manifest["sources"]}
        elif args.command == "inspect":
            result = verify_backup(args.archive)
        else:
            destination = (args.destination or PROJECT_ROOT / "data" / "backups" / f"restored-{stamp}").resolve()
            manifest = restore_backup(args.archive, destination, use_current_program=args.current_program,
                                      program_archive=args.program, program_sha256=args.program_sha256)
            selected = "archive" if args.program else "backup" if manifest["version"] == 2 and not args.current_program else "current"
            result = {"destination": str(destination), "files_restored": len(manifest["files"]),
                      "launcher": str(destination / RESTORED_LAUNCHER), "program_source": selected, "sources": manifest["sources"]}
    except (BackupChanged, BadZipFile, OSError, SecurityViolationError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
