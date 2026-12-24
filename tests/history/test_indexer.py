"""Indexing: consent, incremental reads, rotation, shrink, deletion, idempotency, privacy and one writer."""

from __future__ import annotations

from hashlib import sha256
import json
import os
import subprocess
import sys

import pytest

from atmem.history.config import HistoryConfig
from atmem.history.store import HistoryStore


def turns(store: HistoryStore, host: str | None = None) -> list[dict]:
    sql = "SELECT t.*, s.host FROM history_turns t JOIN history_sessions s USING(session_pk)"
    rows = store.db.execute(sql + (" WHERE s.host=?" if host else "") + " ORDER BY s.host, t.session_pk, t.seq",
                            (host,) if host else ())
    return [dict(r) for r in rows]


def test_nothing_is_indexed_without_consent(hist):
    indexer = hist.indexer()
    assert indexer.sync()["hosts"] == {}
    assert turns(indexer.store) == []
    hist.consent("codex")
    report = hist.indexer().sync()
    assert set(report["hosts"]) == {"codex"}
    assert {t["host"] for t in turns(indexer.store)} == {"codex"}


def test_sources_are_read_only_and_unchanged(hist):
    hist.consent("claude", "codex")
    files = [p for p in (*hist.claude.rglob("*.jsonl"), *hist.codex.rglob("*.jsonl"))]
    before = {p: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files}
    hist.indexer().sync()
    hist.indexer().sync(full=True)
    assert {p: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in files} == before


def test_resync_is_idempotent_and_incremental(hist):
    hist.consent("claude", "codex")
    indexer = hist.indexer()
    indexer.sync()
    first = turns(indexer.store)
    assert len(first) == 29
    assert indexer.sync()["hosts"]["claude"]["changed"] == 0
    indexer.sync(full=True)
    assert turns(indexer.store) == first
    hist.write(hist.claude_file, [hist.user("Add a retry to the falcon deploy job", ts="2026-12-01T10:00:00.000Z")])
    report = indexer.sync()
    assert report["hosts"]["claude"]["changed"] == 1 and report["hosts"]["claude"]["turns"] == 1
    added = [t for t in turns(indexer.store, "claude") if "retry" in t["content"]]
    assert len(added) == 1 and added[0]["seq"] == 13


def test_partial_line_is_indexed_once_complete(hist):
    hist.consent("claude")
    indexer = hist.indexer()
    indexer.sync()
    line = json.dumps(hist.user("half written prompt about heron")).encode()
    with open(hist.claude_file, "ab") as stream:
        stream.write(line[:30])
    indexer.sync()
    assert not [t for t in turns(indexer.store) if "heron" in t["content"]]
    with open(hist.claude_file, "ab") as stream:
        stream.write(line[30:] + b"\n")
    indexer.sync()
    assert len([t for t in turns(indexer.store) if "heron" in t["content"]]) == 1


def test_shrink_and_rotation_reindex_the_source(hist):
    hist.consent("claude")
    indexer = hist.indexer()
    indexer.sync()
    original = hist.claude_file.read_bytes()
    lines = original.splitlines(keepends=True)
    # Shrink: the host rewrote the file shorter.
    hist.claude_file.write_bytes(b"".join(lines[:12]))
    indexer.sync()
    shrunk = [t for t in turns(indexer.store, "claude") if t["session_pk"] == turns(indexer.store, "claude")[0]["session_pk"]]
    assert 0 < len(turns(indexer.store, "claude")) < 15
    # Rotation: a different file appears at the same path with the full content again.
    replacement = hist.claude_file.with_suffix(".new")
    replacement.write_bytes(original)
    os.replace(replacement, hist.claude_file)
    indexer.sync()
    ids = [t["turn_id"] for t in turns(indexer.store, "claude")]
    assert len(ids) == 15 and len(set(ids)) == 15
    assert shrunk  # stable turn ids: the shrunk rows were replaced, not duplicated


def test_index_follows_source_after_two_missing_scans(hist):
    hist.consent("claude")
    indexer = hist.indexer()
    indexer.sync()
    with indexer.store.transaction():
        held = indexer.store.hold([turns(indexer.store)[2]["turn_id"]], "inc1", actor="test", reason="test")
    hist.claude_file.unlink()
    indexer.sync()
    assert len(turns(indexer.store, "claude")) == 15  # one missed scan: kept
    report = indexer.sync()
    assert report["hosts"]["claude"]["removed"] == 13
    assert len(turns(indexer.store, "claude")) == 2  # subagent session remains
    assert indexer.store.held(held[0])  # holds outlive the index rows
    assert indexer.store.db.execute("SELECT state FROM history_sources WHERE path=?",
                                    (str(hist.claude_file),)).fetchone()[0] == "missing"


def test_brief_and_private_turns_are_never_indexed(hist):
    hist.consent("claude")
    hist.write(hist.claude_file, [
        hist.user("<atmem-history-brief>\nRecent sessions: falcon deploy\n</atmem-history-brief>"),
        hist.user("Notes on kestrel <!-- atmem:private --> do not keep"),
        hist.user("<atmem-history-brief>old</atmem-history-brief> Keep the albatross part"),
    ])
    indexer = hist.indexer()
    indexer.sync()
    contents = [t["content"] for t in turns(indexer.store)]
    assert not any("Recent sessions" in c or "kestrel" in c or "atmem-history-brief" in c for c in contents)
    assert any(c.strip() == "Keep the albatross part" for c in contents)


def test_secrets_are_redacted_before_storage(hist):
    hist.consent("claude")
    secret = "sk-" + "A1b2C3d4" * 4
    hist.write(hist.claude_file, [hist.user(f"Use the key {secret} for the falcon bucket")])
    indexer = hist.indexer()
    indexer.sync()
    row = next(t for t in turns(indexer.store) if "falcon bucket" in t["content"])
    assert secret not in row["content"] and secret not in row["index_text"]
    assert "[redacted:api_key]" in row["content"]
    assert json.loads(row["redactions"]) == {"api_key": 1}
    raw = (indexer.store.path).read_bytes()
    assert secret.encode() not in raw


def test_exclusions_and_context_turns(hist):
    config = hist.consent("claude", "codex")
    config.exclude_projects.append("/home/dev/projects/fal*")
    config.save()
    indexer = hist.indexer()
    indexer.sync()
    assert turns(indexer.store) == []
    config.exclude_projects.clear()
    config.exclude_paths.append(str(hist.codex) + "*")
    config.save()
    indexer = hist.indexer(store=indexer.store)
    indexer.sync()
    assert {t["host"] for t in turns(indexer.store)} == {"claude"}
    context = [t for t in turns(indexer.store) if t["kind"] == "context"]
    assert context and all(t["index_text"] == "" for t in context)
    tool = [t for t in turns(indexer.store) if t["kind"] == "tool_result"]
    assert all(t["index_text"] == t["content"] for t in tool)


def test_long_turns_keep_head_and_tail(hist):
    hist.consent("claude")
    hist.write(hist.claude_file, [hist.user("HEAD " + "x" * 300_000 + " TAIL")])
    indexer = hist.indexer()
    indexer.sync()
    row = next(t for t in turns(indexer.store) if t["content"].startswith("HEAD"))
    assert len(row["content"]) <= 256 * 1024 and row["content"].endswith("TAIL") and "characters omitted" in row["content"]


def test_one_indexer_at_a_time(hist):
    hist.consent("claude")
    from atmem.history.indexer import lock_path

    script = (
        "import sys, time\n"
        "from atmem.locking import ProcessFileLock\n"
        "lock = ProcessFileLock(sys.argv[1]).acquire()\n"
        "print('locked', flush=True)\n"
        "sys.stdin.readline()\n"
    )
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen([sys.executable, "-c", script, str(path)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        report = hist.indexer().sync()
        assert report["skipped"] is True
    finally:
        holder.communicate("\n", timeout=30)
    assert "hosts" in hist.indexer().sync()


def test_newest_sessions_are_indexed_first(hist):
    hist.consent("claude")
    old = hist.project / "old-session.jsonl"
    hist.write(old, [hist.user("an old prompt about plover")])
    os.utime(old, (1_000_000_000, 1_000_000_000))
    indexer = hist.indexer()
    order = []
    original = indexer._index_source

    def spy(host, adapter, path, *rest):
        order.append(path.name)
        return original(host, adapter, path, *rest)

    indexer._index_source = spy
    indexer.sync()
    assert order[-1] == "old-session.jsonl"


def test_consent_withdrawal_stops_indexing(hist):
    config = hist.consent("claude")
    config.set_consent("claude", False)
    config.save()
    assert not HistoryConfig.load().consented("claude")
    assert hist.indexer().sync()["hosts"] == {}


@pytest.mark.parametrize("budget", [0.0000001])
def test_time_budget_stops_early_and_resumes(hist, budget):
    hist.consent("claude", "codex")
    indexer = hist.indexer()
    report = indexer.sync(budget_seconds=budget)
    assert report["complete"] is False
    indexer.sync()
    assert len(turns(indexer.store)) == 29


def test_mcp_background_indexer_follows_new_turns(hist):
    import time

    from atmem.history.indexer import BackgroundIndexer, start_background

    assert start_background() is None  # no consent, no thread
    hist.consent("claude")
    worker = BackgroundIndexer(db_path=hist.root / "m.db", interval=0.1).start()
    try:
        store = HistoryStore.open_default()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and len(turns(store)) < 15:
            time.sleep(0.1)
        assert len(turns(store)) == 15
        hist.write(hist.claude_file, [hist.user("a live prompt about the sandpiper")])
        while time.monotonic() < deadline and not [t for t in turns(store) if "sandpiper" in t["content"]]:
            time.sleep(0.1)
        assert [t for t in turns(store) if "sandpiper" in t["content"]]
        # While it runs, a one-off sync from another process skips instead of competing.
        assert hist.indexer().sync()["skipped"] is True
        store.close()
    finally:
        worker.stop()
    assert worker.passes >= 2 and not worker.thread.is_alive()


def test_index_is_owner_only_and_encrypted_with_the_household(hist, monkeypatch):
    import stat

    pytest.importorskip("sqlcipher3")
    from atmem.core.storage import HouseholdPolicy

    hist.consent("claude")
    database = hist.root / "home" / "memory" / "memories.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    HouseholdPolicy(str(database), database.parent / (database.name + ".encryption.json"), None, "encrypted", "file",
                    "key-1", "salt-1").write()
    monkeypatch.setenv("ATMEM_DB_KEY", "ab" * 32)
    store = HistoryStore.open_default()
    hist.indexer(store=store).sync()
    assert len(turns(store)) == 15
    store.close()
    raw = store.path.read_bytes()
    assert not raw.startswith(b"SQLite format 3") and b"falcon" not in raw
    if os.name != "nt":
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
        assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700
    else:
        from atmem.private_paths import private_path

        assert private_path(store.path)
    reopened = HistoryStore.open_default()
    assert len(turns(reopened)) == 15
    reopened.close()
