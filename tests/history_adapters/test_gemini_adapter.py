from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest

from atmem.history.adapters._local import fs_path
from atmem.history.adapters.gemini import GeminiAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "gemini" / "0.46"
MAIN = "session-2026-01-02T03-04-aaaa1111.jsonl"
LEGACY = "session-2025-06-01T09-00-bbbb2222.json"
PARENT_ID = "aaaa1111-0000-4000-8000-000000000001"
SUB_ID = "cccc3333-0000-4000-8000-000000000003"


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "home"
    shutil.copytree(FIXTURES, root / ".gemini" / "tmp")
    return root


def chats(home: Path) -> Path:
    return home / ".gemini" / "tmp" / "demo-project" / "chats"


def by_id(turns):
    return {turn.native_id: turn for turn in turns}


def fingerprint(path: Path):
    stat = os.stat(fs_path(path))
    with open(fs_path(path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest(), stat.st_mtime_ns, stat.st_size


def test_maps_every_record_type(home):
    adapter = GeminiAdapter(home=home)
    path = chats(home) / MAIN
    state: dict = {}
    sessions, turns, offset = adapter.parse(path, 0, state)

    assert offset == path.stat().st_size
    assert len(sessions) == 1
    info = sessions[0]
    assert info.host == "gemini"
    assert info.native_session == PARENT_ID
    assert info.title == "List the files in the demo project"
    assert info.cwd == "/work/demo-project"
    assert info.started_at == "2026-01-02T03:04:05Z"
    assert info.parent_native_session is None
    assert info.git_branch is None

    got = [(t.seq, t.native_id, t.role, t.kind, t.tool_name) for t in turns]
    assert got == [
        (0, "m1", "user", "prompt", None),
        (1, "m2", "system", "context", None),
        (2, "call:call-1", "assistant", "tool_call", "run_shell_command"),
        (3, "result:call-1", "tool", "tool_result", "run_shell_command"),
        (4, "m4", "assistant", "answer", None),
        (5, "m5", "system", "context", None),
        (6, "m6", "system", "context", None),
        (7, "m7", "user", "prompt", None),
        (8, "call:call-2", "assistant", "tool_call", "read_file"),
        (9, "result:call-2", "tool", "tool_result", "read_file"),
        (10, "m10", "user", "prompt", None),
        (11, "m11", "assistant", "answer", None),
        (12, "call:call-3", "assistant", "tool_call", "write_file"),
        (13, "result:call-3", "tool", "tool_result", "write_file"),
        (14, "call:call-4", "assistant", "tool_call", "web_fetch"),
    ]
    turn = by_id(turns)
    assert all(t.host == "gemini" and t.native_session == PARENT_ID for t in turns)
    assert turn["m1"].content == "How do I list the files here?"
    assert turn["m1"].ts == "2026-01-02T03:04:10Z"
    assert turn["call:call-1"].content == 'run_shell_command {"command":"ls"}'
    assert turn["call:call-1"].ts == "2026-01-02T03:04:13Z"
    assert turn["result:call-1"].content == "alpha.txt\nbeta.txt"
    # thought parts are not answers
    assert "Thinking" not in turn["m4"].content
    # the user's typed text wins over the expanded @file content
    assert turn["m7"].content == "Summarize @alpha.txt"
    assert turn["call:call-2"].content == 'read_file {"path":"alpha.txt"}'
    assert turn["result:call-2"].content == "alpha body"
    assert turn["result:call-3"].content == "[error] error: Permission denied."
    assert turn["m10"].content == "Start again after the rewind."
    # src_offset/src_len point at the line that last defined the turn
    raw = path.read_bytes()
    line = raw[turn["m10"].src_offset: turn["m10"].src_offset + turn["m10"].src_len]
    assert json.loads(line)["id"] == "m10"

    assert state["unknown_types"] == {"$set:futureKey": 1, "line:$futureRecord": 1, "message:mystery": 1}
    assert state["bad_lines"] == 1
    assert state["rewinds"] == 1


def test_set_messages_mutation_gives_final_content(home):
    sessions, turns, _ = GeminiAdapter(home=home).parse(chats(home) / MAIN, 0, {})
    assert by_id(turns)["m4"].content == "There are two files: alpha.txt and beta.txt."


def test_incremental_append_reemits_changed_message_with_same_seq(home, tmp_path):
    source = chats(home) / MAIN
    lines = source.read_bytes().splitlines(keepends=True)
    split = next(i for i, line in enumerate(lines) if b'"messages"' in line and b"$set" in line)
    path = tmp_path / "grow" / MAIN
    path.parent.mkdir()
    path.write_bytes(b"".join(lines[:split]))
    adapter = GeminiAdapter(home=home)
    state: dict = {}
    _, first, offset = adapter.parse(path, 0, state)
    assert by_id(first)["m4"].content == "There are two files."
    assert by_id(first)["m4"].seq == 4

    with open(path, "ab") as handle:
        handle.write(b"".join(lines[split:]))
    _, second, offset2 = adapter.parse(path, offset, state)
    changed = by_id(second)
    # m1/m3/m7 repeated unchanged in $set.messages: not returned again
    assert "m1" not in changed and "m7" not in changed and "call:call-1" not in changed
    assert changed["m4"].seq == 4
    assert changed["m4"].content == "There are two files: alpha.txt and beta.txt."
    assert changed["call:call-2"].seq == 8
    assert offset2 == path.stat().st_size


def test_reparse_is_idempotent(home):
    adapter = GeminiAdapter(home=home)
    path = chats(home) / MAIN
    state: dict = {}
    sessions, turns, offset = adapter.parse(path, 0, state)
    assert turns
    again = adapter.parse(path, 0, state)
    assert again == ([], [], offset)
    assert adapter.parse(path, offset, state) == ([], [], offset)
    # a shrunken/replaced file (offset beyond its end) is read again without duplicates
    assert adapter.parse(path, offset + 999, state) == ([], [], offset)


def test_partial_last_line_waits_for_newline(home, tmp_path):
    path = tmp_path / MAIN
    full = (chats(home) / MAIN).read_bytes().splitlines(keepends=True)
    head = b"".join(full[:2])
    path.write_bytes(head + full[3][:20])
    adapter = GeminiAdapter(home=home)
    state: dict = {}
    _, turns, offset = adapter.parse(path, 0, state)
    assert [t.native_id for t in turns] == ["m1"]
    assert offset == len(head)
    path.write_bytes(head + full[3])
    _, turns, offset = adapter.parse(path, offset, state)
    assert [(t.native_id, t.seq) for t in turns] == [("m2", 1)]


def test_crlf_lines_parse_the_same(home, tmp_path):
    lf = chats(home) / MAIN
    crlf = tmp_path / MAIN
    crlf.write_bytes(lf.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    adapter = GeminiAdapter(home=home)
    _, lf_turns, _ = adapter.parse(lf, 0, {})
    _, crlf_turns, offset = adapter.parse(crlf, 0, {})
    strip = lambda turns: [(t.seq, t.native_id, t.kind, t.content) for t in turns]  # noqa: E731
    assert strip(crlf_turns) == strip(lf_turns)
    assert offset == crlf.stat().st_size


def test_legacy_json_rewrite_does_not_duplicate(home):
    adapter = GeminiAdapter(home=home)
    path = chats(home) / LEGACY
    state: dict = {}
    sessions, turns, offset = adapter.parse(path, 0, state)
    assert offset == 0
    assert sessions[0].native_session == "bbbb2222-0000-4000-8000-000000000002"
    assert sessions[0].title == "Older whole-file session"
    assert sessions[0].cwd == "/work/demo-project"
    assert [(t.seq, t.native_id, t.kind) for t in turns] == [
        (0, "o1", "prompt"),
        (1, "o2", "answer"),
        (2, "call:oc1", "tool_call"),
        (3, "result:oc1", "tool_result"),
        (4, "o3", "answer"),
    ]
    assert adapter.parse(path, 0, state) == ([], [], 0)

    record = json.loads(path.read_text(encoding="utf-8"))
    record["messages"].append({"id": "o4", "timestamp": "2025-06-01T09:02:00.000Z", "type": "user", "content": "Thanks."})
    record["messages"][2]["content"] = "It has a title and nothing else."
    path.write_text(json.dumps(record, indent=1), encoding="utf-8")
    _, turns, _ = adapter.parse(path, 0, state)
    assert [(t.seq, t.native_id, t.content) for t in turns] == [
        (4, "o3", "It has a title and nothing else."),
        (5, "o4", "Thanks."),
    ]


def test_discover_finds_sessions_and_subagents(home):
    found = sorted(p.relative_to(chats(home)).as_posix() for p in GeminiAdapter(home=home).discover())
    assert found == [f"{PARENT_ID}/{SUB_ID}.jsonl", LEGACY, MAIN]


def test_discover_skips_json_once_resumed_as_jsonl(home):
    legacy = chats(home) / LEGACY
    (chats(home) / (LEGACY + "l")).write_bytes(b"")
    found = {p.name for p in GeminiAdapter(home=home).discover()}
    assert legacy.name not in found and legacy.name + "l" in found


def test_subagent_session_has_parent(home):
    path = chats(home) / PARENT_ID / f"{SUB_ID}.jsonl"
    sessions, turns, _ = GeminiAdapter(home=home).parse(path, 0, {})
    assert sessions[0].native_session == SUB_ID
    assert sessions[0].parent_native_session == PARENT_ID
    assert sessions[0].cwd == "/work/demo-project"
    assert [(t.kind, t.content) for t in turns] == [("prompt", "Find the config files."), ("answer", "Found one config file.")]


def test_roots_follow_gemini_cli_home(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path / "alt"))
    assert GeminiAdapter().roots() == [tmp_path / "alt" / ".gemini" / "tmp"]
    monkeypatch.delenv("GEMINI_CLI_HOME")
    monkeypatch.setattr("atmem.history.adapters.gemini.user_home", lambda: tmp_path / "u")
    assert GeminiAdapter().roots() == [tmp_path / "u" / ".gemini" / "tmp"]


def test_missing_root_discovers_nothing(tmp_path):
    assert list(GeminiAdapter(home=tmp_path / "nowhere").discover()) == []


def test_sources_are_never_modified(home):
    adapter = GeminiAdapter(home=home)
    paths = list(adapter.discover())
    before = {p: fingerprint(p) for p in paths}
    listing = sorted(str(p) for p in chats(home).rglob("*"))
    state: dict = {}
    for path in paths:
        adapter.parse(path, 0, state.setdefault(str(path), {}))
        adapter.parse(path, 0, state[str(path)])
    assert {p: fingerprint(p) for p in paths} == before
    assert sorted(str(p) for p in chats(home).rglob("*")) == listing


def test_state_is_json_serialisable(home):
    state: dict = {}
    GeminiAdapter(home=home).parse(chats(home) / MAIN, 0, state)
    assert json.loads(json.dumps(state)) == state


def test_long_paths(home, tmp_path):
    # Deeper than Windows MAX_PATH (260): must read through the \\?\ prefix there.
    deep = tmp_path
    while len(str(deep)) < 300:
        deep = deep / ("d" * 40)
    project = deep / ".gemini" / "tmp" / "p" / "chats"
    os.makedirs(fs_path(project), exist_ok=True)
    with open(fs_path(chats(home) / MAIN), "rb") as src, open(fs_path(project / MAIN), "wb") as dst:
        dst.write(src.read())
    adapter = GeminiAdapter(home=deep)
    found = list(adapter.discover())
    assert [p.name for p in found] == [MAIN]
    assert len(str(found[0])) > 260
    _, turns, offset = adapter.parse(found[0], 0, {})
    assert len(turns) == 15 and offset > 0


def test_session_context_block_is_context_not_a_prompt(home, tmp_path):
    """Gemini CLI 0.46 writes its own setup block as a user message; it must never be searched or mined for facts."""
    path = tmp_path / "session-2026-12-20T06-51-dddd4444.jsonl"
    meta = {"sessionId": "dddd4444-0000-4000-8000-000000000004", "projectHash": "0" * 64,
            "startTime": "2026-12-20T06:51:00.000Z", "lastUpdated": "2026-12-20T06:51:00.000Z", "kind": "main"}
    setup = {"id": "c1", "timestamp": "2026-12-20T06:51:01.000Z", "type": "user",
             "content": [{"text": "<session_context>\nThis is the Gemini CLI.\nMy operating system is: darwin\n</session_context>"}]}
    real = {"id": "u1", "timestamp": "2026-12-20T06:51:02.000Z", "type": "user", "content": [{"text": "Deploy the api"}]}
    lines = [meta, {"$set": {"messages": [setup], "lastUpdated": "2026-12-20T06:51:01.000Z"}}, real]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    _, turns, _ = GeminiAdapter(home=home).parse(path, 0, {})
    kinds = {t.native_id: (t.role, t.kind) for t in turns}
    assert kinds["c1"] == ("system", "context")
    assert kinds["u1"] == ("user", "prompt")
