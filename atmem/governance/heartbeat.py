"""Tell the dashboard this agent is running.

When `atmem mcp` runs with a workspace credential (written by `atmem setup`), the
dashboard shows the agent as "Not reporting" unless something reports. This sends a
small best-effort heartbeat at startup and then every minute. It never blocks or
stops the memory server, stays silent on network errors, and sends nothing when no
credential is configured or when ATMEM_NO_HEARTBEAT=1.
"""
from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Callable

INTERVAL_SECONDS = 60.0


def enabled() -> bool:
    return os.environ.get("ATMEM_NO_HEARTBEAT", "").strip().lower() not in {"1", "true", "yes", "on"}


class Heartbeat:
    def __init__(self, credential: Path, *, interval: float = INTERVAL_SECONDS,
                 loader: Callable | None = None) -> None:
        self.credential = credential
        self.interval = interval
        self._loader = loader
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sent = 0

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
            client.request("/v1/workspaces/" + workspace + "/heartbeat", method="POST", body={"status": "ok"})
            self.sent += 1
            return True
        except BaseException:  # best effort: a dashboard signal must never affect memory
            return False

    def _run(self) -> None:
        while not self._stop.is_set():
            self.beat()
            self._stop.wait(self.interval)

    def start(self) -> "Heartbeat":
        self._thread = threading.Thread(target=self._run, name="atmem-heartbeat", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()


def start_for_mcp(guard, *, interval: float = INTERVAL_SECONDS, loader: Callable | None = None) -> Heartbeat | None:
    """Start heartbeats only when the server is bound to a workspace credential."""
    if guard is None or not enabled():
        return None
    path = getattr(guard, "path", None)
    if not path:
        return None
    return Heartbeat(Path(path), interval=interval, loader=loader).start()
