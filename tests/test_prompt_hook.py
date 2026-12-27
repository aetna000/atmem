import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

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
    codex = os.name == "nt" and settings.name == "hooks.json"  # Codex on Windows starts it with PowerShell.
    done = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command] if codex else command, shell=not codex, input=json.dumps({"prompt": prompt, "cwd": str(cwd)}), capture_output=True, text=True, timeout=60)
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
    (repo / ".git").mkdir()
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
    (repo / "src").mkdir()
    assert "purple" in send(hooks, "What is my favourite colour?", repo / "src")
    (repo / ".git").rmdir()  # Outside a repository, Codex 0.172 reads only the folder it is opened in.
    assert "purple" in send(hooks, "What is my favourite colour?", repo)
    assert "blue" in send(hooks, "What is my favourite colour?", repo / "src")


def test_codex_on_windows_gets_a_powershell_line(monkeypatch, tmp_path):
    # Only for this module: Python 3.10 and 3.11 cannot make any path once os.name itself says Windows.
    monkeypatch.setattr(prompt_hook, "os", SimpleNamespace(**{**vars(os), "name": "nt"}))
    home = tmp_path / "Jo O'Neil $x & co"
    line = prompt_hook._command("codex", tmp_path / "config.toml", home)
    assert line.startswith("& '") and str(home).replace("'", "''") in line
    assert prompt_hook._command("claude", tmp_path / "config.toml", home).startswith('"')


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


def test_copilot_gets_the_memory_with_the_message_and_a_reminder_when_it_starts(base, tmp_path, monkeypatch):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / ".copilot"))
    save(base, WS, "My favourite colour is blue")
    save(base, OTHER, "My favourite colour is purple")
    config = tmp_path / ".copilot" / "mcp-config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"mcpServers": {"atmem": entry(base, WS)}}))
    folder, repo = tmp_path / "it's here", tmp_path / "repo"
    folder.mkdir(), (repo / "src").mkdir(parents=True), (repo / ".git").mkdir(), (repo / ".github").mkdir()
    own = repo / ".github" / "mcp.json"
    own.write_text(json.dumps({"mcpServers": {"atmem": entry(base, OTHER)}}))
    done = prompt_hook.install(config, base)
    assert done["enabled"] and done["changed"] and prompt_hook.describe(done) == "yes"
    assert prompt_hook.install(own, base) == {**done, "changed": False}
    hooks = json.loads(Path(done["path"]).read_text())["hooks"]

    def fire(event, cwd, **data):
        hook = hooks[event][0]
        command = ["powershell", "-NoProfile", "-Command", hook["powershell"]] if os.name == "nt" else ["bash", "-c", hook["bash"]]
        run = subprocess.run(command, input=json.dumps({"cwd": str(cwd), **data}), capture_output=True, text=True, timeout=60)
        assert run.returncode == 0, run.stderr
        return json.loads(run.stdout)["additionalContext"] if run.stdout.strip() else ""

    ask = "build me a calcuator in my fav color"
    assert "blue" in fire("userPromptSubmitted", folder, prompt=ask)
    inside = fire("userPromptSubmitted", repo / "src", prompt=ask)
    assert "purple" in inside and "blue" not in inside
    assert "search_memory before asking" in fire("sessionStart", folder, source="new")
    config.write_text("{}")  # AtMem removed from Copilot.
    assert fire("sessionStart", folder, source="new") == fire("userPromptSubmitted", folder, prompt=ask) == ""
    assert prompt_hook.install(config, base, enabled=False)["changed"] and not Path(done["path"]).exists()


def test_a_preference_inside_a_task_is_searched_by_itself():
    assert prompt_hook._searches("build me a calculator in my fav colour") == ["build me a calculator in my fav colour", "my fav colour"]
    assert prompt_hook._searches("Use my editor theme, and our naming rules. Then my editor theme.")[1:] == \
        ["my editor theme", "our naming rules"]
    assert prompt_hook._searches("deploy my app to my usual region")[1:] == ["my app", "my usual region"]
    assert prompt_hook._searches("refactor the parser") == ["refactor the parser"]
    assert len(prompt_hook._searches("my a, my b, my c, my d, my e")) == 4


def test_antigravity_gets_the_memory_once_for_each_message(base, tmp_path):
    save(base, WS, "My favourite colour is blue")
    save(base, OTHER, "My favourite colour is purple")
    config, project = tmp_path / ".gemini" / "config" / "mcp_config.json", tmp_path / "shop"
    config.parent.mkdir(parents=True), (project / ".agents").mkdir(parents=True)
    config.write_text(json.dumps({"mcpServers": {"atmem": entry(base, WS)}}))
    hooks = config.with_name("hooks.json")
    hooks.write_text(json.dumps({"mine": {"Stop": []}}))
    assert prompt_hook.install(config, base)["changed"] and prompt_hook.install(config, base)["changed"] is False
    assert json.loads(hooks.read_text())["mine"] == {"Stop": []}

    def fire(path, cwd, number=0):
        command = json.loads(path.read_text())["atmem-lookup"]["PreInvocation"][0]["command"]
        event = {"lastUserInput": "What is my favourite colour?", "invocationNum": number, "cwd": str(cwd)}
        run = subprocess.run(command, shell=True, input=json.dumps(event), capture_output=True, text=True, timeout=60)
        return json.loads(run.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"] if run.stdout else ""

    assert "blue" in fire(hooks, tmp_path) and fire(hooks, tmp_path, number=1) == ""
    own = project / ".agents" / "mcp_config.json"
    own.write_text(json.dumps({"mcpServers": {"atmem": entry(base, OTHER)}}))
    prompt_hook.install(own, base)
    assert "purple" in fire(own.with_name("hooks.json"), project) and fire(hooks, project) == ""
    prompt_hook.install(config, base, enabled=False)
    assert json.loads(hooks.read_text()) == {"mine": {"Stop": []}}


def test_grok_gets_a_rule_and_a_file_of_the_users_is_left_alone(base, tmp_path, monkeypatch):
    monkeypatch.setenv("GROK_HOME", str(tmp_path / "grok"))
    target, rule = tmp_path / "grok" / "config.toml", tmp_path / "grok" / "rules" / "atmem.md"
    assert prompt_hook.install(target, base)["enabled"] and "search_memory" in rule.read_text()
    prompt_hook.install(target, base, enabled=False)
    assert not rule.exists()
    rule.write_text("mine")
    assert "NOT on" in prompt_hook.describe(prompt_hook.install(target, base)) and rule.read_text() == "mine"


def test_a_fact_stated_inside_a_task_is_pointed_out_so_it_gets_saved(base, tmp_path):
    save(base, WS, "Works at a bakery")
    config = tmp_path / ".claude.json"
    config.write_text(json.dumps({"mcpServers": {"atmem": entry(base, WS)}}))
    say = lambda text: json.dumps(prompt_hook.answer({"prompt": text, "cwd": str(tmp_path)}, agent="claude", config=config, home=base))
    told = say("build a calculator in my fav colour. my fav colour is blue")
    assert "fav colour is blue" in told and "add_memory" in told
    assert say("what is my fav colour?") == say("build a calculator") == "{}"
    save(base, WS, "My fav colour is blue")
    assert "AtMem noticed" not in say("build a calculator. my fav colour is blue")
    changed = say("now my fav colour is red")
    assert "is blue" in changed and "is red" in changed and "update_memory" in changed
    config.write_text("{}")
    assert say("my fav colour is blue") == "{}"


def test_the_note_explains_that_another_chat_may_have_changed_a_value():
    from atmem.prompt_hook import context

    note = context([{"memory": "User's favourite colour is red.", "created_at": "2026-12-26T11:59:47+00:00"}])
    assert "other chats and agents share this memory" in note and "do not ask which is right" in note
