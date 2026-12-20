"""AtMem's own stores, read without opening them for writing.

``Memory()``, ``Journal`` and ``SemanticIndex`` all create or migrate files
when they open, so none of them is used here. Paths follow the same rules
(``ATMEM_HOME``, ``ATMEM_DB``, the beta layout) and the semantic status uses
the shared vocabulary from :mod:`atmem.semantic.health`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import sqlite_ro

HASHING = {"hashing", "hashing-diagnostic", "hash", "deterministic-hashing", "hashing-local-v1"}


def home_label(path: Path, home: Path) -> str:
    try:
        return "~/" + Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(home))).as_posix()
    except ValueError:
        return "$ATMEM_HOME" if os.environ.get("ATMEM_HOME") else "AtMem Home"


def paths(env: dict[str, str]) -> dict[str, Path]:
    from atmem.home.layout import user_home

    configured = env.get("ATMEM_HOME")
    root = Path(configured).expanduser() if configured else user_home() / ".atmem"
    root = Path(os.path.abspath(root))
    if env.get("ATMEM_DB"):
        database = Path(env["ATMEM_DB"]).expanduser()
    else:
        canonical, legacy = root / "memory" / "memories.db", root / "memories.db"
        database = legacy if legacy.exists() and not canonical.exists() else canonical
    return {"root": root, "db": database, "vectors": Path(f"{database}.vectors.db"),
            "history": root / "history" / "history.db", "history_config": root / "history.json",
            "receipts_root": root / "receipts", "governance": root / "config" / "governance" / "connection.json",
            "governance_legacy": root / "governance" / "connection.json"}


def receipts_db(database: Path) -> Path:
    """Where the receipt journal for ``database`` lives (see ``receipts.journal.sqlite_directory``)."""
    import hashlib

    directory = database.parent
    owner = directory / "receipts" / "store"
    try:
        if owner.is_file() and owner.read_text(encoding="utf-8") == database.name:
            return directory / "receipts.db"
    except (OSError, UnicodeDecodeError):
        pass
    if (directory / "receipts.db").exists() and not owner.exists():
        return directory / "receipts.db"
    return directory / "receipts" / hashlib.sha256(os.fsencode(database.name)).hexdigest()[:24] / "receipts.db"


def encrypted(database: Path) -> bool:
    state = Path(f"{database}.encryption.json")
    try:
        return json.loads(state.read_text(encoding="utf-8")).get("state") == "encrypted"
    except FileNotFoundError:
        return False
    except (OSError, ValueError, AttributeError):
        return True  # unreadable state: treat the store as closed to plain reads


def _size(path: Path) -> int:
    total = 0
    for suffix in ("", "-wal"):
        try:
            total += os.stat(f"{path}{suffix}").st_size
        except OSError:
            pass
    return total


def semantic(vectors: Path, subjects: list[str], active_counts: dict[str, int]) -> dict[str, Any]:
    """Retrieval mode per subject from the default vector index."""
    from atmem.semantic.health import SemanticHealthStatus, evaluate_semantic_health

    result: dict[str, Any] = {"index": vectors.exists(), "subjects": {}, "configured_models": []}
    if not vectors.exists():
        for subject in subjects:
            result["subjects"][subject] = {"retrieval": "lexical", "status": SemanticHealthStatus.MISSING.value,
                                           "model": None, "coverage": None}
        result["retrieval"] = "lexical"
        return result
    connection = sqlite_ro.connect(vectors)
    try:
        names = sqlite_ro.tables(connection)
        if not {"vector_epochs", "vector_subjects"} <= names:
            raise ValueError("unknown index format")
        epochs = [dict(row) for row in connection.execute("SELECT * FROM vector_epochs")]
        for epoch in epochs:
            try:
                epoch["identity"] = json.loads(epoch.pop("identity_json", "{}") or "{}")
            except ValueError:
                epoch["identity"] = {}
            epoch["dirty"] = bool(epoch.get("dirty"))
        active_ids = {row["subject_id"]: row["active_epoch_id"]
                      for row in connection.execute("SELECT subject_id, active_epoch_id FROM vector_subjects")}
        entry_counts = {}
        if "vector_entries" in names:
            entry_counts = {(row[0], row[1]): row[2] for row in connection.execute(
                "SELECT epoch_id, subject_id, COUNT(DISTINCT object_id) FROM vector_entries GROUP BY 1, 2")}
    finally:
        connection.close()
    models = sorted({str(e.get("model") or e.get("provider")) for e in epochs
                     if str(e.get("provider", "")).lower() not in HASHING})
    result["configured_models"] = models
    for subject in sorted(set(subjects) | set(active_ids)):
        own = [e for e in epochs if e.get("subject_id") == subject]
        active = next((e for e in own if e.get("epoch_id") == active_ids.get(subject)), None)
        health = evaluate_semantic_health(subject, active_epoch=active, epochs=own,
                                          source_sha256="sha256:discover" if active else None)
        provider = str((active or {}).get("provider", "")).lower()
        identity = (active or {}).get("identity") or {}
        endpoint = str(identity.get("endpoint") or "")
        remote = bool(endpoint) and not endpoint.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))
        real = [e for e in own if str(e.get("provider", "")).lower() not in HASHING]
        if active is None or provider in HASHING or remote:
            retrieval = "lexical"
        elif active.get("dirty"):
            retrieval = "hybrid (index out of date)"
        else:
            retrieval = "hybrid"
        state = health.status.value
        inactive = bool(real) and retrieval == "lexical"
        if provider in HASHING and not real:
            state = "not set up"
        covered = entry_counts.get((active_ids.get(subject), subject)) if active else None
        result["subjects"][subject] = {
            "retrieval": retrieval, "status": state, "model": str(active.get("model")) if active and provider not in HASHING else None,
            "configured_but_inactive": inactive, "remote_embedder_skipped": remote,
            "coverage": None if covered is None or not active_counts.get(subject) else
            round(min(1.0, covered / active_counts[subject]), 3),
        }
    modes = {value["retrieval"] for value in result["subjects"].values()}
    result["retrieval"] = ("hybrid" if modes == {"hybrid"} else "lexical" if modes <= {"lexical"} else
                           "mixed (" + ", ".join(sorted(modes)) + ")")
    result["configured_but_inactive"] = any(v.get("configured_but_inactive") for v in result["subjects"].values())
    return result


def summary(home: Path, env: dict[str, str]) -> dict[str, Any]:
    p = paths(env)
    out: dict[str, Any] = {"present": p["root"].is_dir() or p["db"].is_file(), "home": home_label(p["root"], home),
                           "label": "unknown", "store": None, "retrieval": None, "semantic": None,
                           "receipts": None, "history": None, "governance_connected": None, "problems": []}
    if not out["present"]:
        return out
    out["label"] = "observed"
    receipts_on = env.get("ATMEM_RECEIPTS", "").lower() != "off" and not (p["receipts_root"] / "off").exists()
    rdb = receipts_db(p["db"])
    out["receipts"] = {"enabled": receipts_on, "journal": rdb.exists(), "bytes": _size(rdb), "path": rdb}
    out["governance_connected"] = p["governance"].exists() or p["governance_legacy"].exists()
    store: dict[str, Any] = {"path": p["db"], "label": "unknown", "bytes": _size(p["db"]), "exists": p["db"].is_file(),
                             "encrypted": False, "records": {}, "subjects": 0, "active_by_subject": {},
                             "last_write": None}
    out["store"] = store
    if store["exists"]:
        store["encrypted"] = encrypted(p["db"])
        if store["encrypted"]:
            out["problems"].append("The AtMem store is encrypted, so record counts were not read.")
        else:
            try:
                connection = sqlite_ro.connect(p["db"])
                try:
                    if "records" in sqlite_ro.tables(connection):
                        store["records"] = {row[0]: row[1] for row in connection.execute(
                            "SELECT status, COUNT(*) FROM records GROUP BY status")}
                        store["active_by_subject"] = {row[0]: row[1] for row in connection.execute(
                            "SELECT subject_id, COUNT(*) FROM records WHERE status='active' GROUP BY subject_id")}
                        store["subjects"] = connection.execute(
                            "SELECT COUNT(DISTINCT subject_id) FROM records").fetchone()[0]
                        store["last_write"] = connection.execute(
                            "SELECT MAX(COALESCE(updated_at, created_at)) FROM records").fetchone()[0]
                    store["label"] = "observed"
                finally:
                    connection.close()
            except Exception:  # noqa: BLE001 - any read problem is reported as unknown
                out["problems"].append("The AtMem store could not be read.")
    subjects = list(store["active_by_subject"])
    try:
        out["semantic"] = semantic(p["vectors"], subjects, store["active_by_subject"])
        out["retrieval"] = out["semantic"]["retrieval"]
    except Exception:  # noqa: BLE001
        out["semantic"] = None
        out["retrieval"] = "unknown"
        out["problems"].append("The vector index could not be read.")
    history: dict[str, Any] = {"enabled_hosts": [], "decided_hosts": [], "index": p["history"].exists(),
                               "bytes": _size(p["history"]), "sessions": None, "path": p["history"]}
    try:
        raw = json.loads(p["history_config"].read_text(encoding="utf-8"))
        hosts = raw.get("hosts") if isinstance(raw, dict) and isinstance(raw.get("hosts"), dict) else {}
        history["enabled_hosts"] = sorted(h for h, v in hosts.items()
                                          if isinstance(v, dict) and v.get("enabled") and v.get("consented_at"))
        history["decided_hosts"] = sorted(h for h, v in hosts.items() if isinstance(v, dict) and "enabled" in v)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        out["problems"].append("The session history settings could not be read.")
    if history["index"] and not store["encrypted"]:
        try:
            connection = sqlite_ro.connect(p["history"])
            try:
                history["sessions"] = {row[0]: row[1] for row in connection.execute(
                    "SELECT host, COUNT(*) FROM history_sessions GROUP BY host")}
            finally:
                connection.close()
        except Exception:  # noqa: BLE001
            history["sessions"] = None
    out["history"] = history
    return out
