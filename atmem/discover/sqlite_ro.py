"""Open SQLite files strictly read-only.

A database with no ``-wal`` file beside it is opened ``immutable=1``: SQLite
then creates no ``-wal``/``-shm`` files and takes no locks, so nothing next to
it changes. One with a live ``-wal`` file is opened ``mode=ro`` so committed
changes still in the log are seen. Neither can write.
"""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3


def connect(path: Path, key: str | None = None) -> sqlite3.Connection:
    """Open ``path`` read-only; with ``key``, as a SQLCipher (encrypted) database."""
    path = Path(os.path.abspath(path))
    if not path.is_file():
        raise FileNotFoundError(str(path))
    live = Path(str(path) + "-wal").exists()
    uri = path.as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1")
    if key is not None:
        from sqlcipher3 import dbapi2 as sqlcipher

        connection = sqlcipher.connect(uri, uri=True, timeout=1.0, check_same_thread=False)
        connection.execute(f"PRAGMA key = \"x'{key}'\"")
        connection.row_factory = sqlcipher.Row
        connection.execute("PRAGMA query_only=ON")
        return connection
    connection = sqlite3.connect(uri, uri=True, timeout=1.0, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def tables(connection: sqlite3.Connection) -> set[str]:
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}


def columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
