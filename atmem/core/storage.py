from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Literal, Mapping, Protocol, runtime_checkable

from atmem.locking import ProcessFileLock


SQLITE_HEADER = b"SQLite format 3\x00"
POLICY_FORMAT = "atmem-household-encryption-v1"
POLICY_STATES = {
    "plaintext",
    "migration-prepared",
    "encrypting",
    "encrypted-finalizing",
    "encrypted",
    "decrypting",
}


@dataclass(frozen=True)
class HouseholdPolicy:
    database_path: str
    state_path: Path | None
    lock_path: Path | None
    state: str = "plaintext"
    backend: str | None = None
    key_id: str | None = None
    control_kdf_salt: str | None = None

    @classmethod
    def memory(cls) -> "HouseholdPolicy":
        return cls(database_path=":memory:", state_path=None, lock_path=None)

    @classmethod
    def load(cls, database_path: str | Path) -> "HouseholdPolicy":
        if str(database_path) == ":memory:":
            return cls.memory()
        path = Path(database_path).expanduser().resolve(strict=False)
        state_path = Path(f"{path}.encryption.json")
        lock_path = Path(f"{path}.lock")
        if not state_path.exists():
            return cls(str(path), state_path, lock_path)
        try:
            value = json.loads(state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid household encryption state: {state_path}") from exc
        if not isinstance(value, dict) or value.get("format") != POLICY_FORMAT:
            raise ValueError(f"unsupported household encryption state: {state_path}")
        state = str(value.get("state") or "")
        if state not in POLICY_STATES:
            raise ValueError(f"invalid household encryption state value: {state!r}")
        backend = value.get("backend")
        if backend not in {"file", "keyring"}:
            raise ValueError("household encryption backend must be file or keyring")
        key_id = str(value.get("key_id") or "")
        salt = str(value.get("control_kdf_salt") or "")
        if not key_id or not salt:
            raise ValueError("household encryption state is missing key identity metadata")
        return cls(str(path), state_path, lock_path, state, str(backend), key_id, salt)

    def document(self) -> dict[str, Any]:
        if self.state_path is None:
            raise ValueError(":memory: has no persistent household policy")
        return {
            "format": POLICY_FORMAT,
            "database_path": self.database_path,
            "state": self.state,
            "backend": self.backend,
            "key_id": self.key_id,
            "control_kdf_salt": self.control_kdf_salt,
        }

    def with_state(self, state: str) -> "HouseholdPolicy":
        if state not in POLICY_STATES:
            raise ValueError(f"invalid household state: {state}")
        return HouseholdPolicy(
            self.database_path,
            self.state_path,
            self.lock_path,
            state,
            self.backend,
            self.key_id,
            self.control_kdf_salt,
        )

    def write(self) -> None:
        if self.state_path is None:
            raise ValueError(":memory: policy cannot be written")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_name(f".{self.state_path.name}.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(self.document(), indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o600)
        os.replace(temporary, self.state_path)
        if os.name != "nt":
            descriptor = os.open(self.state_path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)


class HouseholdLock:
    def __init__(self, policy: HouseholdPolicy, *, exclusive: bool = False) -> None:
        self.policy = policy
        self.exclusive = exclusive
        self._lock: ProcessFileLock | None = None

    def acquire(self) -> "HouseholdLock":
        if self.policy.lock_path is None:
            return self
        lock = ProcessFileLock(self.policy.lock_path, exclusive=self.exclusive)
        try:
            lock.acquire()
        except BlockingIOError as exc:
            action = "migrate" if self.exclusive else "open"
            raise RuntimeError(
                f"cannot {action} AtMem household while another process holds {self.policy.lock_path}"
            ) from exc
        self._lock = lock
        return self

    def close(self) -> None:
        if self._lock is None:
            return
        self._lock.close()
        self._lock = None

    def __enter__(self) -> "HouseholdLock":
        return self.acquire()

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _header(path: Path) -> bytes:
    if not path.is_file() or path.stat().st_size == 0:
        return b""
    with path.open("rb") as handle:
        return handle.read(len(SQLITE_HEADER))


def connect(
    path: str | Path,
    *,
    policy: HouseholdPolicy,
    mode: Literal["runtime", "migration", "read_only", "inspect"] = "runtime",
    isolation_level: str | None = None,
):
    if str(path) == ":memory:":
        if policy.database_path != ":memory:" or policy.state != "plaintext":
            raise ValueError(":memory: requires the explicit lock-free plaintext policy")
        return sqlite3.connect(":memory:", isolation_level=isolation_level)
    target = Path(path).expanduser().resolve(strict=False)
    readonly = mode in {"read_only", "inspect"}
    database = str(target)
    if readonly:
        if not target.is_file():
            raise ValueError(f"no existing AtMem database at {target}")
        database = target.as_uri() + "?mode=ro"
        if mode == "inspect" and not all(Path(f"{target}{suffix}").exists() for suffix in ("-wal", "-shm")):
            database += "&immutable=1"
    state = policy.state
    header = _header(target)
    if mode != "migration" and state in {
        "migration-prepared", "encrypting", "encrypted-finalizing", "decrypting"
    }:
        raise RuntimeError(
            f"household migration is {state}; runtime access is fail-closed. "
            "Resume with `atmem household init <path> --encrypted` for a fresh "
            "bootstrap, or `atmem household migrate <path>` for an existing "
            "plaintext household"
        )
    if state == "plaintext":
        if header and header != SQLITE_HEADER:
            raise RuntimeError(
                "household state says plaintext but the database header is not plaintext SQLite"
            )
        return sqlite3.connect(database, uri=readonly, isolation_level=isolation_level)
    if state == "encrypted":
        backup = target.with_name(f".{target.name}.atmem-plaintext-backup")
        if backup.exists():
            raise RuntimeError(
                "encrypted household has a retained plaintext migration backup; "
                "runtime access is fail-closed until `atmem household migrate <path>` "
                "durably completes cleanup"
            )
        if header == SQLITE_HEADER:
            raise RuntimeError(
                "household state says encrypted but the database has a plaintext SQLite header"
            )
        try:
            from sqlcipher3 import dbapi2 as sqlcipher
        except ImportError as exc:
            raise RuntimeError(
                "encrypted household requires a separately provisioned sqlcipher3 runtime"
            ) from exc
        from atmem.core.keys import resolve_database_key

        key = resolve_database_key(policy)
        connection = sqlcipher.connect(database, uri=readonly, isolation_level=isolation_level)
        connection.execute(f"PRAGMA key = \"x'{key}'\"")
        try:
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except Exception as exc:
            connection.close()
            raise RuntimeError(
                "encrypted household could not be opened; the key is missing or incorrect"
            ) from exc
        return connection
    if mode != "migration":
        raise RuntimeError(f"household state {state!r} is not available at runtime")
    raise RuntimeError("migration code must choose its source and destination connection explicitly")


def row_factory_for(policy: HouseholdPolicy):
    if policy.state != "encrypted":
        return sqlite3.Row
    try:
        from sqlcipher3 import dbapi2 as sqlcipher
    except ImportError as exc:
        raise RuntimeError("encrypted household requires sqlcipher3") from exc
    return sqlcipher.Row


class UnsupportedStorageCapability(RuntimeError):
    """A backend explicitly does not provide the requested guarantee."""

    def __init__(self, backend: str, capability: str) -> None:
        self.backend = backend
        self.capability = capability
        super().__init__(f"{backend} does not support {capability}")


class StorageUnavailable(RuntimeError):
    """A configured storage dependency is unavailable or unsafe to use."""


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    backend_id: str
    role: Literal["canonical", "derived"]
    transactions: bool
    concurrency: bool
    rebuild: bool
    backup: bool
    restore: bool
    migration: bool
    verified_deletion: bool
    format: str = "atmem-storage-capabilities-v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "backend_id": self.backend_id,
            "role": self.role,
            "transactions": self.transactions,
            "concurrency": self.concurrency,
            "rebuild": self.rebuild,
            "backup": self.backup,
            "restore": self.restore,
            "migration": self.migration,
            "verified_deletion": self.verified_deletion,
        }


@dataclass(frozen=True, slots=True)
class DerivedGeneration:
    generation_id: str
    canonical_generation: int
    source_sha256: str
    configuration_sha256: str
    active: bool = False


@runtime_checkable
class CanonicalStore(Protocol):
    """Minimum authority-bearing backend contract."""

    def capabilities(self) -> BackendCapabilities: ...
    def record_generation(self, subject_id: str) -> int: ...
    def get_record(self, subject_id: str, record_id: str) -> Mapping[str, Any] | None: ...
    def list_records(self, subject_id: str, **kwargs: Any) -> list[dict[str, Any]]: ...
    def transaction(self, **kwargs: Any): ...


@runtime_checkable
class DerivedIndex(Protocol):
    """Rebuildable candidate source that never authorizes records."""

    def capabilities(self) -> BackendCapabilities: ...
    def active_generation(self, subject_id: str) -> DerivedGeneration | None: ...
    def discard_generation(self, subject_id: str, generation_id: str) -> None: ...
