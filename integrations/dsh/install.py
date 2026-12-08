"""Manage the studio skill and its Desktop MCP profile entry."""

from __future__ import annotations

import argparse
import base64
import codecs
import json
import os
import re
import sys
import uuid
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

if __package__:
    from .dsh_profile import profile_patch
else:
    from dsh_profile import profile_patch

NAME = "mingding-dlc-studio"
BEGIN = b"# BEGIN mingding-dlc-studio managed entry"
END = b"# END mingding-dlc-studio managed entry"


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def local(root: Path, *parts: str) -> Path:
    path = root.joinpath(*parts)
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("安装路径包含重定向。请指定实际 DSH 用户目录。")
    return path


def read(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def atomic_write(path: Path, data: bytes, *, expected: bytes | None = None, staging: Path | None = None,
                 expect_absent: bool = False) -> None:
    with NamedTemporaryFile(dir=staging or path.parent, prefix=f".{NAME}-", delete=False) as handle:
        temp = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        if expect_absent:
            # Publish an added chapter without replacing a file created since the preflight read.
            if os.name == "nt":
                os.rename(temp, path)
            else:
                os.link(temp, path)
            return
        if expected is not None and path.read_bytes() != expected:
            raise ValueError("DSH 配置在操作期间发生变化。请先关闭配置编辑器再重试。")
        if os.name == "nt" and expected is not None:
            import ctypes
            from ctypes import wintypes

            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
            replace.restype = wintypes.BOOL
            if not replace(str(path), str(temp), None, 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            if expected is not None:
                temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def installation_lock(state: Path):
    state.mkdir(mode=0o700, exist_ok=True)
    with local(state, "lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("另一项 DSH 命定织谱安装、更新或回退正在进行。") from exc
        yield


def skill_files(folder: Path) -> dict[str, bytes]:
    files = {}
    if not folder.exists():
        return files
    if not folder.is_dir():
        raise ValueError("技能目录已被其他文件占用。")
    for resource in sorted(folder.rglob("*")):
        relative = resource.relative_to(folder)
        local(folder, *relative.parts)
        if resource.is_file():
            files[relative.as_posix()] = resource.read_bytes()
        elif not resource.is_dir():
            raise ValueError("技能目录中有无法安全处理的文件。")
    return files


def hashes(files: dict[str, bytes]) -> dict[str, str]:
    return {name: digest(data) for name, data in files.items()}


def pending_skill_files(receipt: dict) -> dict[str, str]:
    files = receipt.get("pendingSkillFiles", {})
    if "pendingSkillSHA256" in receipt:  # 单文件更新的旧回执
        return {"SKILL.md": receipt["pendingSkillSHA256"]}
    return files


def patch_block(original: bytes, settings: str) -> tuple[bytes, bytes]:
    text = original.decode("utf-8-sig")
    significant = [row for row in text.splitlines() if row.strip() and not row.lstrip().startswith("#")]
    if significant and significant[0].strip() == "---":
        significant.pop(0)
    if (significant and not significant[0].startswith("- ")) or any(
        row in ("---", "...") for row in significant
    ):
        raise ValueError("桌面补丁需要单份根级 YAML 列表。可先显示配置片段，通过宿主保存。")
    existing_newline = re.search(rb"\r\n|\n|\r", original)
    newline = existing_newline.group() if existing_newline else b"\n"
    needs_separator = original not in (b"", codecs.BOM_UTF8) and not original.endswith((b"\r", b"\n"))
    separator = newline if needs_separator else b""
    block = BEGIN + b"\n" + settings.encode("utf-8") + END + b"\n"
    return separator, separator + block.replace(b"\n", newline)


def strip_managed(data: bytes, managed: bytes, separator: bytes) -> bytes:
    if data.count(managed) != 1 or data.count(BEGIN) != 1 or data.count(END) != 1:
        raise ValueError("命定织谱配置片段已变化。请核对 DSH 用户目录中的回退材料。")
    before, _, after = data.partition(managed)
    if not separator and before not in (b"", codecs.BOM_UTF8) and not before.endswith((b"\n", b"\r")):
        raise ValueError("命定织谱配置片段已离开原来的行边界。")
    return before + (separator if after else b"") + after


REFERENCE_NAMES = (
    "characters-and-lineage.md", "combat-and-reports.md", "events-and-expansions.md",
    "protagonist.md", "workshop-and-lorebook-sim.md",
)


def configuration_state(home: Path) -> dict[str, bool | int]:
    profile = ("profiles", "desktop")
    patch = local(home, *profile, "cordis.patch.yml")
    skill = local(home, "skills", NAME)
    files = skill_files(skill)
    layers = (patch, local(home, *profile, "cordis.yml"), local(home, "cordis.patch.yml"))
    return {
        "skillFileCount": len(files),
        "referencesPresent": all(f"references/{name}" in files for name in REFERENCE_NAMES),
        "desktopPatch": patch.is_file(),
        "serverNamePresent": any(NAME.encode() in read(layer) for layer in layers),
        "officialClientEntryPresent": any(b"@deepseek-ai/dsh-mcp-client" in read(layer) for layer in layers),
        "userSkillPresent": local(home, "skills", NAME, "SKILL.md").is_file(),
        "managedEntryPresent": BEGIN in read(patch),
        "managedReceiptPresent": local(home, f".{NAME}", "active.json").is_file(),
    }


def install(home: Path, deployment: Path, port: int | None) -> str:
    settings = profile_patch(deployment, Path(sys.executable), port)
    source = skill_files(local(deployment, "skills", NAME))
    if "SKILL.md" not in source:
        raise FileNotFoundError("部署目录缺少命定织谱共享技能。")
    state = local(home, f".{NAME}")
    with installation_lock(state):
        target = local(home, "skills", NAME)
        patch = local(home, "profiles", "desktop", "cordis.patch.yml")
        receipt_path = local(state, "active.json")
        current = patch.read_bytes()
        if receipt_path.is_file():
            receipt = json.loads(receipt_path.read_bytes())
            if pending_skill_files(receipt):
                raise ValueError("请先用 update-skill 完成未结束的技能更新，或执行 rollback。")
            if receipt["settingsSHA256"] != digest(settings.encode("utf-8")) or receipt["skillFiles"] != hashes(source):
                raise ValueError("已有命定织谱安装。请先回退，再接入另一套部署。")
            if receipt["phase"] == "rolling-back":
                raise ValueError("请先完成未结束的回退。")
        else:
            if target.exists() or configuration_state(home)["serverNamePresent"]:
                raise ValueError("已有同名档案技能或服务器。请先核对它的来源。")
            separator, managed = patch_block(current, settings)
            backup = local(state, f"before-{uuid.uuid4().hex}.yml")
            with backup.open("xb") as handle:
                handle.write(current)
                handle.flush()
                os.fsync(handle.fileno())
            receipt = {"beforeSHA256": digest(current), "backup": backup.name, "phase": "installing",
                       "settingsSHA256": digest(settings.encode("utf-8")), "skillFiles": hashes(source),
                       "separator": base64.b64encode(separator).decode(), "managed": base64.b64encode(managed).decode()}
            atomic_write(receipt_path, json.dumps(receipt).encode("utf-8"))

        managed = base64.b64decode(receipt["managed"])
        if BEGIN in current or END in current:
            strip_managed(current, managed, base64.b64decode(receipt["separator"]))
        elif receipt["phase"] == "installed" or digest(current) != receipt["beforeSHA256"]:
            raise ValueError("桌面配置已有变化。请核对回退材料。")
        if target.exists():
            if hashes(skill_files(target)) != receipt["skillFiles"]:
                raise ValueError("已安装的技能内容有变化。请核对后再试。")
        elif receipt["phase"] == "installed":
            raise ValueError("原安装的技能目录已变化。请核对回退材料。")
        else:
            target.parent.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=state, prefix="skill-stage-") as temporary:
                staged = Path(temporary) / NAME
                for relative, data in source.items():
                    file = staged / relative
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(data)
                os.rename(staged, target)
        if BEGIN not in current:
            atomic_write(patch, current + managed, expected=current, staging=state)
        if receipt["phase"] == "installed":
            return "已安装"
        receipt["phase"] = "installed"
        atomic_write(receipt_path, json.dumps(receipt).encode("utf-8"))
        return "安装完成"


def update_skill(home: Path, deployment: Path) -> str:
    source_folder = local(deployment, "skills", NAME)
    source = {"SKILL.md": local(source_folder, "SKILL.md").read_bytes()}
    references = local(source_folder, "references")
    for path in sorted(references.glob("*.md")):
        if path.is_file():
            source[f"references/{path.name}"] = local(references, path.name).read_bytes()
    metadata = local(source_folder, "agents", "openai.yaml")
    if metadata.is_file():
        source["agents/openai.yaml"] = metadata.read_bytes()
    state = local(home, f".{NAME}")
    if not state.is_dir():
        raise ValueError("没有本工具登记的安装。")
    with installation_lock(state):
        receipt_path = local(state, "active.json")
        if not receipt_path.is_file():
            raise ValueError("没有本工具登记的安装。")
        receipt_bytes = receipt_path.read_bytes()
        receipt = json.loads(receipt_bytes)
        if receipt["phase"] != "installed":
            raise ValueError("请先完成未结束的安装或回退。")

        target = local(home, "skills", NAME)
        old = receipt["skillFiles"]
        new = hashes(source)
        pending = pending_skill_files(receipt)
        if any(new.get(name) != value for name, value in pending.items()):
            raise ValueError("技能更新尚未完成。请用原更新源重试，或执行 rollback。")
        current_files = {}
        for name in source:
            path = local(target, *Path(name).parts)
            current = path.read_bytes() if path.exists() else None
            current_hash = digest(current) if current is not None else None
            allowed = {old.get(name)}
            if name in pending:
                allowed.add(pending[name])
            if current_hash not in allowed:
                raise ValueError(f"已安装的 {name} 含有本地修改，已保留。")
            current_files[name] = current

        changes = {name: value for name, value in new.items() if value != old.get(name)}
        if not changes:
            return "技能说明已是当前版本"
        if changes != pending or "pendingSkillSHA256" in receipt:
            if pending and not pending.items() <= changes.items():
                raise ValueError("技能更新尚未完成。请用原更新源重试，或执行 rollback。")
            # Keep both revisions in the receipt until the files and receipt agree.
            receipt.pop("pendingSkillSHA256", None)
            receipt["pendingSkillFiles"] = changes
            pending_bytes = json.dumps(receipt).encode("utf-8")
            atomic_write(receipt_path, pending_bytes, expected=receipt_bytes)
            receipt_bytes = pending_bytes
        for name in changes:
            current = current_files[name]
            if current != source[name]:
                path = local(target, *Path(name).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(path, source[name], expected=current, staging=state, expect_absent=current is None)
        receipt["skillFiles"].update(changes)
        receipt.pop("pendingSkillSHA256", None)
        receipt.pop("pendingSkillFiles", None)
        atomic_write(receipt_path, json.dumps(receipt).encode("utf-8"), expected=receipt_bytes)
        return "技能说明已更新"


def rollback(home: Path) -> str:
    state = local(home, f".{NAME}")
    if not state.exists():
        return "没有本工具登记的安装"
    with installation_lock(state):
        receipt_path = local(state, "active.json")
        if not receipt_path.is_file():
            return "没有需要回退的安装"
        receipt = json.loads(receipt_path.read_bytes())
        patch = local(home, "profiles", "desktop", "cordis.patch.yml")
        target = local(home, "skills", NAME)
        current = patch.read_bytes()
        remaining = hashes(skill_files(target))
        expected_files = receipt["skillFiles"]
        pending = pending_skill_files(receipt)
        if any(
            value not in {expected_files.get(name), pending.get(name)}
            for name, value in remaining.items()
        ) or (
            receipt["phase"] == "installed" and not expected_files.keys() <= remaining.keys()
        ):
            raise ValueError("命定织谱技能安装后已变化。请核对 DSH 用户目录中的回退材料。")
        if BEGIN in current or END in current:
            updated = strip_managed(current, base64.b64decode(receipt["managed"]), base64.b64decode(receipt["separator"]))
        else:
            if receipt["phase"] == "installed":
                raise ValueError("桌面配置中的命定织谱片段已改动。请核对回退材料。")
            updated = current
        if target.is_dir():
            recorded_dirs = {parent for name in expected_files.keys() | pending.keys() for parent in Path(name).parents}
            if any(path.is_dir() and path.relative_to(target) not in recorded_dirs for path in target.rglob("*")):
                raise ValueError("命定织谱技能中已有新目录。请核对后再回退。")
        receipt["phase"] = "rolling-back"
        receipt["skillFiles"] = {**expected_files, **pending, **remaining}
        receipt.pop("pendingSkillSHA256", None)
        receipt.pop("pendingSkillFiles", None)
        atomic_write(receipt_path, json.dumps(receipt).encode("utf-8"))
        if updated != current:
            atomic_write(patch, updated, expected=current, staging=state)
        if target.is_dir():
            for name in remaining:
                local(target, *Path(name).parts).unlink()
            dirs = sorted((path for path in target.rglob("*") if path.is_dir()), key=lambda path: len(path.parts), reverse=True)
            for path in dirs:
                path.rmdir()
            target.rmdir()
        receipt_path.unlink()
        return "回退完成"


def main() -> None:
    parser = argparse.ArgumentParser(description="管理本机 DSH 的命定织谱入口。")
    parser.add_argument("operation", choices=("status", "install", "update-skill", "rollback"))
    parser.add_argument("--dsh-home", type=Path, default=Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh"))
    parser.add_argument("--deployment", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--port", type=int, help="仅在 install 时登记命定织谱的网页端口。")
    args = parser.parse_args()
    try:
        home = args.dsh_home.expanduser().resolve(strict=args.operation != "status")
        if args.operation == "status":
            print(json.dumps(configuration_state(home), ensure_ascii=False))
            return
        if args.operation == "rollback":
            result = rollback(home)
        else:
            deployment = args.deployment.expanduser().resolve(strict=True)
            if args.operation == "update-skill":
                result = update_skill(home, deployment)
            else:
                result = install(home, deployment, args.port)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    print(result)


if __name__ == "__main__":
    main()
