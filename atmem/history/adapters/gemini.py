"""Read-only adapter for Gemini CLI chat history.

Where Gemini CLI keeps sessions (``GEMINI_CLI_HOME`` replaces the home
directory, as in Gemini CLI's own ``homedir()``)::

    <home>/.gemini/tmp/<project>/chats/session-<YYYY-MM-DDTHH-MM>-<id8>.jsonl
    <home>/.gemini/tmp/<project>/chats/<parent-session-id>/<session-id>.jsonl   (subagents)
    <home>/.gemini/tmp/<project>/chats/session-*.json                           (older, whole file)
    <home>/.gemini/tmp/<project>/.project_root                                  (project path)

The ``.jsonl`` file is append-only and holds four kinds of line, mirroring
``loadConversationRecord`` in Gemini CLI's ``chatRecordingService``:

* a metadata line ``{sessionId, projectHash, startTime, lastUpdated, kind,
  directories?, summary?, messages?}``;
* message lines ``{id, timestamp, type, content, displayContent?, toolCalls?,
  thoughts?, tokens?, model?}``. A message is appended again, whole, every time
  it changes (tool calls added, tokens counted), so the last copy of an id wins;
* ``{"$set": {...}}`` updates. ``$set.messages`` replaces the whole message
  list; ``summary`` is the session title; ``lastUpdated``/``memoryScratchpad``
  are bookkeeping;
* ``{"$rewindTo": <message id>}`` (the user rewound the conversation).

The older ``.json`` file is one JSON object rewritten in full on each change.
When Gemini CLI resumes one it writes a sibling ``.jsonl``; the ``.json`` is
then ignored here so the same messages are not read twice.

Turns are keyed by message id (tool calls and results by call id) and the
adapter remembers, in ``state``, the seq and a content hash per key. Re-reading
the same bytes (or a rewritten ``.json``) yields no duplicates; a message whose
content changed is returned again with the same seq and native id so the
indexer upserts it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator

from atmem.history.adapters.base import SessionInfo, Turn
from atmem.history.adapters._local import compact_json, count_unknown, fs_path, iso_utc, short_hash
from atmem.home.layout import user_home

HOST = "gemini"
GEMINI_DIR = ".gemini"
PROJECT_ROOT_FILE = ".project_root"
SESSION_PREFIX = "session-"
TOOL_ARGS_LIMIT = 2000

_MESSAGE_KINDS = {
    "user": ("user", "prompt"),
    "gemini": ("assistant", "answer"),
    "model": ("assistant", "answer"),
    "info": ("system", "context"),
    "error": ("system", "context"),
    "warning": ("system", "context"),
    "system": ("system", "context"),
}
# User messages Gemini CLI writes itself (the session setup block), kept as context, never as prompts.
CONTEXT_PREFIXES = ("<session_context", "<environment_context", "<user_instructions")
# Part keys that carry no searchable text (media, thoughts, code execution).
_SKIPPED_PARTS = {
    "inlineData",
    "fileData",
    "executableCode",
    "codeExecutionResult",
    "thoughtSignature",
    "videoMetadata",
}
_KNOWN_SET_KEYS = {
    "messages",
    "summary",
    "lastUpdated",
    "memoryScratchpad",
    "directories",
    "sessionId",
    "projectHash",
    "startTime",
    "kind",
}


class GeminiAdapter:
    """Gemini CLI session files, read-only."""

    host = HOST

    def __init__(self, home: Path | str | None = None) -> None:
        self._home = Path(home) if home is not None else None

    # -- discovery -----------------------------------------------------
    def roots(self) -> list[Path]:
        if self._home is not None:
            base = self._home
        else:
            env = os.environ.get("GEMINI_CLI_HOME")
            base = Path(env) if env else user_home()
        return [base / GEMINI_DIR / "tmp"]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            for project in _subdirs(root):
                chats = project / "chats"
                entries = _entries(chats)
                names = {entry.name for entry, _ in entries}
                for entry, is_dir in entries:
                    if is_dir:
                        for child, child_is_dir in _entries(entry):
                            if not child_is_dir and child.suffix == ".jsonl":
                                yield child
                        continue
                    if not entry.name.startswith(SESSION_PREFIX):
                        continue
                    if entry.suffix == ".jsonl":
                        yield entry
                    elif entry.suffix == ".json" and entry.name + "l" not in names:
                        yield entry

    # -- parsing -------------------------------------------------------
    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        path = Path(path)
        state.setdefault("unknown_types", {})
        parser = _Parser(path, state)
        if path.suffix == ".json":
            parser.parse_whole()
            new_offset = 0
        else:
            new_offset = parser.parse_lines(max(0, int(start_offset or 0)))
        return parser.finish(), parser.turns(), new_offset


def _entries(directory: Path) -> list[tuple[Path, bool]]:
    try:
        with os.scandir(fs_path(directory)) as it:
            found = []
            for entry in it:
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue
                found.append((directory / entry.name, is_dir))
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []
    except OSError:
        return []
    return sorted(found, key=lambda item: item[0].name)


def _subdirs(directory: Path) -> list[Path]:
    return [entry for entry, is_dir in _entries(directory) if is_dir]


class _Parser:
    def __init__(self, path: Path, state: dict) -> None:
        self.path = path
        self.state = state
        self.session: dict = state.setdefault("session", {})
        self.seq: dict = state.setdefault("seq", {})
        self.hashes: dict = state.setdefault("h", {})
        self.pending: dict[str, dict] = {}
        self.offset = 0
        self.length = 0

    # -- input ---------------------------------------------------------
    def parse_whole(self) -> None:
        try:
            with open(fs_path(self.path), "rb") as handle:
                raw = handle.read()
        except FileNotFoundError:
            return
        self.offset, self.length = 0, len(raw)
        try:
            record = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            self.state["bad_lines"] = int(self.state.get("bad_lines", 0)) + 1
            return
        if isinstance(record, dict) and "sessionId" in record:
            self._metadata(record)
        else:
            count_unknown(self.state, "json:" + type(record).__name__)

    def parse_lines(self, start: int) -> int:
        try:
            with open(fs_path(self.path), "rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                if start > size:  # file shrank or was replaced: read it again
                    start = 0
                handle.seek(start)
                data = handle.read(size - start)
        except FileNotFoundError:
            return start
        end = data.rfind(b"\n")
        if end < 0:
            return start
        data = data[: end + 1]
        position = start
        for raw_line in data.split(b"\n")[:-1]:
            line_len = len(raw_line) + 1
            self.offset, self.length = position, line_len
            position += line_len
            text = raw_line.rstrip(b"\r").decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except ValueError:
                self.state["bad_lines"] = int(self.state.get("bad_lines", 0)) + 1
                continue
            self._record(record)
        return start + len(data)

    # -- records -------------------------------------------------------
    def _record(self, record: Any) -> None:
        if not isinstance(record, dict):
            count_unknown(self.state, "line:" + type(record).__name__)
        elif isinstance(record.get("$rewindTo"), str):
            # Gemini drops the rewound messages from its own view. Turns already
            # handed to the indexer stay; the count tells the indexer it happened.
            self.state["rewinds"] = int(self.state.get("rewinds", 0)) + 1
        elif isinstance(record.get("id"), str):
            self._message(record)
        elif isinstance(record.get("$set"), dict):
            update = record["$set"]
            for key in update:
                if key not in _KNOWN_SET_KEYS:
                    count_unknown(self.state, "$set:" + key)
            self._metadata(update)
        elif isinstance(record.get("sessionId"), str) and isinstance(record.get("projectHash"), str):
            self._metadata(record)
        else:
            count_unknown(self.state, "line:" + ",".join(sorted(record)[:4]))

    def _metadata(self, meta: dict) -> None:
        session = self.session
        if isinstance(meta.get("sessionId"), str) and meta["sessionId"]:
            session["id"] = meta["sessionId"]
        if "startTime" in meta and not session.get("started_at"):
            session["started_at"] = iso_utc(meta.get("startTime"))
        if isinstance(meta.get("kind"), str):
            session["kind"] = meta["kind"]
        if isinstance(meta.get("summary"), str) and meta["summary"].strip():
            session["title"] = meta["summary"].strip()
        directories = meta.get("directories")
        if isinstance(directories, list) and directories and isinstance(directories[0], str):
            session["directories0"] = directories[0]
        messages = meta.get("messages")
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict) and isinstance(message.get("id"), str):
                    self._message(message)
                else:
                    count_unknown(self.state, "message:no-id")

    def _message(self, message: dict) -> None:
        mtype = message.get("type")
        mapping = _MESSAGE_KINDS.get(mtype) if isinstance(mtype, str) else None
        if mapping is None:
            count_unknown(self.state, "message:" + str(mtype))
            return
        role, kind = mapping
        mid = message["id"]
        ts = iso_utc(message.get("timestamp"))
        text, calls, responses = self._parts(message.get("content"))
        if mtype == "user" and message.get("displayContent") is not None:
            shown, _, _ = self._parts(message.get("displayContent"))
            if shown.strip():
                text = shown
        if mtype == "user" and text.lstrip().startswith(CONTEXT_PREFIXES):
            role, kind = "system", "context"
        if text.strip():
            self._add(mid, ts, role, kind, text, None)
        for index, call in enumerate(calls):
            call_id = call.get("id") or f"{mid}:{index}"
            name = call.get("name") if isinstance(call.get("name"), str) else None
            self._add(f"call:{call_id}", ts, "assistant", "tool_call", _call_text(name, call.get("args")), name)
        for index, response in enumerate(responses):
            call_id = response.get("id") or f"{mid}:r{index}"
            name = response.get("name") if isinstance(response.get("name"), str) else None
            self._add(f"result:{call_id}", ts, "tool", "tool_result", _response_text(response), name)
        tool_calls = message.get("toolCalls")
        if isinstance(tool_calls, list):
            for index, call in enumerate(tool_calls):
                if not isinstance(call, dict):
                    count_unknown(self.state, "toolCall:" + type(call).__name__)
                    continue
                call_id = call.get("id") or f"{mid}:t{index}"
                name = call.get("name") if isinstance(call.get("name"), str) else None
                call_ts = iso_utc(call.get("timestamp")) or ts
                self._add(f"call:{call_id}", call_ts, "assistant", "tool_call", _call_text(name, call.get("args")), name)
                result = _tool_result_text(call)
                if result:
                    self._add(f"result:{call_id}", call_ts, "tool", "tool_result", result, name)

    def _parts(self, content: Any) -> tuple[str, list[dict], list[dict]]:
        if content is None:
            return "", [], []
        if isinstance(content, str):
            return content, [], []
        if isinstance(content, dict):
            content = [content]
        if not isinstance(content, list):
            count_unknown(self.state, "content:" + type(content).__name__)
            return "", [], []
        texts: list[str] = []
        calls: list[dict] = []
        responses: list[dict] = []
        for part in content:
            if isinstance(part, str):
                texts.append(part)
                continue
            if not isinstance(part, dict):
                count_unknown(self.state, "part:" + type(part).__name__)
                continue
            if isinstance(part.get("text"), str):
                if not part.get("thought"):
                    texts.append(part["text"])
            elif isinstance(part.get("functionCall"), dict):
                calls.append(part["functionCall"])
            elif isinstance(part.get("functionResponse"), dict):
                responses.append(part["functionResponse"])
            elif not (set(part) & _SKIPPED_PARTS):
                count_unknown(self.state, "part:" + ",".join(sorted(part)[:3]))
        return "".join(texts), calls, responses

    def _add(self, native_id: str, ts: str | None, role: str, kind: str, content: str, tool_name: str | None) -> None:
        # The last copy of a key in this read wins; its seq is fixed at first sight.
        if native_id not in self.seq:
            self.seq[native_id] = int(self.state.get("next_seq", 0))
            self.state["next_seq"] = self.seq[native_id] + 1
        self.pending[native_id] = {
            "ts": ts,
            "role": role,
            "kind": kind,
            "content": content,
            "tool_name": tool_name,
            "src_offset": self.offset,
            "src_len": self.length,
        }

    # -- output --------------------------------------------------------
    def _native_session(self) -> str:
        sid = self.session.get("id")
        if not sid:
            stem = self.path.stem
            sid = stem[len(SESSION_PREFIX):] if stem.startswith(SESSION_PREFIX) else stem
            self.session["id"] = sid
        return sid

    def _cwd(self) -> str | None:
        if "cwd" not in self.session:
            chats = self.path.parent
            if chats.name != "chats":  # subagent: chats/<parent id>/<id>.jsonl
                chats = chats.parent
            cwd = None
            try:
                with open(fs_path(chats.parent / PROJECT_ROOT_FILE), "rb") as handle:
                    cwd = handle.read(8192).decode("utf-8", "replace").strip() or None
            except OSError:
                cwd = None
            self.session["cwd"] = cwd
        return self.session.get("cwd") or self.session.get("directories0")

    def _parent(self) -> str | None:
        if self.session.get("kind") == "subagent" or self.path.parent.name != "chats":
            parent = self.path.parent.name
            return parent if parent != "chats" else None
        return None

    def finish(self) -> list[SessionInfo]:
        info = SessionInfo(
            host=HOST,
            native_session=self._native_session(),
            title=self.session.get("title"),
            cwd=self._cwd(),
            git_branch=None,
            started_at=self.session.get("started_at"),
            parent_native_session=self._parent(),
        )
        signature = short_hash(info.native_session, info.title, info.cwd, info.started_at, info.parent_native_session)
        if signature == self.state.get("session_sig"):
            return []
        if not self.pending and not self.hashes and not self.session.get("started_at"):
            # An empty read of an unknown file says nothing about a session yet.
            return []
        self.state["session_sig"] = signature
        return [info]

    def turns(self) -> list[Turn]:
        native_session = self._native_session()
        out: list[Turn] = []
        for native_id, fields in self.pending.items():
            digest = short_hash(fields["kind"], fields["tool_name"], fields["content"])
            if self.hashes.get(native_id) == digest:
                continue
            self.hashes[native_id] = digest
            out.append(
                Turn(
                    host=HOST,
                    native_session=native_session,
                    seq=self.seq[native_id],
                    native_id=native_id,
                    ts=fields["ts"],
                    role=fields["role"],
                    kind=fields["kind"],
                    content=fields["content"],
                    tool_name=fields["tool_name"],
                    src_offset=fields["src_offset"],
                    src_len=fields["src_len"],
                )
            )
        out.sort(key=lambda turn: turn.seq)
        return out


def _call_text(name: str | None, args: Any) -> str:
    label = name or "tool"
    if args in (None, {}, []):
        return label
    return f"{label} {compact_json(args, TOOL_ARGS_LIMIT)}"


def _response_text(response: dict) -> str:
    body = response.get("response")
    if isinstance(body, dict):
        for key in ("output", "content", "result"):
            if isinstance(body.get(key), str):
                return body[key]
        if isinstance(body.get("error"), str):
            return "error: " + body["error"]
    if body is None:
        return ""
    return compact_json(body)


def _tool_result_text(call: dict) -> str:
    texts: list[str] = []
    result = call.get("result")
    if isinstance(result, list):
        for part in result:
            if isinstance(part, dict) and isinstance(part.get("functionResponse"), dict):
                texts.append(_response_text(part["functionResponse"]))
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                texts.append(part["text"])
    elif isinstance(result, str):
        texts.append(result)
    elif isinstance(result, dict):
        texts.append(compact_json(result))
    text = "\n".join(t for t in texts if t)
    if not text and isinstance(call.get("resultDisplay"), str):
        text = call["resultDisplay"]
    status = call.get("status")
    if text and isinstance(status, str) and status not in ("success", "completed"):
        text = f"[{status}] {text}"
    return text
