"""The Map tab of the local dashboard: how memories on this computer connect to each other and to agents.

Nothing here is guessed by a model. Each link is a record AtMem already keeps: a receipt for a save or a
read, a correction, or two memories whose stored vectors are close.
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import sqlite3
from typing import Any

NEWEST = 600  # Memories shown per file. More than this is a cloud nobody can read.
NEIGHBOURS = 3
CLOSE = 0.68


def _agents(path: Path, shown: set[str]) -> list[dict[str, Any]]:
    """Which agent saved and which received each memory, from the receipts on this computer."""
    from atmem.receipts.journal import Journal

    journal = Journal(str(path))
    try:
        record = {(row[0], row[1]): row[2] for row in journal.db.execute("SELECT subject,commitment,record FROM items")}
        found: dict[tuple[str, str, str], int] = defaultdict(int)
        for subject, agent, signed in journal.db.execute("SELECT subject,agent,signed FROM receipts WHERE op='write'"):
            saved = record.get((subject, json.loads(signed)["receipt"].get("written_commit")))
            if saved in shown:
                found[(agent.removeprefix("agent:"), saved, "saved")] += 1
        for subject, agent, commitment in journal.db.execute(
                "SELECT r.subject,r.agent,e.commitment FROM exposures e JOIN receipts r ON r.id=e.receipt WHERE r.op!='write'"):
            got = record.get((subject, commitment))
            if got in shown:
                found[(agent.removeprefix("agent:"), got, "received")] += 1
        return [{"from": agent, "to": item, "kind": kind, "times": times} for (agent, item, kind), times in sorted(found.items())]
    finally:
        journal.db.close()


def _alike(memory: Any, shown: set[str]) -> list[dict[str, Any]]:
    """Each memory's closest few, by the vectors search already uses. Empty when search is by words only."""
    from atmem.semantic import SemanticIndex, default_index_path

    where = default_index_path(memory.store.path)
    if not where.is_file():
        return []
    try:
        import numpy
    except ImportError:
        return []
    index = SemanticIndex(where, policy=memory.policy)
    try:
        rows = index._conn.execute(
            """SELECT v.subject_id,v.object_id,v.vector FROM vector_entries v JOIN vector_subjects s
               ON s.subject_id=v.subject_id AND s.active_epoch_id=v.epoch_id WHERE v.object_type='memory'""").fetchall()
    finally:
        index.close()
    scopes: dict[str, list[tuple[str, bytes]]] = defaultdict(list)
    for scope, record, vector in rows:
        if record in shown:
            scopes[scope].append((record, vector))
    links = {}
    for entries in scopes.values():
        matrix = numpy.frombuffer(b"".join(vector for _, vector in entries), dtype="<f4").reshape(len(entries), -1)
        scores = matrix @ matrix.T
        numpy.fill_diagonal(scores, -1)
        for row, (record, _) in enumerate(entries):
            for near in numpy.argsort(-scores[row])[:NEIGHBOURS]:
                if scores[row][near] >= CLOSE:
                    pair = tuple(sorted((record, entries[near][0])))
                    links[pair] = {"from": pair[0], "to": pair[1], "kind": "alike", "score": round(float(scores[row][near]), 3)}
    return list(links.values())


def _one(local: Any, path: Path) -> dict[str, Any]:
    from atmem.local_api import workspace_of

    memory, workspace = local._memory(path), workspace_of(path)
    rows = memory.store._conn.execute(
        "SELECT id,subject_id,content,status,created_at,raw FROM records WHERE status IN ('active','superseded') "
        "ORDER BY created_at DESC").fetchall()
    blocked = {record for scope in {row[1] for row in rows} for record in memory.store.excluded_record_ids(scope)}
    nodes, corrections = [], []
    for record, _, text, status, created, raw in rows[:NEWEST]:
        nodes.append({"id": record, "text": text, "workspace": workspace, "created_at": created,
                      "state": "blocked" if record in blocked else "current" if status == "active" else "earlier"})
        after = json.loads(raw or "{}").get("superseded_by_id")
        if after:
            corrections.append({"from": record, "to": after, "kind": "corrected"})
    shown = {node["id"] for node in nodes}
    corrections = [link for link in corrections if link["to"] in shown]
    # A correction is close to what it corrects by nature. One link says it better.
    known = {frozenset((link["from"], link["to"])) for link in corrections}
    alike = [link for link in _alike(memory, {node["id"] for node in nodes if node["state"] != "earlier"})
             if frozenset((link["from"], link["to"])) not in known]
    return {"nodes": nodes, "links": corrections + alike + _agents(path, shown), "hidden": max(0, len(rows) - NEWEST)}


def build() -> dict[str, Any]:
    """Every memory file on this computer as one picture. Forgotten memories are not in it."""
    from atmem.local_api import LocalMemories
    from atmem.show import databases

    whole: dict[str, Any] = {"nodes": [], "links": [], "hidden": 0, "problems": []}
    with LocalMemories(auto_vectors=False) as local:
        for path in databases():
            try:
                part = _one(local, path)
            except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
                whole["problems"].append(f"{path}: {error}")
                continue
            for key in ("nodes", "links", "hidden"):
                whole[key] += part[key]
    return whole
