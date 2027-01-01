from __future__ import annotations

import os
from pathlib import Path
import re
import sqlite3

from atmem.home.layout import compatible_home_path
import secrets
import stat
import uuid
from typing import Any

from atmem.core.storage import HouseholdPolicy


KEY_ENV = "ATMEM_DB_KEY"
DEFAULT_KEY_PATH = compatible_home_path("identity/keys/db.key", "keys/db.key")
_IMPORT_KEY_PATH = DEFAULT_KEY_PATH


def default_key_path() -> Path:
    """The household key file for the AtMem Home selected *now*.

    ``DEFAULT_KEY_PATH`` is fixed when this module is imported.  A process that
    selects another AtMem Home later (``ATMEM_HOME`` changed after import) must
    not write that home's key into the first one, so the path is resolved at
    call time.  An explicit override of ``DEFAULT_KEY_PATH`` still wins.
    """

    if DEFAULT_KEY_PATH != _IMPORT_KEY_PATH:
        return DEFAULT_KEY_PATH
    return compatible_home_path("identity/keys/db.key", "keys/db.key")


def workspace_home(database_path: str | Path) -> Path | None:
    """The main AtMem Home of a workspace's memory file, ``<home>/memory/<workspace>/memories.db``."""
    path = Path(database_path).expanduser().resolve(strict=False)
    if path.name == "memories.db" and path.parent.parent.name == "memory" and re.fullmatch(r"[a-f0-9]{32}", path.parent.name):
        return path.parents[2]
    return None


def key_path_for(database_path: str | Path) -> Path:
    """The key file of one memory file.

    Every agent has its own AtMem Home but the agents of a workspace share its memory file, so that
    file's key belongs to the main home, never to whichever agent happened to create it.
    """
    home = workspace_home(database_path)
    if home is None or DEFAULT_KEY_PATH != _IMPORT_KEY_PATH:
        return default_key_path()
    return home_key_path(home)


def home_key_path(home: Path) -> Path:
    """The key file of one AtMem Home, whichever home this process runs in."""
    canonical, legacy = home / "identity" / "keys" / "db.key", home / "keys" / "db.key"
    return legacy if legacy.exists() and not canonical.exists() else canonical


KEYRING_SERVICE = "atmem"
MINIMUM_CIPHER_INTEGRITY_VERSION = (4, 2, 0)


def _sync_database_file(path: Path) -> None:
    """Flush opaque database bytes without Windows CRT text translation."""
    flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
    flags |= getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _require_cipher_integrity_version(value: object) -> tuple[int, int, int]:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(value or "").strip())
    if match is None:
        raise RuntimeError("encrypted candidate reported an invalid SQLCipher version")
    version = tuple(int(part) for part in match.groups())
    if version < MINIMUM_CIPHER_INTEGRITY_VERSION:
        required = ".".join(str(part) for part in MINIMUM_CIPHER_INTEGRITY_VERSION)
        raise RuntimeError(
            f"SQLCipher {required} or later is required for cipher_integrity_check"
        )
    return version


def _validate_key(value: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) != 64 or any(character not in "0123456789abcdef" for character in normalized):
        raise ValueError("AtMem database key must be exactly 64 hexadecimal characters")
    return normalized


def _write_file_key(value: str, path: Path | None = None) -> None:
    path = path or default_key_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        raise ValueError(f"database key already exists: {path}")
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        if os.name == "nt":
            # 0o600 is ignored on Windows: apply an owner-only protected DACL
            # before the key bytes are written. Volumes without ACL support
            # (FAT/exFAT) keep the previous unprotected behaviour.
            from atmem.private_paths import protect_private_path

            try:
                protect_private_path(path)
            except (OSError, ValueError):
                pass
        handle.write(value + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    if os.name != "nt":
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def _read_file_key(path: Path | None = None) -> str:
    path = path or default_key_path()
    if os.name != "nt":
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise RuntimeError(
                f"database key permissions are unsafe ({oct(mode)}); require 0600"
            )
    return _validate_key(path.read_text(encoding="utf-8"))


def initialize_keys(database_path: str | Path, *, backend: str = "file") -> dict[str, Any]:
    if backend not in {"file", "keyring"}:
        raise ValueError("key backend must be file or keyring")
    policy = HouseholdPolicy.load(database_path)
    if policy.state_path is None:
        raise ValueError("persistent keys cannot be initialized for :memory:")
    if policy.state_path.exists():
        return key_status(database_path)
    environment_key = os.environ.get(KEY_ENV)
    key = _validate_key(environment_key) if environment_key else secrets.token_hex(32)
    key_id = f"key_{uuid.uuid4().hex}"
    if backend == "file":
        key_path = key_path_for(database_path)
        if key_path.exists():
            stored_key = _read_file_key(key_path)
            if environment_key and stored_key != key:
                raise RuntimeError(
                    f"{KEY_ENV} differs from the durable household key file"
                )
            key = stored_key
        else:
            _write_file_key(key, key_path)
    else:
        try:
            import keyring
        except ImportError as exc:
            raise RuntimeError("keyring backend requires the keyring package") from exc
        keyring.set_password(KEYRING_SERVICE, key_id, key)
    created = HouseholdPolicy(
        database_path=str(Path(database_path).expanduser().resolve(strict=False)),
        state_path=policy.state_path,
        lock_path=policy.lock_path,
        state="plaintext",
        backend=backend,
        key_id=key_id,
        control_kdf_salt=secrets.token_hex(32),
    )
    created.write()
    return key_status(database_path)


def resolve_database_key(policy: HouseholdPolicy, home: Path | None = None) -> str:
    """The key of an encrypted household. ``home`` names the AtMem Home that keeps its key file, when it is another one."""
    override = os.environ.get(KEY_ENV)
    if override:
        return _validate_key(override)
    if policy.backend == "file":
        path = home_key_path(home) if home else key_path_for(policy.database_path)
        try:
            return _read_file_key(path)
        except FileNotFoundError as exc:
            raise RuntimeError(f"database key file is missing: {path}") from exc
    if policy.backend == "keyring":
        try:
            import keyring
        except ImportError as exc:
            raise RuntimeError("keyring backend requires the keyring package") from exc
        value = keyring.get_password(KEYRING_SERVICE, str(policy.key_id))
        if value is None:
            raise RuntimeError(f"database key {policy.key_id} is missing from keyring")
        return _validate_key(value)
    raise RuntimeError("household has no initialized key backend")


def key_status(database_path: str | Path) -> dict[str, Any]:
    policy = HouseholdPolicy.load(database_path)
    source = None
    available = False
    if os.environ.get(KEY_ENV):
        _validate_key(os.environ[KEY_ENV])
        source, available = "environment", True
    elif policy.backend == "file":
        source = "file"
        try:
            _read_file_key(key_path_for(database_path))
            available = True
        except (FileNotFoundError, RuntimeError, ValueError):
            available = False
    elif policy.backend == "keyring":
        source = "keyring"
        try:
            import keyring

            available = keyring.get_password(KEYRING_SERVICE, str(policy.key_id)) is not None
        except ImportError:
            available = False
    return {
        "format": "atmem-key-status-v1",
        "database_path": policy.database_path,
        "state": policy.state,
        "backend": policy.backend,
        "key_id": policy.key_id,
        "source": source,
        "available": available,
        # Where the key lives (never the key itself): users must back it up.
        "key_path": str(key_path_for(database_path)) if policy.backend == "file" else None,
        "key_exposed": False,
    }


def sqlcipher_runtime_status() -> dict[str, Any]:
    """Report whether the separately provisioned SQLCipher runtime is usable.

    Importing the module is intentionally the only check performed here.  It
    does not create a database, read a key, or silently install a dependency.
    """

    try:
        from sqlcipher3 import dbapi2 as sqlcipher  # type: ignore[import-not-found]
    except ImportError:
        return {
            "format": "atmem-sqlcipher-runtime-status-v1",
            "available": False,
            "module": "sqlcipher3",
            "version": None,
            "reason": "sqlcipher3_not_installed",
        }
    return {
        "format": "atmem-sqlcipher-runtime-status-v1",
        "available": True,
        "module": "sqlcipher3",
        "version": str(getattr(sqlcipher, "sqlite_version", "unknown")),
        "reason": None,
    }


def initialize_encrypted_household(
    database_path: str | Path, *, backend: str = "file"
) -> dict[str, Any]:
    """Create or safely resume one *new* SQLCipher-backed household.

    This operation never converts an existing plaintext database.  The
    ``migration-prepared`` policy state is written before the first encrypted
    page so interruption fails closed.  A later invocation may resume that
    exact fresh bootstrap using the already provisioned key.
    """

    from atmem.core.storage import HouseholdLock, SQLITE_HEADER

    target = Path(database_path).expanduser().resolve(strict=False)
    if str(database_path) == ":memory:":
        raise ValueError("encrypted households require a persistent database path")
    runtime = sqlcipher_runtime_status()
    if not runtime["available"]:
        raise RuntimeError(
            "encrypted household requires sqlcipher3; install the documented "
            "SQLCipher runtime before retrying"
        )
    from sqlcipher3 import dbapi2 as sqlcipher  # type: ignore[import-not-found]

    def database_header() -> bytes:
        if not target.is_file() or target.stat().st_size == 0:
            return b""
        with target.open("rb") as handle:
            return handle.read(len(SQLITE_HEADER))

    policy = HouseholdPolicy.load(target)
    with HouseholdLock(policy, exclusive=True):
        policy = HouseholdPolicy.load(target)
        if target.exists() and target.stat().st_size:
            header = database_header()
            if header == SQLITE_HEADER:
                raise ValueError(
                    "refusing to convert an existing plaintext database; use the "
                    "separate verified migration workflow"
                )
            if policy.state == "encrypted":
                return {
                    **key_status(target),
                    "format": "atmem-encrypted-household-bootstrap-v1",
                    "created": False,
                    "resumed": False,
                    "sqlcipher": runtime,
                }
            if policy.state != "migration-prepared":
                raise RuntimeError(
                    "a non-plaintext database exists without a resumable encrypted bootstrap"
                )
        elif policy.state == "encrypted":
            raise RuntimeError("encrypted household policy exists but its database is missing")

        if policy.backend is None:
            initialize_keys(target, backend=backend)
            policy = HouseholdPolicy.load(target)
        elif policy.backend != backend:
            raise ValueError(
                f"household key backend is already {policy.backend}; requested {backend}"
            )
        if policy.state not in {"plaintext", "migration-prepared"}:
            raise RuntimeError(f"household state {policy.state!r} cannot be bootstrapped")
        prepared = policy.with_state("migration-prepared")
        prepared.write()
        key = resolve_database_key(prepared)
        target.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlcipher.connect(str(target))
        try:
            connection.execute(f"PRAGMA key = \"x'{key}'\"")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS atmem_encrypted_bootstrap "
                "(format TEXT NOT NULL PRIMARY KEY)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO atmem_encrypted_bootstrap(format) VALUES (?)",
                ("atmem-encrypted-household-bootstrap-v1",),
            )
            connection.commit()
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            connection.close()
        if database_header() == SQLITE_HEADER:
            raise RuntimeError("SQLCipher bootstrap unexpectedly produced plaintext SQLite")
        encrypted = prepared.with_state("encrypted")
        encrypted.write()
        return {
            **key_status(target),
            "format": "atmem-encrypted-household-bootstrap-v1",
            "created": True,
            "resumed": policy.state == "migration-prepared",
            "sqlcipher": runtime,
        }


def ensure_new_household_encrypted(
    database_path: str | Path, *, backend: str = "file", wait_seconds: float = 10.0
) -> bool:
    """Create ``database_path`` as an encrypted household if it does not exist yet.

    Used for AtMem's default memory store so encryption at rest is on from the
    first write. An existing database (plaintext or encrypted) is never
    touched; an interrupted fresh bootstrap is resumed. Returns True when the
    household is encrypted afterwards. Without the SQLCipher runtime it returns
    False and the caller keeps the plaintext behaviour.
    """

    import time

    from atmem.core.storage import SQLITE_HEADER

    target = Path(database_path).expanduser().resolve(strict=False)

    def header() -> bytes:
        try:
            with target.open("rb") as handle:
                return handle.read(len(SQLITE_HEADER))
        except OSError:
            return b""

    policy = HouseholdPolicy.load(target)
    if policy.state == "encrypted":
        return True
    current = header()
    if current == SQLITE_HEADER:
        return False  # an existing plaintext store: only an explicit migration converts it
    if current and policy.state != "migration-prepared":
        return False  # unknown bytes: let the normal open report the problem
    if not sqlcipher_runtime_status()["available"]:
        return False
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            initialize_encrypted_household(target, backend=backend)
            return True
        except RuntimeError as exc:
            # Another process is creating the same store right now: wait for it.
            if "another process holds" not in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(0.05)
            if HouseholdPolicy.load(target).state == "encrypted":
                return True


def migrate_plaintext_household(
    database_path: str | Path, *, backend: str = "file"
) -> dict[str, Any]:
    """Atomically replace one plaintext SQLite household with SQLCipher.

    SQLCipher's own ``sqlcipher_export`` copies the complete SQLite schema and
    data.  AtMem verifies table row counts and both databases' integrity before
    the first rename.  The source, encrypted candidate, and short-lived backup
    stay in the same directory so each rename is atomic on Windows, macOS and
    Linux.  A crash leaves a fail-closed policy plus enough local state for the
    same command to resume; runtime opens never guess which file is current.
    """

    from atmem.core.storage import HouseholdLock, SQLITE_HEADER

    target = Path(database_path).expanduser().resolve(strict=False)
    if str(database_path) == ":memory:":
        raise ValueError("encrypted household migration requires a persistent path")
    runtime = sqlcipher_runtime_status()
    if not runtime["available"]:
        raise RuntimeError(
            "encrypted household migration requires sqlcipher3; install the "
            "documented SQLCipher runtime before retrying"
        )
    from sqlcipher3 import dbapi2 as sqlcipher  # type: ignore[import-not-found]

    candidate = target.with_name(f".{target.name}.atmem-encrypted")
    backup = target.with_name(f".{target.name}.atmem-plaintext-backup")
    policy = HouseholdPolicy.load(target)

    def header(path: Path) -> bytes:
        if not path.is_file() or path.stat().st_size == 0:
            return b""
        with path.open("rb") as handle:
            return handle.read(len(SQLITE_HEADER))

    def plaintext_inventory(path: Path) -> dict[str, int]:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            check = connection.execute("PRAGMA integrity_check").fetchone()
            if check is None or check[0] != "ok":
                raise RuntimeError("plaintext source failed SQLite integrity_check")
            rows = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            return {
                str(name): int(
                    connection.execute(
                        f'SELECT count(*) FROM "{str(name).replace(chr(34), chr(34) * 2)}"'
                    ).fetchone()[0]
                )
                for (name,) in rows
            }
        finally:
            connection.close()

    def encrypted_inventory(path: Path, key: str) -> dict[str, int]:
        connection = sqlcipher.connect(str(path))
        try:
            connection.execute(f"PRAGMA key = \"x'{key}'\"")
            version = connection.execute("PRAGMA cipher_version").fetchone()
            if version is None or not str(version[0] or "").strip():
                raise RuntimeError("encrypted candidate did not report a SQLCipher runtime")
            _require_cipher_integrity_version(version[0])
            check = connection.execute("PRAGMA integrity_check").fetchone()
            if check is None or check[0] != "ok":
                raise RuntimeError("encrypted candidate failed SQLCipher integrity_check")
            cipher_errors = connection.execute(
                "PRAGMA cipher_integrity_check"
            ).fetchall()
            if any(str(row[0]).strip().casefold() != "ok" for row in cipher_errors):
                raise RuntimeError(
                    "encrypted candidate failed SQLCipher cipher_integrity_check"
                )
            rows = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            return {
                str(name): int(
                    connection.execute(
                        f'SELECT count(*) FROM "{str(name).replace(chr(34), chr(34) * 2)}"'
                    ).fetchone()[0]
                )
                for (name,) in rows
            }
        finally:
            connection.close()

    def quiesce(path: Path, *, key: str | None = None) -> None:
        # A WAL is part of its database, not a disposable cache.  Cutover moves
        # single files, so require SQLite itself to fold it into the database
        # and leave WAL mode before any rename.  Busy readers must stop the
        # migration instead of permitting an incomplete checkpoint.
        connection = (sqlcipher if key is not None else sqlite3).connect(str(path))
        try:
            if key is not None:
                connection.execute(f"PRAGMA key = \"x'{key}'\"")
            checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint is None or checkpoint[0] != 0:
                raise RuntimeError("migration database is busy; close all readers and retry")
            mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
            if mode is None or str(mode[0]).casefold() != "delete":
                raise RuntimeError("migration requires a standalone database before cutover")
        finally:
            connection.close()

    def sync_directory(path: Path) -> None:
        if os.name == "nt":
            return
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def purge_rebuildable_plaintext_derivatives() -> None:
        vector = Path(f"{target}.vectors.db")
        for path in (
            vector, Path(f"{vector}-wal"), Path(f"{vector}-shm"),
            Path(f"{target}-wal"), Path(f"{target}-shm"),
        ):
            path.unlink(missing_ok=True)

    def remove_checkpointed_source_sidecars() -> None:
        """Remove plaintext WAL state before an encrypted file takes its name.

        The source has already passed ``wal_checkpoint(TRUNCATE)`` before the
        candidate is created.  Windows can retain the now-empty WAL/SHM files
        after the last SQLite connection closes.  If they remain at the target
        name across the rename, SQLCipher may interpret plaintext WAL metadata
        as belonging to the encrypted database and report corruption.
        """

        for suffix in ("-wal", "-shm"):
            Path(f"{target}{suffix}").unlink(missing_ok=True)

    def verify_cutover(key: str, source_inventory: dict[str, int]) -> None:
        try:
            if encrypted_inventory(target, key) != source_inventory:
                raise RuntimeError("encrypted inventory mismatch")
        except (sqlcipher.DatabaseError, RuntimeError, OSError, ValueError):
            # Integrity checks can raise (including SQLCipher HMAC errors), not
            # just return a mismatch.  Keep the failed candidate for inspection
            # and restore the verified source, still under a fail-closed policy.
            os.replace(target, candidate)
            os.replace(backup, target)
            _sync_database_file(target)
            sync_directory(target.parent)
            HouseholdPolicy.load(target).with_state("migration-prepared").write()
            raise RuntimeError(
                "post-rename encrypted verification failed; plaintext restored; "
                "runtime remains fail-closed until migration is retried"
            ) from None

    with HouseholdLock(policy, exclusive=True):
        policy = HouseholdPolicy.load(target)
        if policy.state == "encrypted-finalizing":
            key = resolve_database_key(policy)
            if (
                not target.exists()
                or header(target) == SQLITE_HEADER
            ):
                raise RuntimeError(
                    "encrypted migration cleanup is incomplete; retained files require review"
                )
            target_inventory = encrypted_inventory(target, key)
            if backup.exists():
                if header(backup) != SQLITE_HEADER:
                    raise RuntimeError("retained migration backup is not plaintext SQLite")
                if target_inventory != plaintext_inventory(backup):
                    raise RuntimeError(
                        "finalizing encrypted database differs from its retained source"
                    )
                backup.unlink()
            candidate.unlink(missing_ok=True)
            purge_rebuildable_plaintext_derivatives()
            sync_directory(target.parent)
            policy.with_state("encrypted").write()
            return {
                **key_status(target),
                "format": "atmem-household-migration-v1",
                "migrated": True,
                "resumed": True,
                "sqlcipher": runtime,
            }
        # Finish a rename interrupted after the verified candidate was built.
        if policy.state == "encrypting":
            key = resolve_database_key(policy)
            # Interruption before the first rename: re-verify both complete
            # files, then continue the same atomic cutover.
            if (
                target.exists()
                and header(target) == SQLITE_HEADER
                and candidate.exists()
                and not backup.exists()
            ):
                quiesce(target)
                quiesce(candidate, key=key)
                source_inventory = plaintext_inventory(target)
                if encrypted_inventory(candidate, key) != source_inventory:
                    raise RuntimeError(
                        "interrupted encrypted candidate differs from the plaintext source"
                    )
                os.replace(target, backup)
                remove_checkpointed_source_sidecars()
                os.replace(candidate, target)
                sync_directory(target.parent)
            # Interruption between the two renames.
            if not target.exists() and backup.exists() and candidate.exists():
                quiesce(candidate, key=key)
                remove_checkpointed_source_sidecars()
                os.replace(candidate, target)
                sync_directory(target.parent)
            # Interruption after the second rename: the retained plaintext
            # source remains the authority for the final row-count check.
            if (
                target.exists()
                and header(target) != SQLITE_HEADER
                and backup.exists()
                and header(backup) == SQLITE_HEADER
            ):
                verify_cutover(key, plaintext_inventory(backup))
                policy.with_state("encrypted-finalizing").write()
                backup.unlink(missing_ok=True)
                candidate.unlink(missing_ok=True)
                purge_rebuildable_plaintext_derivatives()
                sync_directory(target.parent)
                policy.with_state("encrypted").write()
                return {
                    **key_status(target),
                    "format": "atmem-household-migration-v1",
                    "migrated": True,
                    "resumed": True,
                    "sqlcipher": runtime,
                }
            raise RuntimeError(
                "interrupted encryption cannot be reconciled automatically; "
                "the source and candidate files were retained"
            )
        if policy.state == "encrypted":
            if backup.exists():
                if (
                    not target.exists()
                    or header(target) == SQLITE_HEADER
                    or header(backup) != SQLITE_HEADER
                ):
                    raise RuntimeError(
                        "encrypted policy has an unreconciled migration backup"
                    )
                # Compatibility cleanup for the earlier state machine.  That
                # implementation wrote ``encrypted`` only after it had already
                # verified exact source/candidate inventories.  Requiring
                # equality again is unsafe because the runtime may since have
                # appended legitimate encrypted rows.  Validate both stores,
                # trust the durable completed-state attestation, then remove
                # the stale plaintext copy while runtime remains fail-closed.
                key = resolve_database_key(policy)
                encrypted_inventory(target, key)
                plaintext_inventory(backup)
                backup.unlink()
                sync_directory(target.parent)
            return {
                **key_status(target),
                "format": "atmem-household-migration-v1",
                "migrated": False,
                "resumed": False,
                "sqlcipher": runtime,
            }
        if policy.state not in {"plaintext", "migration-prepared"}:
            raise RuntimeError(f"household state {policy.state!r} cannot be migrated")
        if not target.is_file() or header(target) != SQLITE_HEADER:
            raise ValueError("migration source must be an existing plaintext SQLite database")
        if backup.exists():
            raise RuntimeError(f"migration backup already exists and requires review: {backup}")

        quiesce(target)
        source_inventory = plaintext_inventory(target)
        if policy.backend is None:
            initialize_keys(target, backend=backend)
            policy = HouseholdPolicy.load(target)
        elif policy.backend != backend:
            raise ValueError(
                f"household key backend is already {policy.backend}; requested {backend}"
            )
        prepared = policy.with_state("migration-prepared")
        prepared.write()
        key = resolve_database_key(prepared)
        candidate.unlink(missing_ok=True)

        # Open the source without a key and export into a keyed attached DB.
        connection = sqlcipher.connect(str(target))
        try:
            escaped = str(candidate).replace("'", "''")
            connection.execute(
                f"ATTACH DATABASE '{escaped}' AS atmem_encrypted KEY \"x'{key}'\""
            )
            connection.execute("SELECT sqlcipher_export('atmem_encrypted')")
            connection.execute(
                "PRAGMA atmem_encrypted.user_version = "
                + str(int(connection.execute("PRAGMA main.user_version").fetchone()[0]))
            )
            connection.commit()
            connection.execute("DETACH DATABASE atmem_encrypted")
        finally:
            connection.close()
        if header(candidate) in {b"", SQLITE_HEADER}:
            raise RuntimeError("SQLCipher migration did not create an encrypted candidate")
        quiesce(candidate, key=key)
        if encrypted_inventory(candidate, key) != source_inventory:
            raise RuntimeError("encrypted candidate row counts differ from plaintext source")
        _sync_database_file(candidate)

        prepared.with_state("encrypting").write()
        os.replace(target, backup)
        remove_checkpointed_source_sidecars()
        os.replace(candidate, target)
        sync_directory(target.parent)
        _sync_database_file(target)
        verify_cutover(key, source_inventory)
        prepared.with_state("encrypted-finalizing").write()
        backup.unlink(missing_ok=True)
        sync_directory(target.parent)
        purge_rebuildable_plaintext_derivatives()
        sync_directory(target.parent)
        prepared.with_state("encrypted").write()
        return {
            **key_status(target),
            "format": "atmem-household-migration-v1",
            "migrated": True,
            "resumed": policy.state == "migration-prepared",
            "tables_verified": len(source_inventory),
            "sqlcipher": runtime,
        }
