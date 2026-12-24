"""Tables of the session-history index (``<ATMEM_HOME>/history/history.db``).

Raw turns live here, apart from the memory records: millions of turns must
not crowd memory search, and memory never accepts agent output as a fact.
Facts extracted from turns are ordinary memory records linked back through
``history_facts``.
"""

from __future__ import annotations

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS history_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS history_sources(
  source_id TEXT PRIMARY KEY,
  host TEXT NOT NULL,
  path TEXT NOT NULL,
  file_id TEXT,
  size INTEGER NOT NULL DEFAULT 0,
  mtime_ns INTEGER NOT NULL DEFAULT 0,
  offset INTEGER NOT NULL DEFAULT 0,
  head_sha256 TEXT,
  state TEXT NOT NULL DEFAULT 'active',
  missing_scans INTEGER NOT NULL DEFAULT 0,
  unknown_types TEXT NOT NULL DEFAULT '{}',
  parse_state TEXT NOT NULL DEFAULT '{}',
  indexed_at TEXT
);
CREATE INDEX IF NOT EXISTS history_sources_host ON history_sources(host, state);
CREATE TABLE IF NOT EXISTS history_sessions(
  session_pk TEXT PRIMARY KEY,
  host TEXT NOT NULL,
  native_id TEXT NOT NULL,
  parent_session_pk TEXT,
  agent_id TEXT,
  project_key TEXT,
  cwd TEXT,
  git_branch TEXT,
  title TEXT,
  started_at TEXT,
  ended_at TEXT,
  turn_count INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'file',
  UNIQUE(host, native_id)
);
CREATE INDEX IF NOT EXISTS history_sessions_project ON history_sessions(project_key, ended_at);
CREATE TABLE IF NOT EXISTS history_turns(
  turn_id TEXT PRIMARY KEY,
  session_pk TEXT NOT NULL,
  source_id TEXT,
  seq INTEGER NOT NULL,
  ts TEXT,
  role TEXT NOT NULL,
  kind TEXT NOT NULL,
  tool_name TEXT,
  content TEXT NOT NULL,
  src_offset INTEGER,
  src_len INTEGER,
  index_text TEXT NOT NULL DEFAULT '',
  content_sha256 TEXT NOT NULL,
  redactions TEXT NOT NULL DEFAULT '{}',
  metadata TEXT
);
CREATE INDEX IF NOT EXISTS history_turns_session ON history_turns(session_pk, seq);
CREATE INDEX IF NOT EXISTS history_turns_source ON history_turns(source_id);
CREATE INDEX IF NOT EXISTS history_turns_ts ON history_turns(ts);
CREATE VIRTUAL TABLE IF NOT EXISTS history_fts USING fts5(
  index_text, tool_name, content='history_turns', content_rowid='rowid', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS history_turns_ai AFTER INSERT ON history_turns BEGIN
  INSERT INTO history_fts(rowid, index_text, tool_name) VALUES (new.rowid, new.index_text, coalesce(new.tool_name, ''));
END;
CREATE TRIGGER IF NOT EXISTS history_turns_ad AFTER DELETE ON history_turns BEGIN
  INSERT INTO history_fts(history_fts, rowid, index_text, tool_name)
  VALUES ('delete', old.rowid, old.index_text, coalesce(old.tool_name, ''));
END;
CREATE TRIGGER IF NOT EXISTS history_turns_au AFTER UPDATE OF index_text, tool_name ON history_turns BEGIN
  INSERT INTO history_fts(history_fts, rowid, index_text, tool_name)
  VALUES ('delete', old.rowid, old.index_text, coalesce(old.tool_name, ''));
  INSERT INTO history_fts(rowid, index_text, tool_name) VALUES (new.rowid, new.index_text, coalesce(new.tool_name, ''));
END;
CREATE TABLE IF NOT EXISTS history_vectors(
  turn_id TEXT PRIMARY KEY,
  epoch TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  vector BLOB NOT NULL
);
CREATE TRIGGER IF NOT EXISTS history_vectors_ad AFTER DELETE ON history_turns BEGIN
  DELETE FROM history_vectors WHERE turn_id=old.turn_id;
END;
CREATE TABLE IF NOT EXISTS history_holds(
  turn_id TEXT NOT NULL,
  incident TEXT NOT NULL,
  actor TEXT NOT NULL,
  reason TEXT,
  created_at TEXT NOT NULL,
  PRIMARY KEY(turn_id, incident)
);
CREATE INDEX IF NOT EXISTS history_holds_incident ON history_holds(incident);
CREATE TABLE IF NOT EXISTS history_facts(
  turn_id TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  record_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(turn_id, subject_id, record_id)
);
CREATE INDEX IF NOT EXISTS history_facts_record ON history_facts(subject_id, record_id);
CREATE TABLE IF NOT EXISTS history_fact_scan(turn_id TEXT PRIMARY KEY, scanned_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history_idempotency(
  session_pk TEXT NOT NULL,
  key TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  PRIMARY KEY(session_pk, key)
);
CREATE TABLE IF NOT EXISTS history_saved(
  agent TEXT NOT NULL,
  name TEXT NOT NULL,
  sql TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY(agent, name)
);
"""
