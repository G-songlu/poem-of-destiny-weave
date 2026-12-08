"""Exercise the installed DSH packages and studio in disposable directories."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

from integrations.dsh.install import configuration_state, install, rollback
from src.domain.dossier.dossier_workflow import DossierWorkflow
from src.interface.http_server import create_server
from src.interface.mcp_server import TOOLS


def call_server(command, *, cwd, environment):
    with subprocess.Popen(command, cwd=cwd, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as proc:
        def request(method, params, identifier=None):
            frame = {"jsonrpc": "2.0", "method": method, "params": params}
            if identifier is not None:
                frame["id"] = identifier
            proc.stdin.write(json.dumps(frame, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            if identifier is not None:
                reply = json.loads(proc.stdout.readline())
                assert reply["id"] == identifier
                return reply["result"]

        def tool(identifier, name, **args):
            return request("tools/call", {"name": name, "arguments": args}, identifier)

        request("initialize", {"protocolVersion": "2025-11-25", "clientInfo": {"name": "DSH fixture", "version": "1"}}, 1)
        request("notifications/initialized", {})
        catalog = request("tools/list", {}, 6)["tools"]
        assert len(catalog) == len(TOOLS) == 25
        assert {tool["name"] for tool in catalog} == {tool["name"] for tool in TOOLS}
        listed = tool(2, "md_dossier_list", query="水灯落在橹上")
        match, = json.loads(listed["content"][0]["text"])["matches"]
        missing = tool(3, "md_dossier_context", dossierId=match["dossierId"], versionId="ver_missing")
        assert missing["isError"]
        page = tool(4, "md_open_page", dossierId=match["dossierId"])
        details = page["structuredContent"]
        assert details["body"].startswith("水灯落在橹上")
        assert page["content"][0]["text"] == details["markdownLink"]
        result = tool(5, "md_audit_and_export", dossierId=match["dossierId"], format="json")
        assert not result["isError"]
        artifact = json.loads(result["content"][0]["text"])
        proc.stdin.close()
        assert proc.wait(timeout=15) == 0
    return details, artifact


def stage_deployment(root: Path) -> Path:
    copytree(PROJECT / "src", root / "src", ignore=ignore_patterns("__pycache__"))
    copytree(PROJECT / "node_helper", root / "node_helper", ignore=ignore_patterns("node_modules", "__pycache__"))
    copytree(PROJECT / "skills/mingding-dlc-studio", root / "skills/mingding-dlc-studio")
    (root / "tools").mkdir()
    copy2(PROJECT / "tools/chat_integration.py", root / "tools/chat_integration.py")
    source_dir = root / "isolated-sources"
    source_dir.mkdir()
    book = source_dir / "world.json"
    book.write_text(json.dumps({"entries": {"22": {"uid": 22, "comment": "石桥消息",
                    "key": ["石桥"], "content": "桥前有一盏长灯。"}}}, ensure_ascii=False), encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "sources.toml").write_text(
        '[tauritavern]\nlive_data_root = ' + json.dumps(str(source_dir), ensure_ascii=False) + '\n'
        '[sources]\nofficial_worldbook = "world.json"\ncandlc_framework = "protocol.json"\nprimary_dlc = "dlc.json"\n'
        'char_archive_book = "characters.json"\nchats_dir = "chats"\nprimary_chat = "chat.jsonl"\nsettings_file = "settings.json"\n',
        encoding="utf-8",
    )
    return book


def verify(dsh: Path) -> dict:
    version = json.loads((dsh / "resources/runtime/primary-runtime/runtime.json").read_bytes())["desktopVersion"]
    runner = dsh / "resources/runtime/cli/bin/dsh.cmd"
    archive = dsh / "resources/app.asar"
    checks = PROJECT / "tests"
    checks.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=checks, prefix=".dsh-verification-") as path:
        work = Path(path)
        ordinary = work / "普通工作区"
        ordinary.mkdir()
        deployment = work / "本地部署副本"
        book = stage_deployment(deployment)
        original_book = book.read_bytes(), book.stat().st_mtime_ns
        home = work / "user config"
        patch = home / "profiles/desktop/cordis.patch.yml"
        patch.parent.mkdir(parents=True)
        original = (b"\xef\xbb\xbf# Existing profile fixture\r\n- insert:\r\n    - id: fixture-unrelated\r\n"
                    b"      name: '@deepseek-ai/dsh-skill-filesystem'\r\n      disabled: true\r\n")
        patch.write_bytes(original)
        assert install(home, deployment, 18473) == "安装完成"
        installed = configuration_state(home)
        assert installed["skillFileCount"] == 7 and installed["referencesPresent"]
        for source in (deployment / "skills").rglob("*"):
            if source.is_file():
                assert source.read_bytes() == (home / source.relative_to(deployment)).read_bytes()
        managed = patch.read_bytes()
        assert managed.startswith(original)
        assert install(home, deployment, 18473) == "已安装" and patch.read_bytes() == managed

        environment = {key: os.environ[key] for key in ("SystemRoot", "ComSpec", "TEMP", "TMP", "PATH", "PATHEXT") if key in os.environ}
        agents = work / "agents user config"
        environment |= {"DSH_HOME": str(home), "DSH_AGENTS_HOME": str(agents)}
        configured = subprocess.run([str(runner), "--profile", "web", "--dump-config", "--patch", str(patch)],
                                    cwd=ordinary, env=environment, capture_output=True, timeout=25)
        assert configured.returncode == 0, configured.stderr.decode("utf-8", errors="replace")
        assert b"mcp-mingding-dlc-studio" in configured.stdout and b"fixture-unrelated" in configured.stdout

        dossiers, patches, dist, database = (deployment / part for part in ("data/dossiers", "data/patches", "dist", "data/index.sqlite"))
        text = "水灯落在橹上。\n\n桥头仍有人守望。"
        workflow = DossierWorkflow(dossiers)
        opened = workflow.open({"name": "渡头手记", "operationId": "dsh-open", "expectedRevision": 0})
        dossier_id = opened["dossierId"]
        workflow.change({"dossierId": dossier_id, "operationId": "dsh-save", "expectedRevision": opened["revision"],
                         "action": "archive", "data": {"manuscript": text, "userQuote": "这两句收进手记。"}})
        dossier = dossiers / f"{dossier_id}.json"
        fingerprint = dossier.read_bytes(), dossier.stat().st_mtime_ns
        with create_server(port=0, dossiers_dir=dossiers, patches_dir=patches, db_path=database,
                           source_dlc_path=book, dist_output_path=dist / "legacy.json", workshop_root=work / "workshop") as web:
            web_task = Thread(target=web.serve_forever, daemon=True)
            web_task.start()
            try:
                launch = [sys.executable, "-I", "-X", "utf8", str(deployment / "tools/chat_integration.py"), "serve",
                          "--port", str(web.server_port), "--dossiers-dir", str(dossiers), "--patches-dir", str(patches),
                          "--dist-dir", str(dist), "--db-path", str(database)]
                native = subprocess.run([str(dsh / "DeepSeek Harness.exe"), "--expose-internals",
                                         str(PROJECT / "integrations/dsh/verify-runtime.mjs"), str(archive),
                                         str(home), str(agents), dossier_id, json.dumps([item["name"] for item in TOOLS]), *launch], cwd=ordinary,
                                        env=environment | {"ELECTRON_RUN_AS_NODE": "1"},
                                        capture_output=True, timeout=35)
                assert native.returncode == 0, native.stderr.decode("utf-8", errors="replace")
                verified = json.loads(native.stdout)
                page, artifact = call_server(launch, cwd=ordinary, environment=environment)
                with urlopen(page["viewURL"], timeout=5) as response:
                    assert b"/studio.js" in response.read()
                local_file = Path(artifact["path"])
                worldbook = local_file.read_bytes()
                assert json.loads(worldbook)["entries"]["0"]["content"] == text
                assert sha256(worldbook).hexdigest() == artifact["sha256"]
                with urlopen(artifact["downloadURL"], timeout=5) as response:
                    assert response.read() == worldbook
                assert (dossier.read_bytes(), dossier.stat().st_mtime_ns) == fingerprint
                assert (book.read_bytes(), book.stat().st_mtime_ns) == original_book
            finally:
                web.shutdown()
                web_task.join(5)

        skill_file = home / "skills/mingding-dlc-studio/SKILL.md"
        skill = skill_file.read_bytes()
        skill_file.write_bytes(skill + b"\nLocal edit\n")
        try:
            rollback(home)
        except ValueError:
            assert patch.read_bytes() == managed and skill_file.read_bytes().endswith(b"Local edit\n")
        else:
            raise AssertionError("Rollback must preserve a modified skill")
        skill_file.write_bytes(skill)
        later = b"# An unrelated edit after install\r\n"
        patch.write_bytes(managed + later)
        assert rollback(home) == "回退完成" and patch.read_bytes() == original + later
        assert not (home / "skills/mingding-dlc-studio").exists()
        backup, = (home / ".mingding-dlc-studio").glob("before-*.yml")
        assert backup.read_bytes() == original
        return {"desktopVersion": version, **verified, "nativePatchComposition": True, "foreignWorkspace": ordinary.name,
                "readOnlyError": True, "dossierUnchanged": True, "manualPageLink": True, "downloadAndLocalFileMatch": True,
                "profileBytesPreservedAndRollbackVerified": True, "modifiedSkillPreserved": True, "humanModelTurns": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("desktop_installation", type=Path, help="现有 DeepSeek Harness 安装目录。")
    print(json.dumps(verify(parser.parse_args().desktop_installation.resolve(strict=True)), ensure_ascii=False))
