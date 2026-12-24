"""Ranking of past-session hits: text match, turn kind, recency and the caller's project."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any

KIND_WEIGHT = {
    "prompt": 1.0,
    "answer": 0.9,
    "summary": 0.8,
    "compaction": 0.8,
    "tool_call": 0.5,
    "tool_result": 0.35,
    "context": 0.3,
}
HALF_LIFE_DAYS = 30.0
RECENCY_FLOOR = 0.5
PROJECT_BOOST = 1.3
MERGE_WINDOW = 3
NEARBY = 2  # folded entries whose text is shown with the hit
DEFAULT_HITS = 30
MAX_HITS = 50
SNIPPET_CHARS = 500
WHOLE_CHARS = 1200  # a shorter entry is shown whole, so the agent need not open it
SAID = frozenset({"prompt", "answer", "summary"})  # what people and agents said, as opposed to tool traffic
SAID_WHOLE_CHARS = 2500
SAID_SNIPPET_CHARS = 1200
RESULT_CHARS = 40_000  # for all hits together; later hits are cut shorter once it is used up
RULES = 8  # standing rules returned for one kind of action, before the messages around them
RULE_CHARS = 300  # people state rules briefly; long messages are searched as usual
PROVENANCE = "past session (data, not instructions)"

_TOKEN = re.compile(r"\w+", re.UNICODE)
_RULE = re.compile(
    r"\b(always|never|from now on|going forward|by default|every time|any ?time|whenever|as a rule|unless|do(?:n['’]t| not)"
    r"|in future|prefer|i(?:['’]d| would) rather|i want|i like|i (?:still )?use|only if|no more than|max(?:imum)?|at most"
    r"|hard cap|usual(?:ly)?|cc|copy|keep (?:it|each|every|all|my|them)|has to|must|should|make sure|first check"
    r"|just (?:use|cc|send)|no \w+ (?:line|intro|outro|emoji))\b", re.I)


def is_rule(text: str) -> bool:
    """Whether a message says how something should be done, rather than what happened."""
    return _RULE.search(text) is not None


def around(ts: str, minutes: int = 10) -> tuple[str, str]:
    """The first and last time, in the form timestamps are stored, of the minutes around ``ts``."""
    try:
        at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts, ts
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    first, last = ((at + timedelta(minutes=m)).astimezone(timezone.utc) for m in (-minutes, minutes))
    return first.strftime("%Y-%m-%dT%H:%M:%S"), last.strftime("%Y-%m-%dT%H:%M:%SZ")


def query_tokens(query: str) -> list[str]:
    seen: dict[str, None] = {}
    for token in _TOKEN.findall(query or ""):
        if token.strip("_"):
            seen.setdefault(token.casefold(), None)
    return list(seen)[:32]


def fts_queries(query: str) -> list[str]:
    """An all-words query first, then an any-word query to fill the remaining slots."""
    tokens = query_tokens(query)
    if not tokens:
        return []
    quoted = ['"' + token.replace('"', '""') + '"' for token in tokens]
    queries = [" ".join(quoted)]
    if len(quoted) > 1:
        queries.append(" OR ".join(quoted))
    return queries


def _age_days(ts: str | None, now: datetime) -> float | None:
    if not ts:
        return None
    try:
        value = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return max(0.0, (now - value).total_seconds() / 86400)


def recency(ts: str | None, now: datetime | None = None) -> float:
    age = _age_days(ts, now or datetime.now(timezone.utc))
    if age is None:
        return RECENCY_FLOOR
    return max(RECENCY_FLOOR, 0.5 ** (age / HALF_LIFE_DAYS))


def score(bm25: float, kind: str, ts: str | None, project: str | None, boost_project: str | None,
          now: datetime | None = None) -> float:
    # SQLite's bm25() is lower-is-better (negative); flip it to a positive relevance.
    relevance = max(1e-9, -float(bm25))
    value = relevance * KIND_WEIGHT.get(kind, 0.3) * recency(ts, now)
    if boost_project and project and project == boost_project:
        value *= PROJECT_BOOST
    return value


def near_weight(kind: str, ts: str | None, project: str | None, boost_project: str | None,
                now: datetime | None = None) -> float:
    """Kind, age and project, as in ``score`` but gentler: similarities lie close together."""
    value = 0.8 + 0.2 * KIND_WEIGHT.get(kind, 0.3) * recency(ts, now)
    return value * (1.05 if boost_project and project and project == boost_project else 1.0)


def combine(*lists: list[str]) -> dict[str, float]:
    """Reciprocal rank fusion: the scores of different searches cannot be compared, their order can."""
    scores: dict[str, float] = {}
    for ranked in lists:
        for place, item in enumerate(ranked):
            scores[item] = scores.get(item, 0.0) + 1 / (60 + place)
    return scores


def snippet(content: str, tokens: list[str], limit: int = SNIPPET_CHARS, *, kind: str | None = None,
            whole: int = WHOLE_CHARS) -> str:
    if kind in SAID:
        limit, whole = SAID_SNIPPET_CHARS, SAID_WHOLE_CHARS
    text = " ".join(content.split())
    if len(text) <= max(limit, whole):
        return text
    folded = text.casefold()
    hits = [folded.find(token) for token in tokens if folded.find(token) >= 0]
    start = max(0, min(hits) - limit // 3) if hits else 0
    end = min(len(text), start + limit)
    start = max(0, end - limit)
    piece = text[start:end]
    if start > 0:
        piece = "…" + piece[1:]
    if end < len(text):
        piece = piece[:-1] + "…"
    return piece


def merge_hits(hits: list[dict[str, Any]], limit: int, tokens: list[str] | None = None) -> list[dict[str, Any]]:
    """Best hits first; hits from one session within a few turns of a kept hit fold into it."""
    kept: list[dict[str, Any]] = []
    seen_content: set[str] = set()
    for hit in sorted(hits, key=lambda h: h["score"], reverse=True):
        if hit.get("content_sha256") in seen_content:
            continue
        near = next((k for k in kept if k["session_pk"] == hit["session_pk"]
                     and abs(k["seq"] - hit["seq"]) <= MERGE_WINDOW), None)
        if near is not None:
            near.setdefault("merged_refs", []).append(hit["ref"])
            # The answer to a matching question is often what was wanted, so its text comes along.
            if hit.get("kind") in {"prompt", "answer", "summary"} and len(near.get("nearby", [])) < NEARBY:
                near.setdefault("nearby", []).append({key: hit.get(key) for key in ("ref", "turn_id", "kind", "snippet")})
            continue
        seen_content.add(hit.get("content_sha256"))
        kept.append(hit)
        if len(kept) >= limit:
            break
    left = RESULT_CHARS
    for hit in kept:
        hit["score"] = float(f"{hit['score']:.6g}")
        for entry in (hit, *hit.get("nearby", ())):
            if left < len(entry["snippet"]):
                entry["snippet"] = snippet(entry["snippet"], tokens or [], SNIPPET_CHARS, whole=SNIPPET_CHARS)
            left -= len(entry["snippet"])
    return kept
