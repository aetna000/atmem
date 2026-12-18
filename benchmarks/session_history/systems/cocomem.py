"""cocomem (github.com/cocoindex-io/cocomem, Apache-2.0) as a system under test.

cocomem runs from its own virtual environment (``--cocomem-venv``), never the one this
harness runs in. Per question it gets:

- ``COCOMEM_DIR`` = ``<question>/idx/cocomem``, with a ``settings.yml`` that has one
  source: the fake home's ``.claude/projects``;
- ``HOME`` and ``CLAUDE_CONFIG_DIR`` pointing at the fake home (``isolated_env``);
- ``COCOINDEX_DISABLE_USAGE_TRACKING=1``, CocoIndex's documented telemetry opt-out
  (cocomem sends none of its own).

Index: ``cocomem reindex`` (starts the daemon, waits for the first full scan), then
``cocomem daemon stop``. Search: ``cocomem search <query> --all -n <limit> --json`` with
``COCOMEM_NO_DAEMON=1``, which reads the store as it is, as cocomem's own benchmark does.
cocomem's search requires every word, and widens to any word when nothing has them all.
Each hit is one event; its ``session_id`` is the session file's uuid.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.session_history.common import QuestionPaths, dir_size
from benchmarks.session_history.systems.base import (
    IndexResult,
    SearchResult,
    isolated_env,
    timed_run,
)

_SETTINGS_SNIPPET = """
import sys
from pathlib import Path
from cocomem.paths import Paths
from cocomem.settings import Settings, Source, save_settings
save_settings(Paths(home=Path(sys.argv[1])),
              Settings(sources=[Source(name="history", agent="claude-code", root=sys.argv[2])]))
"""
_COUNT_SQL = "SELECT (SELECT count(*) FROM sessions) AS sessions, (SELECT count(*) FROM events) AS events"


def cocomem_version(venv: Path) -> str:
    out = subprocess.run(
        [str(venv / "bin" / "python"), "-I", "-c",
         "import importlib.metadata as m;print(m.version('cocomem'), m.version('cocoindex'))"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    return f"cocomem {out[0]} (cocoindex {out[1]})"


class CocomemSystem:
    name = "cocomem"

    def __init__(self, paths: QuestionPaths, venv: Path) -> None:
        self.paths = paths
        self.venv = venv.resolve()
        self.bin = self.venv / "bin" / "cocomem"
        self.idx = paths.index_dir(self.name)
        self.cwd = paths.root / "cwd"
        self.cwd.mkdir(parents=True, exist_ok=True)
        base = {"COCOMEM_DIR": str(self.idx), "COCOINDEX_DISABLE_USAGE_TRACKING": "1"}
        self.env = isolated_env(paths, paths.root / "tmp", base, [str(self.venv / "bin")])
        self.read_env = {**self.env, "COCOMEM_NO_DAEMON": "1"}

    def describe(self) -> dict[str, Any]:
        return {
            "system": self.name,
            "version": cocomem_version(self.venv),
            "search_command": "cocomem search <query> --all -n <limit> --json",
            "env": {"COCOINDEX_DISABLE_USAGE_TRACKING": "1", "COCOMEM_NO_DAEMON": "1 (search)"},
        }

    def index(self) -> IndexResult:
        if self.idx.exists():
            shutil.rmtree(self.idx)
        self.idx.mkdir(parents=True, mode=0o700)
        subprocess.run(
            [str(self.venv / "bin" / "python"), "-I", "-c", _SETTINGS_SNIPPET,
             str(self.idx), str(self.paths.projects)],
            check=True, capture_output=True, text=True,
        )
        proc, seconds = timed_run([str(self.bin), "reindex"], self.env, self.cwd)
        stop, _ = timed_run([str(self.bin), "daemon", "stop"], self.env, self.cwd, timeout=120)
        if proc.returncode != 0:
            return IndexResult(seconds, dir_size(self.idx), ok=False,
                               error=f"reindex: {proc.stdout[-500:]}{proc.stderr[-1500:]}")
        counts = self._query(_COUNT_SQL)
        detail = {"daemon_stop_rc": stop.returncode, **(counts[0] if counts else {})}
        return IndexResult(seconds, self._index_bytes(), detail=detail)

    def _index_bytes(self) -> int:
        # The whole state directory minus the daemon's log and runtime files.
        skip = {"daemon.log", "daemon.pid", "daemon.lock", "client.lock", "last_exit"}
        total = dir_size(self.idx)
        for name in skip:
            p = self.idx / name
            if p.is_file():
                total -= p.stat().st_size
        return total

    def _query(self, sql: str) -> list[dict[str, Any]]:
        proc, _ = timed_run([str(self.bin), "query", "--json", sql], self.read_env, self.cwd)
        if proc.returncode != 0:
            return []
        data = json.loads(proc.stdout)
        return [dict(zip(data["columns"], row, strict=True)) for row in data["rows"]]

    def search(self, query: str, limit: int) -> SearchResult:
        argv = [str(self.bin), "search", "--all", "-n", str(limit), "--json"]
        # A query that starts with "-" would be read as an option; "--" ends the options.
        argv += ["--", query] if query.startswith("-") else [query]
        proc, seconds = timed_run(argv, self.read_env, self.cwd, timeout=120)
        if proc.returncode != 0:
            return SearchResult([], seconds, error=(proc.stdout + proc.stderr)[-1000:])
        data = json.loads(proc.stdout)
        hits = data.get("hits", [])
        return SearchResult(
            [h.get("session_id") for h in hits],
            seconds,
            raw_hits=len(hits),
            detail={"widened": bool(data.get("widened"))},
        )

    def close(self) -> None:
        # Make sure no daemon is left behind for this question.
        timed_run([str(self.bin), "daemon", "stop"], self.env, self.cwd, timeout=120)
