"""Search tables the owner chose, in SQLite or PostgreSQL. An agent sends words, never SQL or table names to run."""
from __future__ import annotations

import ipaddress
import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROWS = 20
SECRET_COLUMN = re.compile(r"passw|passwd|pwd|secret|token|api_?key|private_?key|salt|hash|card_?number|cvv|ssn", re.I)
BINARY = re.compile(r"blob|bytea|binary|vector|tsvector", re.I)
COMMON = {"a", "all", "an", "and", "any", "are", "at", "by", "do", "find", "for", "from", "get", "give", "have", "how", "in", "is",
          "list", "me", "my", "of", "on", "or", "our", "show", "that", "the", "their", "there", "to", "was", "were", "what",
          "when", "where", "which", "who", "with"}


def validate_tables(value) -> dict[str, list[str]]:
    if not isinstance(value, dict) or not 1 <= len(value) <= 50:
        raise ValueError("choose between 1 and 50 tables")
    for table, columns in value.items():
        names = [*(table.split(".", 1) if isinstance(table, str) else [None]), *(columns if isinstance(columns, list) else [None])]
        if any(not isinstance(name, str) or not name or len(name) > 128 or not name.isprintable() for name in names):
            raise ValueError("invalid table or column name")
    return value


def postgres_address(address: str) -> str:
    """The owner's connection address, with encryption required when the database is not on a private network."""
    parsed = urlsplit(address)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or len(parsed.path) < 2:
        raise ValueError("a PostgreSQL address looks like postgresql://user:password@host:5432/database")
    if "sslmode" in dict(parse_qsl(parsed.query)):
        return address
    try:
        private = ipaddress.ip_address(parsed.hostname).is_private
    except ValueError:
        private = "." not in parsed.hostname or parsed.hostname.endswith((".local", ".internal", ".lan"))
    return address if private else address + ("&" if parsed.query else "?") + "sslmode=require"


class _SQLite:
    mark, text = "?", "TEXT"

    def __init__(self, database: str):
        path = Path(database)
        if not path.is_file():
            raise ValueError("that SQLite database file does not exist")
        self.db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)
        until = time.monotonic() + 5
        self.db.set_progress_handler(lambda: int(time.monotonic() > until), 1000)

    def rows(self, sql, values=()):
        return self.db.execute(sql, values).fetchall()

    def tables(self):
        found = {}
        for (name,) in self.rows("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            found[name] = [(row[1], row[2] or "") for row in self.rows(f"PRAGMA table_info({quote(name)})")]
        return found


class _Postgres:
    mark, text = "%s", "text"

    def __init__(self, address: str):
        try:
            import psycopg
        except ImportError:
            raise ValueError("PostgreSQL support is missing; run: pip install 'atmem[postgres]'") from None
        try:
            self.db = psycopg.connect(postgres_address(address), connect_timeout=5)
        except psycopg.Error as error:
            # The driver's message can repeat the address, so only its kind is passed on.
            text = str(error).lower()
            raise ValueError("the database refused the user name or password" if "password" in text or "authentication" in text
                             else "the database does not exist" if "does not exist" in text
                             else "the database could not be reached; check the host, the port and any firewall") from None
        self.db.read_only = True
        self.db.execute("SET LOCAL statement_timeout = 5000")

    def rows(self, sql, values=()):
        return self.db.execute(sql, values).fetchall()

    def tables(self):
        found = {}
        for schema, table, column, kind in self.rows(
                "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1, 2, ordinal_position"):
            found.setdefault(f"{schema}.{table}", []).append((column, kind))
        return found


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _open(config: dict, secret: str | None):
    if config["connector"] == "sqlite":
        return _SQLite(config["database"])
    if not secret:
        raise ValueError("the database address is missing")
    return _Postgres(secret)


def inspect(config: dict, secret: str | None = None) -> dict[str, dict[str, list[str]]]:
    """Tables with the columns an agent may see, and those held back because they look like secrets."""
    source = _open(config, secret)
    try:
        return {table: {"columns": [c for c, kind in columns if not SECRET_COLUMN.search(c) and not BINARY.search(kind)],
                        "held_back": [c for c, _ in columns if SECRET_COLUMN.search(c)]}
                for table, columns in source.tables().items()}
    finally:
        source.db.close()


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def search(config: dict, text: str, *, budget: int, secret: str | None = None) -> dict:
    words = list(dict.fromkeys(_stem(w) for w in re.findall(r"\w+", text.lower()) if w not in COMMON))[:8]
    source = _open(config, secret)
    ranked = []
    try:
        for table, columns in validate_tables(config["tables"]).items():
            if not columns:
                continue
            named = {_stem(part) for part in re.findall(r"[a-z0-9]+", table.lower().rsplit(".", 1)[-1])}
            wanted = [word for word in words if word not in named]
            where = ".".join(quote(part) for part in (table.split(".", 1) if config["connector"] == "postgres" else [table]))
            shown = ", ".join(quote(column) for column in columns)
            if not wanted:  # "show me the orders": the words only name this table.
                if words:
                    ranked += [(0, table, row) for row in source.rows(f"SELECT {shown} FROM {where} LIMIT {ROWS}")]
                continue
            anywhere = " OR ".join(f"lower(CAST({quote(column)} AS {source.text})) LIKE {source.mark} ESCAPE '!'" for column in columns)
            values = ["%" + re.sub(r"([!%_])", r"!\1", word) + "%" for word in wanted for _ in columns]
            score = " + ".join(f"CASE WHEN {anywhere} THEN 1 ELSE 0 END" for _ in wanted)
            ranked += [(row[0] + (len(words) - len(wanted)), table, row[1:]) for row in source.rows(
                f"SELECT * FROM (SELECT {score} AS atmem_matches, {shown} FROM {where}) AS found "
                f"WHERE atmem_matches > 0 ORDER BY atmem_matches DESC LIMIT {ROWS}", values)]
    finally:
        source.db.close()
    ranked.sort(key=lambda item: -item[0])
    result: dict = {"rows": [], "more": len(ranked) > ROWS}
    for _, table, row in ranked[:ROWS]:
        entry = {"table": table, **dict(zip(config["tables"][table], row))}
        if len(json.dumps({"rows": [*result["rows"], entry], "more": True}, ensure_ascii=False, default=str).encode()) > budget:
            result["more"] = True
            break
        result["rows"].append(entry)
    if ranked and not result["rows"]:
        raise ValueError("source result exceeds the authorized context budget; narrow your query")
    return result
