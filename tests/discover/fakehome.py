"""A made-up home folder with every agent and provider kind ``atmem discover`` knows.

Secrets in here are fake but shaped like real keys, so the tests can check
they never appear in any output.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

SECRET = "m0-fakeSECRET9x8y7z6w5v4u3t2s1r"
LETTA_SECRET = "lk-zz1234567890SECRETabcdefqq"
SECRET_PROJECT = "Project-Hydra-Private"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _json(path: Path, value) -> Path:
    return _write(path, json.dumps(value, indent=2))


def _jsonl(path: Path, rows: list[dict]) -> Path:
    return _write(path, "\n".join(json.dumps(r) for r in rows) + "\n")


def _ts(days_ago: float = 2) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _sqlite(path: Path, script: str, rows: list[tuple[str, tuple]] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(script)
    for sql, values in rows:
        db.execute(sql, values)
    db.commit()
    db.close()


def app_dirs(home: Path) -> list[Path]:
    """Electron app-data roots for every platform, so the fixture works on any OS."""
    return [home / "Library" / "Application Support", home / ".config", home / "AppData" / "Roaming"]


def build(home: Path, *, with_atmem: bool = True) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    project = home / "work" / SECRET_PROJECT
    project.mkdir(parents=True)
    # ------------------------------------------------------------ Claude Code
    _json(home / ".claude.json", {
        "mcpServers": {
            "atmem": {"type": "stdio", "command": "python3", "args": ["-m", "atmem", "mcp"]},
            "mem0": {"type": "http", "url": "https://mcp.mem0.ai/mcp", "headers": {"Authorization": f"Bearer {SECRET}"}},
            "github": {"type": "stdio", "command": "github-mcp-server", "args": ["stdio"]},
        },
        "projects": {str(project): {"mcpServers": {
            "memory": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]}}}},
    })
    _write(home / ".claude" / "CLAUDE.md", "# Personal rules\nUse uv.\n")
    _write(home / ".claude" / "projects" / "-work-a" / "memory" / "MEMORY.md", "- user prefers pnpm\n")
    _write(home / ".claude" / "projects" / "-work-a" / "memory" / "build.md", "build notes\n")
    session = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
    base = {"cwd": str(project), "sessionId": session, "version": "2.1.0", "gitBranch": "main"}
    _jsonl(home / ".claude" / "projects" / "-work-a" / f"{session}.jsonl", [
        {**base, "type": "user", "uuid": "u1", "timestamp": _ts(), "message": {"role": "user", "content": "private prompt text"}},
        {**base, "type": "assistant", "uuid": "a1", "timestamp": _ts(), "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "mcp__atmem__search_memory", "input": {"query": "private query"}},
            {"type": "tool_use", "id": "t2", "name": "mcp__mem0__add_memory", "input": {"text": "private memory"}},
            {"type": "tool_use", "id": "t3", "name": "Bash", "input": {"command": "ls"}}]}},
    ])
    # ------------------------------------------------------------------ Codex
    _write(home / ".codex" / "config.toml", f"""
[mcp_servers.atmem]
command = "atmem"
args = ["mcp"]
env = {{ ATMEM_AGENT_ID = "codex" }}

[mcp_servers.mem0]
command = "uvx"
args = ["mem0-mcp-server"]
env = {{ MEM0_API_KEY = "{SECRET}" }}
""")
    _write(home / ".codex" / "AGENTS.md", "Codex rules\n")
    _write(home / ".codex" / "memories" / "note.md", "codex memory\n")
    codex_session = "7c6b5a49-3827-4165-9054-a3b2c1d0e9f8"
    day = datetime.now(timezone.utc) - timedelta(days=2)
    _jsonl(home / ".codex" / "sessions" / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}" / f"rollout-{day:%Y-%m-%dT%H-%M-%S}-{codex_session}.jsonl", [
        {"timestamp": _ts(), "type": "session_meta", "payload": {"id": codex_session, "cwd": str(project), "timestamp": _ts()}},
        {"timestamp": _ts(), "type": "response_item", "payload": {"type": "function_call", "call_id": "c1",
                                                                  "name": "mcp__atmem__memory_recall", "arguments": "{\"q\": \"private\"}"}},
        {"timestamp": _ts(), "type": "response_item", "payload": {"type": "function_call", "call_id": "c2",
                                                                  "name": "mem0__search_memories", "arguments": "{}"}},
    ])
    # ------------------------------------------------------------- Gemini CLI
    _json(home / ".gemini" / "settings.json", {"mcpServers": {"zep": {"httpUrl": "https://mcp.getzep.com/mcp"}}})
    _write(home / ".gemini" / "GEMINI.md", "## Gemini Added Memories\n- likes tea\n")
    # ------------------------------------------------------------ Antigravity
    _json(home / ".gemini" / "config" / "mcp_config.json",
          {"mcpServers": {"supermemory": {"serverUrl": "https://mcp.supermemory.ai/mcp"}}})
    _write(home / ".gemini" / "config" / "rules" / "style.md", "rule\n")
    _json(home / ".gemini" / "antigravity" / "knowledge" / "k1" / "metadata.json", {"title": "private knowledge"})
    # ---------------------------------------------------- GitHub Copilot CLI
    _json(home / ".copilot" / "mcp-config.json", {"mcpServers": {"letta": {
        "type": "local", "command": "npx", "args": ["-y", "@letta-ai/letta-mcp-server"], "tools": ["*"],
        "env": {"LETTA_API_KEY": LETTA_SECRET}}}})
    _write(home / ".copilot" / "copilot-instructions.md", "copilot rules\n")
    _jsonl(home / ".copilot" / "session-state" / "s-1" / "events.jsonl", [
        {"type": "session.start", "data": {"sessionId": "s-1"}, "id": "e1", "timestamp": _ts()}])
    # ------------------------------------------------- VS Code and Cursor apps
    for app in app_dirs(home):
        _json(app / "Code" / "User" / "mcp.json", {"servers": {
            "basic-memory": {"type": "stdio", "command": "uvx", "args": ["basic-memory", "mcp"]}}})
        _write(app / "Code" / "User" / "prompts" / "team.instructions.md", "team\n")
        _json(app / "Code" / "User" / "profiles" / "p1" / "mcp.json", {"servers": {
            "chroma": {"type": "stdio", "command": "uvx", "args": ["chroma-mcp"]}}})
        (app / "Cursor").mkdir(parents=True, exist_ok=True)
    _json(home / ".cursor" / "mcp.json", {"mcpServers": {
        "cognee": {"command": "uvx", "args": ["cognee-mcp"]},
        "hindsight": {"command": "npx", "args": ["-y", "mcp-remote", "https://api.hindsight.ai/mcp"]},
        "redis-memory": {"command": "agent-memory", "args": ["mcp"]},
        "graphiti": {"url": "http://localhost:8000/sse"},
        "cocomem": {"command": "npx", "args": ["-y", "cocomem-mcp"]},
        "byterover": {"command": "npx", "args": ["-y", "byterover-mcp"]},
        "atmem-gateway": {"command": "atmem", "args": ["gateway", "mcp"]},
        "docs": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
        "notes": {"command": "node", "args": ["server.js"]},
    }})
    # ------------------------------------------------------------- OpenClaw
    _json(home / ".openclaw" / "openclaw.json", {"plugins": {"slots": {"memory": "memory-atmem"}}, "mcp": {"servers": {}}})
    _write(home / ".openclaw" / "workspace" / "MEMORY.md", "openclaw memory\n")
    _write(home / ".openclaw" / "workspace" / "memory" / "2026-12-01.md", "daily\n")
    _write(home / ".openclaw" / "workspace" / "AGENTS.md", "openclaw rules\n")
    _write(home / ".openclaw" / "agents" / "main" / "sessions" / "s1.jsonl", "{}\n")
    # --------------------------------------------------------------- Hermes
    _write(home / ".hermes" / "config.yaml", "model:\n  default: x\nmemory:\n  provider: mem0\nmcp_servers:\n"
                                             "  openmemory:\n    url: http://localhost:8765/mcp/openmemory\n")
    _write(home / ".hermes" / "memories" / "MEMORY.md", "hermes memory\n")
    _write(home / ".hermes" / "sessions" / "s1.json", "{}\n")
    _write(home / ".hermes" / ".env", f"MEM0_API_KEY={SECRET}\n")
    # --------------------------------------------------------- project files
    _json(project / ".mcp.json", {"mcpServers": {"qdrant": {"command": "uvx", "args": ["mcp-server-qdrant"]}}})
    _write(project / "AGENTS.md", "shared project rules\n")
    _write(project / "CLAUDE.md", "project claude rules\n")
    _write(project / ".cursor" / "rules" / "style.mdc", "cursor rule\n")
    # ---------------------------------------------------------- local stores
    _sqlite(home / ".mem0" / "history.db",
            "CREATE TABLE history(id TEXT, memory_id TEXT, old_memory TEXT, new_memory TEXT, event TEXT, "
            "created_at TEXT, is_deleted INTEGER);",
            [("INSERT INTO history VALUES(?,?,?,?,?,?,?)", (f"h{i}", f"m{i % 3}", None, "private mem0 text",
                                                             "ADD" if i < 3 else "UPDATE", _ts(), 0)) for i in range(5)])
    _write(home / ".mem0" / "migrations_qdrant" / "collection" / "mem0" / "storage.sqlite", "x")
    _write(home / ".mem0" / "config.json", json.dumps({"api_key": SECRET}))
    _write(home / ".chroma" / "chroma.sqlite3", "x")
    _write(home / ".lancedb" / "t.lance" / "data.bin", "x")
    _write(home / ".basic-memory" / "memory.db", "x")
    if with_atmem:
        _atmem(home)
    return project


def _atmem(home: Path) -> None:
    root = home / ".atmem"
    db = root / "memory" / "memories.db"
    saved = os.environ.get("ATMEM_HOME")
    os.environ["ATMEM_HOME"] = str(root)
    try:
        from atmem import Memory

        # A plaintext store, so this fixture can edit rows with sqlite3.
        memory = Memory(db, auto_vectors=False, encrypted=False)
        texts = ["The user prefers pnpm.", "Deploys run on Fridays.", "Deploys run on Mondays.", "Office is in Berlin.",
                 "Old fact to supersede."]
        for text in texts:
            memory.remember("default", text, session_id="s1")
        memory.close()
        con = sqlite3.connect(db)
        columns = [row[1] for row in con.execute("PRAGMA table_info(records)")]
        picked = ", ".join("?" if c in ("id", "content", "content_normalized") else c for c in columns)
        for new_id, text in (("rec_dup_exact", "The user prefers pnpm."), ("rec_dup_near", "the user prefers PNPM!")):
            con.execute(f"INSERT INTO records({', '.join(columns)}) SELECT {picked} FROM records "
                        "WHERE content='The user prefers pnpm.' LIMIT 1",
                        [new_id if c == "id" else text if c == "content" else text.lower()
                         for c in columns if c in ("id", "content", "content_normalized")])
        ids = [row[0] for row in con.execute("SELECT id FROM records ORDER BY created_at, rowid")]
        con.execute("UPDATE records SET fact_key='deploy_day' WHERE content LIKE 'Deploys run%'")
        con.execute("UPDATE records SET source_session_id=NULL, source_turn_id=NULL, episode_id=NULL WHERE content LIKE 'Office%'")
        con.execute("UPDATE records SET status='quarantined' WHERE content LIKE 'Old fact%'")
        con.execute("UPDATE records SET raw=? WHERE content LIKE 'Office%'", (json.dumps({"expires_at": "2020-01-01T00:00:00+00:00"}),))
        con.commit()
        con.execute("PRAGMA journal_mode=DELETE")
        con.close()
        from atmem.receipts.journal import Item, Journal

        vectors(Path(f"{db}.vectors.db"), ids[:4], active=("sentence-transformers", "bge-small-en"))
        journal = Journal(db)
        content = {rid: b"x" for rid in ids}
        for agent, op, rid in (("claude-code", "read", ids[0]), ("claude-code", "read", ids[1]),
                               ("codex", "read", ids[0]), ("codex", "write", ids[3]), ("claude-code", "read", ids[3])):
            journal.issue(subject="default", agent=agent, session="s", request=1, tool="search_memory", op=op,
                          policy={"grant": "ok"}, items=[Item(rid, content[rid], "title")])
        journal.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        journal.db.execute("PRAGMA journal_mode=DELETE")
        journal.db.close()
    finally:
        if saved is None:
            os.environ.pop("ATMEM_HOME", None)
        else:
            os.environ["ATMEM_HOME"] = saved
    for path in root.rglob("*.db"):
        con = sqlite3.connect(path)
        con.execute("PRAGMA journal_mode=DELETE")
        con.close()
    _json(root / "history.json", {"format": "atmem-history-config-v1", "hosts": {
        "claude": {"enabled": True, "consented_at": _ts(10), "decided_at": _ts(10)},
        "codex": {"enabled": False, "decided_at": _ts(10)}}})
    history = root / "history" / "history.db"
    from atmem.history.schema import SCHEMA

    _sqlite(history, SCHEMA, [
        ("INSERT INTO history_sessions(session_pk, host, native_id, started_at) VALUES(?,?,?,?)",
         ("claude:s", "claude", "s", _ts())),
        ("INSERT INTO history_turns(turn_id, session_pk, seq, ts, role, kind, tool_name, content, content_sha256) "
         "VALUES(?,?,?,?,?,?,?,?,?)", ("t1", "claude:s", 0, _ts(), "assistant", "tool_call",
                                        "mcp__atmem__memory_recall", "private", "x")),
        ("INSERT INTO history_turns(turn_id, session_pk, seq, ts, role, kind, tool_name, content, content_sha256) "
         "VALUES(?,?,?,?,?,?,?,?,?)", ("t2", "claude:s", 1, _ts(), "assistant", "tool_call",
                                        "mcp__mem0__search_memories", "private", "y")),
    ])
    for leftover in list(root.rglob("*-wal")) + list(root.rglob("*-shm")):
        leftover.unlink()


VECTOR_SCHEMA = """
CREATE TABLE vector_epochs(epoch_id TEXT PRIMARY KEY, subject_id TEXT, format TEXT, provider TEXT, model TEXT,
  model_version TEXT, identity_json TEXT, identity_sha256 TEXT, dimensions INTEGER, status TEXT, dirty INTEGER,
  entry_count INTEGER, created_at TEXT, activated_at TEXT, retired_at TEXT);
CREATE TABLE vector_subjects(subject_id TEXT PRIMARY KEY, active_epoch_id TEXT, updated_at TEXT);
CREATE TABLE vector_entries(epoch_id TEXT, subject_id TEXT, object_type TEXT, object_id TEXT, content_sha256 TEXT,
  status_at_index TEXT, dimensions INTEGER, vector BLOB, created_at TEXT);
"""


def vectors(path: Path, record_ids: list[str], *, active: tuple[str, str], retired: tuple[str, str] | None = None) -> None:
    """A vector index in AtMem's format: one active epoch (and optionally a retired one)."""
    path.unlink(missing_ok=True)
    epochs = [("e-active", active, "active")] + ([("e-retired", retired, "retired")] if retired else [])
    rows = []
    for epoch_id, (provider, model), status in epochs:
        identity = {"provider": provider, "model": model, "normalization": "l2", "version": "1"}
        rows.append(("INSERT INTO vector_epochs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (epoch_id, "default", "v1", provider, model, "1", json.dumps(identity), "sha256:x", 8, status, 0,
                      len(record_ids), _ts(), _ts(), None)))
    rows.append(("INSERT INTO vector_subjects VALUES(?,?,?)", ("default", "e-active", _ts())))
    rows += [("INSERT INTO vector_entries VALUES(?,?,?,?,?,?,?,?,?)",
              ("e-active", "default", "record", rid, "x", "active", 8, b"\0" * 32, _ts())) for rid in record_ids]
    _sqlite(path, VECTOR_SCHEMA, rows)


def snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    """Content hash, size and mtime of every file below ``root``."""
    import hashlib

    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            info = path.stat()
            result[str(path.relative_to(root))] = (hashlib.sha256(path.read_bytes()).hexdigest(), info.st_size,
                                                   info.st_mtime_ns)
    return result
