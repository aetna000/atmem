"""Small helpers shared by the Gemini and Cursor history adapters.

Kept private so the adapters stay self-contained next to the core history
package. Nothing here writes to disk.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any

# Windows refuses plain paths at or past MAX_PATH (260) unless long paths are
# enabled machine-wide. The extended-length prefix works everywhere.
_WIN_LONG = 240


def fs_path(path: Path | str) -> str:
    """The string to hand to ``open``/``os.scandir`` for ``path``.

    On Windows, long absolute paths get the ``\\\\?\\`` prefix (``\\\\?\\UNC\\``
    for shares). Elsewhere the path is returned unchanged.
    """

    text = str(path)
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return text
    text = os.path.abspath(text)
    if len(text) < _WIN_LONG:
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def count_unknown(state: dict, label: str) -> None:
    unknown = state.setdefault("unknown_types", {})
    unknown[label] = int(unknown.get(label, 0)) + 1


def short_hash(*parts: Any) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(str(part if part is not None else "\x00").encode("utf-8", "replace"))
        digest.update(b"\x1f")
    return digest.hexdigest()[:16]


def iso_utc(value: Any) -> str | None:
    """ISO-8601 UTC for an ISO string or epoch milliseconds; None if unusable."""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        # Epoch milliseconds only (2001..2100). Smaller numbers are monotonic
        # clocks such as performance.now(), not wall time.
        if not 1e12 <= value < 4.2e12:
            return None
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return None


def compact_json(value: Any, limit: int | None = None) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    if limit is not None and len(text) > limit:
        text = text[:limit] + "…"
    return text
