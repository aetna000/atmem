from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

import pytest

from atmem.history.adapters import cursor as cursor_module
from atmem.history.adapters.cursor import CursorAdapter

ROWS = Path(__file__).parent / "fixtures" / "cursor" / "state_vscdb_rows.json"


def _value(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value)


def build_db(directory: Path) -> Path:
    """A stand-in for Cursor's own database, written the way Cursor writes it."""

    rows = json.loads(ROWS.read_text(encoding="utf-8"))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "state.vscdb"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    connection.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    connection.executemany("INSERT INTO ItemTable VALUES (?, ?)", rows["ItemTable"].items())
    connection.executemany(
        "INSERT INTO cursorDiskKV VALUES (?, ?)", [(k, _value(v)) for k, v in rows["cursorDiskKV"].items()]
    )
    connection.commit()
    connection.close()
    return path


def put(path: Path, key: str, value) -> None:
    """Simulate Cursor updating a row (the adapter itself never writes)."""

    connection = sqlite3.connect(path)
    connection.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (key, _value(value)))
    connection.commit()
    connection.close()


def get(path: Path, key: str):
    connection = sqlite3.connect(path)
    try:
        return json.loads(connection.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (key,)).fetchone()[0])
    finally:
        connection.close()


@pytest.fixture
def db(tmp_path):
    return build_db(tmp_path / "Cursor" / "User" / "globalStorage")


def fast() -> CursorAdapter:
    return CursorAdapter(retries=1, retry_delay=0.01, busy_timeout=0.05)


def table(turns, session):
    return [(t.seq, t.native_id, t.role, t.kind, t.tool_name) for t in turns if t.native_session == session]


def test_maps_composers_and_bubbles(db):
    state: dict = {}
    sessions, turns, offset = fast().parse(db, 0, state)
    assert offset == 0

    info = {s.native_session: s for s in sessions}
    assert set(info) == {"comp-a", "comp-b", "comp-c"}
    assert info["comp-a"].title == "Fix the demo build"
    assert info["comp-a"].started_at == "2026-01-02T03:00:00Z"
    assert info["comp-a"].cwd == "/work/demo-project"
    assert info["comp-a"].parent_native_session is None
    assert info["comp-c"].parent_native_session == "comp-a"
    assert info["comp-b"].title is None
    assert all(s.host == "cursor" and s.git_branch is None for s in sessions)

    assert table(turns, "comp-a") == [
        (0, "u1", "user", "prompt", None),
        (1, "a1", "assistant", "answer", None),
        (2, "a2:call", "assistant", "tool_call", "run_terminal_cmd"),
        (3, "a2:result", "tool", "tool_result", "run_terminal_cmd"),
        (4, "a4", "assistant", "answer", None),
        (5, "a4:call", "assistant", "tool_call", "edit_file"),
        (6, "a4:result", "tool", "tool_result", "edit_file"),
        (7, "u2", "user", "prompt", None),
        (8, "summary:a4", "system", "summary", None),
    ]
    assert table(turns, "comp-b") == [(0, "b-u1", "user", "prompt", None), (1, "b-a1", "assistant", "answer", None)]
    assert table(turns, "comp-c") == [(0, "c-u1", "user", "prompt", None)]

    turn = {(t.native_session, t.native_id): t for t in turns}
    assert turn["comp-a", "u1"].content == "Please fix the demo build."
    assert turn["comp-a", "u1"].ts == "2026-01-02T03:00:01Z"
    assert turn["comp-a", "a1"].ts is None  # performance.now() clock, not wall time
    assert "Consider" not in turn["comp-a", "a1"].content  # thinking skipped
    assert turn["comp-a", "a2:call"].content == 'run_terminal_cmd {"command":"make test","is_background":false}'
    assert turn["comp-a", "a2:result"].content == '{"exitCode":0,"output":"2 passed"}'
    assert turn["comp-a", "a4"].ts == "2026-01-02T03:05:00Z"
    assert turn["comp-a", "a4:result"].content == "[error] error: File is read-only"
    assert turn["comp-a", "u2"].content == "Thanks, ship it.\nSecond line."
    assert turn["comp-a", "summary:a4"].content.startswith("The user asked")
    assert turn["comp-b", "b-u1"].ts == "2025-05-23T11:33:21Z"
    assert not any(t.native_id == "orphan" for t in turns)

    assert state["unknown_types"] == {"bubble:type=3": 1, "composerData:nonjson": 1}
    assert state["missing_bubbles"] == 1


def test_reparse_is_idempotent(db):
    adapter = fast()
    state: dict = {}
    adapter.parse(db, 0, state)
    assert adapter.parse(db, 0, state) == ([], [], 0)
    assert json.loads(json.dumps(state)) == state


def test_changes_are_tracked_by_state(db):
    adapter = fast()
    state: dict = {}
    adapter.parse(db, 0, state)

    bubble = get(db, "bubbleId:comp-a:a1")
    bubble["text"] = "I will run the tests first, then fix."
    put(db, "bubbleId:comp-a:a1", bubble)
    put(db, "bubbleId:comp-a:u3", {"_v": 3, "type": 1, "bubbleId": "u3", "text": "One more thing."})
    composer = get(db, "composerData:comp-a")
    composer["fullConversationHeadersOnly"].append({"bubbleId": "u3", "type": 1})
    composer["lastUpdatedAt"] += 1000
    put(db, "composerData:comp-a", composer)

    sessions, turns, _ = adapter.parse(db, 0, state)
    assert sessions == []  # title/cwd/parent unchanged
    assert [(t.native_session, t.seq, t.native_id, t.content) for t in turns] == [
        ("comp-a", 1, "a1", "I will run the tests first, then fix."),
        ("comp-a", 9, "u3", "One more thing."),
    ]

    composer["name"] = "Fix and ship the demo build"
    composer["lastUpdatedAt"] += 1000
    put(db, "composerData:comp-a", composer)
    sessions, turns, _ = adapter.parse(db, 0, state)
    assert [s.title for s in sessions] == ["Fix and ship the demo build"] and turns == []


def test_composer_being_generated_is_read_again(db):
    adapter = fast()
    composer = get(db, "composerData:comp-c")
    composer["status"] = "generating"
    composer["generatingBubbleIds"] = ["c-a1"]
    put(db, "composerData:comp-c", composer)
    state: dict = {}
    adapter.parse(db, 0, state)
    assert state["composers"]["comp-c"]["sig"] is None
    # streaming text lands in the bubble without the composer row changing
    put(db, "bubbleId:comp-c:c-a1", {"_v": 3, "type": 2, "bubbleId": "c-a1", "text": "Listing"})
    composer["fullConversationHeadersOnly"].append({"bubbleId": "c-a1", "type": 2})
    put(db, "composerData:comp-c", composer)
    _, turns, _ = adapter.parse(db, 0, state)
    assert [(t.seq, t.content) for t in turns] == [(1, "Listing")]
    put(db, "bubbleId:comp-c:c-a1", {"_v": 3, "type": 2, "bubbleId": "c-a1", "text": "Listing the tests: 2 found."})
    _, turns, _ = adapter.parse(db, 0, state)
    assert [(t.seq, t.content) for t in turns] == [(1, "Listing the tests: 2 found.")]
    _, turns, _ = adapter.parse(db, 0, state)
    assert turns == []


def test_tool_call_still_loading_is_read_again(db):
    adapter = fast()
    running = {
        "_v": 3,
        "type": 2,
        "bubbleId": "c-a2",
        "createdAt": "2026-01-02T03:06:00.000Z",
        "toolFormerData": {
            "tool": 15,
            "toolCallId": "tc-9",
            "status": "loading",
            "name": "run_terminal_cmd",
            "rawArgs": json.dumps({"command": "make lint"}),
        },
    }
    put(db, "bubbleId:comp-c:c-a2", running)
    composer = get(db, "composerData:comp-c")
    composer["fullConversationHeadersOnly"].append({"bubbleId": "c-a2", "type": 2})
    put(db, "composerData:comp-c", composer)
    state: dict = {}
    _, turns, _ = adapter.parse(db, 0, state)
    assert [t.native_id for t in turns if t.native_session == "comp-c"] == ["c-u1", "c-a2:call"]
    assert state["composers"]["comp-c"]["sig"] is None
    running["toolFormerData"].update(status="completed", result=json.dumps({"output": "clean"}))
    put(db, "bubbleId:comp-c:c-a2", running)
    _, turns, _ = adapter.parse(db, 0, state)
    assert [(t.seq, t.native_id, t.content, t.ts) for t in turns] == [
        (2, "c-a2:result", '{"output":"clean"}', "2026-01-02T03:06:00Z")
    ]
    assert state["composers"]["comp-c"]["sig"] is not None


def test_locked_database_is_skipped_then_read(db):
    writer = sqlite3.connect(db, isolation_level=None, timeout=0)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        state: dict = {}
        assert fast().parse(db, 0, state) == ([], [], 0)
        assert state["locked_skips"] == 1
        assert "composers" not in state  # nothing half-recorded
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    sessions, turns, _ = fast().parse(db, 0, state)
    assert len(sessions) == 3 and len(turns) == 12


def test_unreadable_file_is_not_fatal(tmp_path):
    bogus = tmp_path / "state.vscdb"
    bogus.write_bytes(b"this is not a sqlite database" * 100)
    state: dict = {}
    assert fast().parse(bogus, 0, state) == ([], [], 0)
    assert state["read_errors"] == 1
    assert fast().parse(tmp_path / "missing.vscdb", 0, state) == ([], [], 0)


def test_database_is_opened_read_only(db):
    def fingerprint():
        stat = db.stat()
        return hashlib.sha256(db.read_bytes()).hexdigest(), stat.st_mtime_ns, stat.st_size

    before = fingerprint()
    listing = sorted(p.name for p in db.parent.iterdir())
    state: dict = {}
    fast().parse(db, 0, state)
    fast().parse(db, 0, state)
    assert fingerprint() == before
    assert sorted(p.name for p in db.parent.iterdir()) == listing  # no -journal/-wal/-shm left behind

    # The connection the adapter opens cannot write even if asked to.
    connection = CursorAdapter()._connect(db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("INSERT INTO cursorDiskKV VALUES ('x', 'y')")
    finally:
        connection.close()


def test_roots_per_os(monkeypatch, tmp_path):
    home = tmp_path / "home"
    monkeypatch.setattr(cursor_module, "user_home", lambda: home)

    monkeypatch.setattr(cursor_module, "_platform", lambda: "darwin")
    assert CursorAdapter().roots() == [home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage"]

    monkeypatch.setattr(cursor_module, "_platform", lambda: "linux")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert CursorAdapter().roots() == [home / ".config" / "Cursor" / "User" / "globalStorage"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert CursorAdapter().roots() == [tmp_path / "xdg" / "Cursor" / "User" / "globalStorage"]

    monkeypatch.setattr(cursor_module, "_platform", lambda: "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert CursorAdapter().roots() == [tmp_path / "Roaming" / "Cursor" / "User" / "globalStorage"]
    monkeypatch.delenv("APPDATA")
    assert CursorAdapter().roots() == [home / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage"]


def test_windows_discovery_with_appdata(monkeypatch, tmp_path):
    roaming = tmp_path / "AppData" / "Roaming"
    db = build_db(roaming / "Cursor" / "User" / "globalStorage")
    monkeypatch.setattr(cursor_module, "_platform", lambda: "win32")
    monkeypatch.setenv("APPDATA", str(roaming))
    assert list(CursorAdapter().discover()) == [db]
    monkeypatch.setenv("APPDATA", str(tmp_path / "elsewhere"))
    assert list(CursorAdapter().discover()) == []


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="real Windows layout")
def test_real_windows_default_root_uses_appdata():
    expected = Path(os.environ["APPDATA"]) / "Cursor" / "User" / "globalStorage"
    assert CursorAdapter().roots() == [expected]


def test_path_with_spaces_and_unicode(tmp_path):
    db = build_db(tmp_path / "Application Support" / "Cürsor dir")
    sessions, turns, _ = fast().parse(db, 0, {})
    assert len(sessions) == 3 and len(turns) == 12
