"""Session history: search past agent sessions, keep facts from them, and contain poisoned turns.

AtMem reads the session files that Claude Code, Codex and other agent hosts
already write (read-only, after the user says yes per host), keeps a redacted
full-text index in ``<ATMEM_HOME>/history/history.db`` and serves it to agents
through the ``search_history``, ``read_history``, ``history_sessions`` and
``history_append`` MCP tools. Nothing here is imported by ``import atmem``.
"""
