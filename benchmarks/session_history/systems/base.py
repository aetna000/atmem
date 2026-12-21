"""The interface every system under test implements, and the isolated environment it runs in."""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from benchmarks.session_history.common import QuestionPaths, assert_not_real_home


@dataclass
class IndexResult:
    seconds: float  # wall time to build the index from nothing
    bytes_on_disk: int  # size of the index directory afterwards
    ok: bool = True
    error: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchResult:
    hit_sessions: list[str | None]  # session uuid per hit, best first; None if unmapped
    seconds: float  # wall time of the search call
    raw_hits: int = 0
    error: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class SessionSearchSystem(Protocol):
    """One system under test. One instance per question; ``close`` when done."""

    name: str

    def describe(self) -> dict[str, Any]:
        """Name, version and settings, for the report."""
        ...

    def index(self) -> IndexResult:
        """Build the index of this question's fake home from nothing."""
        ...

    def search(self, query: str, limit: int) -> SearchResult:
        """Run one query; ``limit`` is the number of hits asked for."""
        ...

    def close(self) -> None: ...


def isolated_env(
    paths: QuestionPaths, tmp: Path, extra: dict[str, str] | None = None, path_dirs: list[str] | None = None
) -> dict[str, str]:
    """A fresh environment that points every agent-history location at the fake home.

    Nothing is inherited from the caller except a minimal PATH and locale, so neither
    system can find the real ~/.claude, ~/.codex or its own real state directory.
    """
    assert_not_real_home(paths.home)
    tmp.mkdir(parents=True, exist_ok=True)
    home = str(paths.home)
    env = {
        "HOME": home,
        "USER": "bench",
        "LOGNAME": "bench",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": str(tmp),
        "CLAUDE_CONFIG_DIR": str(paths.claude_config_dir),
        "CODEX_HOME": str(paths.home / ".codex"),
        "XDG_CONFIG_HOME": str(paths.home / ".config"),
        "XDG_DATA_HOME": str(paths.home / ".local" / "share"),
        "XDG_CACHE_HOME": str(paths.home / ".cache"),
        "XDG_STATE_HOME": str(paths.home / ".local" / "state"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PATH": os.pathsep.join([*(path_dirs or []), "/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
    }
    if os.name == "nt":
        # Windows keeps per-user state under the profile and AppData folders; point them at the
        # fake home too, and keep only the system variables a Windows process needs to start.
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        env.update({
            "USERPROFILE": home,
            "APPDATA": str(paths.home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(paths.home / "AppData" / "Local"),
            "TEMP": str(tmp),
            "TMP": str(tmp),
            "SystemRoot": system_root,
            "windir": system_root,
            "COMSPEC": os.environ.get("COMSPEC", system_root + r"\System32\cmd.exe"),
            "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
            "PATH": os.pathsep.join([*(path_dirs or []), system_root + r"\System32", system_root]),
        })
    if extra:
        env.update(extra)
    return env


def timed_run(
    argv: list[str], env: dict[str, str], cwd: Path, timeout: float = 600
) -> tuple[subprocess.CompletedProcess[str], float]:
    start = time.perf_counter()
    proc = subprocess.run(
        argv, env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
    )
    return proc, time.perf_counter() - start
