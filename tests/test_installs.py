"""One AtMem per computer: the newest install is the one that runs, and an ended key is said out loud."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from atmem import installs, prompt_hook
from atmem.governance import client as governance
from atmem.governance.guard import GovernanceGuard
from atmem.mcp import MCPServer

posix = pytest.mark.skipif(os.name == "nt", reason="uses shell scripts")


@pytest.mark.skipif(not installs._safe_path_flags(), reason="Python 3.10 can only do this for an installed AtMem, not a checkout")
def test_a_projects_own_atmem_folder_is_never_loaded(tmp_path):
    (tmp_path / "atmem").mkdir()
    (tmp_path / "atmem" / "__init__.py").write_text("raise SystemExit('the wrong atmem')")
    shown = subprocess.run([sys.executable, *installs.module_arguments("atmem.cli", "--version")], cwd=tmp_path,
                           capture_output=True, text=True, timeout=60)
    assert shown.returncode == 0 and shown.stdout.startswith("atmem "), shown.stderr


def test_settings_from_older_versions_are_still_recognised():
    for flags in ([], ["-P"], ["-I"]):
        assert installs.without_flags([*flags, "-m", "atmem.cli", "mcp"])[:3] == ["-m", "atmem.cli", "mcp"]
    assert installs.without_flags(None) == []


def _program(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + text + "\n")
    path.chmod(0o755)
    return path


@posix
@pytest.mark.parametrize("linked", [False, True])
def test_an_older_copy_that_comes_first_is_reported_with_a_fix_that_works(tmp_path, monkeypatch, linked):
    app = tmp_path / "my app"
    python = _program(app / "python" / "bin" / "python", "")
    own = _program(app / "bin" / "atmem", f'# {app}/python/bin/python\necho "atmem 9.9.9"')
    real = _program(tmp_path / ("conda" if linked else "old") / "atmem", 'echo "atmem 2.3.14"')
    first = tmp_path / "old" / "atmem"
    if linked:
        first.parent.mkdir()
        first.symlink_to(real)
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setenv("PATH", f"{first.parent}:/usr/bin:/bin")
    other = installs.other_copy_first()
    assert (other["version"], other["path"], other["this_command"]) == ("2.3.14", str(first), str(own))
    assert "2.3.14" in installs.describe(other) and not other["fix"].startswith("sudo")
    subprocess.run(["sh", "-c", other["fix"]], check=True)
    assert first.resolve() == own.resolve() and installs.other_copy_first() is None
    assert (real if linked else first.with_name("atmem-2.3.14")).is_file()  # The other copy is kept.


@posix
def test_a_python_environment_is_left_alone(tmp_path, monkeypatch):
    app = tmp_path / "app"
    monkeypatch.setattr(sys, "executable", str(_program(app / "python" / "bin" / "python", "")))
    _program(app / "bin" / "atmem", f"# {app}/python/bin/python")
    _program(tmp_path / "env" / "bin" / "atmem", 'echo "atmem 2.3.14"')
    (tmp_path / "env" / "pyvenv.cfg").write_text("")
    monkeypatch.setenv("PATH", f"{tmp_path / 'env' / 'bin'}:/usr/bin:/bin")
    other = installs.other_copy_first()
    assert other["fix"] is None and str(app / "bin" / "atmem") in installs.describe(other)


def _refused():
    error = PermissionError("refused")
    error.code, error.status = "invalid_credential", 401
    return error


def test_a_revoked_key_tells_the_agent_what_the_user_must_do(tmp_path, monkeypatch):
    client = Mock()
    client.policy.side_effect = _refused()
    monkeypatch.setattr("atmem.governance.guard.load_connection",
                        lambda path: (client, {"enforce": True, "agentId": "main", "workspaceId": "c" * 32}))
    guard = GovernanceGuard(tmp_path / "connection.json")
    monkeypatch.setattr(GovernanceGuard, "configured", lambda: guard)
    reply = MCPServer(Mock(), default_subject="project:shared").handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_memory", "arguments": {"query": "x"}}})
    text = reply["result"]["content"][0]["text"]
    assert reply["result"]["isError"] and "Tell the user" in text and "revoked" in text and "https://atmem.ai/account/" in text


def test_the_message_hook_says_it_once_in_each_chat(tmp_path, monkeypatch):
    source = {"home": str(tmp_path), "db": "x", "remote": None, "agent": "claude", "subject": "s"}
    monkeypatch.setattr(prompt_hook, "_servers", lambda *_: {"atmem": {"env": {}}})
    monkeypatch.setattr(prompt_hook, "_ours", lambda *_: source)
    monkeypatch.setattr("atmem.governance.host_files.out_of_reach", lambda *_: False)
    monkeypatch.setattr(prompt_hook, "_look_up", Mock(side_effect=prompt_hook.KeyEnded))

    def ask(chat):
        return json.dumps(prompt_hook.answer({"prompt": "My favourite colour is red", "session_id": chat, "cwd": str(tmp_path)},
                                             agent="claude", config=tmp_path / "c", home=tmp_path))

    first = ask("one")
    assert "revoked" in first and "save it now" not in first
    assert "revoked" not in ask("one") and "revoked" in ask("two")


def test_status_names_agents_whose_key_ended_and_ignores_being_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    problems = {"claude": _refused(), "codex": OSError("offline"), "cursor": None}
    for name in problems:
        path = tmp_path / "agents" / ("a" * 32) / f"agent-{name}" / "config" / "governance" / "connection.json"
        path.parent.mkdir(parents=True)
        path.write_text(name)
    monkeypatch.setattr(governance, "load_connection", lambda path: (
        Mock(request=Mock(side_effect=problems[path.read_text()], return_value={})), {"agentId": path.read_text()}))
    assert governance.ended_keys() == ["claude"]
