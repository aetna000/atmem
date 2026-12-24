"""Index agent session files into the history index, one writer at a time.

Each pass looks at every session file of every host the user said yes to,
reads only what was appended since the last pass, and stores redacted turns.
A file that shrank or was replaced is read again from the start (turn ids are
stable, so nothing is duplicated). A file missing for two passes in a row has
its turns removed from the index; holds, receipts and facts extracted from it
stay. Source files are opened read-only and closed straight away.

Only one indexer runs at a time: whoever holds ``history/indexer.lock``. The
``atmem mcp`` server runs it in a background thread every few seconds; the
``atmem history sync`` command and the Claude Code hook run one pass and skip
when another process is already indexing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable

from .adapters import load_adapter
from .adapters._jsonl import os_path
from .adapters.base import SessionInfo, Turn
from .config import BRIEF_TAG, PRIVATE_MARKER, HistoryConfig, history_dir
from .redact import redact
from .store import HistoryStore, cap_content, now_iso, session_pk, turn_id

log = logging.getLogger(__name__)

POLL_SECONDS = 5.0
MISSING_SCANS_TO_DROP = 2
BACKFILL_FACT_DAYS = 30
MAX_FACT_PROMPT = 4000
_BRIEF = re.compile(rf"<{BRIEF_TAG}\b[^>]*>.*?</{BRIEF_TAG}>", re.S)
MEMORY_SIGNAL = re.compile(
    r"\b(?:remember(?:\s+that)?|from now on|always|never|i\s+(?:really\s+)?prefer|i'd\s+prefer|"
    r"my\s+preference|please\s+note\s+that|keep\s+in\s+mind)\b", re.I)


def lock_path(home: str | Path | None = None) -> Path:
    return history_dir(home) / "indexer.lock"


# ----------------------------------------------------------------- turn prep
def prepare_turn(turn: Turn, *, source_id: str | None, config: HistoryConfig,
                 metadata: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Redacted, size-capped row for one turn, or None when it must not be stored."""
    content = turn.content or ""
    if BRIEF_TAG in content:
        # AtMem's own brief must never come back as past history.
        content = _BRIEF.sub("", content)
    if PRIVATE_MARKER in content:
        return None
    if not content.strip():
        return None
    content, counts = redact(content)
    content = cap_content(content)
    if turn.kind == "context" and not config.index_context:
        index_text = ""
    else:
        index_text = content
    return {
        "turn_id": turn_id(turn.host, turn.native_session, turn.native_id, turn.seq),
        "session_pk": session_pk(turn.host, turn.native_session),
        "source_id": source_id,
        "seq": int(turn.seq),
        "ts": turn.ts,
        "role": turn.role,
        "kind": turn.kind,
        "tool_name": turn.tool_name,
        "content": content,
        "src_offset": turn.src_offset,
        "src_len": turn.src_len,
        "index_text": index_text,
        "content_sha256": sha256(content.encode("utf-8", "replace")).hexdigest(),
        "redactions": json.dumps(counts, sort_keys=True),
        "metadata": json.dumps(metadata, sort_keys=True) if metadata else None,
        "_host": turn.host,
        "_native_session": turn.native_session,
    }


# ------------------------------------------------------------------ freezes
class FreezeRules:
    """Open incident write freezes, read from the memory database each batch."""

    def __init__(self, rules: list[tuple[str, str, set, set]]) -> None:
        self.rules = rules

    @classmethod
    def load(cls, memory: Any | None) -> "FreezeRules":
        if memory is None:
            return cls([])
        try:
            conn = memory.store._conn
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_freezes'").fetchone() is None:
                return cls([])
            rows = conn.execute("SELECT subject, incident, shingles, tokens FROM incident_freezes ORDER BY created_at").fetchall()
        except Exception:  # noqa: BLE001 - no freeze table on this backend means no freeze
            return cls([])
        return cls([(str(r[0]), str(r[1]), {tuple(p.split(" ")) for p in json.loads(r[2])}, set(json.loads(r[3])))
                    for r in rows])

    def match(self, content: str) -> tuple[str, str] | None:
        if not self.rules:
            return None
        from atmem.incidents.respond import _WORD, carries_set, shingles

        mine, words = shingles(content), set(_WORD.findall(content.casefold()))
        for subject, incident, phrases, tokens in self.rules:
            if carries_set(mine, phrases) and tokens <= words:
                return subject, incident
        return None


# ----------------------------------------------------------------- indexer
class Indexer:
    def __init__(self, store: HistoryStore, config: HistoryConfig, *, memory: Any | None = None,
                 memory_factory: Callable[[], Any] | None = None, home: str | Path | None = None,
                 adapters: dict[str, Any] | None = None) -> None:
        self.store = store
        self.config = config
        self._memory = memory
        self._memory_factory = memory_factory
        self.home = home
        self._adapters = adapters
        self.saved_records: list[str] = []

    # ---------------------------------------------------------------- memory
    @property
    def memory(self) -> Any | None:
        if self._memory is None and self._memory_factory is not None:
            try:
                self._memory = self._memory_factory()
            except Exception as error:  # noqa: BLE001 - indexing continues without facts
                log.warning("History fact extraction unavailable (%s)", type(error).__name__)
                self._memory_factory = None
        return self._memory

    def adapter(self, host: str) -> Any | None:
        if self._adapters is not None:
            return self._adapters.get(host)
        return load_adapter(host)

    # ------------------------------------------------------------------ pass
    def sync(self, *, hosts: list[str] | None = None, full: bool = False, budget_seconds: float | None = None,
             lock: bool = True) -> dict[str, Any]:
        """One indexing pass. With ``lock``, skip when another indexer holds the lock."""
        if lock:
            from atmem.locking import ProcessFileLock

            guard = ProcessFileLock(lock_path(self.home), exclusive=True, blocking=False)
            try:
                guard.acquire()
            except BlockingIOError:
                return {"skipped": True, "reason": "another AtMem process is indexing history right now"}
            try:
                return self._sync(hosts, full, budget_seconds)
            finally:
                guard.close()
        return self._sync(hosts, full, budget_seconds)

    def _sync(self, hosts: list[str] | None, full: bool, budget_seconds: float | None) -> dict[str, Any]:
        started = time.monotonic()
        deadline = started + budget_seconds if budget_seconds else None
        selected = [h for h in self.config.consented_hosts() if not hosts or h in hosts]
        report: dict[str, Any] = {"hosts": {}, "complete": True}
        # Changed exclusions apply to what is already indexed: read every source again once.
        rules = json.dumps([sorted(self.config.exclude_projects), sorted(self.config.exclude_sessions),
                            sorted(self.config.exclude_paths), self.config.index_context])
        stored = self.store.db.execute("SELECT value FROM history_meta WHERE key='exclusions'").fetchone()
        if stored is not None and stored[0] != rules:
            full = True
            report["reindexed"] = "exclusions changed"
        if stored is None or stored[0] != rules:
            self.store.db.execute("INSERT OR REPLACE INTO history_meta VALUES('exclusions', ?)", (rules,))
        for host in selected:
            adapter = self.adapter(host)
            if adapter is None:
                report["hosts"][host] = {"error": "no adapter for this host in this AtMem version"}
                continue
            report["hosts"][host] = self._sync_host(host, adapter, full, deadline)
            if deadline and time.monotonic() > deadline:
                report["complete"] = False
                break
        if report["complete"]:
            left = deadline - time.monotonic() if deadline else 2.0
            report["tool_output_searchable"] = self.store.index_whole_tool_output(min(2.0, max(0.0, left)))
        report["seconds"] = round(time.monotonic() - started, 3)
        return report

    def _sync_host(self, host: str, adapter: Any, full: bool, deadline: float | None) -> dict[str, Any]:
        summary = {"files": 0, "changed": 0, "turns": 0, "held_on_arrival": 0, "facts": 0, "removed": 0}
        found: list[tuple[int, Path, os.stat_result]] = []
        try:
            paths = list(adapter.discover())
        except OSError as error:
            return {**summary, "error": f"could not list sessions: {error}"}
        for path in paths:
            try:
                st = os.stat(os_path(path))
            except OSError:
                continue
            found.append((st.st_mtime_ns, Path(path), st))
        found.sort(key=lambda item: item[0], reverse=True)  # newest first
        seen: set[str] = set()
        for _, path, st in found:
            source_id = self.source_id(host, path)
            seen.add(source_id)
            summary["files"] += 1
            if self.config.path_excluded(path):
                self._exclude_source(source_id, host, path)
                continue
            if deadline and time.monotonic() > deadline:
                summary["incomplete"] = True
                continue
            try:
                changed = self._index_source(host, adapter, path, st, source_id, full, summary)
            except OSError as error:
                log.warning("History source could not be read (%s)", type(error).__name__)
                continue
            summary["changed"] += int(changed)
        summary["removed"] = self._follow_missing(host, seen)
        return summary

    @staticmethod
    def source_id(host: str, path: Path) -> str:
        normalized = os.path.normcase(os.path.abspath(os.fspath(path)))
        return "src_" + sha256(f"{host}\0{normalized}".encode()).hexdigest()[:24]

    def _exclude_source(self, source_id: str, host: str, path: Path) -> None:
        row = self.store.source(source_id)
        with self.store.transaction():
            if row is not None:
                self.store.delete_source_turns(source_id)
            self.store.save_source({"source_id": source_id, "host": host, "path": os.fspath(path), "state": "excluded",
                                    "offset": 0, "parse_state": "{}", "missing_scans": 0})

    def _follow_missing(self, host: str, seen: set[str]) -> int:
        removed = 0
        for row in self.store.sources(host):
            if row["source_id"] in seen or row["state"] == "missing":
                continue
            misses = int(row["missing_scans"]) + 1
            with self.store.transaction():
                if misses >= MISSING_SCANS_TO_DROP:
                    removed += self.store.delete_source_turns(row["source_id"])
                    self.store.save_source({"source_id": row["source_id"], "host": host, "path": row["path"],
                                            "state": "missing", "missing_scans": misses, "offset": 0,
                                            "parse_state": "{}"})
                else:
                    self.store.save_source({"source_id": row["source_id"], "host": host, "path": row["path"],
                                            "missing_scans": misses})
        return removed

    @staticmethod
    def _signature(path: Path, st: os.stat_result) -> tuple[str, int, int]:
        file_id = f"{st.st_dev}:{st.st_ino}"
        mtime = st.st_mtime_ns
        try:  # SQLite sources (Cursor) change through their write-ahead log first.
            wal = os.stat(os_path(str(path) + "-wal"))
            mtime = max(mtime, wal.st_mtime_ns)
        except OSError:
            pass
        return file_id, int(st.st_size), int(mtime)

    @staticmethod
    def _head(path: Path, length: int) -> str:
        with open(os_path(path), "rb") as stream:
            data = stream.read(length)
        return f"{len(data)}:{sha256(data).hexdigest()}"

    def _index_source(self, host: str, adapter: Any, path: Path, st: os.stat_result, source_id: str,
                      full: bool, summary: dict[str, Any]) -> bool:
        file_id, size, mtime = self._signature(path, st)
        row = self.store.source(source_id)
        if (row is not None and not full and row["state"] == "active" and row["file_id"] == file_id
                and row["size"] == size and row["mtime_ns"] == mtime):
            if row["missing_scans"]:
                self.store.save_source({"source_id": source_id, "host": host, "path": row["path"], "missing_scans": 0})
            return False
        offset = int(row["offset"]) if row else 0
        state = json.loads(row["parse_state"] or "{}") if row else {}
        reset = full or row is None or row["state"] != "active" or row["file_id"] != file_id or size < offset
        if not reset and row["head_sha256"]:
            stored_len = int(str(row["head_sha256"]).split(":", 1)[0])
            reset = self._head(path, stored_len) != row["head_sha256"]
        if reset:
            if row is not None:
                with self.store.transaction():
                    self.store.delete_source_turns(source_id)
            offset, state = 0, {}
        head = self._head(path, 4096)
        for _ in range(100_000):
            sessions, turns, new_offset = adapter.parse(path, offset, state)
            self._store_batch(host, source_id, sessions, turns, summary)
            values = {"source_id": source_id, "host": host, "path": os.fspath(path), "file_id": file_id,
                      "size": size, "mtime_ns": mtime, "offset": new_offset, "head_sha256": head, "state": "active",
                      "missing_scans": 0, "unknown_types": json.dumps(state.get("unknown_types", {}), sort_keys=True),
                      "parse_state": json.dumps(state, sort_keys=True), "indexed_at": now_iso()}
            with self.store.transaction():
                self.store.save_source(values)
            if new_offset <= offset or new_offset >= size:
                break
            offset = new_offset
        return True

    # ---------------------------------------------------------------- writes
    def _store_batch(self, host: str, source_id: str | None, sessions: list[SessionInfo], turns: list[Turn],
                     summary: dict[str, Any], *, origin: str = "file", agent_id: str | None = None,
                     metadata: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        if not sessions and not turns:
            return []
        freezes = FreezeRules.load(self.memory)
        rows: list[dict[str, Any]] = []
        held: list[tuple[dict[str, Any], str, str]] = []
        with self.store.transaction():
            for info in sessions:
                self.store.save_session(info.host, info.native_session, title=info.title, cwd=info.cwd,
                                        git_branch=info.git_branch, started_at=info.started_at,
                                        parent=info.parent_native_session, agent_id=agent_id, origin=origin)
            known_sessions: dict[str, dict[str, Any] | None] = {}
            for turn in turns:
                pk = session_pk(turn.host, turn.native_session)
                if pk not in known_sessions:
                    session = self.store.session(pk)
                    if session is None:
                        self.store.save_session(turn.host, turn.native_session, agent_id=agent_id, origin=origin)
                        session = self.store.session(pk)
                    known_sessions[pk] = session
                session = known_sessions[pk] or {}
                if (self.config.session_excluded(turn.host, turn.native_session)
                        or self.config.project_excluded(session.get("project_key"))):
                    continue
                extra = (metadata or {}).get(f"{turn.native_session}\0{turn.seq}")
                row = prepare_turn(turn, source_id=source_id, config=self.config, metadata=extra)
                if row is not None:
                    rows.append(row)
            existing = self.store.existing_turns(row["turn_id"] for row in rows)
            self.store.save_turns(rows)
            for row in rows:
                if row["turn_id"] in existing:
                    continue
                frozen = freezes.match(row["content"])
                if frozen is not None:
                    subject, incident = frozen
                    self.store.hold([row["turn_id"]], incident, actor="system", reason="write freeze: held on arrival")
                    held.append((row, subject, incident))
            self.store.refresh_sessions(row["session_pk"] for row in rows)
        summary["turns"] = summary.get("turns", 0) + len(rows)
        summary["held_on_arrival"] = summary.get("held_on_arrival", 0) + len(held)
        for row, subject, incident in held:
            self._audit_hold(row, subject, incident)
        held_ids = {row["turn_id"] for row, _, _ in held}
        summary["facts"] = summary.get("facts", 0) + self._extract_facts(
            [row for row in rows if row["turn_id"] not in held_ids and row["turn_id"] not in existing])
        return rows

    def _audit_hold(self, row: dict[str, Any], subject: str, incident: str) -> None:
        memory = self.memory
        if memory is None:
            return
        try:
            memory.store.append_audit_event(
                subject_id=subject, event_type="history.turn_held_on_arrival", actor="system",
                payload={"turn_id": row["turn_id"], "incident": incident, "content_sha256": row["content_sha256"],
                         "host": row["_host"]})
        except Exception as error:  # noqa: BLE001 - the hold itself is already stored
            log.warning("Could not audit a history hold (%s)", type(error).__name__)

    # ----------------------------------------------------------------- facts
    def _extract_facts(self, rows: list[dict[str, Any]]) -> int:
        if not self.config.extract_facts or os.environ.get("ATMEM_HISTORY_FACTS", "").lower() in {"0", "off", "no"}:
            return 0
        candidates = [row for row in rows if row["kind"] == "prompt" and row["role"] == "user"]
        if not candidates:
            return 0
        memory = self.memory
        if memory is None:
            return 0
        cutoff = (datetime.now(timezone.utc) - timedelta(days=BACKFILL_FACT_DAYS)).isoformat()
        stored = 0
        for row in candidates:
            ts = row.get("ts")
            if not ts or ts.replace("Z", "+00:00") < cutoff:
                continue
            already = self.store.db.execute("SELECT 1 FROM history_fact_scan WHERE turn_id=?", (row["turn_id"],)).fetchone()
            if already:
                continue
            try:
                stored += self._extract_one(memory, row)
            except Exception as error:  # noqa: BLE001 - a refused or failed fact never stops indexing
                log.warning("History fact extraction skipped a turn (%s)", type(error).__name__)
            self.store.db.execute("INSERT OR IGNORE INTO history_fact_scan VALUES(?,?)", (row["turn_id"], now_iso()))
        return stored

    def catch_up_facts(self) -> int:
        """Prompts of the last 30 days that an indexer without fact extraction put in the index."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=BACKFILL_FACT_DAYS)).isoformat()
        return self._extract_facts([dict(row) for row in self.store.db.execute(
            """SELECT t.*, s.host AS _host, s.native_id AS _native_session FROM history_turns t
               JOIN history_sessions s ON s.session_pk=t.session_pk
               WHERE t.ts>=? AND t.kind='prompt' AND t.role='user'
               AND NOT EXISTS (SELECT 1 FROM history_fact_scan f WHERE f.turn_id=t.turn_id)
               AND NOT EXISTS (SELECT 1 FROM history_holds h WHERE h.turn_id=t.turn_id) LIMIT 200""", (cutoff,))])

    def _extract_one(self, memory: Any, row: dict[str, Any]) -> int:
        text = row["content"].strip()
        if not text or len(text) > MAX_FACT_PROMPT or "[redacted:" in text:
            return 0
        llm = getattr(memory, "extractor", "rules") == "llm"
        if not llm:
            from atmem.extract import extract_facts

            if not extract_facts(text, source_type="user_message") and not MEMORY_SIGNAL.search(text):
                return 0
        host, native = row["_host"], row["_native_session"]
        safe = re.sub(r"[\s?]", "_", native)[:120]
        reference = f"history:{host}:{safe}:{row['seq']}"
        subject = self.config.subject
        result = memory._remember_for_add(
            subject, text, session_id=f"history:{host}:{safe}", turn_id=row["seq"], source_type="user_message",
            source_ref=reference, agent_id=host,
            metadata={"history_turn": row["turn_id"], "origin": "history_prompt"})
        records = result.get("records") or []
        for record in records:
            self.store.link_fact(row["turn_id"], subject, record["id"])
            self.saved_records.append(record["id"])
        return len(records)


# ------------------------------------------------------- background thread
class BackgroundIndexer:
    """Runs passes every few seconds in ``atmem mcp`` while this process holds the indexer lock."""

    def __init__(self, *, home: str | Path | None = None, db_path: str | Path | None = None,
                 interval: float = POLL_SECONDS, activity: Any = None) -> None:
        self.home = home
        self.db_path = db_path
        self.interval = interval
        self.activity = activity  # tells Activity on atmem.ai which facts were saved, by id only
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.passes = 0

    def start(self) -> "BackgroundIndexer":
        self.thread = threading.Thread(target=self._run, name="atmem-history-indexer", daemon=True)
        self.thread.start()
        return self

    def stop(self, timeout: float = 10.0) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout)

    def _run(self) -> None:
        from atmem.locking import ProcessFileLock

        index_home = HistoryConfig.for_agent(self.home).path.parent
        guard = ProcessFileLock(lock_path(index_home), exclusive=True, blocking=False)
        while not self.stop_event.is_set():
            try:
                guard.acquire()
                break
            except BlockingIOError:
                # Another process indexes; try again later in case it exits.
                if self.stop_event.wait(30):
                    return
            except OSError as error:
                log.warning("History indexer lock unavailable (%s)", type(error).__name__)
                return
        store = memory = None
        try:
            store = HistoryStore.open_default(index_home)

            def open_memory() -> Any:
                nonlocal memory
                from atmem.memory import Memory

                memory = Memory(self.db_path, auto_vectors=False)
                return memory

            while not self.stop_event.is_set():
                try:
                    config = HistoryConfig.for_agent(self.home)
                    if not config.consented_hosts() and not store.has_app_sessions():
                        break
                    indexer = Indexer(store, config, memory=memory, memory_factory=open_memory, home=index_home)
                    indexer.sync(lock=False)
                    indexer.catch_up_facts()
                    memory = indexer._memory
                    if self.activity is not None:
                        for at in range(0, len(indexer.saved_records), 50):
                            self.activity.tool_used("history_facts", {
                                "records": [{"id": record} for record in indexer.saved_records[at:at + 50]]})
                    self.passes += 1
                    # Vectors take the computer's time, so they get about half of it and only when a pass is done.
                    from . import meaning

                    model = meaning.embedder(store)
                    if model is not None:
                        meaning.index(store, model, self.interval)
                except Exception as error:  # noqa: BLE001 - keep serving MCP even if a pass fails
                    log.warning("History indexing pass failed (%s: %s)", type(error).__name__, error)
                if self.stop_event.wait(self.interval):
                    break
        finally:
            if memory is not None:
                try:
                    memory.close()
                except Exception:  # noqa: BLE001
                    pass
            if store is not None:
                store.close()
            guard.close()


def start_background(*, db_path: str | Path | None = None, home: str | Path | None = None,
                     activity: Any = None) -> BackgroundIndexer | None:
    """Start indexing in this MCP server when the user has said yes to at least one host."""
    if os.environ.get("ATMEM_HISTORY", "").lower() in {"0", "off", "no"}:
        return None
    try:
        config = HistoryConfig.for_agent(home)
    except ValueError as error:
        log.warning("History settings unreadable; indexing is off (%s)", error)
        return None
    if not config.consented_hosts() and not (history_dir(config.path.parent) / "history.db").exists():
        return None
    return BackgroundIndexer(home=home, db_path=db_path, activity=activity).start()
