"""Level 3 (opt-in): the condition of the memory itself.

This reads memory text to compare records, so it runs only with ``--health``.
It reads the AtMem store and, when present, Mem0's local SQLite history. The
result holds counts only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any

from . import sqlite_ro
from .atmem_home import connect as atmem_connect, locked, paths as atmem_paths, receipts_db, stores

_WORD = re.compile(r"[\w']+", re.UNICODE)


def _normal(text: str) -> str:
    return " ".join(_WORD.findall(text.casefold()))


def _expired(raw: str, now: str) -> bool:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return False
    when = value.get("expires_at") if isinstance(value, dict) else None
    return isinstance(when, str) and when < now


def atmem(env: dict[str, str], days: int) -> dict[str, Any]:
    """The condition of every memory file. Each file is compared only with itself: workspaces are separate."""
    parts = [_atmem(each, days) for each in stores(env)]
    checked = [part for part in parts if part["available"]]
    if len(parts) == 1 or not checked:
        return parts[0]
    out = dict(checked[0])
    for part in checked[1:]:
        for key, value in part.items():
            # The session history index is shared by every file, so it is counted once.
            if type(value) is int and key != "history_holds":
                out[key] = out.get(key, 0) + value
    coverage = [part["embedding_coverage"] for part in checked if part["embedding_coverage"]]
    if coverage:
        active, hits = sum(c["active"] for c in coverage), sum(c["with_vector"] for c in coverage)
        out["embedding_coverage"] = {"active": active, "with_vector": hits, "share": round(hits / active, 3),
                                     "model_vectors": any(c["model_vectors"] for c in coverage)}
    out["files"], out["files_not_checked"] = len(checked), len(parts) - len(checked)
    return out


def _atmem(env: dict[str, str], days: int) -> dict[str, Any]:
    p = atmem_paths(env)
    out: dict[str, Any] = {"available": False, "label": "unknown", "reason": None}
    if not p["db"].is_file():
        out["reason"] = "no AtMem store"
        return out
    if locked(p["db"], env):
        out["reason"] = "the store is encrypted and its key is not readable here"
        return out
    now = datetime.now(timezone.utc).isoformat()
    connection = atmem_connect(p["db"], env)
    try:
        names = sqlite_ro.tables(connection)
        if "records" not in names:
            out["reason"] = "no records table"
            return out
        rows = connection.execute(
            """SELECT id, subject_id, content, status, fact_key, source_session_id, source_turn_id, episode_id, raw
               FROM records WHERE status IN ('active', 'superseded', 'quarantined')""").fetchall()
        active = [r for r in rows if r["status"] == "active"]
        exact: dict[tuple[str, str], int] = {}
        near: dict[tuple[str, str], set[str]] = {}
        facts: dict[tuple[str, str], set[str]] = {}
        for r in active:
            text = str(r["content"])
            exact[(r["subject_id"], text.strip())] = exact.get((r["subject_id"], text.strip()), 0) + 1
            near.setdefault((r["subject_id"], _normal(text)), set()).add(text.strip())
            if r["fact_key"]:
                facts.setdefault((r["subject_id"], r["fact_key"]), set()).add(_normal(text))
        out.update(
            available=True, label="observed", records=len(rows), active=len(active),
            exact_duplicates=sum(n - 1 for n in exact.values() if n > 1),
            near_duplicates=sum(len(v) - 1 for k, v in near.items() if len(v) > 1 and k[1]),
            conflicting_facts=sum(1 for v in facts.values() if len(v) > 1),
            superseded=sum(1 for r in rows if r["status"] == "superseded"),
            expired_but_active=sum(1 for r in active if _expired(r["raw"], now)),
            missing_provenance=sum(1 for r in active if not (r["source_session_id"] or r["source_turn_id"]
                                                           or r["episode_id"])),
            quarantined=sum(1 for r in rows if r["status"] == "quarantined"),
        )
        out["held_from_retrieval"] = connection.execute(
            "SELECT COUNT(*) FROM retrieval_exclusions").fetchone()[0] if "retrieval_exclusions" in names else 0
        out["trace_holds"] = connection.execute(
            "SELECT COUNT(*) FROM receipt_trace_holds").fetchone()[0] if "receipt_trace_holds" in names else 0
        if "retrieval_events" in names:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            total, empty = connection.execute(
                """SELECT COUNT(*), SUM(CASE WHEN returned_ids IN ('[]','') THEN 1 ELSE 0 END)
                   FROM retrieval_events WHERE created_at>=?""", (cutoff,)).fetchone()
            out["recalls"], out["recalls_returned_nothing"] = total or 0, empty or 0
        active_ids = {(r["subject_id"], r["id"]) for r in active}
    finally:
        connection.close()
    out["embedding_coverage"] = _coverage(p["vectors"], active_ids, env)
    out["history_holds"] = _count(p["history"], "history_holds", env)
    return out


def _count(path: Path, table: str, env: dict[str, str] | None = None) -> int | None:
    if not path.is_file():
        return None
    try:
        connection = atmem_connect(path, env) if env is not None else sqlite_ro.connect(path)
        try:
            if table not in sqlite_ro.tables(connection):
                return 0
            return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            connection.close()
    except Exception:  # noqa: BLE001
        return None


def _coverage(vectors: Path, active_ids: set[tuple[str, str]],
              env: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Share of active records with a vector in their subject's active, non-hashing epoch."""
    if not vectors.is_file() or not active_ids:
        return None
    from .atmem_home import HASHING

    connection = atmem_connect(vectors, env) if env is not None else sqlite_ro.connect(vectors)
    try:
        names = sqlite_ro.tables(connection)
        if not {"vector_subjects", "vector_epochs", "vector_entries"} <= names:
            return None
        covered = {(row[0], row[1]) for row in connection.execute(
            """SELECT ve.subject_id, ve.object_id FROM vector_entries ve
               JOIN vector_subjects vs ON vs.subject_id=ve.subject_id AND vs.active_epoch_id=ve.epoch_id""")}
        providers = {row[0] for row in connection.execute(
            """SELECT e.provider FROM vector_subjects s JOIN vector_epochs e ON e.epoch_id=s.active_epoch_id""")}
    finally:
        connection.close()
    hits = len(active_ids & covered)
    return {"active": len(active_ids), "with_vector": hits, "share": round(hits / len(active_ids), 3),
            "model_vectors": any(str(p).lower() not in HASHING for p in providers)}


def mem0(home: Path, env: dict[str, str]) -> dict[str, Any] | None:
    root = Path(env["MEM0_DIR"]) if env.get("MEM0_DIR") else home / ".mem0"
    path = root / "history.db"
    if not path.is_file():
        return None
    try:
        connection = sqlite_ro.connect(path)
        try:
            if "history" not in sqlite_ro.tables(connection):
                return {"available": False, "label": "unknown", "reason": "unknown format"}
            cols = sqlite_ro.columns(connection, "history")
            events = {}
            if "event" in cols:
                events = {str(row[0]): row[1] for row in connection.execute(
                    "SELECT event, COUNT(*) FROM history GROUP BY event")}
            memories = connection.execute("SELECT COUNT(DISTINCT memory_id) FROM history").fetchone()[0] \
                if "memory_id" in cols else None
            deleted = connection.execute("SELECT COUNT(*) FROM history WHERE is_deleted=1").fetchone()[0] \
                if "is_deleted" in cols else None
        finally:
            connection.close()
    except Exception:  # noqa: BLE001
        return {"available": False, "label": "unknown", "reason": "could not be read"}
    return {"available": True, "label": "observed", "where": "~/.mem0/history.db" if not env.get("MEM0_DIR") else
            "$MEM0_DIR/history.db", "events": events, "memories": memories, "deleted_events": deleted}


def receipts_failures(env: dict[str, str]) -> int:
    path = atmem_paths(env)["receipts_root"] / "failures"
    try:
        return path.stat().st_size
    except OSError:
        return 0


__all__ = ["atmem", "mem0", "receipts_failures", "receipts_db"]
