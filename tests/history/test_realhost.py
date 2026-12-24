"""Real agent CLIs: tell one session a codeword, index it, and ask a second session to find it through MCP.

Each test runs two short prompts against the real host (a few tokens) and is
skipped when the CLI is not installed. Run them with ``-m realhost``. Only the
new session's own file is indexed, into a temporary AtMem Home.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

import pytest

from atmem.history.adapters.claude import ClaudeAdapter
from atmem.history.adapters.codex import CodexAdapter

pytestmark = pytest.mark.realhost

TIMEOUT = 240


def _binary(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        pytest.skip(f"{name} CLI is not installed")
    return path


class OnlyNewFiles:
    """Wrap a real adapter so only session files created by this test are indexed."""

    def __init__(self, adapter, since: float, marker: str) -> None:
        self.adapter, self.since, self.marker = adapter, since, marker
        self.host = adapter.host

    def roots(self):
        return self.adapter.roots()

    def discover(self):
        for path in self.adapter.discover():
            try:
                if os.stat(path).st_mtime < self.since:
                    continue
                with open(path, "rb") as stream:
                    if self.marker.encode() not in stream.read(4_000_000):
                        continue
            except OSError:
                continue
            yield path

    def parse(self, path, start_offset, state):
        return self.adapter.parse(path, start_offset, state)


def _environment(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("NODE_OPTIONS", None)
    env.update(ATMEM_HOME=str(tmp_path / "home"), ATMEM_DB=str(tmp_path / "home" / "memory.db"),
               ATMEM_HISTORY="off", ATMEM_AGENT_ID="realhost-agent")
    return env


def _index(tmp_path: Path, monkeypatch, host: str, adapter) -> int:
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ATMEM_DB", str(tmp_path / "home" / "memory.db"))
    from atmem.history.config import HistoryConfig
    from atmem.history.indexer import Indexer
    from atmem.history.store import HistoryStore

    config = HistoryConfig.load()
    config.set_consent(host, True)
    config.save()
    store = HistoryStore.open_default()
    try:
        report = Indexer(store, config, adapters={host: adapter}).sync()
        return report["hosts"][host]["turns"]
    finally:
        store.close()


def _search_receipts(tmp_path: Path) -> list[str]:
    from atmem import Memory
    from atmem.receipts.journal import Journal

    memory = Memory(tmp_path / "home" / "memory.db", auto_vectors=False)
    journal = Journal(memory.store)
    try:
        return [json.loads(r[0])["receipt"]["tool"] for r in journal.db.execute(
            "SELECT signed FROM receipts WHERE op='read'")]
    finally:
        journal.db.close()
        memory.close()


def _mcp_argv() -> list[str]:
    return [sys.executable, "-m", "atmem", "mcp"]


def test_claude_code_finds_a_codeword_from_an_earlier_session(tmp_path, monkeypatch):
    claude = _binary("claude")
    codeword = "heron-" + secrets.token_hex(4)
    work = tmp_path / "work"
    work.mkdir()
    env = _environment(tmp_path)
    started = time.time() - 1
    first = subprocess.run([claude, "-p", f"Please remember this codeword for a later session: {codeword}. "
                            "Reply with just OK.", "--model", "haiku", "--strict-mcp-config"],
                           cwd=work, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    assert first.returncode == 0, first.stderr[-2000:]
    assert _index(tmp_path, monkeypatch, "claude", OnlyNewFiles(ClaudeAdapter(), started, codeword)) >= 1

    config = tmp_path / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"atmem": {"command": _mcp_argv()[0], "args": _mcp_argv()[1:],
                                                            "env": {k: env[k] for k in ("ATMEM_HOME", "ATMEM_DB",
                                                                                         "ATMEM_HISTORY",
                                                                                         "ATMEM_AGENT_ID")}}}}))
    second = subprocess.run([claude, "-p", "In an earlier session I told you a codeword starting with 'heron-'. "
                             "Use the search_history tool to find it and reply with only the codeword.",
                             "--model", "haiku", "--mcp-config", str(config), "--strict-mcp-config",
                             "--allowedTools", "mcp__atmem__search_history", "mcp__atmem__read_history"],
                            cwd=work, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    assert second.returncode == 0, second.stderr[-2000:]
    assert codeword in second.stdout
    assert "search_history" in _search_receipts(tmp_path)


def test_codex_finds_a_codeword_from_an_earlier_session(tmp_path, monkeypatch):
    codex = _binary("codex")
    codeword = "osprey-" + secrets.token_hex(4)
    work = tmp_path / "work"
    work.mkdir()
    env = _environment(tmp_path)
    started = time.time() - 1
    first = subprocess.run([codex, "exec", "--skip-git-repo-check", "--ignore-user-config", "-s", "read-only",
                            f"Please remember this codeword for a later session: {codeword}. Reply with just OK."],
                           cwd=work, env=env, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    assert first.returncode == 0, first.stderr[-2000:]
    assert _index(tmp_path, monkeypatch, "codex", OnlyNewFiles(CodexAdapter(), started, codeword)) >= 1

    argv = _mcp_argv()
    overrides = [
        "-c", f"mcp_servers.atmem.command={json.dumps(argv[0])}",
        "-c", f"mcp_servers.atmem.args={json.dumps(argv[1:])}",
        "-c", "mcp_servers.atmem.env={" + ", ".join(f"{k} = {json.dumps(env[k])}" for k in
                                                     ("ATMEM_HOME", "ATMEM_DB", "ATMEM_HISTORY", "ATMEM_AGENT_ID"))
        + "}",
        "-c", "mcp_servers.atmem.default_tools_approval_mode=\"approve\"",
    ]
    last = tmp_path / "last.txt"
    second = subprocess.run([codex, "exec", "--skip-git-repo-check", "--ignore-user-config", "-s", "read-only",
                             *overrides, "-o", str(last),
                             "In an earlier session I told you a codeword starting with 'osprey-'. Use the "
                             "search_history tool to find it and reply with only the codeword."],
                            cwd=work, env=env, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    assert second.returncode == 0, second.stderr[-2000:]
    answer = last.read_text() if last.exists() else second.stdout
    assert codeword in answer, (second.stdout[-2000:], second.stderr[-2000:])
    assert "search_history" in _search_receipts(tmp_path)


def test_claude_code_writes_its_own_query(tmp_path, monkeypatch):
    claude = _binary("claude")
    env = _environment(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("ATMEM_HOME", env["ATMEM_HOME"])
    monkeypatch.setenv("ATMEM_DB", env["ATMEM_DB"])
    from atmem.history.api import HistoryService

    service = HistoryService()
    for day in range(1, 8):
        service.append(f"day-{day}", [{"content": f"Deploy {'failed' if day in (2, 5, 6) else 'passed'} for heron-service.",
                                       "timestamp": f"2026-12-0{day}T09:00:00Z"}], host="ops")
    service.close()
    config = tmp_path / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"atmem": {"command": _mcp_argv()[0], "args": _mcp_argv()[1:],
                      "env": {k: env[k] for k in ("ATMEM_HOME", "ATMEM_DB", "ATMEM_HISTORY", "ATMEM_AGENT_ID")}}}}))
    done = subprocess.run([claude, "-p", "How many times did the heron-service deploy fail, according to my past sessions? "
                           "Count them with your own SQL through the query_history tool. Reply with only the number.",
                           "--model", "haiku", "--mcp-config", str(config), "--strict-mcp-config",
                           "--allowedTools", "mcp__atmem__query_history"],
                          cwd=work, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "3" in done.stdout
    assert "query_history" in _search_receipts(tmp_path)
