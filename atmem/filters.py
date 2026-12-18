"""Mem0-compatible memory filters, evaluated identically on every backend.

A filter is a JSON object. Top-level keys are combined with AND::

    {"user_id": "alex", "agent_id": "planner", "category": "food"}

A value is either a literal (equality) or an operator object::

    {"priority": {"gte": 2}, "tags": {"contains": "billing"}}

Operators: ``eq``, ``ne``, ``gt``, ``gte``, ``lt``, ``lte``, ``in``, ``nin``,
``contains`` and ``icontains``. ``"*"`` as a value matches any record where
the field is present. Logical groups are ``{"AND": [...]}``,
``{"OR": [...]}`` and ``{"NOT": [...]}`` (lower-case spellings are accepted).

Field names resolve as follows:

* ``user_id`` -> the AtMem subject, ``agent_id`` -> the stored agent id,
  ``run_id`` (or ``session_id``) -> the record's source session,
* ``created_at``, ``updated_at``, ``expires_at``, ``fact_key``, ``kind``
  (the record scope) and ``source_type`` -> the record's own field,
* ``metadata.<key>`` or any other key -> caller metadata ``<key>``.

The same pure-Python matcher backs SQLite (registered as an SQL function so
filtering happens before candidate bounding) and PostgreSQL, so results never
differ between backends.
"""

from __future__ import annotations

from functools import lru_cache
import json
import re
from typing import Any, Mapping

from atmem.core.canonical import canonical_json

OPERATORS = frozenset(
    {"eq", "ne", "gt", "gte", "lt", "lte", "in", "nin", "contains", "icontains"}
)
_LOGICAL = {"and": "AND", "or": "OR", "not": "NOT"}
RECORD_FIELDS = {
    "user_id": "subject_id",
    "subject_id": "subject_id",
    "agent_id": "agent_id",
    "run_id": "run_id",
    "session_id": "run_id",
    "created_at": "created_at",
    "updated_at": "updated_at",
    "expires_at": "expires_at",
    "fact_key": "fact_key",
    "kind": "kind",
    "source_type": "source_type",
}
_FIELD_RE = re.compile(r"[A-Za-z0-9_.:@/-]{1,128}")
_MAX_DEPTH = 8
_MAX_TERMS = 64
_MISSING = object()


class FilterError(ValueError):
    """A filter document is malformed or uses an unsupported operator."""


def normalize_filters(filters: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Validate a filter document and return its canonical form (or None)."""
    if filters is None:
        return None
    if not isinstance(filters, Mapping):
        raise FilterError("filters must be a JSON object")
    counter = [0]
    normalized = _normalize_group(filters, depth=0, counter=counter)
    return normalized or None


def filters_json(filters: Mapping[str, Any] | None) -> str | None:
    """Canonical JSON for a validated filter (used as an SQL parameter)."""
    normalized = normalize_filters(filters)
    return canonical_json(normalized) if normalized else None


def _normalize_group(
    value: Mapping[str, Any], *, depth: int, counter: list[int]
) -> dict[str, Any]:
    if depth > _MAX_DEPTH:
        raise FilterError("filters are nested too deeply")
    result: dict[str, Any] = {}
    for raw_key, item in value.items():
        key = str(raw_key)
        logical = _LOGICAL.get(key.lower())
        if logical is not None:
            if isinstance(item, Mapping):
                item = [item]
            if not isinstance(item, (list, tuple)) or not item:
                raise FilterError(f"{logical} requires a non-empty list of filters")
            groups = []
            for entry in item:
                if not isinstance(entry, Mapping):
                    raise FilterError(f"{logical} entries must be filter objects")
                groups.append(_normalize_group(entry, depth=depth + 1, counter=counter))
            result[logical] = groups
            continue
        if (
            key == "metadata"
            and isinstance(item, Mapping)
            and not any(str(name).lower() in OPERATORS for name in item)
        ):
            # {"metadata": {"category": "food"}} is the nested spelling of
            # {"metadata.category": "food"}.
            nested = {f"metadata.{name}": entry for name, entry in item.items()}
            result.update(_normalize_group(nested, depth=depth + 1, counter=counter))
            continue
        if not _FIELD_RE.fullmatch(key):
            raise FilterError(f"unsupported filter field name: {key!r}")
        counter[0] += 1
        if counter[0] > _MAX_TERMS:
            raise FilterError("filters may contain at most 64 conditions")
        result[key] = _normalize_condition(key, item)
    return result


def _normalize_condition(field: str, value: Any) -> Any:
    if isinstance(value, Mapping):
        if not value:
            raise FilterError(f"filter for {field!r} is empty")
        condition: dict[str, Any] = {}
        for operator, operand in value.items():
            name = str(operator).lower()
            if name not in OPERATORS:
                raise FilterError(
                    f"unsupported filter operator {operator!r}; "
                    f"use one of {', '.join(sorted(OPERATORS))}"
                )
            if name in {"in", "nin"}:
                if not isinstance(operand, (list, tuple)):
                    raise FilterError(f"{name} requires a list")
                condition[name] = [_literal(field, entry) for entry in operand]
            elif name in {"contains", "icontains"}:
                if not isinstance(operand, (str, int, float, bool)):
                    raise FilterError(f"{name} requires a string or scalar")
                condition[name] = operand
            elif name in {"gt", "gte", "lt", "lte"}:
                if isinstance(operand, bool) or not isinstance(operand, (int, float, str)):
                    raise FilterError(f"{name} requires a number or string")
                condition[name] = operand
            else:
                condition[name] = _literal(field, operand)
        return condition
    return _literal(field, value)


def _literal(field: str, value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_literal(field, entry) for entry in value]
    raise FilterError(f"filter value for {field!r} must be a JSON scalar or list")


def record_view(record: Mapping[str, Any]) -> dict[str, Any]:
    """Project a store record onto the filterable field namespace."""
    raw = record.get("raw") or {}
    if isinstance(raw, str):
        raw = _load(raw)
    return _view(
        raw,
        subject_id=record.get("subject_id"),
        session_id=record.get("source_session_id"),
        created_at=record.get("created_at"),
        updated_at=record.get("updated_at"),
        fact_key=record.get("fact_key"),
        kind=record.get("scope"),
        source_type=record.get("source_type"),
    )


def _view(raw: Mapping[str, Any], **fields: Any) -> dict[str, Any]:
    metadata = raw.get("metadata") if isinstance(raw, Mapping) else None
    return {
        "subject_id": fields.get("subject_id"),
        "agent_id": raw.get("agent_id") if isinstance(raw, Mapping) else None,
        "run_id": fields.get("session_id"),
        "created_at": fields.get("created_at"),
        "updated_at": fields.get("updated_at"),
        "expires_at": raw.get("expires_at") if isinstance(raw, Mapping) else None,
        "fact_key": fields.get("fact_key"),
        "kind": fields.get("kind"),
        "source_type": fields.get("source_type"),
        "metadata": metadata if isinstance(metadata, Mapping) else {},
    }


def matches(filters: Mapping[str, Any] | None, view: Mapping[str, Any]) -> bool:
    """True when ``view`` (see :func:`record_view`) satisfies ``filters``."""
    if not filters:
        return True
    return _match_group(filters, view)


def _match_group(group: Mapping[str, Any], view: Mapping[str, Any]) -> bool:
    for key, condition in group.items():
        if key == "AND":
            if not all(_match_group(entry, view) for entry in condition):
                return False
        elif key == "OR":
            if not any(_match_group(entry, view) for entry in condition):
                return False
        elif key == "NOT":
            if any(_match_group(entry, view) for entry in condition):
                return False
        elif not _match_condition(_resolve(view, key), condition):
            return False
    return True


def _resolve(view: Mapping[str, Any], field: str) -> Any:
    mapped = RECORD_FIELDS.get(field)
    if mapped is not None:
        value = view.get(mapped)
        return _MISSING if value is None else value
    path = field[len("metadata."):] if field.startswith("metadata.") else field
    current: Any = view.get("metadata") or {}
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return _MISSING
        current = current[part]
    return _MISSING if current is None else current


def _match_condition(actual: Any, condition: Any) -> bool:
    if not isinstance(condition, dict):
        return _match_operator(actual, "eq", condition)
    return all(
        _match_operator(actual, operator, operand)
        for operator, operand in condition.items()
    )


def _match_operator(actual: Any, operator: str, operand: Any) -> bool:
    if operator == "eq":
        if operand == "*":
            return actual is not _MISSING
        if operand is None:
            return actual is _MISSING
        return actual is not _MISSING and _equal(actual, operand)
    if operator == "ne":
        if operand is None:
            return actual is not _MISSING
        return actual is _MISSING or not _equal(actual, operand)
    if operator == "in":
        return actual is not _MISSING and any(_equal(actual, item) for item in operand)
    if operator == "nin":
        return actual is _MISSING or not any(_equal(actual, item) for item in operand)
    if actual is _MISSING:
        return False
    if operator in {"contains", "icontains"}:
        fold = operator == "icontains"
        if isinstance(actual, list):
            return any(_contains_item(item, operand, fold) for item in actual)
        if isinstance(actual, str):
            needle = str(operand)
            return needle.casefold() in actual.casefold() if fold else needle in actual
        return False
    comparable = _comparable(actual, operand)
    if comparable is None:
        return False
    left, right = comparable
    if operator == "gt":
        return left > right
    if operator == "gte":
        return left >= right
    if operator == "lt":
        return left < right
    if operator == "lte":
        return left <= right
    raise FilterError(f"unsupported filter operator {operator!r}")


def _contains_item(item: Any, operand: Any, fold: bool) -> bool:
    if isinstance(item, str) and isinstance(operand, str):
        return item.casefold() == operand.casefold() if fold else item == operand
    return _equal(item, operand)


def _equal(actual: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            _equal(left, right) for left, right in zip(actual, expected)
        )
    if isinstance(actual, list):
        # Mem0 semantics: equality against a list field matches membership.
        return any(_equal(item, expected) for item in actual)
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual is expected
    return actual == expected


def _comparable(actual: Any, operand: Any) -> tuple[Any, Any] | None:
    if isinstance(actual, bool) or isinstance(operand, bool):
        return None
    if isinstance(actual, (int, float)) and isinstance(operand, (int, float)):
        return actual, operand
    if isinstance(actual, str) and isinstance(operand, str):
        return actual, operand
    if isinstance(actual, str) and isinstance(operand, (int, float)):
        try:
            return float(actual), float(operand)
        except ValueError:
            return None
    return None


def _load(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        loaded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


@lru_cache(maxsize=64)
def _parsed(filters_text: str) -> dict[str, Any]:
    return json.loads(filters_text)


def sql_record_matches(
    raw: str | None,
    subject_id: str | None,
    session_id: str | None,
    created_at: str | None,
    updated_at: str | None,
    fact_key: str | None,
    kind: str | None,
    source_type: str | None,
    filters_text: str | None,
) -> int:
    """SQLite scalar function: 1 when a records row satisfies the filter."""
    if not filters_text:
        return 1
    view = _view(
        _load(raw),
        subject_id=subject_id,
        session_id=session_id,
        created_at=created_at,
        updated_at=updated_at,
        fact_key=fact_key,
        kind=kind,
        source_type=source_type,
    )
    return 1 if _match_group(_parsed(filters_text), view) else 0


def sql_record_unexpired(raw: str | None, now: str | None) -> int:
    """SQLite scalar function: 0 only for a record whose expires_at has passed."""
    if not now or not raw:
        return 1
    expires_at = _load(raw).get("expires_at")
    if not isinstance(expires_at, str) or not expires_at:
        return 1
    return 1 if expires_at > now else 0


SQL_FILTER_CLAUSE = (
    "atmem_record_matches(raw, subject_id, source_session_id, created_at, "
    "updated_at, fact_key, scope, source_type, ?) = 1"
)
# CASE guarantees the Python function only runs for rows that carry a TTL.
SQL_UNEXPIRED_CLAUSE = (
    "(CASE WHEN instr(raw, '\"expires_at\"') = 0 THEN 1 "
    "ELSE atmem_record_unexpired(raw, ?) END) = 1"
)


def register_sql_functions(connection: Any) -> None:
    """Register the matcher functions on one SQLite/SQLCipher connection."""
    for name, arity, function in (
        ("atmem_record_matches", 9, sql_record_matches),
        ("atmem_record_unexpired", 2, sql_record_unexpired),
    ):
        try:
            connection.create_function(name, arity, function, deterministic=True)
        except Exception:
            # Older SQLite/SQLCipher builds reject deterministic functions.
            connection.create_function(name, arity, function)


def scope_filter(
    filters: Mapping[str, Any] | None,
    *,
    user_id: str | None = None,
    agent_id: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any] | None:
    """Merge Mem0 scoping keyword arguments into one filter document."""
    merged: dict[str, Any] = dict(filters or {})
    for key, value in (("user_id", user_id), ("agent_id", agent_id), ("run_id", run_id)):
        if value is None:
            continue
        existing = merged.get(key)
        if existing is not None and existing != value:
            raise FilterError(f"{key} was given twice with different values")
        merged[key] = value
    return merged or None


def subjects_from_filters(filters: Mapping[str, Any] | None) -> list[str] | None:
    """Subjects named by a top-level ``user_id`` condition, or None for all."""
    if not filters:
        return None
    value = filters.get("user_id", filters.get("subject_id"))
    if isinstance(value, str) and value != "*":
        return [value]
    if isinstance(value, Mapping):
        if isinstance(value.get("eq"), str) and value["eq"] != "*":
            return [value["eq"]]
        if isinstance(value.get("in"), list) and all(isinstance(v, str) for v in value["in"]):
            return list(dict.fromkeys(value["in"]))
    return None
