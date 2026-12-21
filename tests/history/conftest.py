from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CLAUDE_FIXTURE = FIXTURES / "claude" / "2.1"
CODEX_FIXTURE = FIXTURES / "codex" / "0.172"
CLAUDE_SESSION = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
CODEX_SESSION = "7c6b5a49-3827-4165-9054-a3b2c1d0e9f8"


def pytest_configure(config):
    config.addinivalue_line("markers", "realhost: runs a real agent CLI (Claude Code or Codex); skipped when absent")


def pytest_collection_modifyitems(config, items):
    # Real-host runs spend a few model tokens: only with `-m realhost` or ATMEM_REALHOST=1.
    if "realhost" in (config.getoption("-m") or "") or os.environ.get("ATMEM_REALHOST") == "1":
        return
    skip = pytest.mark.skip(reason="real-host test: run with -m realhost or ATMEM_REALHOST=1")
    for item in items:
        if "realhost" in item.keywords:
            item.add_marker(skip)


def iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) - delta).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def claude_user(text: str, *, ts: str | None = None, cwd: str = "/home/dev/projects/falcon", sid: str = "s") -> dict:
    return {"type": "user", "uuid": str(uuid.uuid4()), "timestamp": ts or iso(), "sessionId": sid, "cwd": cwd,
            "gitBranch": "main", "message": {"role": "user", "content": text}}


def claude_answer(text: str, *, ts: str | None = None, cwd: str = "/home/dev/projects/falcon", sid: str = "s") -> dict:
    return {"type": "assistant", "uuid": str(uuid.uuid4()), "timestamp": ts or iso(), "sessionId": sid, "cwd": cwd,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def write_lines(path: Path, rows: list[dict], *, mode: str = "a", newline: str = "\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, mode + "b") as stream:
        for row in rows:
            stream.write((json.dumps(row) + newline).encode())


@pytest.fixture
def hist(tmp_path, monkeypatch):
    """An isolated AtMem Home, user home and copies of the Claude Code and Codex fixtures."""
    user = tmp_path / "user"
    user.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(user))
    # Windows keeps Cursor (and other apps) under the profile's AppData folders.
    monkeypatch.setenv("APPDATA", str(user / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(user / "AppData" / "Local"))
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ATMEM_DB", str(tmp_path / "home" / "memory" / "memories.db"))
    claude = tmp_path / "claude"
    codex = tmp_path / "codex"
    shutil.copytree(CLAUDE_FIXTURE, claude)
    shutil.copytree(CODEX_FIXTURE, codex)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    monkeypatch.setenv("CODEX_HOME", str(codex))
    for name in ("ATMEM_AGENT_ID", "ATMEM_RECEIPTS", "ATMEM_HISTORY", "ATMEM_HISTORY_FACTS", "ATMEM_EXTRACTOR"):
        monkeypatch.delenv(name, raising=False)

    from atmem.history.config import HistoryConfig

    def consent(*hosts: str) -> HistoryConfig:
        config = HistoryConfig.load()
        for host in hosts:
            config.set_consent(host, True)
        config.save()
        return config

    def indexer(memory=None, *, config=None, store=None):
        from atmem.history.indexer import Indexer
        from atmem.history.store import HistoryStore

        store = store or HistoryStore.open_default()
        return Indexer(store, config or HistoryConfig.load(), memory=memory)

    project = claude / "projects" / "-home-dev-projects-falcon"
    return SimpleNamespace(root=tmp_path, claude=claude, codex=codex, project=project, consent=consent,
                           indexer=indexer, iso=iso, user=claude_user, answer=claude_answer, write=write_lines,
                           claude_file=project / f"{CLAUDE_SESSION}.jsonl",
                           codex_file=next(codex.rglob("rollout-*.jsonl")))
