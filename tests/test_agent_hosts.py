"""Where setup writes for each agent, on each system."""
import json
import os
from pathlib import Path

import pytest

from atmem.installs import module_arguments
from atmem.governance import host_files
from atmem.governance.host_files import HOSTS, _loads, host_kind, host_targets
from atmem.local_connect import connect, installed


@pytest.fixture
def machine(tmp_path, monkeypatch):
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME", "GROK_HOME", "GEMINI_CLI_HOME", "XDG_CONFIG_HOME", "ATMEM_WORKSPACE_NAME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"HOME": tmp_path, "USERPROFILE": tmp_path, "APPDATA": tmp_path / "AppData/Roaming",
                        "LOCALAPPDATA": tmp_path / "AppData/Local", "ATMEM_HOME": tmp_path / ".atmem"}.items():
        monkeypatch.setenv(name, str(value))
    return tmp_path


@pytest.mark.parametrize("name,kind", [("claude", "claude"), ("cowork", "cowork"), ("claude-cowork", "cowork"), ("agy", "antigravity"),
                                       ("github-copilot", "copilot"), ("vscode", "copilot"), ("grok", "grok"), ("codex-work", "codex"),
                                       ("claude-desktop", "cowork"), ("support-bot", None)])
def test_an_agent_name_stands_for_one_app(name, kind):
    assert host_kind(name) == kind


def test_a_custom_agent_name_never_changes_an_apps_own_settings(machine):
    assert host_targets("claude-release-bot", None, None) == []


def test_every_agent_is_set_up_without_a_settings_path(machine):
    editor = host_files._app_data() / "Code" / "User"
    editor.mkdir(parents=True)
    (editor / "mcp.json").write_text('{"servers": {"mine": {"type": "stdio", "command": "x"}}, "inputs": []}')
    for agent in HOSTS:
        done = connect(agent=agent)
        path = Path(done["mcp_config"])
        servers = _loads(path.read_text())["mcp_servers"] if path.suffix == ".toml" else json.loads(path.read_text())["mcpServers"]
        start = module_arguments("atmem.cli", "mcp")
        assert servers["atmem"]["args"][:len(start)] == start and servers["atmem"]["env"]["ATMEM_AGENT_ID"] == agent
        assert connect(agent=agent)["host_configuration"]["changed"] is False
    copilot = json.loads((machine / ".copilot/mcp-config.json").read_text())["mcpServers"]["atmem"]
    assert copilot["type"] == "local" and copilot["tools"] == ["*"] and copilot["deferTools"] == "never"
    code = json.loads((editor / "mcp.json").read_text())
    assert code["servers"]["atmem"]["type"] == "stdio" and code["servers"]["mine"] and code["inputs"] == [] and "mcpServers" not in code
    assert {row["agent"] for row in installed()} == set(HOSTS)


def test_claude_cowork_from_the_windows_store(machine, monkeypatch):
    monkeypatch.setattr(host_files.sys, "platform", "win32")
    (machine / "AppData/Local/Packages/Claude_abc").mkdir(parents=True)
    assert host_targets("cowork", None, None)[0][0] == machine / "AppData/Local/Packages/Claude_abc/LocalCache/Roaming/Claude/claude_desktop_config.json"
    # Newer builds moved their data and leave the older folder behind.
    (machine / "AppData/Local/Claude-Data").mkdir()
    (machine / "AppData/Local/Claude-Data/README.txt").write_text("")
    assert "Packages" in host_targets("cowork", None, None)[0][0].parts
    (machine / "AppData/Local/Claude-Data/claude_abc").mkdir()
    assert host_targets("cowork", None, None)[0][0] == machine / "AppData/Local/Claude-Data/claude_abc/claude_desktop_config.json"


def test_one_project_only(machine):
    project = machine / "work"
    (project / ".git").mkdir(parents=True)
    found = {agent: [path.relative_to(project.resolve()).as_posix() for path, _ in host_targets(agent, None, str(project))]
             for agent in ("copilot", "agy", "grok")}
    assert found == {"copilot": [".github/mcp.json", ".vscode/mcp.json"], "agy": [".agents/mcp_config.json"], "grok": [".grok/config.toml"]}
    with pytest.raises(ValueError, match="--host-config"):
        host_targets("cowork", None, str(project))


@pytest.mark.parametrize("agent", ["claude", "codex", "copilot", "grok"])
def test_a_folder_setup_works_in_the_folders_inside_it_and_nowhere_else(machine, agent):
    import subprocess

    shop, deep, other = machine / "shop", machine / "shop/src/app", machine / "shopping"
    deep.mkdir(parents=True), other.mkdir()
    connect(agent=agent, workspace="Mine")
    path = host_files.user_targets(host_files.host_kind(agent))[0][0]
    read = lambda: _loads(path.read_text())["mcp_servers"] if path.suffix == ".toml" else json.loads(path.read_text())["mcpServers"]
    before = read()["atmem"]
    done = connect(agent=agent, project=str(shop), workspace="Shop")
    name = done["host_configuration"]["inside_server"]
    assert done["host_configuration"]["inside"] and read()["atmem"] == before and name.startswith("atmem-shop-")
    assert connect(agent=agent, project=str(shop), workspace="Shop")["host_configuration"]["changed"] is False
    connect(agent=agent, workspace="Mine")
    entry = read()[name]
    ask = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m}) + "\n" for i, m in ((1, "initialize"), (2, "tools/list")))
    tools = {}
    for folder in (shop, deep, other, machine):
        run = subprocess.run([entry["command"], *entry["args"]], input=ask, capture_output=True, text=True, cwd=folder, env={**os.environ, **entry["env"]}, timeout=60)
        tools[folder] = len(json.loads(run.stdout.splitlines()[1])["result"]["tools"])
    assert tools[deep] > 5 and tools[shop] == tools[other] == tools[machine] == 0


def test_a_repository_needs_no_second_entry(machine):
    (machine / "repo/.git").mkdir(parents=True)
    done = connect(agent="copilot", project=str(machine / "repo"))["host_configuration"]
    assert done["inside"] is True and "inside_server" not in done and not (machine / ".copilot/mcp-config.json").exists()


def test_a_folder_setup_says_where_to_open_the_agent():
    from atmem.governance.setup import summary
    result = {"agent_id": "copilot", "workspace_id": "w", "project": "/work/shop", "host_configuration": {"path": "/work/shop/.github/mcp.json", "changed": True}}
    text = summary(result, agent="copilot")
    assert "Close GitHub Copilot and open it in this folder: /work/shop" in text and "without --project" in text
    assert "without --project" not in summary({**result, "project": None}, agent="copilot")


def test_settings_with_comments_are_left_alone(machine):
    path = machine / ".gemini/config/mcp_config.json"
    path.parent.mkdir(parents=True)
    path.write_text('{\n  // mine\n  "mcpServers": {}\n}')
    with pytest.raises(ValueError, match="has comments"):
        connect(agent="agy")
    assert "// mine" in path.read_text()


def test_a_local_agent_can_have_its_own_name(machine):
    first, second = connect(agent="claude"), connect(agent="claude", name="work-laptop")
    assert second["agent_id"] == "work-laptop" and second["mcp_config"] == first["mcp_config"]
    assert second["database"] == first["database"] and second["agent_home"] != first["agent_home"]
    servers = json.loads(Path(second["mcp_config"]).read_text())["mcpServers"]
    assert [name for name in servers if name.startswith("atmem")] == ["atmem"]
    with pytest.raises(ValueError, match="valid agent name"):
        connect(agent="claude", name="two words")
