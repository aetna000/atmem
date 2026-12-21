from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest

from atmem.history.adapters import load_adapter, register_adapter, unregister_adapter
from atmem.history.adapters import vscode as vscode_module
from atmem.history.adapters._local import fs_path
from atmem.history.adapters.vscode import VSCodeAdapter, uri_to_path

FIXTURES = Path(__file__).parent / "fixtures" / "vscode" / "User"
LEGACY = "aaaa1111-0000-4000-8000-000000000001"
LOG = "bbbb2222-0000-4000-8000-000000000002"
MOVED = "cccc3333-0000-4000-8000-000000000003"
EMPTY_WINDOW = "dddd4444-0000-4000-8000-000000000004"
UNUSED = "eeee5555-0000-4000-8000-000000000005"


@pytest.fixture
def user(tmp_path):
    root = tmp_path / "Code" / "User"
    shutil.copytree(FIXTURES, root)
    return root


def legacy_file(user: Path) -> Path:
    return user / "workspaceStorage" / "1a2b3c" / "chatSessions" / f"{LEGACY}.json"


def log_file(user: Path) -> Path:
    return user / "workspaceStorage" / "4d5e6f" / "chatSessions" / f"{LOG}.jsonl"


def table(turns):
    return [(t.seq, t.native_id, t.role, t.kind, t.tool_name) for t in turns]


def by_id(turns):
    return {t.native_id: t for t in turns}


def fingerprint(path: Path):
    stat = os.stat(fs_path(path))
    with open(fs_path(path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest(), stat.st_mtime_ns, stat.st_size


def test_whole_file_session_maps_every_part_kind(user):
    path = legacy_file(user)
    state: dict = {}
    sessions, turns, offset = VSCodeAdapter([user]).parse(path, 0, state)

    assert offset == 0
    assert len(sessions) == 1
    info = sessions[0]
    assert info.host == "vscode"
    assert info.native_session == LEGACY
    assert info.title == "Explain the demo parser"
    assert info.cwd == "/work/demo project"
    assert info.started_at == "2026-01-02T03:04:05Z"
    assert info.git_branch is None and info.parent_native_session is None

    assert table(turns) == [
        (0, "req:request_a1", "user", "prompt", None),
        (1, "tool:call_read_1", "assistant", "tool_call", "copilot_readFile"),
        (2, "resp:response_a1", "assistant", "answer", None),
        (3, "req:request_a2", "user", "prompt", None),
        (4, "tool:call_term_1", "assistant", "tool_call", "run_in_terminal"),
        (5, "result:call_term_1", "tool", "tool_result", "run_in_terminal"),
        (6, "tool:call_mcp_1", "assistant", "tool_call", "mcp_demo_lookup"),
        (7, "result:call_mcp_1", "tool", "tool_result", "mcp_demo_lookup"),
        (8, "tool:call_todo_1", "assistant", "tool_call", "manage_todo_list"),
        (9, "resp:response_a2", "assistant", "answer", None),
    ]
    got = by_id(turns)
    assert got["req:request_a1"].content == "How does the demo parser read input?"
    assert got["req:request_a1"].ts == "2026-01-02T03:04:10Z"
    # markdown parts and inline references joined; thinking, progress, edits and UI parts skipped
    assert got["resp:response_a1"].content == "The parser reads input line by line in `parser.py` and calls `parse_line`."
    assert got["tool:call_read_1"].content == "copilot_readFile Read parser.py"
    assert got["tool:call_term_1"].content == "run_in_terminal pytest -q tests/demo"
    assert got["result:call_term_1"].content == "[exit 1] 1 failed, 3 passed"
    assert got["tool:call_mcp_1"].content == 'mcp_demo_lookup {"term": "demo"}'
    assert got["result:call_mcp_1"].content == "demo found"
    assert got["resp:response_a2"].content == "One demo test fails."  # markdownContent part
    assert all("private reasoning" not in t.content and "Searching" not in t.content for t in turns)
    # the cancelled request with no text and no response gives no turns
    assert not any("request_a3" in (t.native_id or "") or "response_a3" in (t.native_id or "") for t in turns)
    assert state["unknown_types"] == {"part:futurePartKind": 1}
    assert {(t.src_offset, t.src_len) for t in turns} == {(0, path.stat().st_size)}


def test_mutation_log_is_replayed(user):
    path = log_file(user)
    state: dict = {}
    sessions, turns, offset = VSCodeAdapter([user]).parse(path, 0, state)

    assert offset == 0
    [info] = sessions
    assert info.native_session == LOG
    assert info.title == "Demo README"  # set by a kind 1 line after the snapshot
    assert info.cwd == "C:\\Users\\demo\\proj"  # folder of the .code-workspace file
    assert info.started_at == "2026-01-03T03:04:00Z"
    assert table(turns) == [
        (0, "req:request_b1", "user", "prompt", None),
        (1, "tool:call_create_1", "assistant", "tool_call", "copilot_createFile"),
        (2, "resp:response_b1", "assistant", "answer", None),
        (3, "req:request_b2", "user", "prompt", None),
        (4, "resp:response_b2", "assistant", "answer", None),
    ]
    got = by_id(turns)
    # kind 2 with "i" cut the streamed draft before appending the final text
    assert got["resp:response_b1"].content == "Created `README.md` for the demo."
    assert got["tool:call_create_1"].content == 'copilot_createFile {"filePath":"README.md"}'
    assert got["resp:response_b2"].content == "Deleted."  # kind 1 set of a whole response
    # unknown line kind and a path that does not exist are counted, not fatal;
    # the half-written last line is left for the next pass
    assert state["unknown_types"] == {"line:kind9": 1, "line:bad-path": 1}
    assert "bad_lines" not in state
    # each turn points at the line that added its request
    raw = path.read_bytes()
    for turn in turns:
        line = json.loads(raw[turn.src_offset: turn.src_offset + turn.src_len])
        assert line["kind"] == 2 and line["k"] == ["requests"]


def test_reparse_returns_nothing_new_and_fresh_state_is_stable(user):
    adapter = VSCodeAdapter([user])
    for path in (legacy_file(user), log_file(user)):
        state: dict = {}
        sessions, turns, _ = adapter.parse(path, 0, state)
        again = adapter.parse(path, 0, state)
        assert again == ([], [], 0)
        # a full re-index (state lost) gives the same ids and seqs, so the indexer upserts
        _, fresh, _ = adapter.parse(path, 0, {})
        assert table(fresh) == table(turns)
        assert json.loads(json.dumps(state)) == state  # state is stored as JSON


def test_appended_log_lines_return_only_changes(user):
    path = log_file(user)
    adapter = VSCodeAdapter([user])
    state: dict = {}
    _, first, _ = adapter.parse(path, 0, state)
    raw = path.read_bytes()
    complete = raw[: raw.rfind(b"\n") + 1]
    more = [
        {"kind": 1, "k": ["requests", 1, "response"], "v": [{"value": "Deleted README.md."}]},
        {"kind": 2, "k": ["requests"], "v": [{"requestId": "request_b3", "responseId": "response_b3",
                                              "timestamp": 1767409600000, "message": {"text": "Thanks"},
                                              "response": [{"value": "You're welcome."}]}]},
        {"kind": 1, "k": ["customTitle"], "v": "Demo README cleanup"},
    ]
    path.write_bytes(complete + b"".join(json.dumps(line).encode() + b"\n" for line in more))

    sessions, turns, _ = adapter.parse(path, 0, state)
    assert [s.title for s in sessions] == ["Demo README cleanup"]
    assert table(turns) == [
        (4, "resp:response_b2", "assistant", "answer", None),  # same seq, new content: upsert
        (5, "req:request_b3", "user", "prompt", None),
        (6, "resp:response_b3", "assistant", "answer", None),
    ]
    assert by_id(turns)["resp:response_b2"].content == "Deleted README.md."
    assert len(first) == 5


def test_rewritten_whole_file_returns_changed_turns(user):
    path = legacy_file(user)
    adapter = VSCodeAdapter([user])
    state: dict = {}
    adapter.parse(path, 0, state)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["requests"][1]["response"].append({"value": " The fix is in parser.py."})
    data["customTitle"] = "Demo parser fix"
    path.write_text(json.dumps(data), encoding="utf-8")

    sessions, turns, offset = adapter.parse(path, 0, state)
    assert offset == 0
    assert [s.title for s in sessions] == ["Demo parser fix"]
    assert table(turns) == [(9, "resp:response_a2", "assistant", "answer", None)]
    assert turns[0].content == "One demo test fails. The fix is in parser.py."


def test_discovery_skips_superseded_json_and_non_sessions(user):
    found = sorted(p.relative_to(user).as_posix() for p in VSCodeAdapter([user]).discover())
    assert found == [
        f"globalStorage/emptyWindowChatSessions/{EMPTY_WINDOW}.json",
        f"workspaceStorage/1a2b3c/chatSessions/{LEGACY}.json",
        f"workspaceStorage/1a2b3c/chatSessions/{UNUSED}.json",
        f"workspaceStorage/4d5e6f/chatSessions/{LOG}.jsonl",
        f"workspaceStorage/4d5e6f/chatSessions/{MOVED}.jsonl",
    ]
    _, turns, _ = VSCodeAdapter([user]).parse(user / "workspaceStorage" / "4d5e6f" / "chatSessions" / f"{MOVED}.jsonl", 0, {})
    assert [t.content for t in turns] == ["Moved session prompt", "Moved session answer"]


def test_empty_window_session_has_no_cwd(user):
    path = user / "globalStorage" / "emptyWindowChatSessions" / f"{EMPTY_WINDOW}.json"
    sessions, turns, _ = VSCodeAdapter([user]).parse(path, 0, {})
    assert [(s.native_session, s.cwd) for s in sessions] == [(EMPTY_WINDOW, None)]
    assert [(t.kind, t.content) for t in turns] == [("prompt", "What is a demo?"), ("answer", "A small example.")]


def test_unused_chat_gives_no_session(user):
    path = user / "workspaceStorage" / "1a2b3c" / "chatSessions" / f"{UNUSED}.json"
    assert VSCodeAdapter([user]).parse(path, 0, {}) == ([], [], 0)


def test_bad_and_missing_files_are_not_fatal(user, tmp_path):
    adapter = VSCodeAdapter([user])
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    state: dict = {}
    assert adapter.parse(broken, 0, state) == ([], [], 0)
    assert state["bad_lines"] == 1
    other = tmp_path / "list.json"
    other.write_text("[]", encoding="utf-8")
    state = {}
    assert adapter.parse(other, 0, state) == ([], [], 0)
    assert state["unknown_types"] == {"json:list": 1}
    log = tmp_path / "log.jsonl"
    log.write_text('{"kind": 1, "k": ["customTitle"], "v": "x"}\nnope\n[1]\n', encoding="utf-8")
    state = {}
    assert adapter.parse(log, 0, state) == ([], [], 0)
    assert state["bad_lines"] == 1
    assert state["unknown_types"] == {"line:bad-path": 1, "line:list": 1}
    assert adapter.parse(tmp_path / "gone.jsonl", 0, {}) == ([], [], 0)


def test_workspace_folder_uris():
    assert uri_to_path("file:///Users/demo/My%20Project") == "/Users/demo/My Project"
    assert uri_to_path("file:///c%3A/Users/demo/proj") == "C:\\Users\\demo\\proj"
    assert uri_to_path("file://server/share/proj") == "\\\\server\\share\\proj"
    assert uri_to_path("vscode-remote://ssh-remote%2Bbox/home/demo/proj") == "/home/demo/proj"
    assert uri_to_path("vscode-remote://wsl%2Bubuntu/home/demo/proj") == "/home/demo/proj"
    assert uri_to_path("file://") is None


def test_remote_workspace_cwd(user):
    folder = user / "workspaceStorage" / "1a2b3c"
    (folder / "workspace.json").write_text(json.dumps({"folder": "vscode-remote://ssh-remote%2Bbox/srv/demo"}), encoding="utf-8")
    [info], _, _ = VSCodeAdapter([user]).parse(legacy_file(user), 0, {})
    assert info.cwd == "/srv/demo"
    (folder / "workspace.json").unlink()
    [info], _, _ = VSCodeAdapter([user]).parse(legacy_file(user), 0, {})
    assert info.cwd is None


def test_roots_per_os(monkeypatch, tmp_path):
    home = tmp_path / "home"
    monkeypatch.setattr(vscode_module, "user_home", lambda: home)

    monkeypatch.setattr(vscode_module, "_platform", lambda: "darwin")
    support = home / "Library" / "Application Support"
    assert VSCodeAdapter().roots() == [support / "Code" / "User", support / "Code - Insiders" / "User"]

    monkeypatch.setattr(vscode_module, "_platform", lambda: "linux")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert VSCodeAdapter().roots() == [home / ".config" / "Code" / "User", home / ".config" / "Code - Insiders" / "User"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert VSCodeAdapter().roots()[0] == tmp_path / "xdg" / "Code" / "User"

    monkeypatch.setattr(vscode_module, "_platform", lambda: "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert VSCodeAdapter().roots() == [tmp_path / "Roaming" / "Code" / "User",
                                       tmp_path / "Roaming" / "Code - Insiders" / "User"]
    monkeypatch.delenv("APPDATA")
    assert VSCodeAdapter().roots()[0] == home / "AppData" / "Roaming" / "Code" / "User"


def test_insiders_root_is_discovered(monkeypatch, tmp_path):
    monkeypatch.setattr(vscode_module, "_platform", lambda: "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    shutil.copytree(FIXTURES, tmp_path / "Roaming" / "Code - Insiders" / "User")
    names = {p.name for p in VSCodeAdapter().discover()}
    assert f"{LOG}.jsonl" in names and f"{LEGACY}.json" in names


def test_missing_root_discovers_nothing(tmp_path):
    assert list(VSCodeAdapter([tmp_path / "nowhere"]).discover()) == []


def test_registry_loads_by_host_name(user):
    assert isinstance(load_adapter("vscode"), VSCodeAdapter)
    register_adapter("vscode", lambda: VSCodeAdapter([user]))
    try:
        assert f"{LOG}.jsonl" in {p.name for p in load_adapter("vscode").discover()}
    finally:
        unregister_adapter("vscode")


def test_sources_are_never_modified(user):
    adapter = VSCodeAdapter([user])
    watched = sorted(p for p in user.rglob("*") if p.is_file())
    before = {p: fingerprint(p) for p in watched}
    for path in adapter.discover():
        state: dict = {}
        adapter.parse(path, 0, state)
        adapter.parse(path, 0, state)
    assert sorted(p for p in user.rglob("*") if p.is_file()) == watched
    assert {p: fingerprint(p) for p in watched} == before


def test_long_paths(tmp_path):
    deep = tmp_path
    while len(str(deep)) < 300:
        deep = deep / ("d" * 40)
    target = deep / "workspaceStorage" / "1a2b3c" / "chatSessions"
    os.makedirs(fs_path(target), exist_ok=True)
    for source, dest in ((legacy_file(FIXTURES), target / f"{LEGACY}.json"),
                         (FIXTURES / "workspaceStorage" / "1a2b3c" / "workspace.json", target.parent / "workspace.json")):
        with open(fs_path(source), "rb") as src, open(fs_path(dest), "wb") as dst:
            dst.write(src.read())
    adapter = VSCodeAdapter([deep])
    [path] = list(adapter.discover())
    [info], turns, _ = adapter.parse(path, 0, {})
    assert info.cwd == "/work/demo project" and len(turns) == 10
