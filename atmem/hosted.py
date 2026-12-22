"""Memory kept on atmem.ai, for a workspace whose owner turned that on.

This computer keeps its own copy and searches it here. Before a search it asks atmem.ai what changed; after
a change it sends that change. So every computer connected to the workspace has the same memories, and
atmem.ai shows them. Without the owner's switch nothing here runs, and memory text stays on this computer.
"""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any, Callable

SCOPE = "project:shared"
ACTOR = "atmem.ai"
TIMEOUT = 4.0
RETRY_SECONDS = 30.0
RECENT_SECONDS = 2.0
FULL_RETRY_SECONDS = 600.0
BATCH = 50
MAX_BATCH_BYTES = 150_000
MAX_MEMORY_BYTES = 16_000
MAX_TEXT = 12_000
_TABLES = (
    "CREATE TABLE IF NOT EXISTS hosted_memory(workspace TEXT PRIMARY KEY, epoch TEXT NOT NULL, cursor INTEGER NOT NULL, "
    "checked REAL NOT NULL DEFAULT 0, used INTEGER, allowed INTEGER)",
    "CREATE TABLE IF NOT EXISTS hosted_memory_records(record_id TEXT PRIMARY KEY, state TEXT NOT NULL, blocked INTEGER NOT NULL DEFAULT 0, "
    "tried REAL NOT NULL DEFAULT 0)",
)


def is_hosted(memory: Any) -> bool:
    """Whether this memory file is one that atmem.ai also keeps. Reads the file only."""
    connection = getattr(memory.store, "_conn", None)
    try:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'hosted_memory'").fetchone():
            return False
        return connection.execute("SELECT 1 FROM hosted_memory").fetchone() is not None
    except Exception:
        return False


class Hosted:
    """Keeps one memory file and its workspace on atmem.ai the same."""

    def __init__(self, memory: Any, client: Any, workspace: str) -> None:
        self.memory, self.client, self.workspace = memory, client, workspace
        self.store, self.db = memory.store, memory.store._conn
        self.path = "/v1/workspaces/" + workspace + "/memories"
        self.problem: str | None = None
        self._wait_until = 0.0
        self._pushed_at = float("-inf")

    @classmethod
    def open(cls, memory: Any, credential: Path) -> "Hosted":
        from atmem.governance.client import load_connection

        client, binding = load_connection(credential)
        return cls(memory, client, binding["workspaceId"])

    # -------------------------------------------------------------------------------------------- when to sync

    def before_search(self) -> None:
        self._quietly(lambda: self.sync(seconds=TIMEOUT, push=time.monotonic() - self._pushed_at > 60, recent=RECENT_SECONDS))

    def after_change(self) -> None:
        self._quietly(lambda: self.sync(seconds=TIMEOUT))

    def _quietly(self, work: Callable[[], Any]) -> None:
        """atmem.ai being away never stops memory on this computer. What was not sent is sent later."""
        if time.monotonic() < self._wait_until:
            return
        try:
            work()
        except Exception:
            self._wait_until = time.monotonic() + RETRY_SECONDS
            self._pushed_at = float("-inf")

    def sync(self, *, seconds: float | None = None, push: bool = True, recent: float = 0.0,
             progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        """Take what changed on atmem.ai, then send what changed here. ``seconds`` limits how long it may take."""
        deadline = None if seconds is None else time.monotonic() + seconds
        got = sent = 0
        for statement in _TABLES:
            self.db.execute(statement)
        state = self._state()
        if not push and state and 0 <= time.time() - state["checked"] < recent:
            return self._summary(True, got, sent)
        while True:
            state = self._state() or {"epoch": "", "cursor": 0}
            page = self._request(f"?after={state['cursor']}&epoch={state['epoch']}", deadline)
            if not page.get("enabled"):
                with self.store.transaction(immediate=True):
                    self.db.execute("DELETE FROM hosted_memory")
                    self.db.execute("DELETE FROM hosted_memory_records")
                return self._summary(False, got, sent)
            got += self._take(page, new=page["epoch"] != state["epoch"])
            if progress and page["records"]:
                progress(f"{got} received")
            if not page["more"]:
                break
            if deadline is not None and time.monotonic() > deadline:
                return self._summary(True, got, sent)
        if push:
            self._pushed_at = float("-inf")
            while batch := self._waiting():
                sent += self._send(batch, page["epoch"], deadline)
                if progress:
                    progress(f"{sent} sent")
                if deadline is not None and time.monotonic() > deadline:
                    return self._summary(True, got, sent)
            self._pushed_at = time.monotonic()
        return self._summary(True, got, sent)

    def _request(self, query: str, deadline: float | None, body: dict | None = None) -> dict[str, Any]:
        timeout = 30.0 if deadline is None else max(0.5, deadline - time.monotonic())
        return self.client.request(self.path + query, method="POST" if body else "GET", body=body, timeout=timeout)

    def _state(self) -> dict[str, Any] | None:
        row = self.db.execute("SELECT epoch, cursor, checked, used, allowed FROM hosted_memory WHERE workspace = ?", (self.workspace,)).fetchone()
        return dict(row) if row else None

    def _mark(self, record: str, state: str, *, blocked: bool = False) -> None:
        self.db.execute("INSERT INTO hosted_memory_records VALUES (?, ?, ?, ?) ON CONFLICT(record_id) DO UPDATE SET "
                        "state = excluded.state, blocked = excluded.blocked, tried = excluded.tried",
                        (record, state, int(blocked), time.time()))

    def _summary(self, enabled: bool, got: int, sent: int) -> dict[str, Any]:
        state = self._state() if enabled else None
        kept = self.db.execute("SELECT COUNT(*) AS n FROM hosted_memory_records h JOIN records r ON r.id = h.record_id "
                               "WHERE h.state = 'limit' AND r.status = 'active'").fetchone()["n"] if enabled else 0
        self.problem = None
        if kept:
            self.problem = (f"atmem.ai has reached this plan's limit of {state['allowed']} memories. {kept} newer "
                            f"{'memory stays' if kept == 1 else 'memories stay'} on this computer only. To share them, forget some memories or "
                            "choose a larger plan at https://atmem.ai/account/")
        return {"enabled": enabled, "received": got, "sent": sent, "only_here": kept,
                "used": state and state["used"], "limit": state and state["allowed"]}

    # ------------------------------------------------------------------------------------- from atmem.ai to here

    def _take(self, page: dict[str, Any], *, new: bool) -> int:
        with self.store.transaction(immediate=True):
            if new:  # Turned on for the first time, or off and on again: compare everything once.
                self.db.execute("DELETE FROM hosted_memory_records")
            for row in page["records"]:
                getattr(self, "_take_" + row["state"])(row)
            self.db.execute("INSERT INTO hosted_memory(workspace, epoch, cursor, checked) VALUES (?, ?, ?, ?) ON CONFLICT(workspace) DO UPDATE "
                            "SET epoch = excluded.epoch, cursor = excluded.cursor, checked = excluded.checked",
                            (self.workspace, page["epoch"], page["next"], time.time()))
        if page["records"]:
            self.memory._vector_dirty_subjects.add(SCOPE)
        return len(page["records"])

    def _take_active(self, row: dict[str, Any]) -> None:
        record, blocked = row["id"], bool(row.get("blocked"))
        mine = self.store.find_record(record)
        if mine is not None and mine["subject_id"] != SCOPE:
            return
        known = self.db.execute("SELECT state, blocked FROM hosted_memory_records WHERE record_id = ?", (record,)).fetchone()
        if mine is None:
            self._insert(record, row["memory"], row.get("replaces") or [])
        elif mine["subject_id"] == SCOPE and mine["status"] == "active":
            self._supersede(row.get("replaces") or [], record)
        here = record in self.store.excluded_record_ids(SCOPE)
        changed_here = known is not None and known["state"] == "stored" and bool(known["blocked"]) != here
        if mine is None or mine["status"] == "active":
            if changed_here:  # Not sent yet: keep this computer's decision, and send it.
                blocked = bool(known["blocked"])
            elif here != blocked and self.store.get_record(SCOPE, record)["status"] == "active":
                self.memory.set_retrieval_excluded(SCOPE, record, blocked, reason="blocked on another computer" if blocked else "", actor=ACTOR)
        self._mark(record, "stored", blocked=blocked)

    def _insert(self, record: str, value: dict[str, Any], replaces: list[str]) -> None:
        from atmem.memory import _record_integrity_sha256, _sha256

        text, fact_key = value["text"], value.get("fact_key")
        created = value.get("created_at") or None
        raw = {name: value[name] for name in ("metadata", "agent_id", "expires_at") if value.get(name)}
        self._supersede(replaces, record)  # Known from the change itself, whatever each computer's clock says.
        twin = self.store.find_duplicate_record(SCOPE, text, statuses=("active",))
        rivals = [twin] if twin else []
        rivals += [r for r in self.store.active_records_for_fact_key(SCOPE, fact_key) if not twin or r["id"] != twin["id"]]
        self.store.insert_record(subject_id=SCOPE, content=text, source_type=value.get("source_type") or "user_message",
                                 trust_tier=value.get("trust_tier") or "trusted_user", source_session_id=None, source_turn_id=None, episode_id=None,
                                 confidence=value.get("confidence"), scope=value.get("scope") or "user_note", fact_key=fact_key, raw=raw,
                                 record_id=record, created_at=created)
        stored = self.store.get_record(SCOPE, record)
        self.store.append_audit_event(subject_id=SCOPE, event_type="memory.record_created", actor=ACTOR, record_id=record, payload={
            "source_type": stored["source_type"], "trust_tier": stored["trust_tier"], "status": "active", "fact_key": fact_key,
            "supersedes": [], "confidence": stored["confidence"], "scope": stored["scope"], "content_sha256": _sha256(text),
            "record_integrity_sha256": _record_integrity_sha256(stored), "origin": "atmem.ai"})
        self.memory._audit_graph_mutations(SCOPE, self.memory.graph.index_record(stored), record_id=record)
        # Two computers can save one fact while apart. The same text keeps its first copy; a changed fact keeps its newest value.
        for rival in rivals:
            mine, theirs = (rival["created_at"], rival["id"]), (stored["created_at"], record)
            same = twin is not None and rival["id"] == twin["id"]
            loser, winner = (rival["id"], record) if (theirs < mine) == same else (record, rival["id"])
            self._replace(loser, winner)

    def _supersede(self, old: list[str], record: str) -> None:
        for version, mine in self.store.get_records(SCOPE, old).items():
            if mine["status"] == "active":
                self._replace(version, record)

    def _replace(self, loser: str, winner: str) -> None:
        self.store.supersede_records(subject_id=SCOPE, record_ids=[loser], superseded_by_id=winner)
        if self.store.get_record(SCOPE, winner):
            self.memory._audit_graph_mutations(SCOPE, self.memory.graph.supersede_records(SCOPE, [loser], winner))

    def _take_replaced(self, row: dict[str, Any]) -> None:
        mine = self.store.get_record(SCOPE, row["id"])
        if mine and mine["status"] == "active":
            self._replace(row["id"], row.get("replacedBy") or row["id"])
        self._mark(row["id"], "replaced")

    def _take_forgotten(self, row: dict[str, Any]) -> None:
        mine = self.store.get_record(SCOPE, row["id"])
        if mine and mine["status"] != "tombstoned":
            gone = [row["id"]]
            # A change made here while another computer forgot the memory, not sent yet: forgetting wins.
            while (head := (mine.get("raw") or {}).get("superseded_by_id")) and head not in gone:
                mine = self.store.get_record(SCOPE, head)
                if mine is None or mine["status"] == "tombstoned" or self.db.execute(
                        "SELECT 1 FROM hosted_memory_records WHERE record_id = ? AND state = 'stored'", (head,)).fetchone():
                    break
                gone.append(head)
            self.memory.forget_records(SCOPE, gone, actor=ACTOR)
        self._mark(row["id"], "forgotten")

    # ------------------------------------------------------------------------------------- from here to atmem.ai

    def _waiting(self) -> dict[str, list]:
        """The next batch of what atmem.ai does not have yet: new, replaced, blocked or forgotten memories."""
        blocked = self.store.excluded_record_ids(SCOPE)
        forget = [row["record_id"] for row in self.db.execute(
            "SELECT h.record_id FROM hosted_memory_records h JOIN records r ON r.id = h.record_id "
            "WHERE r.status = 'tombstoned' AND h.state NOT IN ('forgotten', 'limit', 'too_large') LIMIT ?", (BATCH,))]
        if forget:
            return {"forget": forget, "put": []}
        # The current version of each memory that was replaced here.
        heads: dict[str, list[str]] = {}
        for row in self.db.execute("SELECT r.id FROM records r JOIN hosted_memory_records h ON h.record_id = r.id "
                                   "WHERE r.subject_id = ? AND r.status = 'superseded' AND h.state = 'stored' LIMIT 500", (SCOPE,)).fetchall():
            head, seen = row["id"], set()
            while head and head not in seen:
                seen.add(head)
                found = self.store.get_record(SCOPE, head)
                if found is None or found["status"] != "superseded":
                    break
                head = (found.get("raw") or {}).get("superseded_by_id")
            if found is not None and found["status"] == "active":
                heads.setdefault(found["id"], []).append(row["id"])
            else:  # Its replacement is gone, so nothing current is left of it.
                forget.append(row["id"])
        if forget:
            return {"forget": forget[:BATCH], "put": []}
        rows = [self.store.get_record(SCOPE, record) for record in heads]
        known = [row["record_id"] for row in self.db.execute("SELECT record_id, blocked FROM hosted_memory_records WHERE state = 'stored'")
                 if bool(row["blocked"]) != (row["record_id"] in blocked) and row["record_id"] not in heads]
        rows += [row for row in (self.store.get_record(SCOPE, record) for record in known[:BATCH]) if row and row["status"] == "active"]
        fresh = self.db.execute(
            "SELECT r.id FROM records r LEFT JOIN hosted_memory_records h ON h.record_id = r.id WHERE r.subject_id = ? AND r.status = 'active' "
            "AND (h.record_id IS NULL OR (h.state = 'limit' AND h.tried < ?)) ORDER BY r.created_at, r.id LIMIT ?",
            (SCOPE, time.time() - FULL_RETRY_SECONDS, BATCH)).fetchall()
        rows += [self.store.get_record(SCOPE, row["id"]) for row in fresh if row["id"] not in heads]
        put, size = [], 0
        for row in rows:
            raw = row.get("raw") or {}
            value = {"text": row["content"], "created_at": row["created_at"], "fact_key": row["fact_key"], "source_type": row["source_type"],
                     "trust_tier": row["trust_tier"], "confidence": row["confidence"], "scope": row["scope"],
                     **{name: raw.get(name) for name in ("metadata", "agent_id", "expires_at")}}
            item = {"id": row["id"], "memory": {name: v for name, v in value.items() if v is not None}, "blocked": row["id"] in blocked,
                    "replaces": heads.get(row["id"], [])[:20]}
            length = len(json.dumps(item).encode())
            if length > MAX_MEMORY_BYTES or not (row["content"] or "").strip() or len(row["content"]) > MAX_TEXT:
                self._mark(row["id"], "too_large")
                continue
            if len(put) == BATCH or size + length > MAX_BATCH_BYTES:
                break
            put.append(item)
            size += length
        return {"forget": [], "put": put} if put else {}

    def _send(self, batch: dict[str, list], epoch: str, deadline: float | None) -> int:
        try:
            reply = self._request("", deadline, {"epoch": epoch, **{name: rows for name, rows in batch.items() if rows}})
        except RuntimeError as error:
            if getattr(error, "code", "") == "hosted_memory_restarted":
                self.db.execute("DELETE FROM hosted_memory")
            raise
        items, results = {item["id"]: item for item in batch["put"]}, reply["results"]
        with self.store.transaction(immediate=True):
            for record, result in results.items():
                item = items.get(record)
                self._mark(record, result, blocked=bool(item and item["blocked"]))
                if item and result == "stored":
                    for old in item["replaces"]:
                        self._mark(old, "replaced")
                elif item and result == "forgotten":  # Another computer forgot this memory while this one changed it.
                    mine = self.store.get_record(SCOPE, record)
                    if mine and mine["status"] != "tombstoned":
                        self.memory.forget_records(SCOPE, [record], actor=ACTOR)
                elif item and result == "replaced":
                    self._replace(record, record)
            self.db.execute("UPDATE hosted_memory SET used = ?, allowed = ? WHERE workspace = ?", (reply["used"], reply["limit"], self.workspace))
        return sum(result in {"stored", "forgotten"} for result in results.values())


# ---------------------------------------------------------------------------------------------- commands and other writers

def credentials(workspace: str) -> list[Path]:
    """The agents on this computer that are connected to a workspace."""
    from atmem.governance.client import load_connection
    from atmem.show import agent_homes

    found = []
    for home in agent_homes():
        path = home / "config" / "governance" / "connection.json"
        try:
            if load_connection(path)[1]["workspaceId"] == workspace:
                found.append(path)
        except (OSError, ValueError, KeyError):
            continue
    return found


def share_change(memory: Any, workspace: str) -> None:
    """After a change made by you rather than an agent: send it now if this workspace is kept on atmem.ai."""
    if is_hosted(memory):
        for credential in credentials(workspace)[:1]:
            Hosted.open(memory, credential).after_change()


def sync_file(path: Path, credential: Path, *, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    from atmem.memory import Memory

    memory = Memory(str(path))
    try:
        return Hosted.open(memory, credential).sync(progress=progress)
    finally:
        memory.close()


def run(args: Any) -> int:
    """``atmem sync``: bring this computer and atmem.ai level now."""
    import sys

    from atmem.local_api import workspace_of
    from atmem.show import databases

    results = []
    for path in databases():
        workspace = workspace_of(path)
        if args.workspace not in (None, workspace):
            continue
        for credential in credentials(workspace)[:1]:
            show = None if args.json or not sys.stderr.isatty() else (lambda text: print("\r" + text + "   ", end="", file=sys.stderr, flush=True))
            results.append({"workspace": workspace, **sync_file(path, credential, progress=show)})
    if args.json:
        print(json.dumps(results))
        return 0
    if not results:
        print("No agent on this computer is connected to atmem.ai" + (f" for workspace {args.workspace}." if args.workspace else "."))
        return 1
    for row in results:
        print(f"\r{row['workspace']}: " + describe(row))
    return 0


def describe(row: dict[str, Any]) -> str:
    if not row["enabled"]:
        return "its memory is only on this computer. To keep it on atmem.ai too, open Memory on https://atmem.ai/account/ and turn it on."
    text = f"in step with atmem.ai. {row['received']} received, {row['sent']} sent."
    if row["only_here"]:
        text += f" {row['only_here']} not sent: the plan's limit of {row['limit']} memories is reached."
    return text
