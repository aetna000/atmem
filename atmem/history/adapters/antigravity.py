"""Google Antigravity conversations: the ``agy`` CLI, the Antigravity 2.0 app and the IDE.

Each product keeps its own folder under ``<home>/.gemini`` (``GEMINI_CLI_HOME``
replaces the home directory, as for Gemini CLI)::

    <home>/.gemini/antigravity-cli/brain/<conversation>/.system_generated/logs/transcript_full.jsonl
    <home>/.gemini/antigravity/brain/...        (Antigravity 2.0 app)
    <home>/.gemini/antigravity-ide/brain/...    (Antigravity IDE)

``transcript_full.jsonl`` and ``transcript.jsonl`` hold the same records; the
second one cuts long fields short (``truncated_fields``). Only the full one is
read when it exists, so turns are not counted twice. ``logs/chunks`` holds the
same bytes split into 100 KiB pieces and ``logs/media`` the attachments; both
are ignored. Turn ids come from ``step_index``, so a session read from either
file keeps its ids.

One record per line: ``{type, step_index, created_at, source, status,
content, ...}``. ``USER_INPUT`` is a prompt (the text inside
``<USER_REQUEST>``); ``PLANNER_RESPONSE`` is the visible answer (never
``thinking``) plus one tool call per ``tool_calls`` entry; each ``GENERIC``
step is the result of the next pending tool call, in order;
``SYSTEM_MESSAGE`` is context the app adds (background task output,
reminders); ``CHECKPOINT`` is the summary written when the conversation is
compacted or a browser subagent hands back.

The project folder and title are not in the transcript. They come, best
effort, from the product folder: ``conversation_summaries.db`` (opened
read-only), then ``cache/conversation_metadata.json``, ``history.jsonl`` and
``.system_generated/subagents/*.json`` (which also names a subagent's
parent). Nothing is ever written.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterator
from urllib.parse import unquote, urlparse

from ._jsonl import count_unknown, iso, iter_records, next_seq, os_path, read_lines, short_json
from .base import SessionInfo, Turn

HOST = "antigravity"
GEMINI_DIR = ".gemini"
# CLI (agy), Antigravity 2.0 app, Antigravity IDE.
PRODUCT_DIRS = ("antigravity-cli", "antigravity", "antigravity-ide")
FULL = "transcript_full.jsonl"
TRUNCATED = "transcript.jsonl"
SUMMARIES_DB = "conversation_summaries.db"
METADATA_JSON = Path("cache") / "conversation_metadata.json"
PROMPT_HISTORY = "history.jsonl"
_SMALL_FILE = 8 * 1024 * 1024

_REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*(?:</USER_REQUEST>|\Z)", re.S)
_METADATA = re.compile(r"<ADDITIONAL_METADATA>.*?(?:</ADDITIONAL_METADATA>|\Z)", re.S)
# Each tool result starts with these bookkeeping lines.
_STEP_HEADER = re.compile(r"\A(?:[ \t]*(?:Created At|Completed At):[^\n]*\n)+")
_COMPACTION = re.compile(r"^#{1,3} Resuming from a compaction", re.M)


def _home() -> Path:
    from atmem.home.layout import user_home

    return user_home()


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def uri_path(uri: Any) -> str | None:
    """A local folder for a ``file://`` workspace URI (or a plain path), else None."""
    if not isinstance(uri, str) or not uri.strip():
        return None
    text = uri.strip()
    if not text.lower().startswith("file:"):
        return text if (text.startswith(("/", "\\")) or re.match(r"[A-Za-z]:[\\/]", text)) else None
    parsed = urlparse(text)
    path = unquote(parsed.path or "")
    if re.match(r"/[A-Za-z]:", path):  # file:///C:/Users/...
        return path[1:].replace("/", "\\")
    if parsed.netloc and parsed.netloc != "localhost":  # file://server/share/...
        return "\\\\" + parsed.netloc + path.replace("/", "\\")
    return path or None


def prompt_text(content: str) -> str:
    """What the person typed: the ``<USER_REQUEST>`` body, without the metadata the app adds."""
    match = _REQUEST.search(content)
    if match:
        return match.group(1)
    return _METADATA.sub("", content).strip()


def result_text(content: str) -> str:
    return _STEP_HEADER.sub("", content, count=1).strip()


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        stat = os.stat(os_path(path))
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _read_small(path: Path) -> bytes | None:
    try:
        with open(os_path(path), "rb") as stream:
            data = stream.read(_SMALL_FILE + 1)
    except OSError:
        return None
    return None if len(data) > _SMALL_FILE else data


def _merge(found: dict[str, dict], conversation: Any, **fields: Any) -> None:
    if not isinstance(conversation, str) or not conversation:
        return
    entry = found.setdefault(conversation, {})
    for key, value in fields.items():
        if value and not entry.get(key):
            entry[key] = value


def _first_workspace(value: Any) -> str | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return uri_path(value)
    if isinstance(value, list):
        for item in value:
            path = uri_path(item)
            if path:
                return path
    return None


def _from_summaries_db(product: Path, found: dict[str, dict]) -> None:
    path = product / SUMMARIES_DB
    if _file_sig(path) is None:
        return
    try:
        db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.5,
                             check_same_thread=False)
    except sqlite3.Error:
        return
    try:
        columns = {row[1] for row in db.execute("PRAGMA table_info(conversation_summaries)")}
        wanted = [c for c in ("conversation_id", "title", "workspace_uris", "parent_conversation_id") if c in columns]
        if "conversation_id" not in wanted:
            return
        for row in db.execute(f"SELECT {', '.join(wanted)} FROM conversation_summaries"):
            values = dict(zip(wanted, row))
            _merge(found, values.get("conversation_id"), title=_text(values.get("title")).strip(),
                   cwd=_first_workspace(values.get("workspace_uris")),
                   parent=_text(values.get("parent_conversation_id")))
    except sqlite3.Error:
        return
    finally:
        db.close()


def _from_metadata_json(product: Path, found: dict[str, dict]) -> None:
    data = _read_small(product / METADATA_JSON)
    if not data:
        return
    try:
        conversations = json.loads(data.decode("utf-8", errors="replace")).get("conversations")
    except (ValueError, AttributeError):
        return
    if not isinstance(conversations, dict):
        return
    for conversation, value in conversations.items():
        summary = value.get("summary") if isinstance(value, dict) else None
        if isinstance(summary, dict):
            _merge(found, conversation, title=_text(summary.get("Title")).strip(),
                   cwd=_first_workspace(summary.get("WorkspaceURIs")))


def _from_prompt_history(product: Path, found: dict[str, dict]) -> None:
    data = _read_small(product / PROMPT_HISTORY)
    if not data:
        return
    for raw in data.splitlines():
        try:
            row = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(row, dict):
            _merge(found, row.get("conversationId"), cwd=uri_path(row.get("workspace")))


def _from_subagents(brain_dir: Path, conversation: str, found: dict[str, dict]) -> None:
    """``<parent>/.system_generated/subagents/<id>.json`` names each child and its folder."""
    folder = brain_dir / conversation / ".system_generated" / "subagents"
    try:
        with os.scandir(os_path(folder)) as entries:
            names = [entry.name for entry in entries if entry.name.endswith(".json")]
    except OSError:
        return
    for name in names:
        data = _read_small(folder / name)
        try:
            row = json.loads(data.decode("utf-8", errors="replace")) if data else None
        except ValueError:
            continue
        if isinstance(row, dict):
            _merge(found, row.get("conversationId"), parent=conversation,
                   cwd=_first_workspace(row.get("workspaceUris")))


class AntigravityAdapter:
    """Antigravity transcripts, read-only."""

    host = HOST

    def __init__(self, home: str | Path | None = None, products: tuple[str, ...] = PRODUCT_DIRS) -> None:
        self._home = Path(home) if home is not None else None
        self._products = products
        self._lookup: dict[str, tuple[Any, dict[str, dict]]] = {}

    def _base(self) -> Path:
        if self._home is not None:
            return self._home
        configured = os.environ.get("GEMINI_CLI_HOME")
        return Path(configured).expanduser() if configured else _home()

    def roots(self) -> list[Path]:
        base = self._base() / GEMINI_DIR
        return [base / product / "brain" for product in self._products]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            try:
                with os.scandir(os_path(root, always=True)) as entries:
                    names = sorted(entry.name for entry in entries if entry.is_dir())
            except OSError:
                continue
            for name in names:
                logs = root / name / ".system_generated" / "logs"
                for file_name in (FULL, TRUNCATED):
                    if os.path.isfile(os_path(logs / file_name)):
                        yield logs / file_name
                        break

    # -- metadata ----------------------------------------------------
    def conversation_info(self, path: Path) -> dict:
        """Title, folder and parent for the conversation that owns ``path`` (best effort)."""
        logs = Path(path).parent
        conversation_dir = logs.parent.parent
        brain_dir = conversation_dir.parent
        product = brain_dir.parent
        conversation = conversation_dir.name
        sources = [product / SUMMARIES_DB, product / (SUMMARIES_DB + "-wal"), product / METADATA_JSON,
                   product / PROMPT_HISTORY]
        signature = tuple(_file_sig(p) for p in sources)
        cached = self._lookup.get(str(product))
        if cached is None or cached[0] != signature:
            found: dict[str, dict] = {}
            _from_summaries_db(product, found)
            _from_metadata_json(product, found)
            _from_prompt_history(product, found)
            cached = (signature, found)
            self._lookup[str(product)] = cached
        info = dict(cached[1].get(conversation, {}))
        if not info.get("parent") or not info.get("cwd"):
            # Subagent records live in the parent's folder; look only when needed.
            children: dict[str, dict] = {}
            try:
                with os.scandir(os_path(brain_dir, always=True)) as entries:
                    parents = [entry.name for entry in entries if entry.is_dir() and entry.name != conversation]
            except OSError:
                parents = []
            for parent in parents:
                if os.path.isdir(os_path(brain_dir / parent / ".system_generated" / "subagents")):
                    _from_subagents(brain_dir, parent, children)
                    if conversation in children:
                        break
            for key, value in children.get(conversation, {}).items():
                if not info.get(key):
                    info[key] = value
        return info

    # -- parsing -----------------------------------------------------
    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        path = Path(path)
        lines, offset = read_lines(path, start_offset)
        session = state.setdefault("session", path.parent.parent.parent.name)
        sessions: list[SessionInfo] = []
        turns: list[Turn] = []
        # Names of tool calls still waiting for their GENERIC result, oldest first.
        pending: list[str] = state.setdefault("pending", [])

        def add(row: dict[str, Any], at: int, size: int, role: str, kind: str, text: str,
                tool: str | None = None, part: str | None = None) -> None:
            if not text or not text.strip():
                return
            step = row.get("step_index")
            native = None
            if isinstance(step, int) and not isinstance(step, bool):
                native = f"step:{step}" + (f"#{part}" if part else "")
            turns.append(Turn(self.host, session, next_seq(state, session), native, iso(row.get("created_at")),
                              role, kind, text, tool, at, size))

        for at, size, row in iter_records(lines, state):
            kind = row.get("type")
            if not state.get("started_at") and row.get("created_at"):
                state["started_at"] = iso(row.get("created_at"))
            content = _text(row.get("content"))
            if kind == "USER_INPUT":
                pending.clear()
                add(row, at, size, "user", "prompt", prompt_text(content))
            elif kind == "PLANNER_RESPONSE":
                # The visible answer only; ``thinking`` is never kept.
                add(row, at, size, "assistant", "answer", content, None, "answer")
                pending.clear()
                calls = row.get("tool_calls") if isinstance(row.get("tool_calls"), list) else []
                for index, call in enumerate(calls):
                    if not isinstance(call, dict):
                        count_unknown(state, "PLANNER_RESPONSE:tool_call:<not-object>")
                        continue
                    name = _text(call.get("name")) or "tool"
                    pending.append(name)
                    add(row, at, size, "assistant", "tool_call", f"{name} {short_json(call.get('args'))}",
                        name, f"call{index}")
            elif kind == "GENERIC":
                tool = pending.pop(0) if pending else None
                text = result_text(content)
                error = _text(row.get("error")).strip()
                if error:
                    text = f"{text}\nerror: {error}" if text else f"error: {error}"
                add(row, at, size, "tool", "tool_result", text or "(no output)", tool)
            elif kind == "SYSTEM_MESSAGE":
                # Background task output and reminders the app adds (AtMem's brief is dropped by the indexer).
                add(row, at, size, "system", "context", content)
            elif kind == "CHECKPOINT":
                pending.clear()
                summary = "compaction" if _COMPACTION.search(content) else "summary"
                add(row, at, size, "system", summary, content or "Conversation compacted")
            else:
                count_unknown(state, str(kind))

        if turns or start_offset == 0 or not state.get("announced"):
            info = self.conversation_info(path)
            current = [info.get("title") or None, info.get("cwd") or None, info.get("parent") or None,
                       state.get("started_at")]
            if not state.get("announced") or current != state.get("meta"):
                state["announced"] = True
                state["meta"] = current
                title, cwd, parent, started = current
                sessions.append(SessionInfo(self.host, session, title[:200] if title else None, cwd, None,
                                            started, parent if parent != session else None))
        if len(pending) > 200:
            del pending[:-200]
        return sessions, turns, offset
