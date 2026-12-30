"""Shared records, inboxes and permissions in one database.

* An agent is known only by its key. No call takes the caller's name, so an author cannot be invented.
* ``MAY_READ`` is the one rule that decides who may have a record. The inbox, opening by receipt,
  search, sharing on and the sender's status all use it, and it is evaluated at the moment of the call.
* Delivery is a lease. A record that is not confirmed comes again after ``retry_after`` seconds, at most
  ``tries`` times. After that it is reported as failed until an administrator recovers it.

The owner of the database creates workspaces and enrols agents with ``Broker``. Agents use a ``Session``.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, Callable, Iterable, Iterator
import uuid

from atmem.extract.validation import screen_content

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
GROUP = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}(\.[A-Za-z0-9][A-Za-z0-9_-]{0,63}){0,15}")
RIGHTS = {"read", "write", "share", "admin"}
MAX_BODY = 65_536
MAX_RECIPIENTS = 1_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS broker_workspaces (
  name TEXT PRIMARY KEY,
  last_seq INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_agents (
  workspace TEXT NOT NULL REFERENCES broker_workspaces(name),
  name TEXT NOT NULL,
  key_sha256 TEXT UNIQUE,
  can_read INTEGER NOT NULL,
  can_write INTEGER NOT NULL,
  can_share INTEGER NOT NULL,
  can_admin INTEGER NOT NULL,
  member_of TEXT,
  member_since INTEGER NOT NULL,
  PRIMARY KEY (workspace, name)
);
CREATE TABLE IF NOT EXISTS broker_records (
  receipt TEXT PRIMARY KEY,
  workspace TEXT NOT NULL REFERENCES broker_workspaces(name),
  seq INTEGER NOT NULL,
  author TEXT NOT NULL,
  reach TEXT NOT NULL CHECK (reach IN ('agents', 'group', 'tree')),
  target TEXT NOT NULL,
  body TEXT,
  request_id TEXT,
  request_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (workspace, seq),
  UNIQUE (workspace, author, request_id)
);
CREATE TABLE IF NOT EXISTS broker_recipients (
  receipt TEXT NOT NULL REFERENCES broker_records(receipt),
  agent TEXT NOT NULL,
  shared_by TEXT NOT NULL,
  PRIMARY KEY (receipt, agent)
);
CREATE TABLE IF NOT EXISTS broker_blocks (
  workspace TEXT NOT NULL,
  agent TEXT NOT NULL,
  target TEXT NOT NULL,
  PRIMARY KEY (workspace, agent, target)
);
CREATE TABLE IF NOT EXISTS broker_deliveries (
  receipt TEXT NOT NULL REFERENCES broker_records(receipt),
  agent TEXT NOT NULL,
  attempts INTEGER NOT NULL,
  last_at REAL NOT NULL,
  confirmed INTEGER NOT NULL,
  PRIMARY KEY (receipt, agent)
);
"""

# Agent ``a`` is entitled to record ``r``. A block on the group a record was shared with beats every
# permission, including being named. A member sees what was shared after it joined.
ENTITLED = """
a.workspace = r.workspace AND a.key_sha256 IS NOT NULL AND r.body IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM broker_blocks b WHERE b.workspace = a.workspace AND b.agent = a.name
                AND r.reach <> 'agents' AND b.target = r.target)
AND (EXISTS (SELECT 1 FROM broker_recipients n WHERE n.receipt = r.receipt AND n.agent = a.name)
     OR (r.seq > a.member_since AND r.reach IN ('group', 'tree') AND a.member_of = r.target)
     OR (r.seq > a.member_since AND r.reach = 'tree'
         AND substr(a.member_of, 1, length(r.target) + 1) = r.target || '.'))
"""
MAY_READ = f"a.can_read = 1 AND ({ENTITLED})"


class Refused(PermissionError):
    """The caller may not do this."""


class Conflict(ValueError):
    """The same request ID was used for a different record."""


@dataclass(frozen=True)
class Record:
    receipt: str
    author: str
    body: Any
    created_at: str
    attempt: int = 0


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _checked(pattern: re.Pattern[str], value: Any, what: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{what} uses letters, digits, dash and underscore")
    return value


class Broker:
    """The owner's side: one database file, its workspaces and its agents."""

    def __init__(self, path: str | Path, *, retry_after: float = 60.0, tries: int = 3,
                 clock: Callable[[], float] = time.time) -> None:
        if retry_after <= 0 or type(tries) is not int or tries < 1:
            raise ValueError("retry_after must be positive and tries at least 1")
        self.retry_after, self.tries, self._clock = float(retry_after), tries, clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("PRAGMA foreign_keys=ON")
            with self._change():
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        self._db.execute(statement)
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _change(self) -> Iterator[None]:
        """One write transaction. The permission check and the write it allows are never apart."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _one(self, sql: str, *values: Any) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, values).fetchone()

    def _all(self, sql: str, *values: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    # ------------------------------------------------------------------ owner
    def create_workspace(self, name: str) -> None:
        _checked(NAME, name, "a workspace name")
        with self._change():
            if self._one("SELECT 1 FROM broker_workspaces WHERE name = ?", name):
                raise ValueError(f"workspace {name} already exists")
            self._db.execute("INSERT INTO broker_workspaces VALUES (?, 0)", (name,))

    def enrol(self, workspace: str, name: str, *, group: str | None = None,
              rights: Iterable[str] = ("read", "write", "share")) -> str:
        """Add an agent and return its key. Only a hash of the key is kept."""
        _checked(NAME, name, "an agent name")
        if group is not None:
            _checked(GROUP, group, "a group")
        rights = set(rights)
        if rights - RIGHTS:
            raise ValueError("rights are read, write, share and admin")
        key = "atb_" + secrets.token_urlsafe(32)
        with self._change():
            last = self._last_seq(workspace)
            if self._one("SELECT 1 FROM broker_agents WHERE workspace = ? AND name = ?", workspace, name):
                raise ValueError(f"{name} was already used in this workspace; choose another name")
            self._db.execute("INSERT INTO broker_agents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                workspace, name, _digest(key), *(int(r in rights) for r in ("read", "write", "share", "admin")),
                group, last))
        return key

    def revoke(self, workspace: str, name: str) -> None:
        """Shut an agent out at once. Its name stays taken, so nobody inherits its records."""
        with self._change():
            done = self._db.execute("UPDATE broker_agents SET key_sha256 = NULL WHERE workspace = ? AND name = ?",
                                    (workspace, name))
            if done.rowcount != 1:
                raise ValueError(f"no agent named {name}")

    def session(self, key: str, *, expected_identity: tuple[str, str] | None = None) -> "Session":
        """Authenticate by key. An optional (workspace, name) claim must match its owner."""
        session = Session(self, key)
        owner = session._me()
        if expected_identity is not None and expected_identity != (owner["workspace"], owner["name"]):
            raise Refused("this key is not valid for the requested identity")
        return session

    def _last_seq(self, workspace: str) -> int:
        row = self._one("SELECT last_seq FROM broker_workspaces WHERE name = ?", workspace)
        if row is None:
            raise ValueError(f"no workspace named {workspace}")
        return int(row["last_seq"])


class Session:
    """What one agent can do. Its identity comes from its key and is looked up again on every call."""

    def __init__(self, broker: Broker, key: str) -> None:
        self._broker, self._key = broker, _digest(key)

    def _me(self, right: str | None = None) -> sqlite3.Row:
        me = self._broker._one("SELECT * FROM broker_agents WHERE key_sha256 = ?", self._key)
        if me is None:
            raise Refused("this key is not valid")
        if right and not me["can_" + right]:
            raise Refused(f"{me['name']} has no right to {right}")
        return me

    # ------------------------------------------------------------------ sharing
    def share(self, body: Any, *, agents: Iterable[str] | None = None, group: str | None = None,
              below: bool = False, request_id: str | None = None) -> str:
        """Share one record with named agents, or with a group (and, with ``below``, the groups under it).

        The body is any JSON value and comes back as it was written. Sending the same ``request_id``
        again returns the first receipt, so a write whose answer was lost can be repeated safely.
        """
        if (agents is None) == (group is None) or below and group is None:
            raise ValueError("share with either agents or a group")
        text = json.dumps(body, ensure_ascii=False, allow_nan=False)
        if json.loads(text) != body:
            raise ValueError("the record must be plain JSON")
        if len(text.encode()) > MAX_BODY:
            raise ValueError(f"a record holds at most {MAX_BODY} bytes")
        if request_id is not None and (not isinstance(request_id, str) or not 0 < len(request_id) <= 128):
            raise ValueError("a request ID has 1 to 128 characters")
        if group is not None:
            names, reach, target = [], "tree" if below else "group", _checked(GROUP, group, "a group")
        else:
            if isinstance(agents, str):
                raise ValueError("agents is a list of names")
            names, reach, target = sorted(set(agents)), "agents", ""
            if not 0 < len(names) <= MAX_RECIPIENTS:
                raise ValueError(f"name 1 to {MAX_RECIPIENTS} agents")
        if reasons := screen_content(text, trusted=True).reason_codes:
            raise ValueError("AtMem does not store this content: " + ", ".join(reasons))
        digest = _digest(json.dumps([text, names, reach, target]))
        b = self._broker
        with b._change():
            me = self._me("write")
            space = me["workspace"]
            if request_id is not None:
                old = b._one("SELECT receipt, request_sha256 FROM broker_records "
                             "WHERE workspace = ? AND author = ? AND request_id = ?", space, me["name"], request_id)
                if old:
                    if old["request_sha256"] != digest:
                        raise Conflict("this request ID was used for a different record")
                    return old["receipt"]
            for name in names:
                self._agent(space, name)
            seq, receipt = b._last_seq(space) + 1, uuid.uuid4().hex
            b._db.execute("UPDATE broker_workspaces SET last_seq = ? WHERE name = ?", (seq, space))
            b._db.execute("INSERT INTO broker_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                receipt, space, seq, me["name"], reach, target, text, request_id, digest,
                datetime.now(timezone.utc).isoformat()))
            b._db.executemany("INSERT INTO broker_recipients VALUES (?, ?, ?)",
                              [(receipt, name, me["name"]) for name in names])
        return receipt

    def pass_on(self, receipt: str, agent: str) -> None:
        """Give another agent a record this one is entitled to. It keeps its author, content and receipt."""
        b = self._broker
        with b._change():
            me = self._me("share")
            row = b._one(f"SELECT r.reach, r.target FROM broker_records r, broker_agents a "
                         f"WHERE r.receipt = ? AND a.key_sha256 = ? AND ({ENTITLED})", receipt, self._key)
            if row is None:
                raise Refused("this record is not yours to share")
            self._agent(me["workspace"], agent)
            if row["reach"] != "agents" and b._one(
                    "SELECT 1 FROM broker_blocks WHERE workspace = ? AND agent = ? AND target = ?",
                    me["workspace"], agent, row["target"]):
                raise Refused(f"{agent} is blocked from this record")
            b._db.execute("INSERT INTO broker_recipients VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                          (receipt, agent, me["name"]))

    def withdraw(self, receipt: str) -> None:
        """The author takes a record back. Its text is erased and nobody can open it again."""
        b = self._broker
        with b._change():
            me = self._me()
            done = b._db.execute("UPDATE broker_records SET body = NULL WHERE receipt = ? AND workspace = ? AND author = ?",
                                 (receipt, me["workspace"], me["name"]))
            if done.rowcount != 1:
                raise Refused("only the author can withdraw a record")

    # ------------------------------------------------------------------ reading
    def pull(self) -> Record | None:
        """The next record for this agent, oldest first, or None. Confirm it once it is handled."""
        b = self._broker
        with b._change():
            me, now = self._me("read"), b._clock()
            row = b._one(f"""
                SELECT r.*, COALESCE(d.attempts, 0) AS attempts FROM broker_agents a
                JOIN broker_records r ON r.workspace = a.workspace
                LEFT JOIN broker_deliveries d ON d.receipt = r.receipt AND d.agent = a.name
                WHERE a.key_sha256 = ? AND ({MAY_READ})
                  AND (d.receipt IS NULL OR (d.confirmed = 0 AND d.attempts < ? AND d.last_at <= ?))
                ORDER BY r.seq LIMIT 1""", self._key, b.tries, now - b.retry_after)
            if row is None:
                return None
            b._db.execute("INSERT INTO broker_deliveries VALUES (?, ?, 1, ?, 0) ON CONFLICT (receipt, agent) "
                          "DO UPDATE SET attempts = broker_deliveries.attempts + 1, last_at = excluded.last_at",
                          (row["receipt"], me["name"], now))
            return self._record(row, row["attempts"] + 1)

    def confirm(self, receipt: str) -> None:
        """Say that a delivered record was handled, so that it does not come again."""
        b = self._broker
        with b._change():
            me = self._me("read")
            done = b._db.execute("UPDATE broker_deliveries SET confirmed = 1 WHERE receipt = ? AND agent = ?",
                                 (receipt, me["name"]))
            if done.rowcount != 1:
                raise Refused("this record was not delivered to you")

    def open(self, receipt: str) -> Record | None:
        """The record behind a receipt, or None. Unknown and forbidden look the same."""
        self._me()
        row = self._broker._one(f"SELECT r.* FROM broker_records r, broker_agents a "
                                f"WHERE r.receipt = ? AND a.key_sha256 = ? AND ({MAY_READ})", receipt, self._key)
        return self._record(row) if row else None

    def search(self, words: str, *, limit: int = 50) -> list[Record]:
        """Readable records that contain every word, newest first."""
        self._me()
        parts = words.lower().split()
        if not parts or not 1 <= limit <= 500:
            raise ValueError("search needs a word, and a limit from 1 to 500")
        like = ["%" + p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for p in parts]
        rows = self._broker._all(
            f"SELECT r.* FROM broker_agents a JOIN broker_records r ON r.workspace = a.workspace "
            f"WHERE a.key_sha256 = ? AND ({MAY_READ})" + " AND lower(r.body) LIKE ? ESCAPE '\\'" * len(like)
            + " ORDER BY r.seq DESC LIMIT ?", self._key, *like, limit)
        return [self._record(row) for row in rows]

    # ------------------------------------------------------------------ receipts to the sender
    def status(self, receipt: str) -> dict[str, str]:
        """For the author only: stored, delivered, acknowledged or failed, for each agent entitled to it."""
        b = self._broker
        with b._lock:
            me = self._me()
            if not b._one("SELECT 1 FROM broker_records WHERE receipt = ? AND workspace = ? AND author = ?",
                          receipt, me["workspace"], me["name"]):
                raise Refused("only the author is told who has a record")
            rows = b._all(f"SELECT a.name, d.attempts, d.last_at, d.confirmed FROM broker_records r "
                          f"JOIN broker_agents a ON a.workspace = r.workspace "
                          f"LEFT JOIN broker_deliveries d ON d.receipt = r.receipt AND d.agent = a.name "
                          f"WHERE r.receipt = ? AND ({MAY_READ}) ORDER BY a.name", receipt)
        late = b._clock() - b.retry_after
        return {r["name"]: "stored" if r["attempts"] is None else "acknowledged" if r["confirmed"]
                else "failed" if r["attempts"] >= b.tries and r["last_at"] <= late else "delivered" for r in rows}

    # ------------------------------------------------------------------ administration
    def _administer(self, agent: str) -> sqlite3.Row:
        me = self._me("admin")
        if me["name"] == agent:
            raise Refused("nobody changes their own access")
        self._agent(me["workspace"], agent)
        return me

    def _agent(self, workspace: str, name: str) -> None:
        if not self._broker._one("SELECT 1 FROM broker_agents WHERE workspace = ? AND name = ? "
                                 "AND key_sha256 IS NOT NULL", workspace, name):
            raise Refused(f"no agent named {name} in this workspace")

    def join(self, agent: str, group: str) -> None:
        """Move an agent to a group. It sees what is shared from now on, and nothing older."""
        _checked(GROUP, group, "a group")
        self._member(agent, group)

    def leave(self, agent: str) -> None:
        self._member(agent, None)

    def _member(self, agent: str, group: str | None) -> None:
        b = self._broker
        with b._change():
            me = self._administer(agent)
            b._db.execute("UPDATE broker_agents SET member_of = ?, member_since = ? WHERE workspace = ? AND name = ?",
                          (group, b._last_seq(me["workspace"]), me["workspace"], agent))

    def block(self, agent: str, group: str) -> None:
        """Keep an agent from everything shared with exactly this group, on every path, at once."""
        _checked(GROUP, group, "a group")
        b = self._broker
        with b._change():
            me = self._administer(agent)
            b._db.execute("INSERT INTO broker_blocks VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                          (me["workspace"], agent, group))

    def unblock(self, agent: str, group: str) -> None:
        b = self._broker
        with b._change():
            me = self._administer(agent)
            b._db.execute("DELETE FROM broker_blocks WHERE workspace = ? AND agent = ? AND target = ?",
                          (me["workspace"], agent, group))

    def failures(self) -> list[tuple[str, str]]:
        """Deliveries that reached the limit without being confirmed: (receipt, agent)."""
        b = self._broker
        with b._lock:
            me = self._me("admin")
            rows = b._all("SELECT d.receipt, d.agent FROM broker_deliveries d JOIN broker_records r ON r.receipt = d.receipt "
                          "WHERE r.workspace = ? AND r.body IS NOT NULL AND d.confirmed = 0 AND d.attempts >= ? "
                          "AND d.last_at <= ? ORDER BY r.seq, d.agent",
                          me["workspace"], b.tries, b._clock() - b.retry_after)
        return [(r["receipt"], r["agent"]) for r in rows]

    def recover(self, receipt: str, agent: str) -> None:
        """Put a failed record back in the agent's inbox, if the agent may still have it."""
        b = self._broker
        with b._change():
            if (receipt, agent) not in self.failures():
                raise Refused("that delivery has not failed")
            if not b._one(f"SELECT 1 FROM broker_records r JOIN broker_agents a ON a.workspace = r.workspace "
                          f"WHERE r.receipt = ? AND a.name = ? AND ({MAY_READ})", receipt, agent):
                raise Refused(f"{agent} may no longer have this record")
            b._db.execute("DELETE FROM broker_deliveries WHERE receipt = ? AND agent = ?", (receipt, agent))

    @staticmethod
    def _record(row: sqlite3.Row, attempt: int = 0) -> Record:
        return Record(row["receipt"], row["author"], json.loads(row["body"]), row["created_at"], attempt)
