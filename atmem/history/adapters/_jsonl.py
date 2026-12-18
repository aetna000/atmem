"""Read-only, incremental JSON Lines reading shared by file adapters."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Callable, Iterator

# One pass reads at most this much of a file; the pipeline calls parse again
# until the stored offset reaches the end, so huge sessions never load whole.
MAX_CHUNK = 16 * 1024 * 1024
MAX_LINE = 96 * 1024 * 1024


def os_path(path: Path | str, *, always: bool = False) -> str:
    """A path the OS accepts, with the Windows long-path prefix past 260 chars (or ``always``)."""
    text = os.fspath(path)
    if os.name == "nt":
        text = os.path.abspath(text)
        if (always or len(text) >= 248) and not text.startswith("\\\\?\\"):
            text = "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text
    return text


def plain_path(text: str) -> Path:
    """Undo :func:`os_path` so stored paths and comparisons use the ordinary spelling."""
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif text.startswith("\\\\?\\"):
        text = text[4:]
    return Path(text)


def walk_files(root: Path, accept: Callable[[tuple[str, ...]], bool], max_depth: int) -> Iterator[Path]:
    """Files under ``root`` whose path parts (relative to root) ``accept`` approves.

    Uses ``os.walk`` on the long-path spelling so deep project folders on
    Windows are not silently skipped.
    """
    base = os_path(root, always=True)  # deeper folders may pass 260 characters
    if not os.path.isdir(base):
        return
    depth0 = base.rstrip("\\/").count(os.sep)
    for directory, dirs, files in os.walk(base):
        depth = directory.rstrip("\\/").count(os.sep) - depth0
        if depth >= max_depth:
            dirs[:] = []
        relative = os.path.relpath(directory, base)
        parts = () if relative == os.curdir else tuple(relative.split(os.sep))
        for name in files:
            if accept((*parts, name)):
                yield plain_path(os.path.join(directory, name))


def read_lines(path: Path, start_offset: int, max_bytes: int = MAX_CHUNK) -> tuple[list[tuple[int, int, bytes]], int]:
    """Complete lines from ``start_offset`` as (offset, length, raw), and the next offset.

    The file is opened read-only and closed before returning (Windows keeps no
    handle that would block the host from rotating or deleting it). A partial
    last line is left for the next pass. A single line longer than the chunk
    (Codex compaction records can be tens of megabytes) is read whole up to
    ``MAX_LINE``; longer ones are skipped and reported as ``<oversized>``.
    """
    with open(os_path(path), "rb") as stream:
        stream.seek(start_offset)
        data = stream.read(max_bytes)
        end = data.rfind(b"\n")
        if end < 0 and len(data) >= max_bytes:
            length, buffer = len(data), bytearray(data)
            while True:
                more = stream.read(max_bytes)
                if not more:
                    return [], start_offset  # the long line is still being written
                cut = more.find(b"\n")
                piece = more if cut < 0 else more[: cut + 1]
                length += len(piece)
                if length <= MAX_LINE:
                    buffer += piece
                if cut >= 0:
                    break
            if length > MAX_LINE:
                return [(start_offset, length, b'"<oversized>"')], start_offset + length
            data, end = bytes(buffer), len(buffer) - 1
    if end < 0:
        return [], start_offset
    lines: list[tuple[int, int, bytes]] = []
    position = 0
    while position <= end:
        stop = data.index(b"\n", position)
        raw = data[position:stop]
        if raw.endswith(b"\r"):
            raw = raw[:-1]
        if raw.strip():
            lines.append((start_offset + position, stop - position + 1, raw))
        position = stop + 1
    return lines, start_offset + end + 1


def iter_records(lines: list[tuple[int, int, bytes]], state: dict) -> Iterator[tuple[int, int, dict[str, Any]]]:
    """Decode JSON objects; anything else is counted, never fatal."""
    for offset, length, raw in lines:
        try:
            row = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            count_unknown(state, "<unparsed>")
            continue
        if not isinstance(row, dict):
            count_unknown(state, "<oversized>" if row == "<oversized>" else "<not-object>")
            continue
        yield offset, length, row


def count_unknown(state: dict, kind: str) -> None:
    unknown = state.setdefault("unknown_types", {})
    key = str(kind)[:80]
    unknown[key] = int(unknown.get(key, 0)) + 1


def next_seq(state: dict, session: str) -> int:
    seqs = state.setdefault("seq", {})
    value = int(seqs.get(session, 0))
    seqs[session] = value + 1
    return value


def iso(value: Any) -> str | None:
    """Normalise a host timestamp (ISO text or epoch seconds/ms) to ISO-8601 UTC."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 1e11 else value
            return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")
        text = str(value)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return None


def block_text(content: Any, *, types: tuple[str, ...] = ("text", "input_text", "output_text")) -> str:
    """Text of a string or a list of typed content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            kind = block.get("type")
            if kind in types and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif kind in {"image", "input_image"}:
                parts.append("[image]")
    return "\n".join(part for part in parts if part)


def short_json(value: Any, limit: int = 600) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."
