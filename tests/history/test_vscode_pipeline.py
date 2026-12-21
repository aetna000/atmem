"""VS Code Copilot Chat sessions flow through the indexer into search, and re-syncs upsert."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from atmem.history.adapters import register_adapter, unregister_adapter
from atmem.history.adapters.vscode import VSCodeAdapter

FIXTURES = Path(__file__).resolve().parents[1] / "history_adapters" / "fixtures" / "vscode" / "User"
LEGACY = "aaaa1111-0000-4000-8000-000000000001"


def _turns(store) -> list[dict]:
    rows = store.db.execute("SELECT t.turn_id, t.seq, t.kind, t.content FROM history_turns t "
                            "JOIN history_sessions s USING(session_pk) WHERE s.host='vscode' ORDER BY t.session_pk, t.seq")
    return [dict(r) for r in rows]


def test_vscode_sessions_index_and_reindex_stably(hist):
    user = hist.root / "vscode" / "Code" / "User"
    shutil.copytree(FIXTURES, user)
    register_adapter("vscode", lambda: VSCodeAdapter([user]))
    try:
        hist.consent("vscode")
        indexer = hist.indexer()
        indexer.sync(hosts=["vscode"])
        first = _turns(indexer.store)
        assert len(first) == 19
        hits = indexer.store.search("pytest", hosts=["vscode"])
        assert hits and all(hit.get("host", "vscode") == "vscode" for hit in hits)

        assert indexer.sync(hosts=["vscode"])["hosts"]["vscode"]["changed"] == 0
        indexer.sync(hosts=["vscode"], full=True)
        assert _turns(indexer.store) == first

        path = user / "workspaceStorage" / "1a2b3c" / "chatSessions" / f"{LEGACY}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["requests"][1]["response"].append({"value": " The fix is in parser.py."})
        path.write_text(json.dumps(data), encoding="utf-8")
        indexer.sync(hosts=["vscode"])
        after = _turns(indexer.store)
        assert len(after) == len(first)
        changed = [t for t in after if t["content"].startswith("One demo test fails.")]
        assert changed and changed[0]["content"].endswith("The fix is in parser.py.")
    finally:
        unregister_adapter("vscode")
