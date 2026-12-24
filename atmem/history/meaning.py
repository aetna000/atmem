"""Search by meaning over past sessions, next to word search.

Prompts, answers and summaries get a vector from the same local model AtMem uses for memories, so
nothing leaves the computer. Tool calls and tool output stay with word search: they are long, there
are many, and people look for exact names in them. Vectors are made in the background, newest turns
first, and live in the history index itself, so encryption, exclusions and forgetting cover them.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

log = logging.getLogger(__name__)

KINDS = ("prompt", "answer", "summary", "compaction")
MAX_CHARS = 1500
BATCH = 16
CANDIDATES = 200
_LOCK = threading.RLock()
_EMBEDDER: tuple[str, Any] | None = None


def enabled() -> bool:
    return os.environ.get("ATMEM_HISTORY_MEANING", "").lower() not in {"0", "off", "no"}


def embedder() -> Any | None:
    """The learned model already chosen for memories, or None when only word search is available."""
    global _EMBEDDER
    if not enabled():
        return None
    from atmem.semantic.defaults import choose_default, create_default_embedder

    choice = choose_default()
    if not choice.learned:
        return None
    key = f"{choice.provider}:{choice.model}"
    with _LOCK:
        if _EMBEDDER is None or _EMBEDDER[0] != key:
            _EMBEDDER = (key, create_default_embedder(choice))
        return _EMBEDDER[1]


def epoch(model: Any) -> str:
    """Vectors of different models are never compared."""
    return f"{getattr(model, 'model_version', '')}:{MAX_CHARS}"


def _pack(vector: Any) -> bytes:
    import numpy as np

    values = np.asarray(vector, dtype="<f4")
    norm = float(np.linalg.norm(values))
    return (values / norm if norm else values).astype("<f2").tobytes()


def index(store: Any, model: Any, seconds: float) -> int:
    """Give vectors to turns that have none, newest first, for about ``seconds``. Returns how many."""
    now, done, deadline = epoch(model), 0, time.monotonic() + seconds
    kinds = ",".join(f"'{kind}'" for kind in KINDS)
    while time.monotonic() < deadline:
        rows = store.db.execute(
            f"""SELECT t.turn_id, t.content_sha256, substr(t.content,1,{MAX_CHARS}) FROM history_turns t
                WHERE t.kind IN ({kinds}) AND NOT EXISTS (
                  SELECT 1 FROM history_vectors v WHERE v.turn_id=t.turn_id AND v.epoch=? AND v.content_sha256=t.content_sha256)
                ORDER BY t.ts DESC LIMIT {BATCH}""", (now,)).fetchall()
        if not rows:
            break
        vectors = model.embed_documents([row[2] for row in rows])
        with store.transaction():
            # A turn forgotten while its vector was being made must not come back as a vector.
            store.db.executemany(
                """INSERT OR REPLACE INTO history_vectors(turn_id, epoch, content_sha256, vector)
                   SELECT ?,?,?,? WHERE EXISTS (SELECT 1 FROM history_turns WHERE turn_id=?)""",
                [(row[0], now, row[1], _pack(vector), row[0]) for row, vector in zip(rows, vectors)])
        done += len(rows)
    return done


def progress(store: Any) -> dict[str, int]:
    kinds = ",".join(f"'{kind}'" for kind in KINDS)
    return {"ready": store.db.execute("SELECT count(*) FROM history_vectors").fetchone()[0],
            "total": store.db.execute(f"SELECT count(*) FROM history_turns WHERE kind IN ({kinds})").fetchone()[0]}


def _matrix(store: Any, now: str) -> tuple[list[str], Any]:
    import numpy as np

    state = tuple(store.db.execute("SELECT count(*), coalesce(max(rowid),0) FROM history_vectors").fetchone())
    cached = getattr(store, "_meaning", None)
    if cached is not None and cached[0] == (now, state):
        return cached[1], cached[2]
    rows = store.db.execute("SELECT turn_id, vector FROM history_vectors WHERE epoch=?", (now,)).fetchall()
    ids = [row[0] for row in rows]
    matrix = (np.frombuffer(b"".join(row[1] for row in rows), dtype="<f2").reshape(len(rows), -1).astype("<f4")
              if rows else None)
    store._meaning = ((now, state), ids, matrix)
    return ids, matrix


def closest(store: Any, text: str, where: str, params: tuple | list = (), limit: int = CANDIDATES) -> list[tuple[str, float]]:
    """Turn ids closest in meaning to ``text`` with their similarity, among turns ``where`` allows."""
    if not isinstance(text, str) or not text.strip():
        return []
    if not store.db.execute("SELECT EXISTS (SELECT 1 FROM history_vectors)").fetchone()[0]:
        return []
    try:
        model = embedder()
        if model is None:
            return []
        import numpy as np

        ids, matrix = _matrix(store, epoch(model))
        if matrix is None:
            return []
        query = np.asarray(model.embed_query(text[:MAX_CHARS]), dtype="<f4")
        scores = matrix @ (query / (float(np.linalg.norm(query)) or 1.0))
    except Exception as error:  # noqa: BLE001 - word search still answers
        log.warning("Search by meaning is unavailable (%s)", type(error).__name__)
        return []
    order = np.argsort(-scores)
    found: list[tuple[str, float]] = []
    step, at = max(limit * 2, 400), 0
    while at < len(order) and len(found) < limit:
        chunk = [(ids[i], float(scores[i])) for i in order[at:at + step]]
        allowed = {row[0] for row in store.db.execute(
            f"""SELECT t.turn_id FROM json_each(?) j CROSS JOIN history_turns t ON t.turn_id=j.value
                CROSS JOIN history_sessions s ON s.session_pk=t.session_pk WHERE {where}""",
            (json.dumps([tid for tid, _ in chunk]), *params))}
        found += [(tid, score) for tid, score in chunk if tid in allowed]
        at, step = at + step, step * 4
    return found[:limit]
