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

import json
import os
import re
import time
import uuid
from pathlib import Path
import threading
from typing import Callable

INTERVAL_SECONDS = 60.0
ACTIVITY_DELAY_SECONDS = 0.3
CLAIM_SECONDS = 120.0
MAX_EVENT_AGE_SECONDS = 6 * 86400
SAVED_TOOLS = frozenset({"add_memory", "memory_remember", "update_memory", "history_facts"})
SEARCHED_TOOLS = frozenset({"search_memory", "memory_recall", "memory_recall_block", "memory_context_pack",
                            "get_profile", "list_memories"})
CHAT_SEARCH_TOOLS = frozenset({"search_history", "query_history", "history_sessions"})
CHAT_READ_TOOLS = frozenset({"read_history", "check_draft"})
DELETED_TOOLS = frozenset({"forget_memory", "delete_memory", "memory_forget"})
MAX_QUEUE = 200
MAX_EVENTS_PER_REPORT = 50
MAX_RECORDS_PER_EVENT = 50
_RECORD_ID = re.compile(r"[A-Za-z0-9_.:-]{1,96}")


def _rows(outcome) -> list:
    if isinstance(outcome, dict):
        for key in ("results", "records", "memories", "rows", "sessions"):
            if isinstance(outcome.get(key), list):
                return outcome[key]
        return [outcome] if any(isinstance(outcome.get(key), str) for key in ("id", "record_id", "ref")) else []
    return outcome if isinstance(outcome, list) else []


def record_ids(outcome) -> list[str]:
    """Opaque record IDs from a tool result, in order, without any text."""
    ids: list[str] = []
    for row in _rows(outcome):
        if not isinstance(row, dict):
            continue
        value = row.get("id") or row.get("record_id") or row.get("ref")
        if isinstance(value, str) and _RECORD_ID.fullmatch(value) and value not in ids:
            ids.append(value)
    if not ids and isinstance(outcome, dict):
        for key in ("record_ids", "stable_record_ids", "dynamic_record_ids", "deleted_ids"):
            for value in outcome.get(key) if isinstance(outcome.get(key), list) else []:
                if isinstance(value, str) and _RECORD_ID.fullmatch(value) and value not in ids:
                    ids.append(value)
    return ids


def result_count(outcome) -> int:
    return len(_rows(outcome)) or len(record_ids(outcome))


def enabled() -> bool:
    return os.environ.get("ATMEM_NO_HEARTBEAT", "").strip().lower() not in {"1", "true", "yes", "on"}


class Outbox:
    """Memory actions not yet reported, one small private file each.

    An agent often closes seconds after it saves something. Keeping each action on disk until
    atmem.ai confirms it means the next start of this agent sends whatever was left.
    Files hold what an event holds: never memory text or search words.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def add(self, event: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
        draft = self.folder / (name + ".tmp")
        descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(event, stream)
        os.replace(draft, self.folder / (name + ".json"))
        for old in sorted(self.folder.glob("*.json"))[:-MAX_QUEUE]:
            old.unlink(missing_ok=True)

    def take(self) -> list[tuple[Path, dict]]:
        """Claim waiting actions, so two sessions of one agent never report the same one."""
        now, taken = time.time(), []
        for path in sorted(self.folder.glob("*.sending")):
            try:
                if now - path.stat().st_mtime > CLAIM_SECONDS:  # Its session ended mid-send.
                    os.replace(path, path.with_suffix(".json"))
            except OSError:
                pass
        for path in sorted(self.folder.glob("*.json"))[:MAX_EVENTS_PER_REPORT]:
            claimed = path.with_suffix(".sending")
            try:
                os.utime(path)
                os.replace(path, claimed)
                event = json.loads(claimed.read_text(encoding="utf-8"))
            except OSError:
                continue
            except ValueError:
                claimed.unlink(missing_ok=True)
                continue
            if now - event.get("at", 0) / 1000 > MAX_EVENT_AGE_SECONDS:
                claimed.unlink(missing_ok=True)
                continue
            taken.append((claimed, event))
        return taken

    def done(self, taken: list[tuple[Path, dict]], *, keep: bool) -> None:
        for path, _ in taken:
            try:
                if keep:
                    os.replace(path, path.with_suffix(".json"))
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                pass

    def waiting(self) -> bool:
        return next(self.folder.glob("*.json"), None) is not None


class Heartbeat:
    def __init__(self, credential: Path, *, interval: float = INTERVAL_SECONDS,
                 loader: Callable | None = None) -> None:
        self.credential = credential
        self.interval = interval
        self._loader = loader
        self._stop = threading.Event()
        self._news = threading.Event()
        self._sending = threading.Lock()
        self.outbox = Outbox(credential.parent / "activity-outbox")
        self._thread: threading.Thread | None = None
        self.sent = 0
        self.rejected = False
        self.key_ended = False

    def tool_used(self, name: str, outcome=None) -> None:
        """Queue one successful memory action: its kind, time, record IDs and result count."""
        action = ("saved" if name in SAVED_TOOLS else "searched" if name in SEARCHED_TOOLS
                  else "deleted" if name in DELETED_TOOLS else "chats_searched" if name in CHAT_SEARCH_TOOLS
                  else "chat_read" if name in CHAT_READ_TOOLS else None)
        if action is None:
            return
        event = {"action": action, "tool": name, "at": int(time.time() * 1000),
                 "records": record_ids(outcome)[:MAX_RECORDS_PER_EVENT]}
        if action in {"searched", "chats_searched"}:
            event["results"] = min(result_count(outcome), 10000)
        self.outbox.add(event)
        self._news.set()

    def beat(self) -> bool:
        """Send one heartbeat. Returns False on any failure; never raises."""
        with self._sending:
            return self._beat()

    def _beat(self) -> bool:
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
        try:
            taken = self.outbox.take()
        except OSError:
            taken = []
        body = {"status": "ok", **({"events": [event for _, event in taken]} if taken else {})}
        try:
            client.request("/v1/workspaces/" + workspace + "/heartbeat", method="POST", body=body)
        except BaseException as error:
            status = getattr(error, "status", None)
            # A report the server calls malformed would block every later one, so it is dropped.
            self.outbox.done(taken, keep=status != 400)
            self.rejected, self.key_ended = status in {401, 403}, status == 401
            return False
        self.outbox.done(taken, keep=False)
        self.rejected = False
        self.sent += 1
        if self.outbox.waiting():
            self._news.set()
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
        """Stop, sending what is left if there is time; the rest waits for the next start."""
        self._stop.set()
        self._news.set()
        try:
            if self.outbox.waiting() or self._sending.locked():
                last = threading.Thread(target=self.beat, name="atmem-heartbeat-last", daemon=True)
                last.start()
                last.join(4.0)
        except OSError:
            pass


def start_for_mcp(guard, *, interval: float = INTERVAL_SECONDS, loader: Callable | None = None) -> Heartbeat | None:
    """Start heartbeats only when the server is bound to a workspace credential."""
    if guard is None or not enabled():
        return None
    path = getattr(guard, "path", None)
    if not path:
        return None
    return Heartbeat(Path(path), interval=interval, loader=loader).start()
