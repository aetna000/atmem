"""Tell the dashboard this agent is running.

When `atmem mcp` runs with a workspace credential (written by `atmem setup`), the
dashboard shows the agent as "Not reporting" unless something reports. This sends a
small best-effort heartbeat at startup and then every minute. It also carries one
event per memory action since the last report: what the agent did (saved, searched,
deleted), when, which memory record IDs were involved and how many results came
back. Never the memory text, the search words or file names. Activity on atmem.ai
shows these as an audit trail. It never blocks or
stops the memory server, stays silent on network errors, and sends nothing when no
credential is configured or when ATMEM_NO_HEARTBEAT=1.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
import threading
from typing import Callable

INTERVAL_SECONDS = 60.0
ACTIVITY_DELAY_SECONDS = 5.0
SAVED_TOOLS = frozenset({"add_memory", "memory_remember"})
SEARCHED_TOOLS = frozenset({"search_memory", "memory_recall", "memory_recall_block", "memory_context_pack",
                            "get_profile", "list_memories", "search_history"})
DELETED_TOOLS = frozenset({"delete_memory", "memory_forget"})
MAX_QUEUE = 200
MAX_EVENTS_PER_REPORT = 50
MAX_RECORDS_PER_EVENT = 10
_RECORD_ID = re.compile(r"[A-Za-z0-9_.:-]{1,96}")


def record_ids(outcome) -> list[str]:
    """Opaque record IDs from a tool result, in order, without any text."""
    rows = outcome.get("results") if isinstance(outcome, dict) else outcome
    if isinstance(outcome, dict) and rows is None and isinstance(outcome.get("id"), str):
        rows = [outcome]
    ids: list[str] = []
    for row in rows if isinstance(rows, list) else []:
        value = row.get("id") if isinstance(row, dict) else None
        if isinstance(value, str) and _RECORD_ID.fullmatch(value) and value not in ids:
            ids.append(value)
    return ids


def result_count(outcome) -> int:
    rows = outcome.get("results") if isinstance(outcome, dict) else outcome
    return len(rows) if isinstance(rows, list) else 0


def enabled() -> bool:
    return os.environ.get("ATMEM_NO_HEARTBEAT", "").strip().lower() not in {"1", "true", "yes", "on"}


class Heartbeat:
    def __init__(self, credential: Path, *, interval: float = INTERVAL_SECONDS,
                 loader: Callable | None = None) -> None:
        self.credential = credential
        self.interval = interval
        self._loader = loader
        self._stop = threading.Event()
        self._news = threading.Event()
        self._lock = threading.Lock()
        self._events: list[dict] = []
        self._thread: threading.Thread | None = None
        self.sent = 0

    def tool_used(self, name: str, outcome=None) -> None:
        """Queue one successful memory action: its kind, time, record IDs and result count."""
        action = ("saved" if name in SAVED_TOOLS else "searched" if name in SEARCHED_TOOLS
                  else "deleted" if name in DELETED_TOOLS else None)
        if action is None:
            return
        event = {"action": action, "tool": name, "at": int(time.time() * 1000),
                 "records": record_ids(outcome)[:MAX_RECORDS_PER_EVENT]}
        if action == "searched":
            event["results"] = min(result_count(outcome), 10000)
        with self._lock:
            self._events.append(event)
            del self._events[:-MAX_QUEUE]
        self._news.set()

    def _take(self) -> list[dict]:
        with self._lock:
            taken, self._events = self._events[:MAX_EVENTS_PER_REPORT], self._events[MAX_EVENTS_PER_REPORT:]
        if self._events:
            self._news.set()
        return taken

    def _restore(self, taken: list[dict]) -> None:
        with self._lock:
            self._events = (taken + self._events)[-MAX_QUEUE:]

    def beat(self) -> bool:
        """Send one heartbeat. Returns False on any failure; never raises."""
        try:
            loader = self._loader
            if loader is None:
                from .client import load_connection as loader
            client, binding = loader(self.credential)
            workspace = binding.get("workspaceId")
            if not isinstance(workspace, str) or not workspace:
                return False
        except BaseException:  # best effort: a dashboard signal must never affect memory
            return False
        activity = self._take()
        body = {"status": "ok", **({"events": activity} if activity else {})}
        try:
            client.request("/v1/workspaces/" + workspace + "/heartbeat", method="POST", body=body)
        except BaseException:
            self._restore(activity)
            return False
        self.sent += 1
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            self._news.clear()
            self.beat()
            # Wake early, shortly after memory work, so Activity updates within seconds.
            if self._news.wait(self.interval) and not self._stop.is_set():
                self._stop.wait(min(ACTIVITY_DELAY_SECONDS, self.interval))

    def start(self) -> "Heartbeat":
        self._thread = threading.Thread(target=self._run, name="atmem-heartbeat", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._news.set()


def start_for_mcp(guard, *, interval: float = INTERVAL_SECONDS, loader: Callable | None = None) -> Heartbeat | None:
    """Start heartbeats only when the server is bound to a workspace credential."""
    if guard is None or not enabled():
        return None
    path = getattr(guard, "path", None)
    if not path:
        return None
    return Heartbeat(Path(path), interval=interval, loader=loader).start()
