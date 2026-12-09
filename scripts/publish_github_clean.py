"""《命定织谱》AGPL-3.0 洁净孤儿发版导出与零泄露审计脚本。

重要安全红线：
- 本脚本只执行本地白名单导出、零泄露扫描与可选的本地 orphan Git 初始化；
- 严禁执行任何 git push、git remote 或联网推送操作，推送必须由人工复核后手动完成；
- 本脚本源码保持 100% 通用脱敏，不含任何本机用户名或私人词条；如需附加本机私有词巡检，
  可在未入库的本地文件 `config/local_privacy_terms.txt` 或环境变量中提供（每行一项）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]

ROOT_FILES: frozenset[str] = frozenset({
    "VERSION",
    "LICENSE",
    "README.md",
    ".gitignore",
    "start_ui.bat",
    "启动命定织谱（无黑框）.vbs",
    "一键创建桌面快捷方式.bat",
})

EXPLICIT_FILES: frozenset[str] = frozenset({
    "config/sources.example.toml",
    "node_helper/parse_ejs.mjs",
    "node_helper/package.json",
    "node_helper/vendor/acorn.mjs",
    "node_helper/vendor/ACORN-LICENSE.txt",
    "src/fixtures/official_custom_start_catalog.json",
    "scripts/publish_github_clean.py",
    "tests/test_wo62_vanilla_st_and_release.py",
})

REQUIRED_FILES: frozenset[str] = frozenset({
    "VERSION",
    "LICENSE",
    "README.md",
    "config/sources.example.toml",
    "src/launcher.py",
    "src/core/self_update.py",
    "src/interface/routes/self_update_routes.py",
    "tools/update_worker.py",
    "web/studio.html",
    "node_helper/parse_ejs.mjs",
    "node_helper/vendor/acorn.mjs",
    "skills/mingding-dlc-studio/SKILL.md",
    "skills/mingding-dlc-studio/agents/openai.yaml",
    "skills/mingding-dlc-studio/references/characters-and-lineage.md",
    "skills/mingding-dlc-studio/references/combat-and-reports.md",
    "skills/mingding-dlc-studio/references/events-and-expansions.md",
    "skills/mingding-dlc-studio/references/protagonist.md",
    "skills/mingding-dlc-studio/references/workshop-and-lorebook-sim.md",
    "scripts/publish_github_clean.py",
})

WHITELIST_DIRS: dict[str, frozenset[str]] = {
    "src": frozenset({".py"}),
    "web": frozenset({".html", ".js", ".mjs", ".css", ".svg", ".webp", ".ico", ".txt"}),
    "assets/showcase": frozenset({".jpg", ".jpeg", ".webp"}),
    "tools": frozenset({".py"}),
    "skills/mingding-dlc-studio": frozenset({".md", ".yaml"}),
    "integrations/dsh": frozenset({".py", ".js", ".mjs", ".md", ".json", ".yml"}),
}

EXCLUDED_FILES: frozenset[str] = frozenset({
    "tools/build_showcase_site.py",
    "tools/build_kaine_sfw_preview.py",
    "tools/package_demo.py",
    "src/fixtures/wo01_action_info.txt",
    "web/assets/cover-social.png",
})

ZIP_EXCLUDED_FILES: frozenset[str] = frozenset({
    "web/assets/cover-social.png",
})

SKIP_DIR_NAMES: frozenset[str] = frozenset({
    "__pycache__",
    "node_modules",
    "tests",
    "test",
    "tmp",
    "temp",
    "logs",
    "data",
    "dist",
    "references",
    "docs",
    "showcase_seeds",
    "showcase_runtime",
})

FORBIDDEN_TOP_DIRS: frozenset[str] = frozenset({
    "references",
    "data",
    "dist",
    "docs",
    ".git",
    ".codex-attachments",
    ".impeccable",
})

FORBIDDEN_EXACT_PATHS: frozenset[str] = frozenset({
    "config/" + "sources.toml",
    "config/local_privacy_terms.txt",
    ".env",
})

FORBIDDEN_PATH_SEGMENTS: frozenset[str] = frozenset({
    "__pycache__",
    "node_modules",
    "references",
    "reviews",
    "showcase_seeds",
    "showcase_runtime",
})

BINARY_SUFFIXES: frozenset[str] = frozenset({".webp", ".ico", ".png", ".jpg", ".jpeg", ".gif"})

LOCAL_PRIVACY_TERMS_REL = Path("config") / "local_privacy_terms.txt"

# 通用零泄露检测规则（不含任何硬编码真实本机用户名或私人敏感词字面量）。
LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "local_user_path",
        re.compile(
            r"(?:[A-Za-z]:[/\\]+Users[/\\]+"
            r"(?!(?:<[^/\\\s>]+>|Public|Default|All Users|example|demo|user|username|yourname)\b)"
            r"[A-Za-z0-9_\u0080-\uffff][^/\\\s'\"`<>()\[\]{}|]*)"
            r"|(?:(?<![A-Za-z0-9._-])/Users/"
            r"(?!(?:<[^/\s>]+>|Shared|example|demo|user|username|yourname)\b)"
            r"[A-Za-z0-9_\u0080-\uffff][^/\s'\"`<>()\[\]{}|]*)"
            r"|(?:(?<![A-Za-z0-9._-])/home/"
            r"(?!(?:<[^/\s>]+>|example|demo|user|username|yourname)\b)"
            r"[A-Za-z0-9_\u0080-\uffff][^/\s'\"`<>()\[\]{}|]*)",
            re.I,
        ),
    ),
    (
        "openai_or_api_key",
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b|\bAIza[0-9A-Za-z_-]{30,}\b|\bgh[po]_[A-Za-z0-9]{30,}\b"),
    ),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    ),
    (
        "private_project_id",
        re.compile(r"\bg-p-[a-f0-9]{32}\b", re.I),
    ),
)

_FORBIDDEN_CONFIG_REF = re.compile(r"config[/\\]+sources\." + r"toml", re.I)


def _parse_privacy_terms_lines(lines: Sequence[str]) -> list[tuple[str, re.Pattern[str]]]:
    rules: list[tuple[str, re.Pattern[str]]] = []
    for raw in lines:
        item = raw.strip()
        if not item or item.startswith("#"):
            continue
        if item.startswith("re:"):
            expr = item[3:].strip()
            if expr:
                rules.append(("local_privacy_term", re.compile(expr, re.I)))
        else:
            rules.append(("local_privacy_term", re.compile(re.escape(item), re.I)))
    return rules


def load_extra_privacy_patterns(
    source_root: Path,
    extra_terms: Sequence[str] | None = None,
) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """从可选 gitignored 本地文件、环境变量与调用参数加载额外隐私词规则。"""
    raw_lines: list[str] = []
    candidate_files: list[Path] = [source_root / LOCAL_PRIVACY_TERMS_REL]
    if env_file := os.environ.get("MINGDING_PRIVACY_TERMS_FILE", "").strip():
        candidate_files.append(Path(env_file))
    for terms_file in candidate_files:
        if terms_file.is_file():
            raw_lines.extend(terms_file.read_text(encoding="utf-8-sig", errors="replace").splitlines())
    if env_terms := os.environ.get("MINGDING_PRIVACY_TERMS", "").strip():
        for part in re.split(r"[\r\n;]+", env_terms):
            if part.strip():
                raw_lines.append(part.strip())
    if extra_terms:
        raw_lines.extend(str(item) for item in extra_terms if item)
    return tuple(_parse_privacy_terms_lines(raw_lines))


def _assert_not_symlink(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"发版源包含符号链接或重解析点，已拒绝：{path}")


def _is_skill_reference_doc(posix: PurePosixPath) -> bool:
    return (
        len(posix.parts) == 4
        and tuple(part.casefold() for part in posix.parts[:3]) == ("skills", "mingding-dlc-studio", "references")
        and posix.suffix.casefold() == ".md"
    )


def _validate_relative_path(rel: str) -> str | None:
    posix = PurePosixPath(rel)
    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
        return f"非法相对路径：{rel}"
    lower_rel = rel.casefold()
    if lower_rel in FORBIDDEN_EXACT_PATHS:
        return f"禁止导出的私有文件：{rel}"
    if posix.parts[0].casefold() in FORBIDDEN_TOP_DIRS:
        return f"禁止导出的目录：{rel}"
    for part in posix.parts:
        low = part.casefold()
        if low in FORBIDDEN_PATH_SEGMENTS and not (low == "references" and _is_skill_reference_doc(posix)):
            return f"禁止导出的路径片段：{rel}"
    if posix.name.casefold().startswith(".env") and posix.name.casefold() != ".env.example":
        return f"禁止导出的环境变量文件：{rel}"
    if posix.suffix.casefold() in {".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".pem", ".key"}:
        return f"禁止导出的二进制/凭据文件：{rel}"
    return None


def collect_whitelist(source_root: Path) -> list[tuple[str, Path]]:
    """按严格白名单收集待发版文件（绝不使用黑名单兜底）。"""
    root = source_root.resolve()
    selected: set[str] = set()

    for name in sorted(ROOT_FILES | EXPLICIT_FILES):
        candidate = root / name
        if candidate.exists():
            selected.add(name)

    for folder, suffixes in WHITELIST_DIRS.items():
        base = root / folder
        if not base.exists():
            continue
        _assert_not_symlink(base)
        for current_str, dirs, files in os.walk(base):
            current = Path(current_str)
            allow_skill_refs = folder == "skills/mingding-dlc-studio" and current == base
            dirs[:] = sorted(
                d for d in dirs
                if (d.casefold() not in SKIP_DIR_NAMES or (allow_skill_refs and d.casefold() == "references"))
                and not d.startswith(".")
                and not d.casefold().startswith(("test-", "test_", "tmp-", "tmp_"))
            )
            for child_dir in dirs:
                _assert_not_symlink(current / child_dir)
            for filename in sorted(files):
                if filename.startswith((".", "test_")) or ".test." in filename:
                    continue
                path = current / filename
                if path.suffix.casefold() not in suffixes:
                    continue
                rel = path.relative_to(root).as_posix()
                if rel in EXCLUDED_FILES:
                    continue
                selected.add(rel)

    items: list[tuple[str, Path]] = []
    for rel in sorted(selected):
        path = root / rel
        if not path.is_file():
            raise ValueError(f"白名单文件不存在或不是普通文件：{rel}")
        for parent in path.relative_to(root).parents:
            if str(parent) != ".":
                _assert_not_symlink(root / parent)
        _assert_not_symlink(path)
        items.append((rel, path))
    return items


def audit_entries(
    source_root: Path,
    entries: list[tuple[str, Path]],
    *,
    extra_terms: Sequence[str] | None = None,
) -> dict[str, Any]:
    """对每一份待导出文件执行路径门禁、必备文件校验与逐行零泄露扫描。"""
    violations: list[dict[str, Any]] = []
    present = {rel for rel, _ in entries}
    active_patterns = (*LEAK_PATTERNS, *load_extra_privacy_patterns(source_root, extra_terms=extra_terms))

    for req in sorted(REQUIRED_FILES):
        if req not in present:
            violations.append({"kind": "missing_required", "path": req, "detail": f"缺少必备公开发版文件：{req}"})

    license_path = source_root / "LICENSE"
    if "LICENSE" in present and license_path.is_file():
        lic_text = license_path.read_text(encoding="utf-8-sig", errors="replace")
        if "GNU AFFERO GENERAL PUBLIC LICENSE" not in lic_text or "Version 3" not in lic_text:
            violations.append({"kind": "invalid_license", "path": "LICENSE", "detail": "LICENSE 不是有效的 GNU AGPL-3.0 协议全文"})

    for rel, path in entries:
        path_err = _validate_relative_path(rel)
        if path_err:
            violations.append({"kind": "forbidden_path", "path": rel, "detail": path_err})
            continue
        raw = path.read_bytes()
        if path.suffix.casefold() in BINARY_SUFFIXES:
            continue
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            violations.append({"kind": "unreadable_text", "path": rel, "detail": "文本文件无法按 UTF-8/UTF-16 解码核验"})
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule_name, rx in active_patterns:
                if rx.search(line):
                    violations.append({
                        "kind": f"leak:{rule_name}",
                        "path": rel,
                        "line": lineno,
                        "detail": f"{rel}:{lineno} 命中敏感泄露规则 [{rule_name}]",
                    })
            if _FORBIDDEN_CONFIG_REF.search(line):
                violations.append({
                    "kind": "leak:private_config_ref",
                    "path": rel,
                    "line": lineno,
                    "detail": f"{rel}:{lineno} 包含私有配置路径引用",
                })

    return {
        "ok": len(violations) == 0,
        "file_count": len(entries),
        "violations": violations,
        "files": [rel for rel, _ in entries],
    }


def verify_exported_tree(
    output_dir: Path,
    *,
    extra_terms: Sequence[str] | None = None,
) -> dict[str, Any]:
    """对导出目标目录做独立二次全量盘点与零泄露核验（排除 .git 目录本身）。"""
    root = output_dir.resolve()
    exported: list[tuple[str, Path]] = []
    for current_str, dirs, files in os.walk(root):
        current = Path(current_str)
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for filename in sorted(files):
            path = current / filename
            _assert_not_symlink(path)
            rel = path.relative_to(root).as_posix()
            exported.append((rel, path))
    return audit_entries(root, exported, extra_terms=extra_terms)


def _ensure_safe_output_dir(source_root: Path, output_dir: Path, *, force: bool) -> Path:
    src = source_root.resolve()
    dst = output_dir.resolve()
    if dst == src or src.is_relative_to(dst):
        raise ValueError(f"输出目录不能是源仓库本身或其父目录：{dst}")
    if dst.is_relative_to(src):
        rel_first = dst.relative_to(src).parts[0].casefold()
        if rel_first in {"src", "web", "config", "data", "references", "skills", "node_helper", ".git"}:
            raise ValueError(f"禁止将发版目录导出到受保护仓库子目录：{dst}")
    if dst.exists():
        if not dst.is_dir():
            raise ValueError(f"输出路径已存在且不是目录：{dst}")
        existing = list(dst.iterdir())
        if existing and not force:
            raise FileExistsError(f"输出目录非空：{dst}（如确认清空覆盖请加 --force）")
        if existing and force:
            for item in existing:
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink()
    else:
        dst.mkdir(parents=True, exist_ok=True)
    return dst


def _run_git(cwd: Path, *args: str, extra_env: dict[str, str] | None = None) -> str:
    # 物理兜底：永远禁止任何 git push / remote / fetch / pull 网络指令。
    if args and args[0].casefold() in {"push", "fetch", "pull", "remote", "clone"}:
        raise RuntimeError(f"安全护栏禁止发版脚本执行 git {args[0]}！")
    env = {**os.environ, **(extra_env or {})}
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败（退出码 {proc.returncode}）：{proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def _init_orphan_git_repo(output_dir: Path, *, branch: str, commit_message: str) -> dict[str, Any]:
    _run_git(output_dir, "init")
    _run_git(output_dir, "checkout", "--orphan", branch)
    _run_git(output_dir, "add", "-A")
    # 仅在本机未配置 git 身份时提供无个人信息占位的提交者，避免提交失败或写入私人邮箱。
    git_env = {
        "GIT_AUTHOR_NAME": os.environ.get("MINGDING_RELEASE_AUTHOR", "Mingding Studio Release"),
        "GIT_AUTHOR_EMAIL": os.environ.get("MINGDING_RELEASE_EMAIL", "release@mingding-zhipu.local"),
        "GIT_COMMITTER_NAME": os.environ.get("MINGDING_RELEASE_AUTHOR", "Mingding Studio Release"),
        "GIT_COMMITTER_EMAIL": os.environ.get("MINGDING_RELEASE_EMAIL", "release@mingding-zhipu.local"),
    }
    _run_git(output_dir, "commit", "-m", commit_message, extra_env=git_env)
    commit_sha = _run_git(output_dir, "rev-parse", "HEAD")
    commit_count = int(_run_git(output_dir, "rev-list", "--count", "HEAD"))
    if commit_count != 1:
        raise RuntimeError(f"孤儿发版仓库提交数异常（期望 1，实际 {commit_count}）。")
    return {"branch": branch, "commit_sha": commit_sha, "commit_count": commit_count}


def _ensure_safe_zip_path(source_root: Path, zip_path: Path, *, force: bool) -> Path:
    src = source_root.resolve()
    dst = zip_path.resolve()
    if dst == src or src.is_relative_to(dst):
        raise ValueError(f"输出压缩包路径不能是源仓库本身或其父目录：{dst}")
    if dst.is_relative_to(src):
        rel_first = dst.relative_to(src).parts[0].casefold()
        if rel_first in {"src", "web", "config", "data", "references", "skills", "node_helper", ".git"}:
            raise ValueError(f"禁止将发版压缩包写入受保护仓库子目录：{dst}")
    if dst.exists():
        if dst.is_dir() or dst.is_symlink():
            raise ValueError(f"输出压缩包路径不是可覆盖的普通文件：{dst}")
        if not force:
            raise FileExistsError(f"输出压缩包已存在：{dst}（如确认覆盖请加 --force）")
    dst.parent.mkdir(parents=True, exist_ok=True)
    return dst


def _write_clean_zip(
    source_root: Path,
    entries: list[tuple[str, Path]],
    zip_path: Path,
    *,
    force: bool,
) -> dict[str, Any]:
    """将通过零泄露审计的白名单文件打成洁净 .zip，并写出配套 .sha256（标准 sha256sum 格式）。"""
    dst = _ensure_safe_zip_path(source_root, zip_path, force=force)
    excluded_cf = {item.casefold() for item in ZIP_EXCLUDED_FILES}
    zip_entries = [(rel, path) for rel, path in entries if rel.casefold() not in excluded_cf]

    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, src_path in zip_entries:
            zf.write(src_path, arcname=rel)

    # 二次校验压缩包内容：全成员合法、无排除图床文件、必备文件齐全
    with zipfile.ZipFile(dst, "r") as zf:
        names = zf.namelist()
    if len(names) != len(zip_entries):
        raise RuntimeError(f"压缩包文件数异常（期望 {len(zip_entries)}，实际 {len(names)}）。")
    for member in names:
        if member.casefold() in excluded_cf:
            raise RuntimeError(f"压缩包意外包含排除文件：{member}")
        if err := _validate_relative_path(member):
            raise RuntimeError(f"压缩包包含违规路径：{err}")
    member_set = set(names)
    missing_req = [req for req in sorted(REQUIRED_FILES) if req not in member_set]
    if missing_req:
        raise RuntimeError(f"压缩包缺少必备文件：{', '.join(missing_req)}")

    hasher = hashlib.sha256()
    with dst.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(chunk)
    digest = hasher.hexdigest()

    sha_path = Path(f"{dst}.sha256")
    if sha_path.exists() and (sha_path.is_dir() or sha_path.is_symlink()):
        raise ValueError(f"校验文件路径无效：{sha_path}")
    sha_path.write_text(f"{digest}  {dst.name}\n", encoding="utf-8")

    return {
        "path": str(dst),
        "sha256": digest,
        "sha256_path": str(sha_path),
        "file_count": len(zip_entries),
        "size_bytes": dst.stat().st_size,
    }


def export_clean_release(
    *,
    source_root: Path = REPO_ROOT,
    output_dir: Path | None = None,
    zip_path: Path | None = None,
    dry_run: bool = False,
    init_git: bool = True,
    branch: str = "main",
    commit_message: str = "Initial clean AGPL-3.0 public release of 命定织谱",
    force: bool = False,
    extra_terms: Sequence[str] | None = None,
) -> dict[str, Any]:
    """执行白名单扫描，并在非 dry-run 模式下导出干净发版树、洁净 .zip 或二者兼得（绝不 git push）。"""
    src = source_root.resolve()
    entries = collect_whitelist(src)
    audit = audit_entries(src, entries, extra_terms=extra_terms)
    mode = "dry-run" if dry_run else ("export+zip" if (output_dir is not None and zip_path is not None) else ("zip" if zip_path is not None else "export"))
    result: dict[str, Any] = {
        "mode": mode,
        "source_root": str(src),
        "file_count": audit["file_count"],
        "ok": audit["ok"],
        "violations": audit["violations"],
        "files": audit["files"],
        "pushed": False,
    }
    if not audit["ok"] or dry_run:
        return result

    if output_dir is None and zip_path is None:
        raise ValueError("非 --dry-run 模式必须提供 --output-dir <目标目录> 或 --zip <目标压缩包>。")

    if output_dir is not None:
        dst = _ensure_safe_output_dir(src, output_dir, force=force)
        for rel, src_path in entries:
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_path, target)

        post_audit = verify_exported_tree(dst, extra_terms=extra_terms)
        if not post_audit["ok"]:
            result["ok"] = False
            result["violations"] = post_audit["violations"]
            return result

        result["output_dir"] = str(dst)
        result["verified_file_count"] = post_audit["file_count"]
        if init_git:
            git_info = _init_orphan_git_repo(dst, branch=branch, commit_message=commit_message)
            result["git"] = git_info
        result["manual_push_hint"] = [
            f'cd "{dst}"',
            "git remote add origin <你的公开仓库 URL>",
            f"git push -u origin {branch}",
        ]

    if zip_path is not None:
        zip_info = _write_clean_zip(src, entries, zip_path, force=force)
        result["zip"] = zip_info
        result.setdefault("verified_file_count", zip_info["file_count"])

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="《命定织谱》AGPL-3.0 洁净孤儿发版导出与零泄露审计脚本（严禁自动 git push）"
    )
    parser.add_argument("--source-root", type=Path, default=REPO_ROOT, help="待审计的源仓库根目录")
    parser.add_argument("--dry-run", action="store_true", help="仅执行白名单收集与全量零泄露审计，不写入磁盘")
    parser.add_argument("--output-dir", type=Path, default=None, help="洁净发版导出目录（绝不覆盖源仓库）")
    parser.add_argument("--zip", dest="zip_path", type=Path, default=None, help="打包洁净发版 .zip 压缩包并生成配套 .sha256（自动排除外部图床封面图）")
    parser.add_argument("--commit-message", default="Initial clean AGPL-3.0 public release of 命定织谱", help="孤儿提交说明")
    parser.add_argument("--branch", default="main", help="孤儿分支名称（默认 main）")
    parser.add_argument("--no-git", action="store_true", help="仅导出文件，不初始化本地 orphan Git 仓库")
    parser.add_argument("--force", action="store_true", help="允许清空非空的 --output-dir 或覆盖已有 --zip 后重新导出")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出审计与导出报告")
    args = parser.parse_args(argv)

    dry_run = args.dry_run or (args.output_dir is None and args.zip_path is None)
    try:
        report = export_clean_release(
            source_root=args.source_root,
            output_dir=args.output_dir,
            zip_path=args.zip_path,
            dry_run=dry_run,
            init_git=not args.no_git,
            branch=args.branch,
            commit_message=args.commit_message,
            force=args.force,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc), "pushed": False}, ensure_ascii=False, indent=2))
        else:
            print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if report["ok"]:
            if dry_run:
                print(f"[OK] 零泄露审计通过：共核验 {report['file_count']} 个白名单公开发版文件（0 泄露，未写入磁盘，未执行 git push）。")
            else:
                if report.get("output_dir"):
                    print(f"[OK] 洁净发版导出完成：共导出并二次核验 {report['verified_file_count']} 个文件 -> {report['output_dir']}")
                    if git_info := report.get("git"):
                        print(f"[OK] 已生成单条干净孤儿提交：分支 {git_info['branch']}，commit {git_info['commit_sha'][:12]}（历史提交数={git_info['commit_count']}）。")
                if zip_info := report.get("zip"):
                    print(
                        f"[OK] 洁净发版压缩包生成完成：{zip_info['path']}（{zip_info['file_count']} 个文件，"
                        f"{zip_info['size_bytes']} bytes，SHA-256={zip_info['sha256'][:16]}... -> {zip_info['sha256_path']}）"
                    )
                if report.get("manual_push_hint"):
                    print("[提示] 本脚本严禁自动推送远程。人工复核无误后，可手动执行：")
                    for cmd in report.get("manual_push_hint", []):
                        print(f"  {cmd}")
        else:
            print(f"[FAIL] 零泄露门禁拦截：发现 {len(report['violations'])} 项问题：", file=sys.stderr)
            for item in report["violations"]:
                print(f"  - [{item['kind']}] {item['detail']}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
