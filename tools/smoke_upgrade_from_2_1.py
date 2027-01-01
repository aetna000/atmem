#!/usr/bin/env python3
"""Create a published-version fixture, then prove the current release upgrades it safely."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
import re
import sqlite3

from atmem import Memory
from atmem.control.manager import ControlPlaneManager


SUBJECT = "upgrade-user"
MEMORY_TEXT = "My favorite lunch is burgers."
CANDIDATE_TEXT = "Remember that I prefer concise answers."


def _manager(value: object) -> ControlPlaneManager:
    # AtMem 2.1 returned the manager directly. AtMem 2.2 additionally reports
    # whether an existing shadow migration was reused.
    return value[0] if isinstance(value, tuple) else value  # type: ignore[index,return-value]


def _optional_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def create_fixture(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=False)
    database = root / "memory.db"
    memory = Memory(database)
    try:
        admission = memory.remember(
            SUBJECT,
            MEMORY_TEXT,
            session_id="upgrade-release-gate",
        )
        record_id = admission["records"][0]["id"]
        record_content = admission["records"][0]["content"]
        assert memory.verify(SUBJECT)["valid"] is True
    finally:
        memory.close()

    manager = _manager(
        ControlPlaneManager.start(
            host="generic",
            state_path=root / "control-plane.json",
            control_root=root / "migrations",
            subject_id=SUBJECT,
            memory_db=database,
        )
    )
    capture = manager.capture(
        CANDIDATE_TEXT,
        authenticated_user=True,
        subject_id=SUBJECT,
        agent_id="main",
    )
    state = manager.state()
    candidates = manager.candidates()
    manifest = {
        "source_version": importlib.metadata.version("atmem"),
        "optional_atflows_version": _optional_version("atflows"),
        "record_id": record_id,
        "record_content": record_content,
        "migration_id": state.migration_id,
        "mode": state.mode.value,
        "candidate_ids": sorted(str(row["id"]) for row in candidates),
        "capture_candidate_ids": sorted(capture.get("candidate_ids") or []),
    }
    assert manifest["source_version"] in {
        "2.9.5",
        "2.1.0",
        "2.2.3",
        "2.2.4",
        "2.2.5",
        "2.2.6",
        "2.3.2",
        "2.3.4b1",
        "2.3.4",
        "2.3.5",
        "2.3.6",
        "2.3.7",
        "2.3.8",
        "2.3.9",
        "2.3.10b1",
        "2.3.10",
        "2.3.11b1",
        "2.3.11",
        "2.3.12",
        "2.3.13",
        "2.3.14",
        "2.3.15b1",
        "2.3.15", "2.8.0", "2.9.0", "2.9.1b12", "2.9.1", "2.9.2",
    }
    assert manifest["mode"] == "shadow"
    assert manifest["candidate_ids"]
    (root / "fixture.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def verify_upgrade(root: Path) -> None:
    from atmem.control.store import ENCRYPTED_CONTROL_MAGIC

    manifest = json.loads((root / "fixture.json").read_text(encoding="utf-8"))
    metadata = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    expected_atmem = re.search(r'^version = "([^"]+)"$', metadata, re.MULTILINE).group(1)
    assert importlib.metadata.version("atmem") == expected_atmem
    expected_atbot = re.search(r'"atmem-atbot==([^" ]+)"', metadata).group(1)
    assert importlib.metadata.version("atmem-atbot") == expected_atbot
    # Core upgrades must neither install nor alter an optional AtFlows runtime.
    # The explicit extra and its pinned version have separate installed gates.
    assert _optional_version("atflows") == manifest["optional_atflows_version"]

    database = root / "memory.db"
    memory = Memory(database)
    try:
        recalled = memory.recall(SUBJECT, "favorite lunch", min_score=0.0)
        matching = [row for row in recalled if row["id"] == manifest["record_id"]]
        assert matching and matching[0]["content"] == manifest["record_content"]
        assert memory.verify(SUBJECT)["valid"] is True
    finally:
        memory.close()

    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {
        "protocol_sources",
        "protocol_candidate_sets",
        "semantic_index_registry",
        "record_generations",
    } <= tables
    assert Path(f"{database}.vectors.db").is_file()

    manager = ControlPlaneManager(root / "control-plane.json")
    state = manager.state()
    assert state.migration_id == manifest["migration_id"]
    assert state.mode.value == "shadow"
    candidate_ids = {str(row["id"]) for row in manager.candidates()}
    assert set(manifest["candidate_ids"]) <= candidate_ids
    evidence_db = Path(state.control_dir) / "evidence.db"
    assert evidence_db.read_bytes().startswith(ENCRYPTED_CONTROL_MAGIC)
    try:
        with sqlite3.connect(evidence_db) as connection:
            connection.execute("SELECT value FROM schema_meta").fetchone()
    except sqlite3.DatabaseError:
        pass
    else:
        raise AssertionError("protected control evidence remained readable as plaintext SQLite")
    assert manager.control_schema_version() == 6
    print(f"AtMem persisted-state -> {expected_atmem} upgrade smoke test passed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("create", "verify"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.mode == "create":
        create_fixture(args.root)
    else:
        verify_upgrade(args.root)


if __name__ == "__main__":
    main()
