"""One bounded, content-free error boundary for every settings parser."""
from __future__ import annotations

import re
from typing import Any

from .files import Skipped


def parse(kind: str, text: str) -> dict[str, Any]:
    try:
        if kind == "toml":
            doc = _toml(text)
        elif kind == "yaml":
            doc = yaml_subset(text)
        else:
            from .parse_json import loads

            doc = loads(text, comments=kind == "jsonc")
        if not isinstance(doc, dict):
            raise ValueError
        pending = [(doc, 0)]
        count = 0
        while pending:
            obj, depth = pending.pop()
            count += 1
            if depth > 48 or count > 65536:
                raise Skipped("format limit reached")
            if isinstance(obj, (dict, list)):
                pending.extend((v, depth + 1) for v in (obj.values() if isinstance(obj, dict) else obj))
        return doc
    except Skipped:
        raise
    except (ValueError, RecursionError, OverflowError, TypeError, KeyError, IndexError):
        pass
    raise Skipped("could not be parsed")


def _toml(text: str) -> dict[str, Any]:
    # Bound work on hostile dotted keys before constructing nested tables.
    if any(line.count(".") > 128 or len(line) > 32768 for line in text.splitlines()):
        raise Skipped("format limit reached")
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        try:
            import tomli as tomllib  # type: ignore[no-redef]
        except ModuleNotFoundError:
            raise Skipped("TOML reader not available on this Python") from None
    return tomllib.loads(text)


_KEY = re.compile(r"^(\s*)([A-Za-z0-9_.@/\-\"' ]+?)\s*:(?:\s+(.*))?$")


def yaml_subset(text: str) -> dict[str, Any]:
    """Nested mappings of plain scalars, enough for Hermes ``config.yaml``.

    Lists, anchors and flow collections are skipped (their parent key keeps an
    empty mapping). Values are never evaluated.
    """
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith(("#", "- ", "-\t")) or raw.strip() == "-":
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ValueError
        match = _KEY.match(raw)
        if not match:
            continue
        indent, key, value = len(match[1]), match[2].strip().strip("\"'"), match[3]
        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise ValueError
        parent = stack[-1][1]
        if value is None or value.strip() == "" or value.strip().startswith("#"):
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
            continue
        value = value.strip()
        if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) > 1:
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()
            if value in ("[]", "{}"):
                value = [] if value == "[]" else {}
            elif value.startswith(("[", "{", "&", "*", "|", ">")):
                value = None
            elif value.lower() in ("true", "false"):
                value = value.lower() == "true"
        parent[key] = value
    return root
