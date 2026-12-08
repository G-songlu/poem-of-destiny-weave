"""Windows 便捷启动器：支持无黑框运行、单实例防重复打开与桌面快捷方式生成。"""

from __future__ import annotations

import argparse
import ctypes
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from src.core.safety import CONFIG_PATH, PROJECT_ROOT
from src.core.studio_runtime import build_fingerprint, port_is_listening, probe, request_restart, studio_url

LOG_PATH = PROJECT_ROOT / "data" / "reports" / "studio_runtime.log"


def _ensure_streams() -> None:
    """当通过 pythonw/pyw 无控制台启动时，将 stdout/stderr 重定向到本地日志避免打印报错。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log_fp = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_fp
    if sys.stderr is None:
        sys.stderr = log_fp


def _show_msg(title: str, text: str, *, is_error: bool = False) -> None:
    if sys.platform == "win32":
        flags = 0x10 if is_error else 0x40
        try:
            ctypes.windll.user32.MessageBoxW(0, str(text), str(title), flags)
            return
        except Exception:
            pass
    print(f"[{title}] {text}")


def launch_studio(
    *, port: int = 18473, open_browser: bool = True, check_only: bool = False, restart: bool = False,
    interactive_setup: bool = False,
) -> None:
    _ensure_streams()
    from src.interface.http_server import serve_ui  # 提前验证核心模块可导入

    build = build_fingerprint()
    if check_only:
        print(f"LAUNCHER_CHECK_OK {build}")
        return

    existing = probe(port)
    if existing and not restart and existing.get("build") == build:
        url = studio_url(port)
        if open_browser:
            webbrowser.open(url)
        print(f"命定织谱已运行: {url}")
        return
    if not existing and port_is_listening(port):
        raise RuntimeError(f"端口 {port} 被未能识别的服务占用。请确认原窗口或由它自己的启动方式关闭。")
    if interactive_setup and not CONFIG_PATH.exists():
        from tools.tavern_setup import select_sources

        try:
            if not select_sources():
                return
        except RuntimeError as exc:
            print(f"未能打开酒馆目录选择窗口，将以空源模式启动：{exc}", file=sys.stderr, flush=True)
    if existing:
        request_restart(port, existing)
    serve_ui(port=port, open_browser=open_browser, exact_port=True, build=build)


def create_desktop_shortcut(*, target_dir: Path | None = None, show_dialog: bool = True,
                            refresh_icon: bool = False) -> Path:
    """在桌面（或指定目录）生成无黑框「命定织谱」快捷方式。"""
    _ensure_streams()
    pyw = shutil.which("pyw")
    if pyw:
        exe_path = pyw
        args = "-3 -X utf8 -m src.launcher"
    else:
        sibling = Path(sys.executable).with_name("pythonw.exe")
        exe_path = str(sibling) if sibling.is_file() else shutil.which("pythonw") or sys.executable
        args = "-X utf8 -m src.launcher"

    out_dir_ps = (
        f"$d = '{str(target_dir.resolve()).replace(chr(39), chr(39) * 2)}'"
        if target_dir is not None
        else "$d = [Environment]::GetFolderPath('Desktop')"
    )
    if target_dir is not None:
        target_dir.mkdir(parents=True, exist_ok=True)

    icon_path = (PROJECT_ROOT / "web" / "assets" / "studio.ico").resolve()
    if not icon_path.is_file():
        raise FileNotFoundError(icon_path)
    icon_location = str(icon_path).replace("'", "''") + ",0"
    working_dir = str(PROJECT_ROOT).replace("'", "''")
    ps_lines = [
        "$ErrorActionPreference = 'Stop'",
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)",
        "$ws = New-Object -ComObject WScript.Shell",
        out_dir_ps,
        "$lnkPath = Join-Path $d '命定织谱.lnk'",
        "$oldLnkPath = Join-Path $d '命定之诗 DLC 创作台.lnk'",
        "if (!(Test-Path -LiteralPath $lnkPath) -and (Test-Path -LiteralPath $oldLnkPath -PathType Leaf)) {",
        "  $oldShortcut = $ws.CreateShortcut($oldLnkPath)",
        f"  if ($oldShortcut.WorkingDirectory -eq '{working_dir}') {{ Move-Item -LiteralPath $oldLnkPath -Destination $lnkPath }}",
        "}",
    ]
    if refresh_icon:
        ps_lines.append("if (!(Test-Path -LiteralPath $lnkPath -PathType Leaf)) { throw '未找到命定织谱快捷方式' }")
        ps_lines.append("$s = $ws.CreateShortcut($lnkPath)")
        ps_lines.append(f"if ($s.WorkingDirectory -ne '{working_dir}') {{ throw '快捷方式指向其他工作区' }}")
    else:
        ps_lines.extend([
            "$s = $ws.CreateShortcut($lnkPath)",
            f"$s.TargetPath = '{exe_path.replace(chr(39), chr(39) * 2)}'",
            f"$s.Arguments = '{args}'",
            f"$s.WorkingDirectory = '{working_dir}'",
        ])
    ps_lines.extend([
        "$s.Description = '命定织谱（无黑框直开网页）'",
        f"$s.IconLocation = '{icon_location}'",
        "$s.Save()",
        "Write-Output $lnkPath",
    ])
    cp = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", "\n".join(ps_lines)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )

    created_path = Path((cp.stdout or "").strip().splitlines()[-1])
    if not created_path.exists():
        raise RuntimeError(f"快捷方式未生成: {created_path}")

    if show_dialog and not refresh_icon:
        _show_msg("快捷方式已就绪", f"已在桌面创建快捷方式：\n{created_path}\n\n以后直接双击桌面图标即可无黑框打开网页。")
    print(f"SHORTCUT_CREATED: {created_path}")
    return created_path


def main() -> None:
    parser = argparse.ArgumentParser(description="命定织谱启动器")
    parser.add_argument("--port", type=int, default=18473)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--restart", action="store_true", help="有序重启指定端口上的本项目服务")
    parser.add_argument("--shortcut", action="store_true")
    parser.add_argument("--refresh-shortcut-icon", action="store_true", help="刷新命定织谱快捷方式的名称与图标")
    parser.add_argument("--shortcut-dir", type=Path, default=None)
    parser.add_argument("--no-dialog", action="store_true")
    args = parser.parse_args()

    if args.shortcut or args.refresh_shortcut_icon or args.shortcut_dir is not None:
        create_desktop_shortcut(target_dir=args.shortcut_dir, show_dialog=not args.no_dialog,
                                refresh_icon=args.refresh_shortcut_icon)
        return

    try:
        launch_studio(port=args.port, open_browser=not args.no_open, check_only=args.check, restart=args.restart,
                      interactive_setup=not (args.no_dialog or args.no_open or args.restart))
    except Exception as exc:
        if not args.no_dialog:
            _show_msg("命定织谱启动失败", str(exc), is_error=True)
        raise


if __name__ == "__main__":
    main()
