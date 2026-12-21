from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3

import pytest

from atmem.history.adapters import load_adapter
from atmem.history.adapters._jsonl import os_path
from atmem.history.adapters.antigravity import AntigravityAdapter, prompt_text, result_text, uri_path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "antigravity" / "1.5"
CLI_SESSION = "1a2b3c4d-0000-4000-8000-00000000000a"
TRUNCATED_ONLY = "2b3c4d5e-0000-4000-8000-00000000000b"
APP_PARENT = "3c4d5e6f-0000-4000-8000-00000000000c"
APP_CHILD = "4d5e6f70-0000-4000-8000-00000000000d"


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "nobody"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nobody"))


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "home"
    shutil.copytree(FIXTURES, root)
    return root


def logs(home: Path, session: str, product: str = "antigravity-cli") -> Path:
    return home / ".gemini" / product / "brain" / session / ".system_generated" / "logs"


def make_summaries_db(product: Path, rows: list[tuple]) -> Path:
    """The ``conversation_summaries`` table Antigravity keeps (only the columns the adapter reads matter)."""
    path = product / "conversation_summaries.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, "
               "step_count INTEGER, last_modified_time datetime, workspace_uris TEXT, status TEXT, "
               "parent_conversation_id TEXT, app_data_dir TEXT, raw_summary BLOB)")
    db.executemany("INSERT INTO conversation_summaries (conversation_id, title, workspace_uris, "
                   "parent_conversation_id, app_data_dir) VALUES (?, ?, ?, ?, ?)", rows)
    db.commit()
    db.close()
    return path


def fingerprint(path: Path):
    stat = os.stat(os_path(path))
    with open(os_path(path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest(), stat.st_mtime_ns, stat.st_size


def append(path: Path, rows: list[dict], tail: bytes = b"") -> None:
    with open(path, "ab") as stream:
        for row in rows:
            stream.write(json.dumps(row).encode() + b"\n")
        stream.write(tail)


def test_maps_every_record_type(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    state: dict = {}
    sessions, turns, offset = AntigravityAdapter(home).parse(path, 0, state)

    assert offset == path.stat().st_size
    assert state.get("unknown_types", {}) == {}
    assert len(sessions) == 1
    info = sessions[0]
    assert (info.host, info.native_session, info.title, info.cwd, info.git_branch, info.started_at,
            info.parent_native_session) == (
        "antigravity", CLI_SESSION, "Fix heron arm64 build error H7302", "/home/dev/projects/heron", None,
        "2026-12-03T11:00:00Z", None)

    got = [(t.seq, t.native_id, t.role, t.kind, t.tool_name) for t in turns]
    assert got == [
        (0, "step:0", "user", "prompt", None),
        (1, "step:1#call0", "assistant", "tool_call", "run_command"),
        (2, "step:1#call1", "assistant", "tool_call", "read_file"),
        (3, "step:2", "tool", "tool_result", "run_command"),
        (4, "step:3", "tool", "tool_result", "read_file"),
        (5, "step:4", "system", "context", None),
        (6, "step:5#answer", "assistant", "answer", None),
        (7, "step:6", "system", "compaction", None),
        (8, "step:7", "user", "prompt", None),
        (9, "step:8", "system", "context", None),
        (10, "step:9#answer", "assistant", "answer", None),
        (11, "step:9#call0", "assistant", "tool_call", "write_file"),
        (12, "step:9#call1", "assistant", "tool_call", "run_command"),
        (13, "step:10", "tool", "tool_result", "write_file"),
        (14, "step:11", "tool", "tool_result", "run_command"),
    ]
    assert all(t.host == "antigravity" and t.native_session == CLI_SESSION for t in turns)
    by_id = {t.native_id: t for t in turns}
    assert by_id["step:0"].content == "Why does the heron build fail with error H7302 on arm64?"
    assert by_id["step:0"].ts == "2026-12-03T11:00:00Z"
    assert by_id["step:1#call0"].content.startswith("run_command ") and "cmake --build build-arm64" in \
        by_id["step:1#call0"].content
    assert by_id["step:2"].content == "Command output:\nerror H7302: NEON intrinsics missing for arm64"
    assert by_id["step:3"].content == "error: file not found: CMakeLists.txt"
    assert by_id["step:5#answer"].content.startswith("H7302 means the NEON intrinsics")
    assert by_id["step:6"].content.startswith("# Resuming from a compaction")
    assert by_id["step:11"].content.startswith("Task Description: Run tests")
    text = " ".join(t.content for t in turns)
    for hidden in ("private reasoning", "hidden chain of thought", "ADDITIONAL_METADATA", "The current local time",
                   "USER_REQUEST", "Created At", "Completed At"):
        assert hidden not in text
    for turn in turns:
        assert turn.src_offset is not None and turn.src_len and turn.src_len > 0


def test_src_offsets_point_at_the_record_line(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    raw = path.read_bytes()
    _, turns, _ = AntigravityAdapter(home).parse(path, 0, {})
    for turn in turns:
        row = json.loads(raw[turn.src_offset: turn.src_offset + turn.src_len])
        assert f"step:{row['step_index']}" == turn.native_id.split("#")[0]


def test_checkpoint_from_browser_subagent_is_a_summary(home):
    path = logs(home, APP_CHILD, "antigravity") / "transcript_full.jsonl"
    sessions, turns, _ = AntigravityAdapter(home).parse(path, 0, {})
    assert [t.kind for t in turns] == ["prompt", "tool_call", "tool_result", "summary"]
    assert turns[2].tool_name == "webview_browser" and turns[2].content.startswith("URL: http://localhost:8080")
    assert sessions[0].parent_native_session == APP_PARENT
    assert sessions[0].cwd == "/home/dev/projects/falcon"


def test_discover_prefers_full_transcript(home):
    found = list(AntigravityAdapter(home).discover())
    names = {p.parent.parent.parent.name: p.name for p in found}
    assert names == {CLI_SESSION: "transcript_full.jsonl", TRUNCATED_ONLY: "transcript.jsonl",
                     APP_PARENT: "transcript_full.jsonl", APP_CHILD: "transcript_full.jsonl"}
    assert len(found) == 4  # chunks/ and media/ are never sources


def test_truncated_transcript_keeps_turn_ids(home):
    adapter = AntigravityAdapter(home)
    folder = logs(home, CLI_SESSION)
    _, full, _ = adapter.parse(folder / "transcript_full.jsonl", 0, {})
    _, short, _ = adapter.parse(folder / "transcript.jsonl", 0, {})
    assert [(t.native_id, t.kind) for t in short] == [(t.native_id, t.kind) for t in full]
    (folder / "transcript_full.jsonl").unlink()
    assert {p.name for p in adapter.discover() if p.parent == folder} == {"transcript.jsonl"}


def test_unknown_types_counted_not_fatal(home):
    path = logs(home, TRUNCATED_ONLY) / "transcript.jsonl"
    append(path, [{"type": "BROWSER_STEP", "step_index": 2, "content": "x"},
                  {"type": "BROWSER_STEP", "step_index": 3, "content": "y"},
                  {"type": "PLANNER_RESPONSE", "step_index": 4, "created_at": "2026-12-03T11:25:00Z",
                   "content": "still parsed after unknown types", "tool_calls": ["bad"]}],
           b"not json\n[1, 2]\n")
    state: dict = {}
    _, turns, offset = AntigravityAdapter(home).parse(path, 0, state)
    assert state["unknown_types"] == {"BROWSER_STEP": 2, "<unparsed>": 1, "<not-object>": 1,
                                      "PLANNER_RESPONSE:tool_call:<not-object>": 1}
    assert turns[-1].content == "still parsed after unknown types"
    assert offset == path.stat().st_size


def test_partial_last_line_waits_for_newline(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    adapter = AntigravityAdapter(home)
    state: dict = {}
    _, first, offset = adapter.parse(path, 0, state)
    row = {"type": "USER_INPUT", "step_index": 12, "created_at": "2026-12-03T11:09:00Z", "source": "USER_EXPLICIT",
           "status": "DONE", "content": "<USER_REQUEST>\nlate\n</USER_REQUEST>"}
    line = json.dumps(row).encode()
    append(path, [], line[:20])
    sessions, turns, again = adapter.parse(path, offset, state)
    assert (sessions, turns, again) == ([], [], offset)
    append(path, [], line[20:] + b"\n")
    _, turns, final = adapter.parse(path, again, state)
    assert [(t.content, t.seq, t.native_id) for t in turns] == [("late", len(first), "step:12")]
    assert final == path.stat().st_size


def test_incremental_offset_matches_full_parse(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    adapter = AntigravityAdapter(home)
    _, full, _ = adapter.parse(path, 0, {})
    raw = path.read_bytes()
    # Cut between a tool call and its result so the pending tool name must survive the pass.
    marker = raw.index(b'"step_index":3,')
    cut = raw.rindex(b"\n", 0, marker) + 1
    path.write_bytes(raw[:cut])
    state: dict = {}
    sessions, head, offset = adapter.parse(path, 0, state)
    assert offset == cut and len(sessions) == 1
    state = json.loads(json.dumps(state))  # the pipeline stores state as JSON between passes
    path.write_bytes(raw)
    more_sessions, tail, end = adapter.parse(path, offset, state)
    assert end == len(raw) and more_sessions == []

    def strip(turns):
        return [(t.seq, t.native_id, t.kind, t.content, t.tool_name, t.src_offset) for t in turns]

    assert strip(head + tail) == strip(full)
    assert tail[0].tool_name == "read_file"


def test_reparse_is_idempotent(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    adapter = AntigravityAdapter(home)
    assert adapter.parse(path, 0, {}) == adapter.parse(path, 0, {})


def test_crlf_lines_parse_the_same(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    _, lf, _ = AntigravityAdapter(home).parse(path, 0, {})
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    _, crlf, offset = AntigravityAdapter(home).parse(path, 0, {})
    assert [(t.kind, t.content) for t in crlf] == [(t.kind, t.content) for t in lf]
    assert offset == path.stat().st_size


def test_cwd_and_title_from_summaries_db(home):
    product = home / ".gemini" / "antigravity"
    make_summaries_db(product, [
        (APP_PARENT, "Check the kestrel chart", json.dumps(["file:///home/dev/projects/falcon"]), "", "antigravity"),
        (APP_CHILD, "", json.dumps(["file:///home/dev/projects/falcon"]), APP_PARENT, "antigravity"),
    ])
    adapter = AntigravityAdapter(home)
    sessions, _, _ = adapter.parse(logs(home, APP_PARENT, "antigravity") / "transcript_full.jsonl", 0, {})
    assert (sessions[0].title, sessions[0].cwd, sessions[0].parent_native_session) == (
        "Check the kestrel chart", "/home/dev/projects/falcon", None)
    child, _, _ = adapter.parse(logs(home, APP_CHILD, "antigravity") / "transcript_full.jsonl", 0, {})
    assert child[0].parent_native_session == APP_PARENT and child[0].title is None


def test_summaries_db_wins_over_cache_files(home):
    product = home / ".gemini" / "antigravity-cli"
    make_summaries_db(product, [(CLI_SESSION, "Renamed in the app", json.dumps(["file:///srv/heron%20v2"]), "", "")])
    sessions, _, _ = AntigravityAdapter(home).parse(logs(home, CLI_SESSION) / "transcript_full.jsonl", 0, {})
    assert (sessions[0].title, sessions[0].cwd) == ("Renamed in the app", "/srv/heron v2")


def test_cwd_from_prompt_history_when_no_metadata(home):
    sessions, _, _ = AntigravityAdapter(home).parse(logs(home, TRUNCATED_ONLY) / "transcript.jsonl", 0, {})
    assert (sessions[0].title, sessions[0].cwd) == (None, "/home/dev/projects/falcon")


def test_missing_or_broken_metadata_is_not_fatal(home):
    product = home / ".gemini" / "antigravity-cli"
    (product / "cache" / "conversation_metadata.json").write_text("{not json")
    (product / "history.jsonl").write_text("nope\n")
    (product / "conversation_summaries.db").write_bytes(b"not a database")
    sessions, turns, _ = AntigravityAdapter(home).parse(logs(home, CLI_SESSION) / "transcript_full.jsonl", 0, {})
    assert (sessions[0].title, sessions[0].cwd) == (None, None) and len(turns) == 15


def test_title_change_is_reemitted(home):
    path = logs(home, CLI_SESSION) / "transcript_full.jsonl"
    adapter = AntigravityAdapter(home)
    state: dict = {}
    _, _, offset = adapter.parse(path, 0, state)
    meta = home / ".gemini" / "antigravity-cli" / "cache" / "conversation_metadata.json"
    data = json.loads(meta.read_text())
    data["conversations"][CLI_SESSION]["summary"]["Title"] = "Heron NEON fix"
    meta.write_text(json.dumps(data))
    os.utime(meta, ns=(1, 1))  # a different mtime even on coarse clocks
    append(path, [{"type": "USER_INPUT", "step_index": 12, "content": "<USER_REQUEST>next</USER_REQUEST>"}])
    sessions, _, _ = adapter.parse(path, offset, json.loads(json.dumps(state)))
    assert [s.title for s in sessions] == ["Heron NEON fix"]


@pytest.mark.parametrize("uri,expected", [
    ("file:///home/dev/projects/heron", "/home/dev/projects/heron"),
    ("file:///C:/Users/dev/projects/heron", "C:\\Users\\dev\\projects\\heron"),
    ("file:///c%3A/Users/dev/My%20Project", "c:\\Users\\dev\\My Project"),
    ("file://server/share/heron", "\\\\server\\share\\heron"),
    ("/home/dev/plain", "/home/dev/plain"),
    ("C:\\Users\\dev\\plain", "C:\\Users\\dev\\plain"),
    ("https://example.invalid/x", None),
    ("", None),
    (None, None),
])
def test_uri_path(uri, expected):
    assert uri_path(uri) == expected


def test_prompt_and_result_text_helpers():
    assert prompt_text("<USER_REQUEST>\n  hello\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>") == \
        "hello"
    assert prompt_text("<USER_REQUEST>\ncut short") == "cut short"  # truncated transcript
    assert prompt_text("plain text\n<ADDITIONAL_METADATA>\nlocal time\n</ADDITIONAL_METADATA>") == "plain text"
    assert result_text("Created At: a\nCompleted At: b\nbody\nCreated At: kept") == "body\nCreated At: kept"
    assert result_text("no header") == "no header"


def test_roots_cover_cli_app_and_ide(monkeypatch, tmp_path):
    monkeypatch.setattr("atmem.history.adapters.antigravity._home", lambda: tmp_path / "u")
    base = tmp_path / "u" / ".gemini"
    assert AntigravityAdapter().roots() == [base / "antigravity-cli" / "brain", base / "antigravity" / "brain",
                                            base / "antigravity-ide" / "brain"]


def test_roots_follow_gemini_cli_home(monkeypatch, tmp_path, home):
    monkeypatch.setenv("GEMINI_CLI_HOME", str(home))
    assert AntigravityAdapter().roots()[0] == home / ".gemini" / "antigravity-cli" / "brain"
    assert len(list(AntigravityAdapter().discover())) == 4


def test_windows_user_profile_root(monkeypatch):
    # On Windows user_home() is %USERPROFILE%; the folders sit under it exactly as on macOS and Linux.
    from pathlib import PureWindowsPath

    profile = PureWindowsPath("C:/Users/dev")
    monkeypatch.setattr("atmem.history.adapters.antigravity._home", lambda: profile)
    roots = AntigravityAdapter().roots()
    assert [str(r) for r in roots] == ["C:\\Users\\dev\\.gemini\\antigravity-cli\\brain",
                                       "C:\\Users\\dev\\.gemini\\antigravity\\brain",
                                       "C:\\Users\\dev\\.gemini\\antigravity-ide\\brain"]


def test_missing_root_discovers_nothing(tmp_path):
    assert list(AntigravityAdapter(tmp_path / "nowhere").discover()) == []


def test_registry_loads_by_host_name():
    adapter = load_adapter("antigravity")
    assert isinstance(adapter, AntigravityAdapter) and adapter.host == "antigravity"


def test_sources_are_never_modified(home):
    make_summaries_db(home / ".gemini" / "antigravity", [(APP_PARENT, "t", "[]", "", "")])
    adapter = AntigravityAdapter(home)
    before = {p: fingerprint(p) for p in home.rglob("*") if p.is_file()}
    listing = sorted(str(p) for p in home.rglob("*"))
    for path in adapter.discover():
        state: dict = {}
        adapter.parse(path, 0, state)
        adapter.parse(path, 0, state)
    assert {p: fingerprint(p) for p in home.rglob("*") if p.is_file()} == before
    assert sorted(str(p) for p in home.rglob("*")) == listing


def test_long_paths(tmp_path):
    # Deeper than Windows MAX_PATH (260): must read through the \\?\ prefix there.
    deep = tmp_path
    while len(str(deep)) < 300:
        deep = deep / ("d" * 40)
    source = logs(FIXTURES, CLI_SESSION)
    target = logs(deep, CLI_SESSION)
    os.makedirs(os_path(target), exist_ok=True)
    with open(os_path(source / "transcript_full.jsonl"), "rb") as src, \
            open(os_path(target / "transcript_full.jsonl"), "wb") as dst:
        dst.write(src.read())
    adapter = AntigravityAdapter(deep)
    found = list(adapter.discover())
    assert [p.name for p in found] == ["transcript_full.jsonl"] and len(str(found[0])) > 260
    sessions, turns, offset = adapter.parse(found[0], 0, {})
    assert len(turns) == 15 and offset > 0 and sessions[0].native_session == CLI_SESSION
