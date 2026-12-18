"""AtMem 2.9 session history as a system under test: a thin adapter.

AtMem 2.9 reads the same Claude Code session files (``$CLAUDE_CONFIG_DIR/projects``) into
``<ATMEM_HOME>/history/history.db``. This adapter only runs its public commands:

- index:  ``atmem history sync --host claude --full`` (after the setup commands, below)
- search: ``atmem history search <query> --host claude --limit <n> --json``, or in
  ``python`` mode ``Memory(...).history.search(query, host="claude", limit=n)`` in one
  long-lived worker process (no process start per query).

Each question gets ``ATMEM_HOME=<question>/idx/atmem`` and the fake ``HOME`` and
``CLAUDE_CONFIG_DIR`` from ``isolated_env``. Every command line is a template, so a flag
renamed in the core branch is a ``--atmem-*`` option away, not a code change.

Mapping a hit to a session uses, in order: a session field (``native_session``,
``session_id``, ``session``, ``sessionId``), else the ``ref`` ``claude:<sid8>:<seq>``,
whose 8-character prefix is matched against the question's own session uuids. A prefix
that matches none or several is counted as unmapped and reported.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmarks.session_history.common import QuestionPaths, dir_size
from benchmarks.session_history.systems.base import (
    IndexResult,
    SearchResult,
    isolated_env,
    timed_run,
)

SESSION_KEYS = ("native_session", "session_id", "session", "sessionId", "native_session_id")
LIST_KEYS = ("hits", "results", "items", "turns")


@dataclass
class AtMemConfig:
    command: list[str] = field(default_factory=lambda: ["atmem"])  # how to run the CLI
    # Run before the first sync, in order (consent and the like). Placeholders as below.
    setup: list[list[str]] = field(default_factory=list)
    sync: list[str] = field(
        default_factory=lambda: ["history", "sync", "--host", "claude", "--full"]
    )
    # {query} and {limit} are replaced; {query} must be a whole argument.
    search: list[str] = field(
        default_factory=lambda: [
            "history", "search", "{query}", "--host", "claude", "--limit", "{limit}", "--json"
        ]
    )
    mode: str = "cli"  # or "python"
    python: str = sys.executable  # interpreter for python mode (has atmem importable)
    memory_factory: str = "atmem:Memory"  # module:callable, called with no arguments
    extra_env: dict[str, str] = field(default_factory=dict)
    max_limit: int | None = None  # cap the limit asked for, if the CLI enforces one

    @classmethod
    def from_args(
        cls,
        command: str | None,
        setup: str | None,
        sync: str | None,
        search: str | None,
        mode: str | None,
        python: str | None,
        factory: str | None,
        max_limit: int | None,
    ) -> AtMemConfig:
        cfg = cls()
        if command:
            cfg.command = shlex.split(command)
        if setup:
            cfg.setup = [shlex.split(s) for s in json.loads(setup)]
        if sync:
            cfg.sync = shlex.split(sync)
        if search:
            cfg.search = shlex.split(search)
        if mode:
            cfg.mode = mode
        if python:
            cfg.python = python
        if factory:
            cfg.memory_factory = factory
        cfg.max_limit = max_limit
        return cfg


def map_hit(hit: dict[str, Any], sessions: list[str]) -> tuple[str | None, str | None]:
    """The session uuid of one hit, and a note when it could not be mapped."""
    for key in SESSION_KEYS:
        value = hit.get(key)
        if isinstance(value, str) and value:
            if value in sessions:
                return value, None
            matches = [s for s in sessions if s.startswith(value)]
            if len(matches) == 1:
                return matches[0], None
    ref = hit.get("ref")
    if isinstance(ref, str) and ref.count(":") >= 2:
        prefix = ref.split(":")[1]
        matches = [s for s in sessions if s.startswith(prefix)]
        if len(matches) == 1:
            return matches[0], None
        return None, f"ref {ref}: {len(matches)} sessions match"
    return None, "no session field or ref"


def hits_of(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [h for h in payload if isinstance(h, dict)]
    if isinstance(payload, dict):
        for key in LIST_KEYS:
            if isinstance(payload.get(key), list):
                return [h for h in payload[key] if isinstance(h, dict)]
    return []


def _fill(template: list[str], **values: str) -> list[str]:
    return [values[a[1:-1]] if a[1:-1] in values and a.startswith("{") else a for a in template]


_WORKER = r"""
import importlib, json, sys, time
module, _, attr = sys.argv[1].partition(":")
memory = getattr(importlib.import_module(module), attr)()
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    start = time.perf_counter()
    try:
        hits = memory.history.search(req["query"], host="claude", limit=req["limit"])
        hits = [h if isinstance(h, dict) else getattr(h, "__dict__", {"value": str(h)}) for h in hits]
        out = {"hits": hits, "seconds": time.perf_counter() - start}
    except Exception as e:  # report, keep serving
        out = {"error": f"{type(e).__name__}: {e}", "seconds": time.perf_counter() - start}
    print(json.dumps(out, default=str), flush=True)
"""


class AtMemSystem:
    name = "atmem"

    def __init__(self, paths: QuestionPaths, sessions: list[str], config: AtMemConfig) -> None:
        self.paths = paths
        self.sessions = sessions
        self.cfg = config
        self.idx = paths.index_dir(self.name)
        self.cwd = paths.root / "cwd"
        self.cwd.mkdir(parents=True, exist_ok=True)
        bin_dirs = [str(Path(config.command[0]).parent)] if os.sep in config.command[0] else []
        bin_dirs.append(str(Path(config.python).parent))
        extra = {"ATMEM_HOME": str(self.idx), "ATMEM_AGENT_ID": "session-history-bench"}
        extra.update(config.extra_env)
        self.env = isolated_env(paths, paths.root / "tmp", extra, bin_dirs)
        self._worker: subprocess.Popen[str] | None = None

    def describe(self) -> dict[str, Any]:
        version = "unknown"
        try:
            proc = subprocess.run([*self.cfg.command, "--version"], env=self.env, cwd=self.cwd,
                                  capture_output=True, text=True, timeout=60, check=False)
            version = (proc.stdout or proc.stderr).strip().splitlines()[0] if proc.returncode == 0 else version
        except (OSError, subprocess.TimeoutExpired, IndexError):
            pass
        return {
            "system": self.name,
            "version": version,
            "mode": self.cfg.mode,
            "setup_commands": [shlex.join(["atmem", *s]) for s in self.cfg.setup],
            "sync_command": shlex.join(["atmem", *self.cfg.sync]),
            "search_command": (
                shlex.join(["atmem", *self.cfg.search])
                if self.cfg.mode == "cli"
                else f"{self.cfg.memory_factory}().history.search(query, host='claude', limit=n)"
            ),
        }

    def _run(self, args: list[str], timeout: float = 1800) -> tuple[subprocess.CompletedProcess[str], float]:
        return timed_run([*self.cfg.command, *args], self.env, self.cwd, timeout=timeout)

    def index(self) -> IndexResult:
        if self.idx.exists():
            shutil.rmtree(self.idx)
        self.idx.mkdir(parents=True, mode=0o700)
        start = time.perf_counter()
        for step in self.cfg.setup:
            proc, _ = self._run(step)
            if proc.returncode != 0:
                return IndexResult(time.perf_counter() - start, dir_size(self.idx), ok=False,
                                   error=f"setup {step}: {(proc.stdout + proc.stderr)[-1500:]}")
        setup_s = time.perf_counter() - start
        proc, seconds = self._run(self.cfg.sync)
        if proc.returncode != 0:
            return IndexResult(seconds, dir_size(self.idx), ok=False,
                               error=f"sync: {(proc.stdout + proc.stderr)[-1500:]}")
        history = self.idx / "history"
        size = dir_size(history) if history.is_dir() else dir_size(self.idx)
        return IndexResult(seconds, size, detail={"setup_seconds": setup_s,
                                                   "measured_dir": "history" if history.is_dir() else "."})

    def _limit(self, limit: int) -> int:
        return min(limit, self.cfg.max_limit) if self.cfg.max_limit else limit

    def search(self, query: str, limit: int) -> SearchResult:
        limit = self._limit(limit)
        if self.cfg.mode == "python":
            return self._search_python(query, limit)
        template = self.cfg.search
        if query.startswith("-") and "{query}" in template:
            # Put the query after "--" so it is not read as an option.
            template = [a for a in template if a != "{query}"] + ["--", "{query}"]
        argv = _fill(template, query=query, limit=str(limit))
        proc, seconds = self._run(argv, timeout=120)
        if proc.returncode != 0:
            return SearchResult([], seconds, error=(proc.stdout + proc.stderr)[-1000:])
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            return SearchResult([], seconds, error=f"not JSON: {e}: {proc.stdout[:300]}")
        return self._mapped(hits_of(payload), seconds)

    def _mapped(self, hits: list[dict[str, Any]], seconds: float) -> SearchResult:
        mapped, notes = [], []
        for hit in hits:
            sid, note = map_hit(hit, self.sessions)
            mapped.append(sid)
            if note:
                notes.append(note)
        return SearchResult(mapped, seconds, raw_hits=len(hits),
                            detail={"unmapped": len(notes), "unmapped_examples": notes[:3]})

    def _search_python(self, query: str, limit: int) -> SearchResult:
        if self._worker is None:
            self._worker = subprocess.Popen(
                [self.cfg.python, "-c", _WORKER, self.cfg.memory_factory],
                env=self.env, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True,
            )
            ready = self._worker.stdout.readline() if self._worker.stdout else ""
            if not ready:
                err = self._worker.stderr.read() if self._worker.stderr else ""
                self._worker = None
                return SearchResult([], 0.0, error=f"python worker did not start: {err[-1000:]}")
        assert self._worker.stdin and self._worker.stdout
        self._worker.stdin.write(json.dumps({"query": query, "limit": limit}) + "\n")
        self._worker.stdin.flush()
        out = json.loads(self._worker.stdout.readline())
        if "error" in out:
            return SearchResult([], out["seconds"], error=out["error"])
        return self._mapped(hits_of(out), out["seconds"])

    def close(self) -> None:
        if self._worker is not None:
            if self._worker.stdin:
                self._worker.stdin.close()
            try:
                self._worker.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self._worker.kill()
            self._worker = None
