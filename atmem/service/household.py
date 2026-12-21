"""Public application boundary for household storage protection."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atmem.core.keys import (
    initialize_encrypted_household,
    key_status,
    migrate_plaintext_household,
    sqlcipher_runtime_status,
)
from atmem.core.storage import HouseholdPolicy, SQLITE_HEADER


def _header(target: Path) -> bytes:
    try:
        if target.is_file() and target.stat().st_size:
            with target.open("rb") as handle:
                return handle.read(len(SQLITE_HEADER))
    except OSError:
        pass
    return b""


def encryption_summary(database_path: str | Path) -> dict[str, Any]:
    """Plain on/off encryption state of one memory store (no key material)."""

    target = Path(database_path).expanduser().resolve(strict=False)
    header = _header(target)
    summary: dict[str, Any] = {
        "format": "atmem-encryption-summary-v1",
        "database_path": str(target),
        "exists": bool(header),
        "encrypted": False,
        "state": "plaintext",
        "backend": None,
        "key_path": None,
        "key_source": None,
        "key_available": False,
        "sqlcipher_available": bool(sqlcipher_runtime_status()["available"]),
        "fix": None,
    }
    try:
        policy = HouseholdPolicy.load(target)
    except ValueError as exc:
        summary.update(state="unreadable", error=str(exc))
        return summary
    summary["state"] = policy.state
    if policy.backend is not None:
        try:
            key = key_status(target)
        except ValueError:
            key = {}
        summary.update(
            backend=policy.backend,
            key_path=key.get("key_path"),
            key_source=key.get("source"),
            key_available=bool(key.get("available")),
        )
    summary["encrypted"] = policy.state == "encrypted" and header != SQLITE_HEADER
    if summary["exists"] and not summary["encrypted"]:
        summary["fix"] = f"atmem household migrate {target}"
    return summary


def _is_default_store(target: Path) -> bool:
    from atmem.memory import default_database_path

    try:
        return target == default_database_path().expanduser().resolve(strict=False)
    except (OSError, ValueError):
        return False


def _encrypt_history_index() -> bool:
    """Bring session history (history.db) under the default store's key."""

    from atmem.history.config import history_dir
    from atmem.history.store import HistoryStore

    path = history_dir() / "history.db"
    if not path.is_file() or not path.stat().st_size:
        return False
    HistoryStore(path).close()  # opening converts a plaintext index
    return True


class HouseholdApplication:
    """Create and inspect storage without exposing key material."""

    @staticmethod
    def status(database_path: str | Path) -> dict[str, Any]:
        target = Path(database_path).expanduser().resolve(strict=False)
        policy = HouseholdPolicy.load(target)
        header = _header(target)
        backup = target.with_name(f".{target.name}.atmem-plaintext-backup")
        candidate = target.with_name(f".{target.name}.atmem-encrypted")
        return {
            "format": "atmem-household-status-v1",
            "database_path": str(target),
            "exists": target.is_file(),
            "state": policy.state,
            "encrypted_header": bool(header and header != SQLITE_HEADER),
            "key": key_status(target),
            "sqlcipher": sqlcipher_runtime_status(),
            "migration_artifacts": {
                "plaintext_backup_retained": backup.is_file(),
                "encrypted_candidate_retained": candidate.is_file(),
            },
        }

    @staticmethod
    def initialize(
        database_path: str | Path, *, encrypted: bool, backend: str = "file"
    ) -> dict[str, Any]:
        if not encrypted:
            raise ValueError(
                "household initialization currently requires encrypted=True; "
                "ordinary Memory(path) remains the explicit plaintext development path"
            )
        result = initialize_encrypted_household(database_path, backend=backend)
        return {
            **result,
            "status": HouseholdApplication.status(database_path),
            "insecure_development_override": False,
        }

    @staticmethod
    def migrate(
        database_path: str | Path, *, backend: str = "file"
    ) -> dict[str, Any]:
        result = migrate_plaintext_household(database_path, backend=backend)
        target = Path(database_path).expanduser().resolve(strict=False)
        history = False
        if _is_default_store(target):
            history = _encrypt_history_index()
        status = HouseholdApplication.status(database_path)
        return {
            **result,
            "status": status,
            "history_index_encrypted": history,
            "plaintext_backup_retained": status["migration_artifacts"][
                "plaintext_backup_retained"
            ],
        }
