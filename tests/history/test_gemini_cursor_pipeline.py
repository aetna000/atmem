"""Gemini CLI and Cursor sessions flow through sync into search_history."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from atmem.history.adapters import load_adapter

FIXTURES = Path(__file__).resolve().parents[1] / "history_adapters" / "fixtures"


@pytest.fixture
def home(tmp_path, monkeypatch):
    user = tmp_path / "user"
    user.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(user))
    monkeypatch.setenv("APPDATA", str(user / "AppData" / "Roaming"))
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)  # CI runners set it; Cursor reads it on Linux
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "atmem-home"))
    return user


def _cursor_root(user: Path) -> Path:
    if sys.platform == "darwin":
        return user / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage"
    if sys.platform.startswith("win"):
        return user / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage"
    return user / ".config" / "Cursor" / "User" / "globalStorage"


def test_gemini_and_cursor_sessions_become_searchable(home) -> None:
    gemini = home / ".gemini" / "tmp" / "demo-project"
    shutil.copytree(FIXTURES / "gemini" / "0.46" / "demo-project", gemini)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "history_adapters"))
    from test_cursor_adapter import build_db  # synthetic Cursor state.vscdb

    root = _cursor_root(home)
    root.mkdir(parents=True)
    built = build_db(root)
    if built.name != "state.vscdb":
        built.rename(root / "state.vscdb")

    assert load_adapter("gemini").roots()[0].is_relative_to(home)
    assert load_adapter("cursor").roots()[0].is_relative_to(home)

    import json
    import os
    import subprocess

    env = {**os.environ}

    def cli(*args: str) -> dict:
        out = subprocess.run([sys.executable, "-m", "atmem", "history", *args, "--json"],
                             capture_output=True, text=True, env=env, check=True).stdout
        return json.loads(out)

    cli("enable", "gemini", "cursor")
    cli("sync")
    listed = cli("sessions", "--limit", "50")
    rows = listed.get("sessions", listed) if isinstance(listed, dict) else listed
    assert {"gemini", "cursor"} <= {row["host"] for row in rows}, rows
