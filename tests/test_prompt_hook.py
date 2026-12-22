import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from atmem import Memory
from atmem import prompt_hook

WS, OTHER = "d" * 32, "e" * 32


@pytest.fixture
def base(tmp_path, monkeypatch):
    home = tmp_path / ".atmem"
    monkeypatch.setenv("ATMEM_HOME", str(home))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    for name in ("ATMEM_DB", "ATMEM_DB_KEY", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    return home


def save(base, workspace, text):
    path = base / "memory" / workspace / "memories.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    memory = Memory(str(path))
    record = memory.add(text, user_id="project:shared")["results"][0]["id"]
    memory.close()
    return path, record


def entry(base, workspace):
    return {"command": sys.executable, "args": ["-m", "atmem.cli", "mcp", "--db", str(base / "memory" / workspace / "memories.db"),
                                                "--subject", "project:shared"],
            "env": {"ATMEM_HOME": str(base / "agents" / workspace / ("agent-" + "a" * 24))}}


def send(settings: Path, prompt, cwd):
    """Run the installed hook exactly as the agent does."""
    command = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["UserPromptSubmit"][-1]["hooks"][0]["command"]
    done = subprocess.run(command, shell=True, input=json.dumps({"prompt": prompt, "cwd": str(cwd)}), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] if done.stdout else ""


def test_each_message_gets_the_current_value_not_the_old_one(base, tmp_path):
    path, record = save(base, WS, "My favourite colour is blue")
    config = tmp_path / ".claude.json"
    config.write_text(json.dumps({"mcpServers": {"atmem": entry(base, WS)}}))
    assert prompt_hook.install(config, base)["enabled"] is True
    settings = tmp_path / ".claude" / "settings.json"
    assert "blue" in send(settings, "What is my favourite colour?", tmp_path)
    memory = Memory(str(path))
    changed = memory.update(record, "My favourite colour is green")["id"]
    text = send(settings, "What is my favourite colour?", tmp_path)
    assert "green" in text and "blue" not in text and "out of date" in text
    assert send(settings, "refactor the parser module", tmp_path) == "" and send(settings, "/help", tmp_path) == ""
    memory.set_retrieval_excluded("project:shared", changed, True, reason="blocked")
    assert send(settings, "What is my favourite colour?", tmp_path) == ""
    memory.close()
    config.write_text("{}")  # AtMem removed from the agent.
    assert send(settings, "What is my favourite colour?", tmp_path) == ""


def test_a_project_uses_its_own_workspace(base, tmp_path):
    save(base, WS, "My favourite colour is blue")
    save(base, OTHER, "My favourite colour is purple")
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    config = tmp_path / ".claude.json"
    config.write_text(json.dumps({"mcpServers": {"atmem": entry(base, WS)},
                                  "projects": {repo.resolve().as_posix(): {"mcpServers": {"atmem": entry(base, OTHER)}}}}))
    prompt_hook.install(config, base)
    settings = tmp_path / ".claude" / "settings.json"
    inside = send(settings, "What is my favourite colour?", repo / "src")
    assert "purple" in inside and "blue" not in inside
    assert "blue" in send(settings, "What is my favourite colour?", tmp_path)


def test_codex_reads_its_own_settings_and_ignores_an_untrusted_project(base, tmp_path):
    from atmem.governance.host_files import merge_toml

    save(base, WS, "My favourite colour is blue")
    save(base, OTHER, "My favourite colour is purple")
    config = tmp_path / ".codex" / "config.toml"
    config.parent.mkdir()
    config.write_bytes(merge_toml(None, {"atmem": entry(base, WS)}, label=None, add=False)[0])
    repo = tmp_path / "repo"
    (repo / ".codex").mkdir(parents=True)
    (repo / ".git").mkdir()
    own = repo / ".codex" / "config.toml"
    own.write_bytes(merge_toml(None, {"atmem": entry(base, OTHER)}, label=None, add=False)[0])
    assert prompt_hook.install(own, base)["path"] == str(tmp_path / ".codex" / "hooks.json")
    hooks = tmp_path / ".codex" / "hooks.json"
    assert "blue" in send(hooks, "What is my favourite colour?", repo)
    with config.open("a") as stream:
        stream.write(f"\n[projects.{json.dumps(str(repo.resolve()))}]\ntrust_level = \"trusted\"\n")
    assert "purple" in send(hooks, "What is my favourite colour?", repo)


def test_memory_outside_atmem_home_is_never_read(base, tmp_path):
    outside = entry(tmp_path / "elsewhere", WS)
    assert prompt_hook._ours(entry(base, WS), base) and prompt_hook._ours(outside, base) is None
    assert prompt_hook._ours({"command": "x", "args": ["y"], "env": {}}, base) is None


def test_other_hooks_and_settings_are_kept(base, tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    mine = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}],
                                      "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "log"}]}]}}
    settings.write_text(json.dumps(mine))
    config = tmp_path / ".claude.json"
    for _ in range(2):
        prompt_hook.install(config, base)
    now = json.loads(settings.read_text())
    assert len(now["hooks"]["UserPromptSubmit"]) == 2 and now["hooks"]["UserPromptSubmit"][0] == mine["hooks"]["UserPromptSubmit"][0]
    prompt_hook.install(config, base, enabled=False)
    assert json.loads(settings.read_text()) == mine
    settings.write_text("{broken")
    broken = prompt_hook.install(config, base)
    assert broken["enabled"] is False and settings.read_text() == "{broken" and "NOT on" in prompt_hook.describe(broken)
    assert prompt_hook.install(tmp_path / ".cursor" / "mcp.json", base)["supported"] is False


def test_access_rules_are_not_fetched_for_every_message(tmp_path, monkeypatch):
    from atmem.governance import client
    from atmem.governance.guard import GovernanceGuard

    path = tmp_path / "connection.json"
    path.write_text("{}")
    asked = []
    policy = {"allowedAgentIds": ["claude"], "sharedScopes": ["s"], "blockedScopes": [], "providerKinds": ["atmem"], "maxContextBytes": 4096}

    class Client:
        def policy(self, binding):
            asked.append(1)
            return policy

    load = lambda _path: (Client(), {"enforce": True, "agentId": "claude"})
    monkeypatch.setattr(client, "load_connection", load)
    monkeypatch.setattr("atmem.governance.guard.load_connection", load)
    for _ in range(3):
        guard = GovernanceGuard(path)
        prompt_hook._policy_cache(guard)
        assert guard.check("s") == 4096
        with pytest.raises(PermissionError):
            guard.check("private")
    assert len(asked) == 1
    path.write_text('{"new": "key"}')
    guard = GovernanceGuard(path)
    prompt_hook._policy_cache(guard)
    guard.check("s")
    assert len(asked) == 2
