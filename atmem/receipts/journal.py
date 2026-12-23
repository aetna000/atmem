"""Private SQLite receipt journal. A writer transaction serializes each append."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from atmem.home.layout import resolve_home
from atmem.locking import ProcessFileLock
from atmem.private_paths import protect_private_path

from .blocks import block
from .encoding import ZERO, sha
from .keys import key_file
from .merkle import Tree, leaf, node
from .packs import pack, policy_hash
from .receipts import ReceiptChain, entry, sign

SCHEMA = """
CREATE TABLE IF NOT EXISTS gateways(stream TEXT PRIMARY KEY, public TEXT);
CREATE TABLE IF NOT EXISTS streams(
 stream TEXT PRIMARY KEY, seq INTEGER DEFAULT 0, prev TEXT, stamp INTEGER DEFAULT 0,
 uploaded INTEGER DEFAULT 0, witnessed INTEGER DEFAULT 0, sync_error TEXT);
CREATE TABLE IF NOT EXISTS receipts(
 id TEXT PRIMARY KEY, stream TEXT, seq INTEGER, t INTEGER, subject TEXT, agent TEXT,
 session TEXT, op TEXT, pack TEXT, signed TEXT, leaves TEXT, UNIQUE(stream,seq));
CREATE INDEX IF NOT EXISTS receipt_lineage ON receipts(stream,subject,agent,session,op,seq);
CREATE INDEX IF NOT EXISTS receipt_time ON receipts(subject,t);
CREATE TABLE IF NOT EXISTS items(
 commitment TEXT, subject TEXT, record TEXT, title BLOB, kind TEXT, PRIMARY KEY(subject,commitment));
CREATE INDEX IF NOT EXISTS item_record ON items(subject,record);
CREATE TABLE IF NOT EXISTS exposures(
 commitment TEXT, receipt TEXT REFERENCES receipts(id) ON DELETE CASCADE,
 PRIMARY KEY(commitment,receipt));
CREATE INDEX IF NOT EXISTS receipt_items ON exposures(receipt);
CREATE TABLE IF NOT EXISTS nodes(
 stream TEXT, level INTEGER, pos INTEGER, digest BLOB, PRIMARY KEY(stream,level,pos));
CREATE TABLE IF NOT EXISTS heads(
 stream TEXT, size INTEGER, head TEXT, witness TEXT, PRIMARY KEY(stream,size));
"""


class JournalTree(Tree):
    """Only completed perfect subtrees are retained. Proofs take O(log n) reads."""

    def __init__(self, db, stream, size):
        self.db, self.stream, self.count = db, stream, size

    def __len__(self):
        return self.count

    def _range(self, start, size):
        if size and size & (size - 1) == 0:
            row = self.db.execute(
                "SELECT digest FROM nodes WHERE stream=? AND level=? AND pos=?",
                (self.stream, size.bit_length() - 1, start // size),
            ).fetchone()
            return row[0]
        return super()._range(start, size)

    def append(self, data):
        digest, pos, level = leaf(data), self.count, 0
        while True:
            self.db.execute("INSERT INTO nodes VALUES(?,?,?,?)", (self.stream, level, pos, digest))
            if pos % 2 == 0:
                break
            digest = node(self._range((pos - 1) << level, 1 << level), digest)
            level += 1
            pos //= 2
        self.count += 1


@dataclass(frozen=True)
class Item:
    record: str
    content: bytes
    title: str
    media: str = "text/plain"
    kind: str = "record"
    source: str = ""

    def commitment(self, key, subject):
        meta = {
            "source_id": self.source or subject,
            "item_id": self.record,
            "version": int.from_bytes(sha(self.content)[:6], "big"),
            "media_type": self.media,
        }
        return block(key, meta, self.content)["commit"]


def sqlite_directory(path):
    """Keep the conventional beside-DB layout without mixing sibling databases."""
    directory = path.parent
    private = directory / "receipts"
    if private.is_symlink():
        raise ValueError("receipt directory cannot be a symlink")
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    owner = private / "store"
    with ProcessFileLock(private / "store.lock", blocking=True):
        if not owner.exists() and not (directory / "receipts.db").exists() and path.name != "receipts.db":
            owner.write_text(path.name, encoding="utf-8")
        if owner.is_file() and owner.read_text(encoding="utf-8") == path.name:
            return directory
    return private / sha(os.fsencode(path.name)).hex()[:24]


def switched_off():
    """``atmem receipts off`` in the main AtMem Home covers every agent set up from it."""
    from atmem.show import main_home

    home = resolve_home()
    return os.getenv("ATMEM_RECEIPTS", "").lower() == "off" or any(
        (root / "receipts" / "off").exists() for root in {home, main_home(home)}
    )


def erase_titles(store, subject, records):
    """Forgetting a memory also erases the start of its text that receipts keep for display."""
    path = str(getattr(store, "path", "") or "")
    if not records or not path or path == ":memory:":
        return
    try:
        place = Path(path).expanduser().resolve()
        if not (place.parent / "receipts").is_dir():
            return
        journal = Journal(path)
        try:
            with journal.transaction():
                journal._erase_titles(subject, records)
        finally:
            journal.db.close()
    except Exception as error:
        logging.getLogger(__name__).warning(
            "A forgotten memory's title could not be erased from local receipts (%s)", type(error).__name__)


class Journal:
    def __init__(self, store, *, workspace=None):
        path = getattr(store, "path", store)
        root = resolve_home() / "receipts"
        from atmem.store.postgres import PostgreSQLStore
        from atmem.store.sqlite import SQLiteStore

        self.pg = store.receipts_workspace_key if isinstance(store, PostgreSQLStore) else None
        ephemeral = str(path) == ":memory:"
        memory_uri = None
        if self.pg:
            self.secret = self.pg()
            directory = root / sha(self.secret).hex()[:24]
        elif ephemeral:
            if isinstance(store, SQLiteStore):
                self.secret, memory_uri = store.receipt_memory()
            else:
                self.secret = secrets.token_bytes(32)
            directory = root
        else:
            directory = sqlite_directory(Path(path).expanduser().resolve())
            self.key_path = directory / "receipts/workspace.key"
            self.secret = key_file(self.key_path)
        self.cipher = AESGCM(bytes.fromhex(policy_hash(self.secret, "atmem-local-title-key-v1")))
        self.workspace = workspace or sha(b"workspace" + self.secret).hex()[:32]
        seed = key_file(root / "gateway.key")
        self.key = Ed25519PrivateKey.from_private_bytes(seed)
        self.public = self.key.public_key().public_bytes_raw().hex()
        self.key_id = sha(bytes.fromhex(self.public)).hex()[:16]
        self.stream = self.workspace + "/" + self.key_id
        self.days = int(os.getenv("ATMEM_RECEIPTS_LOCAL_DAYS", "7"))
        if self.days <= 0:
            raise ValueError("ATMEM_RECEIPTS_LOCAL_DAYS must be positive")
        self.path = ":memory:" if ephemeral else str(directory / "receipts.db")
        if not ephemeral:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            dbpath = Path(self.path)
            if dbpath.is_symlink():
                raise ValueError("receipts database cannot be a symlink")
            fd = os.open(dbpath, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            protect_private_path(dbpath)
        self.connection_target = memory_uri or self.path
        self.db = sqlite3.connect(
            self.connection_target, uri=bool(memory_uri), isolation_level=None, timeout=2
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        # WAL negotiation needs exclusive access when two first-time issuers
        # arrive together. Subsequent appends use the ordinary SQLite writer lock.
        initialization = (
            nullcontext()
            if ephemeral
            else ProcessFileLock(Path(self.path).with_suffix(".init.lock"), blocking=True)
        )
        with initialization:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            self.db.execute(
                "INSERT OR IGNORE INTO streams(stream,prev) VALUES(?,?)", (self.stream, ZERO.hex())
            )
            self.db.execute("INSERT OR IGNORE INTO gateways VALUES(?,?)", (self.stream, self.public))
        with self.transaction():
            self.prune()

    @contextmanager
    def transaction(self, *, write=True):
        self.db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def prune(self):
        now = int(time.time() * 1000)
        cutoff = max(0, now - self.days * 86_400_000)
        expired = self.db.execute("DELETE FROM receipts WHERE t<?", (cutoff,))
        if expired.rowcount:
            self.db.execute(
                "DELETE FROM items WHERE NOT EXISTS "
                "(SELECT 1 FROM exposures e JOIN receipts r ON r.id=e.receipt WHERE e.commitment=items.commitment AND r.subject=items.subject)"
            )
        self.next_prune = now + 60_000

    def state(self):
        return self.db.execute("SELECT * FROM streams WHERE stream=?", (self.stream,)).fetchone()

    def enabled(self):
        return not switched_off()

    def title(self, row):
        data = row["title"]
        try:
            return self.cipher.decrypt(data[:12], data[12:], row["commitment"].encode()).decode()
        except InvalidTag:
            return "(title unavailable with current workspace key)"

    def _seal_title(self, item, commitment):
        nonce = secrets.token_bytes(12)
        return nonce + self.cipher.encrypt(nonce, item.title[:80].encode(), commitment.encode())

    def _erase_titles(self, subject, records):
        for rid in records:
            for row in self.db.execute(
                "SELECT commitment FROM items WHERE subject=? AND record=?", (subject, rid)
            ).fetchall():
                placeholder = Item(rid, b"", "(forgotten record)")
                self.db.execute(
                    "UPDATE items SET title=? WHERE subject=? AND commitment=?",
                    (self._seal_title(placeholder, row[0]), subject, row[0]),
                )

    def issue(self, *, subject, agent, session, request, tool, op, items, policy, forgotten=()):
        if not self.enabled():
            return
        now = int(time.time() * 1000)
        pairs = [(item, item.commitment(self.secret, subject)) for item in items]
        leaves = [commit for _, commit in pairs] if op == "read" else []
        packed = pack([{"commit": c} for c in leaves], policy_hash(self.secret, policy))
        with self.transaction():
            if now >= self.next_prune:
                self.prune()
            state = self.state()
            chain = ReceiptChain(self.workspace, self.key_id, self.key)
            chain.seq, chain.prev = state["seq"], state["prev"]
            now = max(now, state["stamp"])
            tree = JournalTree(self.db, self.stream, chain.seq)
            derived = None
            if op == "write":
                derived = [
                    row[0]
                    for row in self.db.execute(
                        """SELECT pack FROM receipts WHERE stream=? AND subject=? AND agent=?
                    AND session=? AND op='read' AND t>=? GROUP BY pack ORDER BY MAX(seq) DESC LIMIT 20""",
                        (self.stream, subject, agent, session, now - 1_800_000),
                    )
                ]
            for written in [c for _, c in pairs] if op == "write" else [None]:
                signed = chain.issue(
                    packed,
                    agent_id=agent,
                    session_id=session,
                    tool=tool,
                    request_id=f"{request}-{uuid.uuid4().hex}",
                    t_gateway=now,
                    op=op,
                    decision="deny" if op == "deny" else "allow",
                    written_commit=written,
                    derived_from=derived,
                )
                rid = entry(signed).hex()
                tree.append(bytes.fromhex(rid))
                self.db.execute(
                    "INSERT INTO receipts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        self.stream,
                        chain.seq,
                        now,
                        subject,
                        agent,
                        session,
                        op,
                        packed["pack_id"],
                        json.dumps(signed),
                        json.dumps(leaves),
                    ),
                )
                self.db.executemany(
                    "INSERT OR IGNORE INTO exposures VALUES(?,?)",
                    [(c, rid) for c in (leaves if written is None else [written])],
                )
                self.checkpoint(tree, now)
            self._erase_titles(subject, forgotten)
            self.db.executemany(
                "INSERT OR IGNORE INTO items VALUES(?,?,?,?,?)",
                [(c, subject, i.record, self._seal_title(i, c), i.kind) for i, c in pairs],
            )
            self.db.execute(
                "UPDATE streams SET seq=?,prev=?,stamp=? WHERE stream=?",
                (chain.seq, chain.prev, now, self.stream),
            )

    def checkpoint(self, tree=None, now=None, *, force=False):
        if tree is None:
            tree = JournalTree(self.db, self.stream, self.state()["seq"])
        last = self.db.execute(
            "SELECT size,head FROM heads WHERE stream=? ORDER BY size DESC LIMIT 1", (self.stream,)
        ).fetchone()
        now = max(int(time.time() * 1000) if now is None else now, self.state()["stamp"])
        if last:
            previous_head = json.loads(last["head"])
            now = max(now, previous_head["sth"]["t"])
            if last["size"] == len(tree):
                return previous_head
            if (
                not force
                and len(tree) % 100
                and len(tree) - last["size"] < 100
                and now - previous_head["sth"]["t"] < 60_000
            ):
                return
        sth = {"size": len(tree), "root": tree.root().hex(), "t": now, "gateway_key_id": self.key_id}
        head = {"sth": sth, "sig": sign(self.key, "sth", sth)}
        self.db.execute(
            "INSERT INTO heads(stream,size,head) VALUES(?,?,?)", (self.stream, len(tree), json.dumps(head))
        )
        return head
