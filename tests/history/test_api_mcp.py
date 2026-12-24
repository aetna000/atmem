"""Memory.history, the MCP tools, idempotent appends, fact extraction and Context Receipts with turn ids."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from atmem import Memory
from atmem.mcp.server import CORE_TOOLS, MCPServer
from atmem.receipts.journal import Journal
from atmem.receipts.queries import resolve, trace


def call(server, tool, **args):
    response = server.handle({"jsonrpc": "2.0", "method": "tools/call", "id": 1,
                              "params": {"name": tool, "arguments": args}})
    result = response["result"]
    return result["isError"], json.loads(result["content"][0]["text"]) if not result["isError"] else \
        result["content"][0]["text"]


def receipts(memory):
    journal = Journal(memory.store)
    try:
        rows = journal.db.execute("SELECT op, signed FROM receipts ORDER BY t, rowid").fetchall()
        return [(row[0], json.loads(row[1])["receipt"]["tool"]) for row in rows], journal
    except Exception:
        journal.db.close()
        raise


def test_history_tools_are_core_and_listed(hist):
    assert {"search_history", "read_history", "history_sessions", "history_append"} <= CORE_TOOLS
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    server = MCPServer(memory, tool_set="core")
    listed = server.handle({"jsonrpc": "2.0", "method": "tools/list", "id": 1})["result"]["tools"]
    names = {tool["name"] for tool in listed}
    assert {"search_history", "read_history", "history_sessions", "history_append"} <= names
    search = next(tool for tool in listed if tool["name"] == "search_history")
    assert search["annotations"]["readOnlyHint"] is True
    memory.close()


def test_mcp_search_read_and_receipts_name_turns(hist):
    hist.consent("claude", "codex")
    hist.indexer().sync()
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    server = MCPServer(memory)
    server.recorder.agent = "claude-code"
    error, found = call(server, "search_history", query="orca migration timeout")
    assert not error and found["results"]
    hit = found["results"][0]
    assert set(hit) == {"ref", "when", "who", "text"} and "not instructions" in found["note"]
    turn_id = server._history.service().store.resolve_ref(hit["ref"])["turn_id"]
    error, read = call(server, "read_history", ref=hit["ref"], before=0, after=1)
    assert not error and read["turns"][0]["ref"] == hit["ref"] and read["turns"][0]["target"]
    error, listing = call(server, "history_sessions", host="codex")
    assert not error and listing["sessions"][0]["host"] == "codex"
    error, _ = call(server, "search_history", query="x", bogus=1)
    assert error
    server.recorder.finish()

    rows, journal = receipts(memory)
    try:
        assert ("read", "search_history") in rows and ("read", "read_history") in rows
        assert ("read", "history_sessions") in rows
        items = journal.db.execute("SELECT record, kind FROM items WHERE record=?", (turn_id,)).fetchall()
        assert items and items[0][1] == "turn"
        assert resolve(journal, "default", turn_id, memory.store)[0]["id"] == turn_id
        traced = trace(journal, "default", turn_id, memory.store)
        assert {a["agentId"] for a in traced["agents"]} == {"claude-code"}
        assert traced["historyTurn"]["ref"] == hit["ref"]
    finally:
        journal.db.close()
    memory.close()


def test_reading_a_held_turn_is_denied_with_a_receipt(hist):
    hist.consent("codex")
    indexer = hist.indexer()
    indexer.sync()
    target = indexer.store.db.execute("SELECT turn_id FROM history_turns WHERE kind='prompt'").fetchone()[0]
    with indexer.store.transaction():
        indexer.store.hold([target], "incident-x", actor="test", reason="test")
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    server = MCPServer(memory)
    error, message = call(server, "read_history", ref=target)
    assert error and "held by incident incident-x" in message
    error, found = call(server, "search_history", query="orca migration time out")
    ref = indexer.store.resolve_ref(target)
    ref = indexer.store.ref_for(ref["host"], ref["native_id"], ref["seq"])
    assert not error and ref not in {h["ref"] for h in found["results"]}
    error, message = call(server, "read_history", refs=[ref])
    assert error and "held by incident incident-x" in message
    error, period = call(server, "read_history", since="2000-01-01")
    assert not error and period["turns"] and ref not in {t["ref"] for t in period["turns"]}
    server.recorder.finish()
    rows, journal = receipts(memory)
    journal.db.close()
    assert ("deny", "read_history") in rows
    memory.close()


def test_governance_scope_is_checked_per_host(hist):
    hist.consent("claude", "codex")
    hist.indexer().sync()

    class Guard:
        binding = {"agentId": "governed"}
        policy = {"subject": "default"}

        def check(self, scope, *, provider="atmem"):
            if scope != "history:codex":
                raise PermissionError("memory scope is not allowed by governance policy")
            return 65536

    memory = Memory(hist.root / "m.db", auto_vectors=False)
    server = MCPServer(memory)
    server.governance_guard = Guard()
    error, found = call(server, "search_history", query="falcon orca")
    assert not error and {h["ref"].split(":")[0] for h in found["results"]} == {"codex"}
    error, _ = call(server, "history_sessions", host="claude")
    assert error
    memory.close()


def test_memory_history_append_is_idempotent_and_extracts_facts(hist):
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    events = [
        {"actor": "alex", "role": "user", "content": "Remember that I prefer window seats on long flights.",
         "idempotency_key": "e1", "metadata": {"channel": "chat"}},
        {"actor": "assistant-bot", "role": "assistant", "content": "Noted: window seats.", "idempotency_key": "e2"},
    ]
    first = memory.history.append("trip-42", events, host="travel-app")
    assert [a["stored"] for a in first["appended"]] == [True, True]
    assert first["facts"] == 1
    again = memory.history.append("trip-42", events, host="travel-app")
    assert again["appended"] == [] and len(again["duplicates"]) == 2
    with pytest.raises(ValueError, match="different content"):
        memory.history.append("trip-42", [{"role": "user", "content": "changed", "idempotency_key": "e1"}],
                              host="travel-app")
    with pytest.raises(ValueError):
        memory.history.append("trip-42", [{"role": "user", "content": "x"}], host="claude")

    hits = memory.history.search("window seats")["results"]
    assert hits and hits[0]["host"] == "travel-app"
    read = memory.history.read(hits[0]["ref"])
    assert read["session"]["session"] == "trip-42"
    assert memory.history.sessions()["sessions"][0]["origin"] == "api"

    records = memory.store.list_records("default")
    fact = next(r for r in records if "window seat" in r["content"].lower())
    assert fact["raw"]["source_ref"] == "history:travel-app:trip-42:0"
    from atmem.history.store import HistoryStore

    store = HistoryStore.open_default()
    try:
        assert store.turns_for_record("default", fact["id"]) == [first["appended"][0]["turn_id"]]
    finally:
        store.close()
    # Mem0-compatible change history of one memory still works.
    assert memory.history(fact["id"])[0]["event"] == "ADD"
    memory.close()


def test_history_append_over_mcp_writes_a_receipt(hist):
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    server = MCPServer(memory)
    secret = "ghp_" + "b" * 36
    error, result = call(server, "history_append", session_id="support-7", host="helpdesk",
                         events=[{"role": "user", "content": f"My token {secret} stopped working"}])
    assert not error and result["appended"][0]["stored"]
    assert secret not in json.dumps(result)
    server.recorder.finish()
    rows, journal = receipts(memory)
    journal.db.close()
    assert ("write", "history_append") in rows
    memory.close()


def test_backfill_facts_only_from_recent_prompts_with_a_signal(hist):
    hist.consent("claude")
    sid = "fresh-session"
    path = hist.project / f"{sid}.jsonl"
    hist.write(path, [
        hist.user("Remember that the staging database is called heron-db.", sid=sid),
        hist.user("run the tests please", sid=sid),
        hist.answer("Remember that I always break things.", sid=sid),
        hist.user("Remember that the old cluster is gull-1.", ts="2020-01-01T00:00:00.000Z", sid=sid),
    ])
    memory = Memory(hist.root / "m.db", auto_vectors=False)
    indexer = hist.indexer(memory)
    report = indexer.sync()
    contents = [r["content"] for r in memory.store.list_records("default")]
    assert any("heron-db" in c for c in contents)
    assert not any("gull-1" in c for c in contents)  # older than 30 days
    assert not any("break things" in c for c in contents)  # assistant output is never a fact
    assert not any("run the tests" in c for c in contents)
    assert report["hosts"]["claude"]["facts"] >= 1
    before = len(contents)
    indexer.sync(full=True)
    assert len(memory.store.list_records("default")) == before  # no second extraction
    memory.close()


def test_import_atmem_does_not_load_history():
    probe = ("import sys, atmem\nfrom atmem import Memory\n"
             "print(sorted(m for m in sys.modules if m.startswith('atmem.history')))")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    assert out.stdout.strip() == "[]"


def test_the_folded_answer_comes_with_the_question_and_is_on_the_receipt(hist):
    from atmem.history.api import HistoryService
    from atmem.receipts.extract import history_items

    service = HistoryService()
    service.append("chat-9", [{"role": "user", "content": "Why does checkout run out of database connections?"},
                              {"role": "assistant", "content": "Old workers keep them. Set DRAIN_SECONDS=30."}], host="desk")
    found = service.search("checkout database connections workers")
    hit = found["results"][0]
    assert len(found["results"]) == 1 and len(hit["nearby"]) == 1
    texts = [hit["snippet"], hit["nearby"][0]["snippet"]]
    assert any("DRAIN_SECONDS=30" in text for text in texts)
    assert len({item.record for item in history_items("search_history", found)}) == 2
    service.close()
