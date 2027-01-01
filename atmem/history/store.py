"""The session-history index: one SQLite (or SQLCipher) file with full-text search."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterable, Iterator

from . import rank
from .schema import SCHEMA, SCHEMA_VERSION

MAX_CONTENT = 256 * 1024


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def session_pk(host: str, native: str) -> str:
    return "hs_" + sha256(f"{host}\0{native}".encode()).hexdigest()[:24]


def turn_id(host: str, native_session: str, native_id: str | None, seq: int) -> str:
    key = native_id if native_id else f"#seq{seq}"
    return "ht_" + sha256(f"{host}\0{native_session}\0{key}".encode()).hexdigest()[:24]


def cap_content(text: str, limit: int = MAX_CONTENT) -> str:
    if len(text) <= limit:
        return text
    keep = (limit - 64) // 2
    omitted = len(text) - 2 * keep
    return text[:keep] + f"\n[... {omitted} characters omitted ...]\n" + text[-keep:]


_PROJECT_CACHE: dict[str, str] = {}


def project_key(cwd: str | None) -> str | None:
    """The git root that contains ``cwd`` (when it still exists here), else ``cwd`` itself."""
    if not cwd:
        return None
    if cwd in _PROJECT_CACHE:
        return _PROJECT_CACHE[cwd]
    result = cwd
    try:
        cursor = Path(cwd)
        for candidate in (cursor, *cursor.parents):
            if (candidate / ".git").exists():
                result = str(candidate)
                break
    except (OSError, ValueError):
        pass
    if len(_PROJECT_CACHE) > 4096:
        _PROJECT_CACHE.clear()
    _PROJECT_CACHE[cwd] = result
    return result


def _plaintext_header(path: Path) -> bool:
    from atmem.core.storage import SQLITE_HEADER

    try:
        with path.open("rb") as handle:
            return handle.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False


def encrypt_plaintext_index(path: Path, key: str) -> bool:
    """Replace a plaintext history index with an encrypted copy (same rows).

    The index was created before its household was encrypted. SQLCipher's
    ``sqlcipher_export`` copies schema and rows into a keyed sibling file, the
    copy is checked, then it takes the original name in one atomic rename (the
    sibling lives in the same folder on every platform). Returns True when a
    plaintext file was converted.
    """
    from sqlcipher3 import dbapi2 as sqlcipher

    from atmem.locking import ProcessFileLock

    with ProcessFileLock(Path(f"{path}.encrypt.lock"), exclusive=True, blocking=True):
        if not _plaintext_header(path):
            return False
        candidate = path.with_name(f".{path.name}.atmem-encrypted")
        candidate.unlink(missing_ok=True)
        source = sqlcipher.connect(str(path), timeout=10)
        try:
            source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            counts = {name: source.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
                      for (name,) in source.execute(
                          "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            escaped = str(candidate).replace("'", "''")
            source.execute(f"ATTACH DATABASE '{escaped}' AS atmem_encrypted KEY \"x'{key}'\"")
            source.execute("SELECT sqlcipher_export('atmem_encrypted')")
            version = int(source.execute("PRAGMA main.user_version").fetchone()[0])
            source.execute(f"PRAGMA atmem_encrypted.user_version = {version}")
            source.commit()
            source.execute("DETACH DATABASE atmem_encrypted")
        finally:
            source.close()
        check = sqlcipher.connect(str(candidate))
        try:
            check.execute(f"PRAGMA key = \"x'{key}'\"")
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("encrypted history index failed its integrity check")
            for name, count in counts.items():
                if check.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] != count:
                    raise RuntimeError("encrypted history index differs from the plaintext index")
        finally:
            check.close()
        _private(candidate)
        for suffix in ("-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        os.replace(candidate, path)
        return True


def _connect(path: Path) -> Any:
    """Plain SQLite, or SQLCipher with the household key when the memory household is encrypted."""
    from atmem.core.storage import HouseholdPolicy
    from atmem.home.layout import resolve_home
    from atmem.memory import default_database_path

    home = path.expanduser().resolve(strict=False).parent.parent
    owner = None
    # A shared index belongs to its own Home even when the calling agent
    # also has an encrypted personal store with a different key.
    if home != resolve_home() and path.parent.name == "history":
        database = home / "memory" / "memories.db"
        if not database.exists() and (home / "memories.db").exists():
            database = home / "memories.db"
        policy = HouseholdPolicy.load(database)
        if policy.state == "encrypted":
            owner = home
    if owner is None:
        policy = HouseholdPolicy.load(default_database_path())
        if policy.state != "encrypted":
            if home.parent.parent.name == "agents":
                policy = HouseholdPolicy.load(home.parents[2] / "memory" / home.parent.name / "memories.db")
            else:
                policy, owner = HouseholdPolicy.load(home / "memory" / "memories.db"), home
    if policy.state == "encrypted":
        from sqlcipher3 import dbapi2 as sqlcipher

        from atmem.core.keys import resolve_database_key

        key = resolve_database_key(policy, owner)
        if _plaintext_header(path):
            # Indexed before the memory store was encrypted: encrypt it now
            # rather than keep session text in plaintext beside it.
            encrypt_plaintext_index(path, key)
        connection = sqlcipher.connect(str(path), timeout=10, isolation_level=None)
        connection.execute(f"PRAGMA key = \"x'{key}'\"")
        connection.row_factory = sqlcipher.Row
        return connection
    connection = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def _private(path: Path) -> None:
    from atmem.private_paths import protect_private_path

    try:
        protect_private_path(path)
    except (OSError, ValueError):
        if os.name != "nt":
            raise


class HistoryStore:
    """Thread-confined: each thread (MCP requests, the indexer) opens its own."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            created = not self.path.parent.exists()
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if created:
                _private(self.path.parent)
            if not self.path.exists():
                descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(descriptor)
                _private(self.path)
            self.db = _connect(self.path)
            self.db.execute("PRAGMA busy_timeout=10000")
            self._wal()
        else:
            self.db = sqlite3.connect(":memory:", isolation_level=None)
            self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR IGNORE INTO history_meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))

    def _wal(self) -> None:
        # Two processes opening a new index at once can both try to switch it to WAL; the loser
        # gets SQLITE_BUSY without the busy handler, so wait and look again.
        deadline = time.monotonic() + 15
        while True:
            try:
                if str(self.db.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                    self.db.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)

    @classmethod
    def open_default(cls, home: str | Path | None = None) -> "HistoryStore":
        from .config import history_dir

        return cls(history_dir(home) / "history.db")

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def index_whole_tool_output(self, seconds: float = 2.0) -> bool:
        """Make tool output saved by AtMem 2.9 and earlier searchable past its first 2 KB. True when done.

        Works through old rows in small steps and remembers where it stopped, so a large index never
        holds up a pass.
        """
        def meta(key: str) -> int | None:
            row = self.db.execute("SELECT value FROM history_meta WHERE key=?", (key,)).fetchone()
            return int(row[0]) if row else None

        last = meta("tool_index_last")
        if last is None:
            last = self.db.execute("SELECT coalesce(max(rowid),0) FROM history_turns").fetchone()[0]
            self.db.execute("INSERT OR IGNORE INTO history_meta VALUES('tool_index_last',?)", (str(last),))
        at, deadline = meta("tool_index_at") or 0, time.monotonic() + seconds
        while at < last:
            if time.monotonic() > deadline:
                return False
            upper = min(last, at + 2000)
            with self.transaction():
                self.db.execute("""UPDATE history_turns SET index_text=content WHERE rowid>? AND rowid<=?
                                   AND kind IN ('tool_call','tool_result') AND length(index_text)<length(content)""",
                                (at, upper))
                self.db.execute("INSERT OR REPLACE INTO history_meta VALUES('tool_index_at',?)", (str(upper),))
            at = upper
        return True

    # ---------------------------------------------------------------- sources
    def source(self, source_id: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT * FROM history_sources WHERE source_id=?", (source_id,)).fetchone()
        return dict(row) if row else None

    def sources(self, host: str | None = None) -> list[dict[str, Any]]:
        if host:
            rows = self.db.execute("SELECT * FROM history_sources WHERE host=?", (host,))
        else:
            rows = self.db.execute("SELECT * FROM history_sources")
        return [dict(row) for row in rows]

    def save_source(self, values: dict[str, Any]) -> None:
        columns = list(values)
        self.db.execute(
            f"INSERT INTO history_sources({','.join(columns)}) VALUES({','.join('?' * len(columns))}) "
            f"ON CONFLICT(source_id) DO UPDATE SET " + ",".join(f"{c}=excluded.{c}" for c in columns if c != "source_id"),
            [values[c] for c in columns])

    def delete_source_turns(self, source_id: str) -> int:
        sessions = [r[0] for r in self.db.execute(
            "SELECT DISTINCT session_pk FROM history_turns WHERE source_id=?", (source_id,))]
        removed = self.db.execute("DELETE FROM history_turns WHERE source_id=?", (source_id,)).rowcount
        self.refresh_sessions(sessions)
        return removed

    # --------------------------------------------------------------- sessions
    def save_session(self, host: str, native: str, *, title: str | None = None, cwd: str | None = None,
                     git_branch: str | None = None, started_at: str | None = None, parent: str | None = None,
                     agent_id: str | None = None, origin: str = "file") -> str:
        pk = session_pk(host, native)
        parent_pk = session_pk(host, parent) if parent else None
        self.db.execute(
            """INSERT INTO history_sessions(session_pk,host,native_id,parent_session_pk,agent_id,project_key,cwd,
                   git_branch,title,started_at,origin) VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(session_pk) DO UPDATE SET
                   parent_session_pk=coalesce(excluded.parent_session_pk, parent_session_pk),
                   agent_id=coalesce(excluded.agent_id, agent_id),
                   project_key=coalesce(excluded.project_key, project_key),
                   cwd=coalesce(excluded.cwd, cwd), git_branch=coalesce(excluded.git_branch, git_branch),
                   title=coalesce(excluded.title, title), started_at=coalesce(started_at, excluded.started_at)""",
            (pk, host, native, parent_pk, agent_id, project_key(cwd), cwd, git_branch, title, started_at, origin))
        return pk

    def session(self, pk: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT * FROM history_sessions WHERE session_pk=?", (pk,)).fetchone()
        return dict(row) if row else None

    def refresh_sessions(self, pks: Iterable[str]) -> None:
        for pk in set(pks):
            self.db.execute(
                """UPDATE history_sessions SET
                     turn_count=(SELECT COUNT(*) FROM history_turns WHERE session_pk=?),
                     ended_at=(SELECT MAX(ts) FROM history_turns WHERE session_pk=?),
                     started_at=coalesce(started_at, (SELECT MIN(ts) FROM history_turns WHERE session_pk=?))
                   WHERE session_pk=?""", (pk, pk, pk, pk))

    # ------------------------------------------------------------------ turns
    def existing_turns(self, ids: Iterable[str]) -> set[str]:
        ids = list(ids)
        found: set[str] = set()
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            found |= {r[0] for r in self.db.execute(
                f"SELECT turn_id FROM history_turns WHERE turn_id IN ({','.join('?' * len(chunk))})", chunk)}
        return found

    def save_turns(self, rows: list[dict[str, Any]]) -> None:
        columns = ["turn_id", "session_pk", "source_id", "seq", "ts", "role", "kind", "tool_name", "content",
                   "src_offset", "src_len", "index_text", "content_sha256", "redactions", "metadata"]
        self.db.executemany(
            f"INSERT INTO history_turns({','.join(columns)}) VALUES({','.join('?' * len(columns))}) "
            "ON CONFLICT(turn_id) DO UPDATE SET " + ",".join(f"{c}=excluded.{c}" for c in columns[1:]),
            [[row.get(c) for c in columns] for row in rows])

    def turn(self, tid: str) -> dict[str, Any] | None:
        row = self.db.execute(
            """SELECT t.*, s.host, s.native_id, s.project_key, s.title, s.cwd FROM history_turns t
               JOIN history_sessions s ON s.session_pk=t.session_pk WHERE t.turn_id=?""", (tid,)).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------- refs
    def ref_for(self, host: str, native: str, seq: int) -> str:
        short = native if len(native) <= 12 else native[:8]
        if short != native:
            count = self.db.execute(
                "SELECT COUNT(*) FROM history_sessions WHERE host=? AND substr(native_id,1,?)=?",
                (host, len(short), short)).fetchone()[0]
            if count > 1:
                short = native
        return f"{host}:{short}:{seq}"

    def resolve_ref(self, ref: str) -> dict[str, Any]:
        """A turn by ``host:session:seq`` (session may be a unique prefix) or by ``ht_`` id."""
        ref = (ref or "").strip()
        if ref.startswith("ht_"):
            found = self.turn(ref)
            if found is None:
                raise LookupError(f"no turn {ref}")
            return found
        parts = ref.split(":")
        if len(parts) < 3 or not parts[-1].lstrip("-").isdigit():
            raise ValueError("ref must look like host:session:seq (for example claude:1a2b3c4d:12) or ht_<id>")
        host, native, seq = parts[0], ":".join(parts[1:-1]), int(parts[-1])
        rows = self.db.execute("SELECT session_pk FROM history_sessions WHERE host=? AND native_id=?",
                               (host, native)).fetchall()
        if not rows:
            rows = self.db.execute(
                "SELECT session_pk FROM history_sessions WHERE host=? AND substr(native_id,1,?)=?",
                (host, len(native), native)).fetchall()
        if not rows:
            raise LookupError(f"no session {host}:{native}")
        if len(rows) > 1:
            raise LookupError(f"{host}:{native} matches {len(rows)} sessions; use more of the session id")
        if seq < 0:
            last = self.db.execute("SELECT MAX(seq) FROM history_turns WHERE session_pk=?", (rows[0][0],)).fetchone()[0]
            seq = (last or 0) + seq + 1
        row = self.db.execute("SELECT turn_id FROM history_turns WHERE session_pk=? AND seq>=? ORDER BY seq LIMIT 1",
                              (rows[0][0], seq)).fetchone()
        if row is None:
            raise LookupError(f"no turn {ref}")
        return self.turn(row[0])  # type: ignore[return-value]

    # ------------------------------------------------------------------ holds
    def held(self, tid: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT * FROM history_holds WHERE turn_id=?", (tid,))]

    def hold(self, turn_ids: Iterable[str], incident: str, *, actor: str, reason: str) -> list[str]:
        changed = []
        stamp = now_iso()
        for tid in dict.fromkeys(turn_ids):
            if self.db.execute("INSERT OR IGNORE INTO history_holds VALUES(?,?,?,?,?)",
                               (tid, incident, actor, reason, stamp)).rowcount:
                changed.append(tid)
        return changed

    def release(self, incident: str) -> list[str]:
        ids = [r[0] for r in self.db.execute("SELECT turn_id FROM history_holds WHERE incident=?", (incident,))]
        self.db.execute("DELETE FROM history_holds WHERE incident=?", (incident,))
        return ids

    # ------------------------------------------------------------------ facts
    def link_fact(self, tid: str, subject: str, record_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO history_facts VALUES(?,?,?,?)", (tid, subject, record_id, now_iso()))

    def facts_for(self, turn_ids: Iterable[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tid in dict.fromkeys(turn_ids):
            out += [dict(r) for r in self.db.execute("SELECT * FROM history_facts WHERE turn_id=?", (tid,))]
        return out

    def turns_for_record(self, subject: str, record_id: str) -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT turn_id FROM history_facts WHERE subject_id=? AND record_id=?", (subject, record_id))]

    # ----------------------------------------------------------------- search
    def _visible(self, hosts: list[str], projects: list[str] | None, project: str | None,
                 exclude_projects: Iterable[str], exclude_sessions: Iterable[str]) -> tuple[list[str], list[Any]] | None:
        """The conditions a turn must meet for this caller, or None when nothing can."""
        where = [f"s.host IN ({','.join('?' * len(hosts))})",
                 "NOT EXISTS (SELECT 1 FROM history_holds h WHERE h.turn_id=t.turn_id)"]
        params: list[Any] = list(hosts)
        if project:
            where.append("(s.project_key=? OR s.cwd=?)")
            params += [project, project]
        if projects is not None:
            if not projects:
                return None
            where.append("(" + " OR ".join("coalesce(s.project_key,'') GLOB ?" for _ in projects) + ")")
            params += list(projects)
        for pattern in exclude_projects:
            where.append("NOT (coalesce(s.project_key,'') GLOB ?)")
            params.append(pattern)
        for native in exclude_sessions:
            where.append("s.native_id<>?")
            params.append(native.split(":", 1)[-1])
        return where, params

    def search(self, query: str, *, hosts: list[str], projects: list[str] | None = None,
               project: str | None = None, kind: str | None = None, since: str | None = None,
               file: str | None = None, limit: int = 10, boost_project: str | None = None,
               exclude_projects: Iterable[str] = (), exclude_sessions: Iterable[str] = ()) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), rank.MAX_HITS))
        if not hosts:
            return []
        tokens = rank.query_tokens(query)
        visible = self._visible(hosts, projects, project, exclude_projects, exclude_sessions)
        if visible is None:
            return []
        where, params = visible
        if kind:
            where.append("t.kind=?")
            params.append(kind)
        if since:
            where.append("t.ts>=?")
            params.append(since)
        if file:
            where.append("instr(t.content, ?)>0")
            params.append(file)
        hits: dict[str, dict[str, Any]] = {}
        pool = min(400, limit * 20)
        for match in rank.fts_queries(query):
            sql = f"""SELECT t.turn_id, t.session_pk, t.seq, t.ts, t.role, t.kind, t.tool_name, t.content,
                             t.content_sha256, s.host, s.native_id, s.project_key, s.title, bm25(history_fts) AS bm
                      FROM history_fts JOIN history_turns t ON t.rowid=history_fts.rowid
                      JOIN history_sessions s ON s.session_pk=t.session_pk
                      WHERE history_fts MATCH ? AND {' AND '.join(where)}
                      ORDER BY bm LIMIT ?"""
            try:
                rows = self.db.execute(sql, [match, *params, pool]).fetchall()
            except sqlite3.OperationalError:
                continue
            for row in rows:
                if row["turn_id"] in hits:
                    continue
                hits[row["turn_id"]] = dict(row)
            if len(hits) >= pool:
                break
        # Word matches and turns close in meaning are two ranked lists; a turn high on either comes first.
        now = datetime.now(timezone.utc)
        words = sorted(hits, key=lambda tid: rank.score(hits[tid]["bm"], hits[tid]["kind"], hits[tid]["ts"],
                                                        hits[tid]["project_key"], boost_project, now), reverse=True)
        from . import meaning

        close = dict(meaning.closest(self, query, " AND ".join(where), params))
        for tid in close:
            if tid not in hits:
                hits[tid] = {**self.turn(tid), "bm": None}
        near = sorted(close, key=lambda tid: close[tid] * rank.near_weight(
            hits[tid]["kind"], hits[tid]["ts"], hits[tid]["project_key"], boost_project, now), reverse=True)
        scores = rank.combine(words, near)
        prepared = []
        for row in hits.values():
            prepared.append({
                "ref": self.ref_for(row["host"], row["native_id"], row["seq"]),
                "turn_id": row["turn_id"],
                "session_pk": row["session_pk"],
                "seq": row["seq"],
                "host": row["host"],
                "session": row["native_id"],
                "kind": row["kind"],
                "role": row["role"],
                "tool_name": row["tool_name"],
                "ts": row["ts"],
                "project": row["project_key"],
                "title": row["title"],
                "snippet": rank.snippet(row["content"], tokens, kind=row["kind"]),
                "content_sha256": row["content_sha256"],
                "provenance": rank.PROVENANCE,
                "found_by": [name for name, found in (("words", row["bm"] is not None), ("meaning", row["turn_id"] in close))
                             if found],
                "score": scores[row["turn_id"]],
            })
        return rank.merge_hits(prepared, limit, tokens)

    def standing_rules(self, doing: str, *, hosts: list[str], projects: list[str] | None = None,
                       project: str | None = None, exclude_projects: Iterable[str] = (),
                       exclude_sessions: Iterable[str] = ()) -> list[dict[str, Any]]:
        """Short things the user said about how work like ``doing`` should be done, oldest first.

        Rules are often spread over a few messages in a row, so the short ones around a match come too.
        """
        visible = self._visible(hosts, projects, project, exclude_projects, exclude_sessions) if hosts else None
        if visible is None or not doing.strip():
            return []
        where, params = visible
        where = [*where, "t.kind='prompt'", f"length(t.content)<={rank.RULE_CHARS}"]
        condition = " AND ".join(where)
        from . import meaning

        found = [tid for tid, _ in meaning.closest(self, doing, condition, params, limit=600)]
        if not found:
            match = rank.fts_queries(" ".join(w for w in rank.query_tokens(doing) if len(w) > 3))
            found = [row[0] for row in self.db.execute(
                f"""SELECT t.turn_id FROM history_fts JOIN history_turns t ON t.rowid=history_fts.rowid
                    JOIN history_sessions s ON s.session_pk=t.session_pk
                    WHERE history_fts MATCH ? AND {condition} ORDER BY bm25(history_fts) LIMIT 600""",
                [match[-1], *params])] if match else []
        chosen: dict[str, dict[str, Any]] = {}
        texts: set[str] = set()

        def take(turn: dict[str, Any] | None) -> bool:
            if turn is None or turn["turn_id"] in chosen:
                return False
            text = " ".join(rank.query_tokens(turn["content"]))
            if text in texts:
                return False
            texts.add(text)
            chosen[turn["turn_id"]] = turn
            return True

        rules = 0
        for tid in found:
            turn = self.turn(tid)
            if turn is None or not rank.is_rule(turn["content"]) or not take(turn):
                continue
            rules += 1
            around = self.db.execute(
                f"""SELECT t.turn_id FROM history_turns t JOIN history_sessions s ON s.session_pk=t.session_pk
                    WHERE {condition} AND s.host=? AND coalesce(s.project_key,'')=? AND t.ts BETWEEN ? AND ?
                    ORDER BY t.ts, t.seq LIMIT 6""",
                [*params, turn["host"], turn["project_key"] or "", *rank.around(turn["ts"])]) if turn["ts"] else []
            for row in around:
                take(self.turn(row[0]))
            if rules >= rank.RULES:
                break
        return [{"ref": self.ref_for(t["host"], t["native_id"], t["seq"]), "turn_id": t["turn_id"],
                 "session_pk": t["session_pk"], "ts": t["ts"], "text": " ".join(t["content"].split())}
                for t in sorted(chosen.values(), key=lambda t: (t["ts"] or "", t["seq"]))]

    def find_text(self, text: str, limit: int = 200) -> list[dict[str, Any]]:
        """Turns containing ``text``: an exact-phrase search first, then a plain substring scan."""
        needle = text.strip()
        if not needle:
            return []
        found: dict[str, dict[str, Any]] = {}
        phrase = '"' + " ".join(rank.query_tokens(needle)).replace('"', '""') + '"'
        try:
            for row in self.db.execute(
                    """SELECT t.turn_id FROM history_fts JOIN history_turns t ON t.rowid=history_fts.rowid
                       WHERE history_fts MATCH ? LIMIT ?""", (phrase, limit * 5)):
                turn = self.turn(row[0])
                if turn and needle.casefold() in turn["content"].casefold():
                    found[turn["turn_id"]] = turn
        except sqlite3.OperationalError:
            pass
        if len(found) < limit:
            for row in self.db.execute("SELECT turn_id FROM history_turns WHERE instr(lower(content), lower(?))>0 LIMIT ?",
                                       (needle, limit)):
                if row[0] not in found:
                    turn = self.turn(row[0])
                    if turn:
                        found[row[0]] = turn
        return list(found.values())[:limit]

    def session_turns(self, pk: str, low: int, high: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM history_turns WHERE session_pk=? AND seq BETWEEN ? AND ? ORDER BY seq", (pk, low, high))]

    def timeline(self, *, hosts: list[str], projects: list[str] | None = None, project: str | None = None,
                 exclude_projects: Iterable[str] = (), exclude_sessions: Iterable[str] = (),
                 turn_ids: list[str] | None = None, near: dict[str, Any] | None = None, before: int = 0, after: int = 0,
                 since: str | None = None, until: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Turns of any session in the order they were said: chosen ones, those around a turn, or a period.

        Around a turn and for a period, only what people and agents said is listed, without tool traffic.
        """
        visible = self._visible(hosts, projects, project, exclude_projects, exclude_sessions) if hosts else None
        if visible is None:
            return []
        where, params = visible
        said = "t.kind IN (" + ",".join(f"'{kind}'" for kind in sorted(rank.SAID)) + ")"
        columns = ("t.*, s.host, s.native_id, s.project_key, s.title FROM history_turns t "
                   "JOIN history_sessions s ON s.session_pk=t.session_pk")

        def rows(extra: list[str], values: list[Any], order: str, count: int) -> list[dict[str, Any]]:
            return [dict(row) for row in self.db.execute(
                f"SELECT {columns} WHERE {' AND '.join([*where, *extra])} ORDER BY {order} LIMIT ?",
                [*params, *values, count])]

        forward, back = "t.ts, t.session_pk, t.seq", "t.ts DESC, t.session_pk DESC, t.seq DESC"
        if turn_ids is not None:
            return rows([f"t.turn_id IN ({','.join('?' * len(turn_ids))})"], list(turn_ids), forward, len(turn_ids)) \
                if turn_ids else []
        if near is not None:
            at = [near["ts"], near["session_pk"], near["seq"]]
            place = "(t.ts, t.session_pk, t.seq)"
            earlier = rows([said, f"{place}<(?,?,?)"], at, back, before) if before else []
            later = rows([said, f"{place}>(?,?,?)"], at, forward, after) if after else []
            return [*reversed(earlier), *rows(["t.turn_id=?"], [near["turn_id"]], forward, 1), *later]
        extra, values = [said], []
        for bound, sign in ((since, ">="), (until, "<")):
            if bound:
                extra.append(f"t.ts{sign}?")
                values.append(bound)
        return rows(extra, values, forward, limit)

    def list_sessions(self, *, hosts: list[str], projects: list[str] | None = None, project: str | None = None,
                      since: str | None = None, limit: int = 20, exclude_projects: Iterable[str] = ()) -> list[dict[str, Any]]:
        if not hosts:
            return []
        where = [f"host IN ({','.join('?' * len(hosts))})", "turn_count>0"]
        params: list[Any] = list(hosts)
        if project:
            where.append("(project_key=? OR cwd=?)")
            params += [project, project]
        if projects is not None:
            if not projects:
                return []
            where.append("(" + " OR ".join("coalesce(project_key,'') GLOB ?" for _ in projects) + ")")
            params += list(projects)
        for pattern in exclude_projects:
            where.append("NOT (coalesce(project_key,'') GLOB ?)")
            params.append(pattern)
        if since:
            where.append("coalesce(ended_at, started_at)>=?")
            params.append(since)
        rows = self.db.execute(
            f"SELECT * FROM history_sessions WHERE {' AND '.join(where)} "
            "ORDER BY coalesce(ended_at, started_at) DESC LIMIT ?", [*params, max(1, min(int(limit), 100))])
        return [dict(r) for r in rows]

    # ------------------------------------------------------------- forgetting
    def forget(self, *, host: str | None = None, session: str | None = None, everything: bool = False) -> dict[str, int]:
        """Remove index rows only. Source files, holds, receipts and extracted facts stay."""
        if not (host or session or everything):
            raise ValueError("choose --host, --session or --all")
        with self.transaction():
            if everything:
                pks = [r[0] for r in self.db.execute("SELECT session_pk FROM history_sessions")]
            elif session:
                h, _, native = session.partition(":") if ":" in session else (host or "", "", session)
                pks = [r[0] for r in self.db.execute(
                    "SELECT session_pk FROM history_sessions WHERE (?='' OR host=?) AND (native_id=? OR substr(native_id,1,?)=?)",
                    (h, h, native, len(native), native))]
            else:
                pks = [r[0] for r in self.db.execute("SELECT session_pk FROM history_sessions WHERE host=?", (host,))]
            turns = 0
            for pk in pks:
                turns += self.db.execute("DELETE FROM history_turns WHERE session_pk=?", (pk,)).rowcount
                self.db.execute("DELETE FROM history_sessions WHERE session_pk=?", (pk,))
            if everything or (host and not session):
                params = () if everything else (host,)
                sql = "UPDATE history_sources SET state='excluded', offset=0, parse_state='{}'"
                self.db.execute(sql + ("" if everything else " WHERE host=?"), params)
            return {"sessions": len(pks), "turns": turns}

    # ----------------------------------------------------------------- status
    def has_app_sessions(self) -> bool:
        """Whether an app added its own conversations, which need no session files."""
        return bool(self.db.execute("SELECT EXISTS (SELECT 1 FROM history_sessions WHERE origin='api')").fetchone()[0])

    def status(self) -> dict[str, Any]:
        hosts: dict[str, Any] = {}
        for row in self.db.execute(
                "SELECT host, COUNT(*) AS sessions, SUM(turn_count) AS turns, MAX(ended_at) AS last FROM history_sessions GROUP BY host"):
            hosts[row["host"]] = {"sessions": row["sessions"], "turns": row["turns"] or 0, "last_turn": row["last"]}
        for row in self.db.execute(
                "SELECT host, COUNT(*) AS files, SUM(state='missing') AS missing FROM history_sources GROUP BY host"):
            hosts.setdefault(row["host"], {"sessions": 0, "turns": 0, "last_turn": None})
            hosts[row["host"]].update(files=row["files"], missing_files=row["missing"] or 0)
        unknown: dict[str, int] = {}
        for row in self.db.execute("SELECT unknown_types FROM history_sources"):
            for key, value in json.loads(row[0] or "{}").items():
                unknown[key] = unknown.get(key, 0) + int(value)
        held = self.db.execute("SELECT COUNT(DISTINCT turn_id) FROM history_holds").fetchone()[0]
        facts = self.db.execute("SELECT COUNT(*) FROM history_facts").fetchone()[0]
        from . import meaning

        return {"hosts": hosts, "meaning": meaning.progress(self), "held_turns": held, "linked_facts": facts, "unknown_record_types": unknown,
                "path": str(self.path)}
