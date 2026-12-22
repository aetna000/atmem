"""Tell the dashboard this agent is running.

When `atmem mcp` runs with a workspace credential (written by `atmem setup`), the
dashboard shows the agent as "Not reporting" unless something reports. This sends a
small best-effort heartbeat at startup and then every minute, with counts of memory
work since the last report (how many memories were saved and searches made, never
their content) so Activity on atmem.ai shows the agent using memory. It never blocks or
stops the memory server, stays silent on network errors, and sends nothing when no
credential is configured or when ATMEM_NO_HEARTBEAT=1.
"""
from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Callable

INTERVAL_SECONDS = 60.0
ACTIVITY_DELAY_SECONDS = 5.0
SAVED_TOOLS = frozenset({"add_memory", "memory_remember"})
SEARCHED_TOOLS = frozenset({"search_memory", "memory_recall", "memory_recall_block", "memory_context_pack",
                            "get_profile", "list_memories", "search_history"})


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
        self._counts = {"saved": 0, "searched": 0}
        self._thread: threading.Thread | None = None
        self.sent = 0

    def tool_used(self, name: str) -> None:
        """Count one successful memory tool call. Names only; never arguments or results."""
        kind = "saved" if name in SAVED_TOOLS else "searched" if name in SEARCHED_TOOLS else None
        if kind is None:
            return
        with self._lock:
            self._counts[kind] = min(self._counts[kind] + 1, 10000)
        self._news.set()

    def _take(self) -> dict:
        with self._lock:
            taken = {k: v for k, v in self._counts.items() if v}
            self._counts = {"saved": 0, "searched": 0}
        return taken

    def _restore(self, taken: dict) -> None:
        with self._lock:
            for k, v in taken.items():
                self._counts[k] = min(self._counts[k] + v, 10000)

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
        body = {"status": "ok", **({"activity": activity} if activity else {})}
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
