from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest

from atmem.history.adapters import load_adapter, register_adapter, unregister_adapter
from atmem.history.adapters._jsonl import os_path
from atmem.history.adapters.copilot import CopilotAdapter, read_title

FIXTURES = Path(__file__).resolve().parents[1] / "history" / "fixtures" / "copilot" / "1.0.120"
SESSION = "5d4c3b2a-1908-4f7e-8d6c-5b4a39281706"
CWD = "/home/dev/projects/falcon"


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "nobody"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nobody"))


@pytest.fixture
def base(tmp_path):
    root = tmp_path / "copilot"
    shutil.copytree(FIXTURES, root)
    return root


def events(base: Path) -> Path:
    return base / "session-state" / SESSION / "events.jsonl"


def fingerprint(path: Path):
    stat = os.stat(os_path(path))
    with open(os_path(path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest(), stat.st_mtime_ns, stat.st_size


def append(path: Path, rows: list[dict], tail: bytes = b"") -> None:
    with open(path, "ab") as stream:
        for row in rows:
            stream.write(json.dumps(row).encode() + b"\n")
        stream.write(tail)


def test_maps_every_record_type(base):
    path = events(base)
    state: dict = {}
    sessions, turns, offset = CopilotAdapter(base).parse(path, 0, state)

    assert offset == path.stat().st_size
    assert state.get("unknown_types", {}) == {}
    assert len(sessions) == 1
    info = sessions[0]
    assert (info.host, info.native_session, info.cwd, info.git_branch, info.started_at) == (
        "copilot", SESSION, CWD, "main", "2026-12-03T11:00:00Z")
    assert info.title == "Fix heron arm64 build error H7302"
    assert info.parent_native_session is None

    got = [(t.seq, t.role, t.kind, t.tool_name) for t in turns]
    assert got == [
        (0, "user", "prompt", None),
        (1, "assistant", "tool_call", "bash"),
        (2, "tool", "tool_result", "bash"),
        (3, "assistant", "tool_call", "search_history"),
        (4, "tool", "tool_result", "search_history"),
        (5, "assistant", "answer", None),
        (6, "assistant", "answer", None),
        (7, "system", "compaction", None),
    ]
    assert all(t.host == "copilot" and t.native_session == SESSION for t in turns)
    prompt, call, result, mcp_call, mcp_result, answer1, answer2, compaction = turns
    assert prompt.content.startswith("Why does the heron build fail with error H7302")
    assert "injected copy" not in prompt.content  # content, never transformedContent
    assert prompt.native_id == "ev-0008" and prompt.ts == "2026-12-03T11:00:08Z"
    assert call.content.startswith("bash ") and "cmake --build build-arm64" in call.content
    assert result.content == "error H7302: NEON intrinsics missing for arm64"
    assert "H7302" in mcp_call.content and mcp_call.content.startswith("search_history ")
    assert mcp_result.content == "error: MCP server did not answer"
    assert answer1.content.startswith("H7302 means") and answer2.content.startswith("enable -mfpu=neon")
    assert compaction.content == "Summary: H7302 fixed by enabling NEON for arm64."
    for turn in turns:
        assert turn.src_offset is not None and turn.src_len and turn.src_len > 0
    text = " ".join(t.content for t in turns)
    for hidden in ("private reasoning", "opaque", "system prompt text", "injected instructions", "guidance",
                   "slow down", "full detailed output"):
        assert hidden not in text


def test_src_offsets_point_at_the_event_line(base):
    path = events(base)
    raw = path.read_bytes()
    _, turns, _ = CopilotAdapter(base).parse(path, 0, {})
    for turn in turns:
        row = json.loads(raw[turn.src_offset: turn.src_offset + turn.src_len])
        assert row["id"] == turn.native_id


def test_unknown_types_counted_not_fatal(base):
    path = events(base)
    append(path, [{"type": "subagent.started", "id": "x1", "data": {}},
                  {"type": "subagent.started", "id": "x2", "data": {}},
                  {"type": "user.message", "id": "x3", "timestamp": "2026-12-03T11:05:00Z",
                   "data": {"content": "still parsed after unknown types"}}],
           b"not json\n[1, 2]\n")
    state: dict = {}
    _, turns, offset = CopilotAdapter(base).parse(path, 0, state)
    assert state["unknown_types"] == {"subagent.started": 2, "<unparsed>": 1, "<not-object>": 1}
    assert turns[-1].content == "still parsed after unknown types"
    assert offset == path.stat().st_size


def test_partial_last_line_waits_for_newline(base):
    path = events(base)
    adapter = CopilotAdapter(base)
    state: dict = {}
    _, first, offset = adapter.parse(path, 0, state)
    row = {"type": "user.message", "id": "late", "timestamp": "2026-12-03T11:09:00Z", "data": {"content": "late"}}
    line = json.dumps(row).encode()
    append(path, [], line[:20])
    sessions, turns, again = adapter.parse(path, offset, state)
    assert (sessions, turns, again) == ([], [], offset)
    append(path, [], line[20:] + b"\n")
    _, turns, final = adapter.parse(path, again, state)
    assert [(t.content, t.seq, t.native_id) for t in turns] == [("late", len(first), "late")]
    assert final == path.stat().st_size


def test_incremental_offset_matches_full_parse(base):
    path = events(base)
    adapter = CopilotAdapter(base)
    full_state: dict = {}
    _, full, _ = adapter.parse(path, 0, full_state)

    raw = path.read_bytes()
    cut = raw.index(b"\n", len(raw) // 2) + 1
    partial = base / "session-state" / "copy" / "events.jsonl"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(raw[:cut])
    state: dict = {}
    sessions, head, offset = adapter.parse(partial, 0, state)
    assert offset == cut and len(sessions) == 1
    partial.write_bytes(raw)
    more_sessions, tail, end = adapter.parse(partial, offset, state)
    assert end == len(raw)
    assert all(info.native_session == SESSION for info in more_sessions)

    def strip(turns):
        return [(t.seq, t.native_id, t.kind, t.content, t.tool_name, t.src_offset) for t in turns]

    assert strip(head + tail) == strip(full)
    assert json.loads(json.dumps(state)) == state


def test_tool_names_survive_across_passes(base):
    path = events(base)
    raw = path.read_bytes()
    marker = raw.index(b'"tool.execution_complete"')
    cut = raw.rindex(b"\n", 0, marker) + 1
    copy = base / "session-state" / "split" / "events.jsonl"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(raw[:cut])
    adapter = CopilotAdapter(base)
    state = json.loads(json.dumps({}))
    _, _, offset = adapter.parse(copy, 0, state)
    state = json.loads(json.dumps(state))  # the pipeline stores state as JSON between passes
    copy.write_bytes(raw)
    _, turns, _ = adapter.parse(copy, offset, state)
    assert turns[0].kind == "tool_result" and turns[0].tool_name == "bash"


def test_reparse_is_idempotent(base):
    path = events(base)
    adapter = CopilotAdapter(base)
    _, first, _ = adapter.parse(path, 0, {})
    _, second, _ = adapter.parse(path, 0, {})
    assert first == second


def test_session_without_start_uses_folder_name(tmp_path):
    folder = tmp_path / "session-state" / "abcd"
    folder.mkdir(parents=True)
    path = folder / "events.jsonl"
    append(path, [{"type": "session.context_changed", "id": "e0", "data": {"cwd": "C:\\Users\\dev\\proj"}},
                  {"type": "user.message", "id": "e1", "data": {"content": "hi"}}])
    sessions, turns, _ = CopilotAdapter(tmp_path).parse(path, 0, {})
    assert [s.native_session for s in sessions] == ["abcd"]
    assert sessions[0].cwd == "C:\\Users\\dev\\proj" and sessions[0].title is None
    assert [t.native_session for t in turns] == ["abcd"]


def test_windows_cwd_kept_verbatim(base):
    path = events(base)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]["data"]["context"].update(cwd="C:\\Users\\dev\\projects\\falcon", gitRoot="C:\\Users\\dev\\projects\\falcon")
    path.write_text("".join(json.dumps(row) + "\r\n" for row in rows))
    sessions, turns, offset = CopilotAdapter(base).parse(path, 0, {})
    assert sessions[0].cwd == "C:\\Users\\dev\\projects\\falcon"
    assert len(turns) == 8 and offset == path.stat().st_size


def test_crlf_lines_parse_the_same(base, tmp_path):
    path = events(base)
    _, lf_turns, _ = CopilotAdapter(base).parse(path, 0, {})
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    _, crlf_turns, offset = CopilotAdapter(base).parse(path, 0, {})
    assert [(t.kind, t.content) for t in crlf_turns] == [(t.kind, t.content) for t in lf_turns]
    assert offset == path.stat().st_size


def test_title_change_is_reemitted(base):
    path = events(base)
    adapter = CopilotAdapter(base)
    state: dict = {}
    _, _, offset = adapter.parse(path, 0, state)
    (path.parent / "workspace.yaml").write_text("id: x\nname: 'Renamed: heron''s build'\n")
    append(path, [{"type": "user.message", "id": "n1", "data": {"content": "next"}}])
    sessions, _, _ = adapter.parse(path, offset, state)
    assert [s.title for s in sessions] == ["Renamed: heron's build"]


@pytest.mark.parametrize("value,expected", [
    ("plain title", "plain title"),
    ('"quoted \\"x\\""', 'quoted "x"'),
    ("|\n  line one\n  line two", "line one line two"),
])
def test_read_title_scalars(tmp_path, value, expected):
    (tmp_path / "workspace.yaml").write_text(f"id: x\nname: {value}\nuser_named: false\n")
    assert read_title(tmp_path) == expected


def test_read_title_missing(tmp_path):
    assert read_title(tmp_path) is None


def test_discover_finds_events_files_only(base):
    stray = base / "session-state" / SESSION / "checkpoints"
    stray.mkdir()
    (stray / "events.jsonl").write_text("{}\n")
    (base / "session-state" / "events.jsonl").write_text("{}\n")
    assert [p.parent.name for p in CopilotAdapter(base).discover()] == [SESSION]


def test_roots_follow_copilot_home(monkeypatch, tmp_path):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "alt"))
    assert CopilotAdapter().roots() == [tmp_path / "alt" / "session-state"]
    monkeypatch.delenv("COPILOT_HOME")
    monkeypatch.setattr("atmem.history.adapters.copilot._home", lambda: tmp_path / "u")
    assert CopilotAdapter().roots() == [tmp_path / "u" / ".copilot" / "session-state"]


def test_copilot_home_discovery(monkeypatch, base):
    monkeypatch.setenv("COPILOT_HOME", str(base))
    assert [p.parent.name for p in CopilotAdapter().discover()] == [SESSION]


def test_missing_root_discovers_nothing(tmp_path):
    assert list(CopilotAdapter(tmp_path / "nowhere").discover()) == []


def test_registry_loads_by_host_name(base):
    adapter = load_adapter("copilot")
    assert isinstance(adapter, CopilotAdapter) and adapter.host == "copilot"
    register_adapter("copilot", lambda: CopilotAdapter(base))
    try:
        assert [p.parent.name for p in load_adapter("copilot").discover()] == [SESSION]
    finally:
        unregister_adapter("copilot")


def test_sources_are_never_modified(base):
    adapter = CopilotAdapter(base)
    paths = list(adapter.discover())
    watched = paths + [p.parent / "workspace.yaml" for p in paths]
    before = {p: fingerprint(p) for p in watched}
    listing = sorted(str(p) for p in base.rglob("*"))
    for path in paths:
        state: dict = {}
        adapter.parse(path, 0, state)
        adapter.parse(path, 0, state)
    assert {p: fingerprint(p) for p in watched} == before
    assert sorted(str(p) for p in base.rglob("*")) == listing


def test_long_paths(tmp_path):
    # Deeper than Windows MAX_PATH (260): must read through the \\?\ prefix there.
    deep = tmp_path
    while len(str(deep)) < 300:
        deep = deep / ("d" * 40)
    folder = deep / "session-state" / SESSION
    os.makedirs(os_path(folder), exist_ok=True)
    for name in ("events.jsonl", "workspace.yaml"):
        with open(os_path(FIXTURES / "session-state" / SESSION / name), "rb") as src, \
                open(os_path(folder / name), "wb") as dst:
            dst.write(src.read())
    adapter = CopilotAdapter(deep)
    found = list(adapter.discover())
    assert [p.name for p in found] == ["events.jsonl"]
    assert len(str(found[0])) > 260
    sessions, turns, offset = adapter.parse(found[0], 0, {})
    assert len(turns) == 8 and offset > 0 and sessions[0].title == "Fix heron arm64 build error H7302"


def test_sync_indexes_copilot_sessions(monkeypatch, tmp_path, base):
    monkeypatch.setenv("COPILOT_HOME", str(base))
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "atmem-home"))
    monkeypatch.setenv("ATMEM_DB", str(tmp_path / "atmem-home" / "memory" / "memories.db"))
    for name in ("ATMEM_AGENT_ID", "ATMEM_HISTORY", "ATMEM_HISTORY_FACTS", "ATMEM_EXTRACTOR"):
        monkeypatch.delenv(name, raising=False)
    # A brief AtMem itself injected must never be indexed.
    append(events(base), [{"type": "user.message", "id": "brief", "timestamp": "2026-12-03T11:10:00Z",
                           "data": {"content": "<atmem-history-brief>earlier sessions</atmem-history-brief>"}}])
    from atmem.history.config import HistoryConfig
    from atmem.history.indexer import Indexer
    from atmem.history.store import HistoryStore

    config = HistoryConfig.load()
    config.set_consent("copilot", True)
    config.save()
    before = fingerprint(events(base))
    store = HistoryStore.open_default()
    report = Indexer(store, HistoryConfig.load()).sync()
    assert report["hosts"]["copilot"].get("error") is None, report
    rows = [dict(r) for r in store.db.execute(
        "SELECT t.kind, t.content, s.cwd, s.title FROM history_turns t JOIN history_sessions s USING(session_pk) "
        "WHERE s.host='copilot' ORDER BY t.seq")]
    assert [r["kind"] for r in rows] == ["prompt", "tool_call", "tool_result", "tool_call", "tool_result",
                                         "answer", "answer", "compaction"]
    assert rows[0]["cwd"] == CWD and rows[0]["title"] == "Fix heron arm64 build error H7302"
    assert not any("earlier sessions" in r["content"] for r in rows)
    hits = store.search("H7302 arm64", hosts=["copilot"])
    assert hits and all(hit.get("host", "copilot") == "copilot" for hit in hits)
    assert fingerprint(events(base)) == before
