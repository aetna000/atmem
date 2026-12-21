"""Antigravity (agy CLI and 2.0 app) conversations flow through the indexer into search, and re-syncs upsert."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from atmem.history.adapters import register_adapter, unregister_adapter
from atmem.history.adapters.antigravity import AntigravityAdapter

FIXTURES = Path(__file__).resolve().parents[1] / "history_adapters" / "fixtures" / "antigravity" / "1.5"
CLI_SESSION = "1a2b3c4d-0000-4000-8000-00000000000a"
APP_PARENT = "3c4d5e6f-0000-4000-8000-00000000000c"
APP_CHILD = "4d5e6f70-0000-4000-8000-00000000000d"


def _turns(store) -> list[dict]:
    rows = store.db.execute("SELECT t.turn_id, t.seq, t.kind, t.tool_name, t.content, t.index_text, s.native_id "
                            "FROM history_turns t JOIN history_sessions s USING(session_pk) "
                            "WHERE s.host='antigravity' ORDER BY s.native_id, t.seq")
    return [dict(r) for r in rows]


def _sessions(store) -> dict[str, dict]:
    rows = store.db.execute("SELECT native_id, title, cwd, parent_session_pk, turn_count FROM history_sessions "
                            "WHERE host='antigravity'")
    return {r["native_id"]: dict(r) for r in rows}


def test_antigravity_sessions_index_and_reindex_stably(hist):
    home = hist.root / "agy-home"
    shutil.copytree(FIXTURES, home)
    register_adapter("antigravity", lambda: AntigravityAdapter(home))
    try:
        hist.consent("antigravity")
        indexer = hist.indexer()
        report = indexer.sync(hosts=["antigravity"])
        assert report["hosts"]["antigravity"].get("error") is None, report
        first = _turns(indexer.store)
        # 15 + 2 + 5 + 4 turns, minus the SYSTEM_MESSAGE that only held AtMem's own brief.
        assert len(first) == 25
        contents = " ".join(t["content"] for t in first)
        assert "earlier sessions in heron" not in contents  # <atmem-history-brief> is dropped on ingest
        assert "private reasoning" not in contents and "hidden chain of thought" not in contents
        context = [t for t in first if t["kind"] == "context"]
        assert context and all(t["index_text"] == "" for t in context)  # context is stored, not indexed

        sessions = _sessions(indexer.store)
        assert set(sessions) == {CLI_SESSION, "2b3c4d5e-0000-4000-8000-00000000000b", APP_PARENT, APP_CHILD}
        assert sessions[CLI_SESSION]["title"] == "Fix heron arm64 build error H7302"
        assert sessions[CLI_SESSION]["cwd"] == "/home/dev/projects/heron"
        assert sessions[APP_CHILD]["parent_session_pk"] and sessions[APP_CHILD]["cwd"] == "/home/dev/projects/falcon"

        hits = indexer.store.search("H7302 NEON", hosts=["antigravity"])
        assert hits and all(hit.get("host", "antigravity") == "antigravity" for hit in hits)

        assert indexer.sync(hosts=["antigravity"])["hosts"]["antigravity"]["changed"] == 0
        indexer.sync(hosts=["antigravity"], full=True)
        assert _turns(indexer.store) == first

        path = home / ".gemini" / "antigravity-cli" / "brain" / CLI_SESSION / ".system_generated" / "logs" / \
            "transcript_full.jsonl"
        with open(path, "ab") as stream:
            stream.write(json.dumps({"type": "PLANNER_RESPONSE", "step_index": 12, "created_at": "2026-12-03T11:09:00Z",
                                     "source": "MODEL", "status": "DONE", "content": "The ospreyfix landed in NOTES.md.",
                                     "thinking": "do not keep"}).encode() + b"\n")
        indexer.sync(hosts=["antigravity"])
        after = _turns(indexer.store)
        assert len(after) == len(first) + 1
        assert [t["turn_id"] for t in after if t["native_id"] == CLI_SESSION][:-1] == \
            [t["turn_id"] for t in first if t["native_id"] == CLI_SESSION]
        assert indexer.store.search("ospreyfix", hosts=["antigravity"])
    finally:
        unregister_adapter("antigravity")
