"""The atmem history command, the session-start brief, connect/restore and the init consent step."""

from __future__ import annotations

import io
import json
import sys

import pytest

from atmem.history import connect
from atmem.history.config import HistoryConfig


def run(monkeypatch, capsys, *argv, stdin: str | None = None):
    from atmem.cli import main

    monkeypatch.setattr(sys, "argv", ["atmem", *argv])
    if stdin is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    code = 0
    try:
        main()
    except SystemExit as exit_:
        code = exit_.code or 0
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def no_claude_cli(monkeypatch):
    monkeypatch.setattr(connect.shutil, "which", lambda name: None)


def test_cli_end_to_end(hist, monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, "history", "status")
    assert code == 0 and "not set up" in out
    code, _, err = run(monkeypatch, capsys, "history", "sync")
    assert code == 2 and "not switched on" in err
    assert run(monkeypatch, capsys, "history", "enable", "claude", "codex")[0] == 0
    code, out, _ = run(monkeypatch, capsys, "history", "sync", "--json")
    assert code == 0 and json.loads(out)["hosts"]["codex"]["turns"] == 14
    code, out, _ = run(monkeypatch, capsys, "history", "search", "orca", "migration", "--json")
    hits = json.loads(out)["results"]
    assert code == 0 and hits[0]["host"] == "codex"
    code, out, _ = run(monkeypatch, capsys, "history", "read", hits[0]["ref"])
    assert code == 0 and "orca" in out
    code, out, _ = run(monkeypatch, capsys, "history", "sessions")
    assert "Fix falcon deploy E4211" in out
    code, out, _ = run(monkeypatch, capsys, "history", "status")
    assert "Claude Code" in out and "on" in out
    code, out, _ = run(monkeypatch, capsys, "history", "hold", hits[0]["ref"], "--json")
    incident = json.loads(out)["incident"]
    code, out, _ = run(monkeypatch, capsys, "history", "search", "orca", "migration", "--json")
    assert hits[0]["turn_id"] not in {h["turn_id"] for h in json.loads(out)["results"]}
    assert run(monkeypatch, capsys, "history", "release", incident)[1].startswith("Released 1")
    code, out, _ = run(monkeypatch, capsys, "history", "exclude", "add", "--project", "/home/dev/projects/falcon")
    assert code == 0
    run(monkeypatch, capsys, "history", "sync")
    code, out, _ = run(monkeypatch, capsys, "history", "search", "orca", "--json")
    assert json.loads(out)["results"] == []
    run(monkeypatch, capsys, "history", "exclude", "remove", "--project", "/home/dev/projects/falcon")
    code, out, _ = run(monkeypatch, capsys, "history", "forget", "--host", "codex")
    assert code == 0 and "Removed 1 sessions" in out
    code, _, err = run(monkeypatch, capsys, "history", "read", "codex:nothing:0")
    assert code == 1 and "no session" in err


def test_brief_for_session_start_and_compaction(hist, monkeypatch, capsys):
    hist.consent("claude", "codex")
    hist.indexer().sync()
    payload = {"session_id": "brand-new", "cwd": "/home/dev/projects/falcon", "source": "startup"}
    code, out, _ = run(monkeypatch, capsys, "history", "brief", "--host", "claude", "--format", "claude-hook",
                       "--sync", "2", stdin=json.dumps(payload))
    assert code == 0
    context = json.loads(out)["hookSpecificOutput"]
    assert context["hookEventName"] == "SessionStart"
    text = context["additionalContext"]
    assert text.startswith("<atmem-history-brief>") and text.endswith("</atmem-history-brief>")
    assert "Fix falcon deploy E4211" in text and "search_history" in text
    assert text.count(" ref ") == 3

    payload = {"session_id": "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e", "cwd": "/x", "source": "compact"}
    code, out, _ = run(monkeypatch, capsys, "history", "brief", "--host", "claude", "--format", "claude-hook",
                       stdin=json.dumps(payload))
    pointer = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert 'read_history(ref="claude:0f1e2d3c:0")' in pointer

    # A project with no history and a host without consent print nothing.
    code, out, _ = run(monkeypatch, capsys, "history", "brief", "--format", "claude-hook",
                       stdin=json.dumps({"cwd": "/somewhere/else"}))
    assert code == 0 and out == ""


def test_connect_claude_apply_and_restore(hist, monkeypatch, capsys, no_claude_cli):
    settings = hist.claude / "settings.json"
    original = json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]},
                           "theme": "dark"}, indent=1).encode()
    settings.write_bytes(original)
    preview = connect.preview("claude")
    assert preview["files"][0]["changes"] and settings.read_bytes() == original
    report = connect.apply("claude")
    assert report["mcp"]["status"] == "skipped" and "claude mcp add atmem" in report["mcp"]["manual"]
    value = json.loads(settings.read_text())
    assert value["theme"] == "dark" and value["hooks"]["Stop"]
    matchers = {g["matcher"]: g["hooks"][0]["command"] for g in value["hooks"]["SessionStart"]}
    assert set(matchers) == {"startup|resume", "compact"}
    assert "history brief --host claude --format claude-hook --sync 2" in matchers["startup|resume"]
    assert "-m atmem" in matchers["compact"] and "--home" in matchers["compact"]
    again = connect.apply("claude")
    assert again["files"][0]["changed"] is False
    restored = connect.restore("claude")
    assert restored["files"][0]["method"] == "snapshot" and settings.read_bytes() == original

    # When the host edits the file after connecting, restore removes only AtMem's hooks.
    connect.apply("claude")
    value = json.loads(settings.read_text())
    value["model"] = "edited-by-host"
    settings.write_text(json.dumps(value))
    restored = connect.restore("claude")
    assert restored["files"][0]["method"] == "removed AtMem entries only"
    value = json.loads(settings.read_text())
    assert value["model"] == "edited-by-host" and "SessionStart" not in value["hooks"]
    assert value["hooks"]["Stop"]


def test_connect_codex_apply_and_restore(hist, monkeypatch, capsys):
    config = hist.codex / "config.toml"
    agents = hist.codex / "AGENTS.md"
    original = b'model = "gpt-x"\n\n[profiles.fast]\neffort = "low"\n'
    config.write_bytes(original)
    agents.write_bytes(b"# My rules\n\nBe brief.\n")
    code, out, _ = run(monkeypatch, capsys, "history", "connect", "codex", "--apply")
    assert code == 0, out
    text = config.read_text()
    assert "[mcp_servers.atmem]" in text
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib
    parsed = tomllib.loads(text)
    assert parsed["model"] == "gpt-x" and parsed["profiles"]["fast"]["effort"] == "low"
    server = parsed["mcp_servers"]["atmem"]
    assert server["command"] == sys.executable and server["args"][-1] == "mcp" and "-m" in server["args"]
    assert server["env"]["ATMEM_HOME"]
    assert "call search_history" in agents.read_text() and agents.read_text().startswith("# My rules")
    run(monkeypatch, capsys, "history", "connect", "codex", "--apply")
    assert config.read_text().count("[mcp_servers.atmem]") == 1
    code, out, _ = run(monkeypatch, capsys, "history", "connect", "codex", "--restore")
    assert code == 0
    assert config.read_bytes() == original and agents.read_bytes() == b"# My rules\n\nBe brief.\n"


def test_connect_codex_leaves_an_existing_server_alone(hist):
    config = hist.codex / "config.toml"
    config.write_text('[mcp_servers.atmem]\ncommand = "atmem"\nargs = ["mcp"]\n')
    report = connect.apply("codex")
    assert report["files"][0]["changed"] is False
    assert config.read_text().count("mcp_servers.atmem") == 1


def test_init_history_step(hist, no_claude_cli):
    assert connect.setup_history(None, interactive=False)["note"].startswith("not set up")
    assert HistoryConfig.load().hosts == {}
    answers = iter(["y", "n", "n", "n"])
    report = connect.setup_history(None, interactive=True, ask=lambda prompt: next(answers), say=lambda _: None)
    assert report["enabled"] == ["claude"] and report["declined"] == ["codex"]
    assert {h["host"]: h["sessions"] for h in report["detected"]} == {"claude": 2, "codex": 1}
    config = HistoryConfig.load()
    assert config.consented("claude") and not config.consented("codex") and config.decided("codex")
    assert config.hosts["claude"]["consented_at"]
    report = connect.setup_history("yes", interactive=False)
    assert report["enabled"] == ["claude", "codex"]
    assert report["connected"]["codex"]["applied"] and report["connected"]["claude"]["applied"]
    assert (hist.claude / "settings.json").exists() and (hist.codex / "config.toml").exists()


def test_python_dash_m_atmem_runs_the_cli(hist):
    import subprocess

    out = subprocess.run([sys.executable, "-m", "atmem", "history", "status"], capture_output=True, text=True,
                         check=True)
    assert "not set up" in out.stdout
