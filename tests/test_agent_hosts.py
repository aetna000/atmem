"""Where setup writes for each agent, on each system."""
import json
from pathlib import Path

import pytest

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
        assert servers["atmem"]["args"][:3] == ["-m", "atmem.cli", "mcp"] and servers["atmem"]["env"]["ATMEM_AGENT_ID"] == agent
        assert connect(agent=agent)["host_configuration"]["changed"] is False
    copilot = json.loads((machine / ".copilot/mcp-config.json").read_text())["mcpServers"]["atmem"]
    assert copilot["type"] == "local" and copilot["tools"] == ["*"]
    code = json.loads((editor / "mcp.json").read_text())
    assert code["servers"]["atmem"]["type"] == "stdio" and code["servers"]["mine"] and code["inputs"] == [] and "mcpServers" not in code
    assert {row["agent"] for row in installed()} == set(HOSTS)


def test_claude_cowork_from_the_windows_store(machine, monkeypatch):
    monkeypatch.setattr(host_files.sys, "platform", "win32")
    (machine / "AppData/Local/Packages/Claude_abc").mkdir(parents=True)
    assert host_targets("cowork", None, None)[0][0] == machine / "AppData/Local/Packages/Claude_abc/LocalCache/Roaming/Claude/claude_desktop_config.json"


def test_one_project_only(machine):
    project = machine / "work"
    (project / ".git").mkdir(parents=True)
    found = {agent: [path.relative_to(project.resolve()).as_posix() for path, _ in host_targets(agent, None, str(project))]
             for agent in ("copilot", "agy", "grok")}
    assert found == {"copilot": [".github/mcp.json", ".vscode/mcp.json"], "agy": [".agents/mcp_config.json"], "grok": [".grok/config.toml"]}
    with pytest.raises(ValueError, match="--host-config"):
        host_targets("cowork", None, str(project))


def test_settings_with_comments_are_left_alone(machine):
    path = machine / ".gemini/config/mcp_config.json"
    path.parent.mkdir(parents=True)
    path.write_text('{\n  // mine\n  "mcpServers": {}\n}')
    with pytest.raises(ValueError, match="has comments"):
        connect(agent="agy")
    assert "// mine" in path.read_text()
