"""Each adapter maps every record type observed in real host files, and never fails on new ones."""

from __future__ import annotations

import json
from pathlib import Path

from atmem.history.adapters import available_hosts, load_adapter, register_adapter, unregister_adapter
from atmem.history.adapters.base import KINDS, ROLES, Adapter, SessionInfo, Turn
from atmem.history.adapters.claude import ClaudeAdapter
from atmem.history.adapters.codex import CodexAdapter

from .conftest import CLAUDE_FIXTURE, CLAUDE_SESSION, CODEX_FIXTURE, CODEX_SESSION


def parse_all(adapter, path: Path):
    state: dict = {}
    sessions, turns, offset = adapter.parse(path, 0, state)
    assert offset == path.stat().st_size
    return sessions, turns, state


def test_claude_maps_every_observed_record_type():
    adapter = ClaudeAdapter(CLAUDE_FIXTURE / "projects")
    path = next(p for p in adapter.discover() if p.stem == CLAUDE_SESSION)
    sessions, turns, state = parse_all(adapter, path)
    assert state.get("unknown_types") in (None, {})
    assert [(t.kind, t.role) for t in turns] == [
        ("context", "user"), ("context", "user"), ("prompt", "user"), ("answer", "assistant"),
        ("tool_call", "assistant"), ("tool_result", "tool"), ("tool_result", "tool"), ("prompt", "user"),
        ("context", "user"), ("answer", "assistant"), ("summary", "system"), ("compaction", "system"),
        ("summary", "user"),
    ]
    assert [t.seq for t in turns] == list(range(len(turns)))
    assert all(t.kind in KINDS and t.role in ROLES and t.host == "claude" for t in turns)
    # Thinking blocks are never stored.
    assert not any("private reasoning" in t.content for t in turns)
    call = next(t for t in turns if t.kind == "tool_call")
    assert call.tool_name == "Bash" and "kubectl logs" in call.content
    assert next(t for t in turns if t.kind == "tool_result").tool_name == "Bash"
    assert sessions[-1].title == "Fix falcon deploy E4211"
    assert any(s.cwd == "/home/dev/projects/falcon" and s.git_branch == "main" for s in sessions)
    assert sessions[0].started_at == "2026-12-01T09:00:00Z"
    assert all(t.native_id and t.src_offset is not None and t.src_len for t in turns)


def test_claude_subagent_is_a_child_session():
    adapter = ClaudeAdapter(CLAUDE_FIXTURE / "projects")
    path = next(p for p in adapter.discover() if "subagents" in p.parts)
    sessions, turns, _ = parse_all(adapter, path)
    assert sessions[0].native_session == "a1b2c3d4e5f60718"
    assert sessions[0].parent_native_session == CLAUDE_SESSION
    assert [t.kind for t in turns] == ["prompt", "answer"]


def test_codex_maps_every_observed_record_type():
    adapter = CodexAdapter(CODEX_FIXTURE)
    path = next(adapter.discover())
    sessions, turns, state = parse_all(adapter, path)
    assert state.get("unknown_types") in (None, {})
    assert sessions[0] == SessionInfo("codex", CODEX_SESSION, None, "/home/dev/projects/falcon", "main",
                                      "2026-12-02T10:00:00Z", None)
    kinds = [t.kind for t in turns]
    assert kinds.count("prompt") == 2 and kinds.count("answer") == 2
    assert kinds.count("tool_call") == 2 and kinds.count("tool_result") == 4
    assert kinds.count("compaction") == 1 and kinds.count("context") == 3
    compaction = next(t for t in turns if t.kind == "compaction")
    assert "600s" in compaction.content and "replacement copy" not in compaction.content
    assert not any("developer instructions" in t.content for t in turns)
    assert not any("encrypted" in t.content for t in turns)
    patch = next(t for t in turns if t.tool_name == "apply_patch" and t.kind == "tool_result")
    assert "Patched" in patch.content


def test_unknown_records_are_counted_not_fatal(tmp_path):
    path = tmp_path / "projects" / "p" / "s1.jsonl"
    path.parent.mkdir(parents=True)
    rows = [{"type": "brand-new-type", "x": 1}, {"type": "user", "uuid": "u", "message": {"content": "hello there"}}]
    path.write_bytes(b"not json\n[1,2]\n" + b"".join(json.dumps(r).encode() + b"\n" for r in rows))
    state: dict = {}
    _, turns, _ = ClaudeAdapter(tmp_path / "projects").parse(path, 0, state)
    assert [t.content for t in turns] == ["hello there"]
    assert state["unknown_types"] == {"<unparsed>": 1, "<not-object>": 1, "brand-new-type": 1}


def test_partial_last_line_waits_and_crlf_is_read(tmp_path):
    path = tmp_path / "projects" / "p" / "s2.jsonl"
    path.parent.mkdir(parents=True)
    first = json.dumps({"type": "user", "uuid": "a", "message": {"content": "first line"}}).encode() + b"\r\n"
    second = json.dumps({"type": "user", "uuid": "b", "message": {"content": "second line"}}).encode()
    path.write_bytes(first + second[:20])
    adapter = ClaudeAdapter(tmp_path / "projects")
    state: dict = {}
    _, turns, offset = adapter.parse(path, 0, state)
    assert [t.content for t in turns] == ["first line"] and offset == len(first)
    path.write_bytes(first + second + b"\n")
    _, turns, offset = adapter.parse(path, offset, state)
    assert [(t.content, t.seq) for t in turns] == [("second line", 1)]
    assert offset == path.stat().st_size


def test_registry_finds_adapters_by_host_name():
    assert isinstance(load_adapter("claude"), ClaudeAdapter)
    assert isinstance(load_adapter("codex"), CodexAdapter)
    assert load_adapter("no-such-host") is None and load_adapter("base") is None
    assert {"claude", "codex"} <= set(available_hosts())

    class Fake:
        host = "fake"

        def roots(self):
            return []

        def discover(self):
            return iter(())

        def parse(self, path, start_offset, state):
            return [], [], 0

    register_adapter("fake", Fake)
    try:
        assert isinstance(load_adapter("fake"), Fake)
        assert isinstance(load_adapter("fake"), Adapter)
        assert "fake" in available_hosts()
    finally:
        unregister_adapter("fake")


def test_turn_and_session_shapes_are_the_fixed_interface():
    turn = Turn("api", "s", 0, None, None, "user", "prompt", "x")
    assert turn.tool_name is None and turn.src_offset is None and turn.src_len is None
    info = SessionInfo("api", "s", None, None, None, None)
    assert info.parent_native_session is None


def test_format_probe_prints_structure_never_content():
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[2] / "scripts" / "history_format_probe.py"
    for host, root in (("claude", CLAUDE_FIXTURE), ("codex", CODEX_FIXTURE)):
        out = subprocess.run([sys.executable, str(script), host, "--root", str(root)], capture_output=True,
                             text=True, check=True).stdout
        assert "[types]" in out and "[keys]" in out
        for private in ("falcon", "E4211", "orca", "/home/dev", CLAUDE_SESSION, CODEX_SESSION, "2026-12"):
            assert private not in out
    claude = subprocess.run([sys.executable, str(script), "claude", "--root", str(CLAUDE_FIXTURE)],
                            capture_output=True, text=True, check=True).stdout
    assert "system/compact_boundary" in claude and "user/user:tool_result" in claude
