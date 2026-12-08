"""Add one local DSH client bundle without resolving other installed plugins."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .install import atomic_write, digest, installation_lock, local
else:
    from install import atomic_write, digest, installation_lock, local

PLUGIN = "mingding-dlc-studio-sidebar"
FILES = {"package.json": "package.json", "pnpm-lock.yaml": "pnpm-lock.yaml", "installed-lock.yaml": (Path("node_modules") / ".pnpm" / "lock.yaml").as_posix()}
PACKAGE_FILES = ("package.json", "index.js", "client.js", "cordis.patch.yml")


def package_delta(original: bytes, specifier: str, previous: str | None = None) -> bytes:
    manifest = json.loads(original)
    if manifest_bytes(manifest) != original:
        raise ValueError("桌面 package.json 的格式与原生生成格式不同，无法只追加一个包。")
    dependencies = manifest["dependencies"]
    bundles = manifest["dsh"]["profile"]["bundles"]
    if previous is None:
        if PLUGIN in dependencies or PLUGIN in bundles:
            raise ValueError("桌面档案已有同名插件。")
        bundles.append(PLUGIN)
    elif dependencies.get(PLUGIN) != previous or bundles.count(PLUGIN) != 1:
        raise ValueError("正式档案的原侧栏组件与回退记录不一致。")
    dependencies[PLUGIN] = specifier
    return manifest_bytes(manifest)


def manifest_bytes(manifest: dict) -> bytes:
    return (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def lock_delta(original: bytes, specifier: str, version: str, previous: tuple[str, str] | None = None) -> bytes:
    text = original.decode("utf-8")
    if previous is None and PLUGIN in text:
        raise ValueError("桌面锁文件已有同名插件。")
    importer = re.search(r"(?m)^importers:\n(?:\n)?  \.:\n(?:    [^\n]*\n)*?    dependencies:\n((?: {6,}[^\n]*\n)+)", text)
    if importer is None:
        raise ValueError("无法定位锁文件中的桌面根依赖。")
    entry = lock_entry(specifier, version)
    start, end = importer.span(1)
    dependencies = text[start:end]
    if previous is not None:
        before = lock_entry(*previous)
        if dependencies.count(before) != 1:
            raise ValueError("正式锁中的原侧栏组件引用有变动。")
        dependencies = dependencies.replace(before, entry, 1)
    else:
        dependencies += entry
    return (text[:start] + dependencies + text[end:]).encode("utf-8")


def lock_entry(specifier: str, version: str) -> str:
    return (f"      {PLUGIN}:\n        specifier: {link_scalar(specifier)}\n"
            f"        version: {link_scalar(version)}\n")


def link_values(package: Path, profile: Path) -> tuple[str, str]:
    relative = Path(os.path.relpath(package, profile)).as_posix()
    return "link:" + package.as_posix(), "link:" + relative


def link_scalar(value: str) -> str:
    if re.search(r":\s|\s#|[\r\n\t]", value):
        return "'" + value.replace("'", "''") + "'"
    return value


def verify_lock(app: Path, state: Path, manifest: bytes, lock: bytes) -> None:
    runtime = app / "resources/runtime/primary-runtime/dependencies"
    environment = {key: os.environ[key] for key in ("SystemRoot", "ComSpec", "TEMP", "TMP", "PATH", "PATHEXT") if key in os.environ}
    settings = re.findall(rb"(?m)^  ((?:autoInstallPeers|excludeLinksFromLockfile): (?:true|false))$", lock)
    if len(settings) != 2:
        raise ValueError("无法复用桌面原锁文件的 pnpm 设置。")
    with TemporaryDirectory(dir=state, prefix="sidebar-frozen-") as folder:
        stage = Path(folder)
        (stage / "package.json").write_bytes(manifest)
        (stage / "pnpm-lock.yaml").write_bytes(lock)
        (stage / "pnpm-workspace.yaml").write_bytes(b"\n".join(settings) + b"\n")
        (stage / "empty.npmrc").touch()
        environment["npm_config_userconfig"] = str(stage / "empty.npmrc")
        # Verify the already-installed graph. Trust is scoped to this no-install,
        # offline check of the original lock plus one dependency-free local link.
        process = subprocess.run([
            str(runtime / "node/bin/node.exe"), str(runtime / "pnpm/bin/pnpm.mjs"), "install", "--offline",
            "--lockfile-only", "--frozen-lockfile", "--ignore-scripts", "--trust-lockfile", "--store-dir", str(stage / "store"),
        ], cwd=stage, env=environment, capture_output=True, timeout=30)
        if process.returncode != 0:
            errors = sorted(set(re.findall(rb"ERR_PNPM_[A-Z_]+", process.stdout + process.stderr)))
            raise ValueError("隔离冻结锁校验失败。" + ", ".join(code.decode("ascii") for code in errors))
        if (stage / "package.json").read_bytes() != manifest or (stage / "pnpm-lock.yaml").read_bytes() != lock:
            raise ValueError("隔离校验期间文件被重写。")


def profile_paths(home: Path) -> dict[str, Path]:
    profile = local(home, "profiles", "desktop")
    return {name: local(profile, *Path(relative).parts) for name, relative in FILES.items()}


def publish(paths: dict[str, Path], snapshot: Path, *, enable: bool) -> None:
    package = local(snapshot, "package")
    junction = paths["package.json"].parent / "node_modules" / PLUGIN
    old = local(snapshot, "before")
    new = local(snapshot, "after")
    fingerprints = json.loads(local(snapshot, "fingerprints.json").read_bytes())
    previous = fingerprints.get("previous")
    fallback = local(snapshot.parent, previous, "package") if previous is not None else None
    desired_package = package if enable else fallback
    if not enable and fallback is not None:
        old_fingerprints = json.loads(local(fallback.parent, "fingerprints.json").read_bytes())["package"]
        if any(digest(local(fallback, name).read_bytes()) != checksum for name, checksum in old_fingerprints.items()):
            raise ValueError("上一版客户端的回退副本已变化。")
    copies = {group: {name: local(folder, name).read_bytes() for name in fingerprints[group]}
              for group, folder in (("before", old), ("after", new), ("package", package))}
    if any(digest(data) != fingerprints[group][name] for group, files in copies.items() for name, data in files.items()):
        raise ValueError("本机回退副本校验失败。")
    current = {}
    for name, path in paths.items():
        current[name] = path.read_bytes()
        if current[name] not in (copies["before"][name], copies["after"][name]):
            raise ValueError("桌面档案安装后有其他修改。已保留当前配置和回退副本。")
    linked = junction.resolve() if junction.is_junction() else None
    if os.path.lexists(junction) and (linked is None or linked not in (package, fallback)):
        raise ValueError("同名插件目录已由其他安装占用。")
    if desired_package is not None and not desired_package.is_dir():
        raise ValueError("本机回退包不存在。")
    if linked is not None and linked != desired_package:
        junction.rmdir()
    if desired_package is not None and linked != desired_package:
        import _winapi

        _winapi.CreateJunction(str(desired_package), str(junction))
        if not junction.is_junction() or junction.resolve() != desired_package:
            raise ValueError("本地插件目录连接校验失败。")
    order = ("pnpm-lock.yaml", "installed-lock.yaml", "package.json") if enable else tuple(paths)
    for name in order:
        desired = copies["after" if enable else "before"][name]
        if desired != current[name]:
            atomic_write(paths[name], desired, expected=current[name], staging=snapshot)


def prepare(paths: dict[str, Path], app: Path, state: Path, source: Path, baseline: Path | None,
            previous: Path | None = None) -> Path:
    profile = paths["package.json"].parent
    junction = profile / "node_modules" / PLUGIN
    if previous is None and os.path.lexists(junction):
        raise ValueError("同名插件目录已存在。")
    original = {name: path.read_bytes() for name, path in paths.items()}
    previous_values = None
    if previous is not None:
        package_path = local(previous, "package")
        if (not junction.is_junction() or junction.resolve() != package_path or
                any(data != local(previous, "after", name).read_bytes() for name, data in original.items())):
            raise ValueError("正式安装状态已变化。已保留现有配置和原回退副本。")
        previous_values = link_values(package_path, profile)
    if original["pnpm-lock.yaml"] != original["installed-lock.yaml"]:
        raise ValueError("桌面档案的两份现用锁尚未一致。")
    if baseline is not None and any((baseline / name).read_bytes() != (profile / name).read_bytes()
                                    for name in ("package.json", "pnpm-lock.yaml", "cordis.yml", "cordis.patch.yml")):
        raise ValueError("桌面档案与既有回退基线不一致。")
    runtime = json.loads((app / "resources/runtime/primary-runtime/runtime.json").read_bytes())
    package = {name: (source / name).read_bytes() for name in PACKAGE_FILES}
    manifest = json.loads(package["package.json"])
    if (manifest["name"] != PLUGIN or manifest.get("dependencies") or manifest.get("scripts")
            or manifest["engines"]["dsh"] != runtime["desktopVersion"]):
        raise ValueError("此方案需使用版本匹配且没有依赖或安装脚本的本地命定织谱侧栏包。")

    from uuid import uuid4

    snapshot = local(state, f"sidebar-local-{uuid4().hex[:12]}")
    specifier, version = link_values(snapshot / "package", profile)
    revision = package_delta(original["package.json"], specifier, previous_values[0] if previous_values else None)
    updated_lock = lock_delta(original["pnpm-lock.yaml"], specifier, version, previous_values)
    snapshot.mkdir(mode=0o700)
    for directory, files in (("before", original), ("after", {"package.json": revision, "pnpm-lock.yaml": updated_lock,
                                  "installed-lock.yaml": updated_lock}), ("package", package)):
        target = local(snapshot, directory)
        target.mkdir()
        for name, data in files.items():
            (target / name).write_bytes(data)
    try:
        verify_lock(app, state, original["package.json"], original["pnpm-lock.yaml"])
    except ValueError as exc:
        raise ValueError(f"开工清单和锁：{exc}") from exc
    try:
        verify_lock(app, state, revision, updated_lock)
    except ValueError as exc:
        raise ValueError(f"候选清单和锁：{exc}") from exc
    (snapshot / "fingerprints.json").write_bytes(manifest_bytes({
        "before": {name: digest(data) for name, data in original.items()},
        "after": {name: digest((snapshot / "after" / name).read_bytes()) for name in original},
        "package": {name: digest(data) for name, data in package.items()},
        **({"previous": previous.name} if previous is not None else {}),
    }))
    return snapshot


def snapshot_of(path: Path, state: Path) -> Path | None:
    return local(state, json.loads(path.read_bytes())["snapshot"]) if path.is_file() else None


def previous_of(snapshot: Path) -> str | None:
    return json.loads(local(snapshot, "fingerprints.json").read_bytes()).get("previous")


def package_version(snapshot: Path) -> str:
    return json.loads(local(snapshot, "package", "package.json").read_bytes())["version"]


def require_desktop_closed() -> None:
    process = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq DeepSeek Harness.exe"],
                             capture_output=True, text=True, encoding="mbcs", errors="replace", timeout=12)
    if process.returncode != 0:
        raise ValueError("无法核对 DSH 是否已经自然退出。")
    if any(row and row[0].casefold() == "deepseek harness.exe" for row in csv.reader(process.stdout.splitlines())):
        raise ValueError("DSH 仍在运行。候选保留为待激活，当前登记已保留。")


def main() -> None:
    parser = argparse.ArgumentParser(description="离线登记或撤销这一个 DeepSeek Harness 侧栏组件。")
    parser.add_argument("action", choices=("install", "stage", "activate", "rollback", "status"))
    parser.add_argument("--dsh-home", type=Path, default=Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh"))
    parser.add_argument("--app", type=Path, help="运行冻结锁校验的现装 DSH 目录。")
    parser.add_argument("--baseline", type=Path, help="可选，上一份正式配置的只读备份目录。")
    args = parser.parse_args()
    try:
        home = args.dsh_home.resolve(strict=True)
        state = local(home, ".mingding-dlc-studio")
        paths = profile_paths(home)
        active = local(state, "sidebar-active.json")
        staged = local(state, "sidebar-staged.json")
        if args.action == "status":
            manifest = json.loads(paths["package.json"].read_bytes())
            junction = paths["package.json"].parent / "node_modules" / PLUGIN
            current = snapshot_of(active, state)
            candidate = snapshot_of(staged, state)
            has_link = junction.is_junction()
            active_version = package_version(current) if current and has_link and junction.resolve() == current / "package" else None
            print(json.dumps({"dependency": PLUGIN in manifest["dependencies"],
                              "bundle": PLUGIN in manifest["dsh"]["profile"]["bundles"],
                              "junction": has_link, "rollback": current is not None, "staged": candidate is not None,
                              "activeVersion": active_version, "stagedVersion": package_version(candidate) if candidate else None}))
            return
        with installation_lock(state):
            current = snapshot_of(active, state)
            if args.action == "stage":
                if current is None or args.app is None:
                    raise ValueError("请先完成客户端登记，再用 --app 指定现装 DSH 目录准备更新。")
                snapshot = prepare(paths, args.app.resolve(strict=True), state, Path(__file__).resolve().parent / "sidebar",
                                   args.baseline, previous=current)
                atomic_write(staged, manifest_bytes({"snapshot": snapshot.name}))
            elif args.action == "activate":
                snapshot = snapshot_of(staged, state)
                if snapshot is None:
                    raise ValueError("尚无待激活的客户端更新。")
                if current is None or current.name not in (previous_of(snapshot), snapshot.name):
                    raise ValueError("待激活包的上一个版本与正式登记不一致。")
                require_desktop_closed()
                try:
                    publish(paths, snapshot, enable=True)
                except (OSError, ValueError):
                    publish(paths, snapshot, enable=False)
                    raise
                atomic_write(active, manifest_bytes({"snapshot": snapshot.name}))
                staged.unlink()
            elif args.action == "rollback" and current is None:
                print("没有由本工具登记的侧栏组件")
                return
            else:
                require_desktop_closed()
                snapshot = current
                if snapshot is None:
                    if args.app is None:
                        raise ValueError("请用 --app 指定现装 DSH 目录。")
                    snapshot = prepare(paths, args.app.resolve(strict=True), state, Path(__file__).resolve().parent / "sidebar", args.baseline)
                    atomic_write(active, manifest_bytes({"snapshot": snapshot.name}))
                publish(paths, snapshot, enable=args.action == "install")
                if args.action == "rollback":
                    previous = previous_of(snapshot)
                    if previous is None:
                        active.unlink()
                    else:
                        atomic_write(active, manifest_bytes({"snapshot": previous}))
            print(json.dumps({"action": args.action, "snapshot": snapshot.name, "profile": "desktop"}))
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
