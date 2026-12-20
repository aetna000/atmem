"""Count files without opening them: number, bytes, oldest and newest change."""
from __future__ import annotations

from datetime import datetime, timezone
from fnmatch import fnmatch
import os
from pathlib import Path
from typing import Any

MAX_ENTRIES = 50_000
SQLITE = (".db", ".sqlite", ".sqlite3")


def iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def empty() -> dict[str, Any]:
    return {"files": 0, "bytes": 0, "oldest": None, "newest": None, "groups": 0, "sqlite": 0, "truncated": False}


def add(stats: dict[str, Any], size: int, mtime: float) -> None:
    stats["files"] += 1
    stats["bytes"] += size
    stats["oldest"] = mtime if stats["oldest"] is None else min(stats["oldest"], mtime)
    stats["newest"] = mtime if stats["newest"] is None else max(stats["newest"], mtime)


def finish(stats: dict[str, Any]) -> dict[str, Any]:
    stats["oldest"], stats["newest"] = iso(stats["oldest"]), iso(stats["newest"])
    return stats


def files(path: Path, pattern: str | None = None, depth: int = 1) -> dict[str, Any]:
    """One file, or matching files below a folder. Links are not followed."""
    stats = empty()
    groups: set[str] = set()
    try:
        info = os.stat(path, follow_symlinks=False)
    except (OSError, ValueError):
        return finish(stats)
    if pattern is None:
        if os.path.isfile(path):
            add(stats, info.st_size, info.st_mtime)
            stats["sqlite"] = int(str(path).lower().endswith(SQLITE))
        return finish(stats)
    pending = [(Path(path), 0)]
    seen = 0
    while pending:
        folder, level = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_ENTRIES:
                        stats["truncated"] = True
                        pending.clear()
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        relative = Path(entry.path).relative_to(path).as_posix()
                        if entry.is_dir():
                            if level + 1 < depth:
                                pending.append((Path(entry.path), level + 1))
                            continue
                        if not entry.is_file() or not fnmatch(relative, pattern) or entry.name == ".DS_Store":
                            continue
                        item = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    add(stats, item.st_size, item.st_mtime)
                    if entry.name.lower().endswith(SQLITE):
                        stats["sqlite"] += 1
                    groups.add(relative.split("/", 1)[0] if "/" in relative else ".")
        except (OSError, ValueError):
            continue
    stats["groups"] = len(groups)
    return finish(stats)


def merge(parts: list[dict[str, Any]]) -> dict[str, Any]:
    total = empty()
    for part in parts:
        total["files"] += part["files"]
        total["bytes"] += part["bytes"]
        total["sqlite"] += part.get("sqlite", 0)
        total["groups"] += part.get("groups", 0)
        total["truncated"] = total["truncated"] or part.get("truncated", False)
        for key, pick in (("oldest", min), ("newest", max)):
            if part[key]:
                total[key] = part[key] if total[key] is None else pick(total[key], part[key])
    return total
