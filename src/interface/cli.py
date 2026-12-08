"""命定织谱 CLI 入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.protocol.auditor import audit_all
from src.domain.workshop.compiler import compile_compatible_dlc, rollback_last_compile
from src.domain.workshop.merger import three_way_compare
from src.domain.workshop.patches import create_field_patch, list_patches, set_patch_status
from src.interface.reporter import generate_reports
from src.domain.save_advisor import inspect_live_save
from src.core.scanner import DLC_RAW_SNAPSHOT_PATH, scan_all
from src.core.watcher import poll_once, watch_loop
from src.interface.http_server import serve_ui


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="mingding-dlc-auditor", description="命定织谱")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("scan", help="全量扫描实时世界书、canDLC 与 DLC 并建立索引")
    sub.add_parser("audit", help="按 canDLC 与世界书规则基准运行五维审查")
    sub.add_parser("save-check", help="只读核对实时聊天存档中的已激活 DLC 角色与事件")

    rep = sub.add_parser("report", help="生成体检报告与审查数据包")
    rep.add_argument("--pilot", action="store_true", help="突出生成阿尔娜与龙姬扩展首批报告")

    sub.add_parser("patch-list", help="查看当前补丁库列表")
    pa = sub.add_parser("patch-approve", help="审批通过指定补丁")
    pa.add_argument("patch_id")

    comp = sub.add_parser("compile", help="编译独立兼容版 DLC（仅应用已批准补丁）")
    comp.add_argument("--out", type=Path, default=None)

    sub.add_parser("rollback", help="回滚最近一次编译输出")

    du = sub.add_parser("diff-update", help="对比旧原版与新版原版执行三方合并")
    du.add_argument("theirs", type=Path)
    du.add_argument("--base", type=Path, default=DLC_RAW_SNAPSHOT_PATH)

    w = sub.add_parser("watch", help="监听本地文件变更（只读入队，不自动改写）")
    w.add_argument("--once", action="store_true", help="只检查一次")

    ui = sub.add_parser("ui", help="打开命定织谱（仅监听 127.0.0.1）")
    ui.add_argument("--port", type=int, default=18473)
    ui.add_argument("--open", action="store_true", help="自动在浏览器打开")

    args = parser.parse_args()

    if args.cmd == "scan":
        print(json.dumps(scan_all(), ensure_ascii=False, indent=2))
    elif args.cmd == "audit":
        print(json.dumps(audit_all(), ensure_ascii=False, indent=2))
    elif args.cmd == "save-check":
        print(json.dumps(inspect_live_save(), ensure_ascii=False, indent=2))
    elif args.cmd == "report":
        res = generate_reports(pilot_only=args.pilot)
        print(json.dumps({k: str(v) for k, v in res.items()}, ensure_ascii=False, indent=2))
    elif args.cmd == "patch-list":
        print(json.dumps(list_patches(), ensure_ascii=False, indent=2))
    elif args.cmd == "patch-approve":
        p = set_patch_status(args.patch_id, "approved")
        print(f"已审批: {p}")
    elif args.cmd == "compile":
        print(json.dumps(compile_compatible_dlc(output_path=args.out), ensure_ascii=False, indent=2))
    elif args.cmd == "rollback":
        print(f"已回滚自备份: {rollback_last_compile()}")
    elif args.cmd == "diff-update":
        print(json.dumps(three_way_compare(base_dlc_path=args.base, theirs_dlc_path=args.theirs), ensure_ascii=False, indent=2))
    elif args.cmd == "watch":
        if args.once:
            print(json.dumps(poll_once(), ensure_ascii=False, indent=2))
        else:
            watch_loop()
    elif args.cmd == "ui":
        serve_ui(port=args.port, open_browser=args.open)


if __name__ == "__main__":
    main()
