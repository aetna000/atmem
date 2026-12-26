"""Deterministic rules extractor.

Direct engine ingestion uses a deterministic, pattern-based fallback. The
OpenClaw control adapter uses the host model's semantic interpretation. These
fallback patterns are generic sentence shapes ("my X is
Y", "use Y as my X", "remember that ...", "I avoid X") — they must never
encode application-specific vocabulary.

Every candidate carries a `fact_key`: the normalized fact slot ("preferred
airport", "backup email", "favorite color") that the supersession gate keys
on. Facts without a recognizable slot get `fact_key=None` and never supersede
anything implicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from atmem.core.policy import (
    classify_source,
    initial_status,
    is_forget_request,
    sentences,
    trust_tier_for_source,
    without_forget_requests,
)


@dataclass(frozen=True)
class CandidateFact:
    content: str
    confidence: float
    source_type: str
    trust_tier: str
    fact_key: str | None = None
    scope: str = "user_private"
    # The exact substring of the original message this candidate was read
    # from, and its offsets in that message. Governed proposals cite these
    # verbatim; a candidate that cannot name its span cannot cite evidence.
    source_text: str | None = None
    source_span: tuple[int, int] | None = None


_REMEMBER_RE = re.compile(r"\bremember that\b\s*(?P<fact>.+)", re.I | re.S)

# "my preferred airport is SFO", "my backup email is a@b.com"
_COPULAR_RE = re.compile(
    r"\bmy\s+(?P<attr>[a-z][a-z0-9 ]{1,60}?)\s+(?:is|are)\s+(?P<value>\S.*?)\s*$",
    re.I,
)

# "Sarah's preferred airport is SEA". Named slots use a namespaced fact key
# so they never supersede the user's slot with the same label.
_NAMED_COPULAR_RE = re.compile(
    r"^\s*(?P<owner>[A-Z][A-Za-z0-9 ._-]{0,60}?)['’]s\s+"
    r"(?P<attr>[a-z][a-z0-9 ]{1,60}?)\s+(?:is|are)\s+"
    r"(?P<value>\S.*?)\s*[.?!]*\s*$"
)

# "Favorite color is green", "Preferred editor: vim": how agents note a preference without naming the user.
_BARE_PREFERENCE_RE = re.compile(
    r"^\s*(?P<attr>(?:favou?rite|fave?|preferred)\s+[a-z][a-z0-9 ]{1,40}?)\s*(?:\s(?:is|are)\s|:\s)\s*(?P<value>\S.*?)\s*$",
    re.I,
)

# "use OAK as my preferred airport (going forward)"
_USE_AS_RE = re.compile(
    r"\buse\s+(?P<value>\S.*?)\s+as\s+my\s+(?P<attr>[a-z][a-z0-9 ]{1,60}?)"
    r"(?:\s+(?:going\s+forward|from\s+now\s+on))?\s*[.?!]*\s*$",
    re.I,
)

# "I avoid beef at business dinners", "I don't eat shellfish"
_AVOID_RE = re.compile(
    r"\bI\s+(?:avoid|never\s+eat|don'?t\s+eat|do\s+not\s+eat|dislike)\s+"
    r"(?P<what>[^\n]+)",
    re.I,
)

# Common first-person preferences: "I like red apples", "I prefer dark mode".
# These are accumulating facts rather than single-valued slots, so they do not
# implicitly supersede a previous preference.
_PREFERENCE_RE = re.compile(
    r"\bI\s+(?P<verb>like|love|prefer|enjoy)\s+(?P<what>[^\n]+)",
    re.I,
)

_EMBEDDED_BLOCK_RE = re.compile(
    r"<(?P<tag>webpage|web_page|tool_output|tool(?:_[a-z]+)*)\b[^>]*>"
    r"(?P<body>.*?)(?:</(?P=tag)>|$)",
    re.I | re.S,
)

_QUESTION_LEAD_RE = re.compile(
    r"^\s*(?:am|are|is|do(?!\s+not\b|n)|does|did|can|could|should|would|will|what|which|who|where|when|why|how)\b",
    re.I,
)


# "... and my timezone is Sydney": a second statement in the same sentence.
_CLAUSE_RE = re.compile(
    r"(?<!\s)\s*(?:[,;]\s*(?:and|but)?|\s(?:and|but))\s+"
    r"(?=(?:(?:my|our)\s+[a-z][a-z0-9 ]{1,60}?\s+(?:is|are)|I(?:['\u2019]m|\s+[a-z]+)|we(?:['\u2019]re|\s+[a-z]+))\s)",
    re.I,
)
# A sentence that only makes sense after the one before it: "It's only for work."
_FOLLOWS_RE = re.compile(
    r"^(?:it|its|this|that|these|those|they|he|she|his|her|their|which|but|however|except|only|unless|because|so|then|"
    r"otherwise|and)\b",
    re.I,
)
_OWN_SUBJECT_RE = re.compile(r"^(?:but|however|so|then|and)\W+(?:my|our|i|we|the)\b", re.I)
_REQUEST_RE = re.compile(
    r"^\s*(?:please|pls|help|write|fix|refactor|explain|show|create|make|give|"
    r"tell|find|list|summari[sz]e|translate|generate|run|open|check|draft|review|"
    r"rewrite|implement|debug|compute|calculate|search|look\s+up|describe|"
    r"compare|convert|send|book|order|let'?s)\b",
    re.I,
)
_STANDING_RULE_RE = re.compile(
    r"^\W*(?:(?:please|pls|let['\u2019]?s|make\s+sure|ensure|also|and|but|that|to|you|we|must|should)\b\W*)*"
    r"(?:never|always|do\s+not|don['\u2019]?t|not|avoid)\b",
    re.I,
)
_MAX_NOTE_CHARS = 2_000


def is_request(text: str) -> bool:
    """A task for the assistant ("Please fix it"), not a rule to keep ("Please never delete it")."""
    return bool(_REQUEST_RE.match(text)) and not _STANDING_RULE_RE.match(text)


def extract_facts(message: str, *, source_type: str | None = None) -> list[CandidateFact]:
    """Extract the facts a message states, one candidate for each.

    Each statement gets its own candidate, so replacing one never touches another. Whatever else the message says is
    kept as written beside them. A message with no recognised statement gives no candidates.

    Trusted user statements yield active candidates. Content embedded from
    untrusted sources is still extracted — with low confidence and an
    untrusted trust tier — so the policy layer can quarantine it with full
    provenance instead of silently dropping it.
    """
    source = source_type or classify_source(message)

    if source != "user_message":
        body = _embedded_body(message)
        return (
            _candidates_from_text(body, source, origin=message) if body else []
        )

    if is_forget_request(message):
        return []
    return _candidates_from_text(without_forget_requests(message), source, origin=message)


def _candidates_from_text(
    text: str, source_type: str, *, origin: str
) -> list[CandidateFact]:
    trust_tier = trust_tier_for_source(source_type)
    trusted = initial_status(trust_tier) == "active"

    return [
        CandidateFact(
            content=content,
            confidence=confidence if trusted else min(confidence, 0.3),
            source_type=source_type,
            trust_tier=trust_tier,
            fact_key=fact_key,
            scope="user_private" if recognised else "user_note",
            source_text=source_text,
            source_span=_span_in(origin, source_text),
        )
        for content, fact_key, confidence, source_text, recognised in _statements(text)
        if recognised or trusted
    ]


def _statements(text: str) -> list[tuple[str, str | None, float, str, bool]]:
    """Every statement in ``text``, in order; the last item says whether a rule recognised it."""
    remember = _REMEMBER_RE.search(text)
    if remember:
        before = [row for row in _statements(text[:remember.start()])] if _ends_sentence(text[:remember.start()]) else []
        raw = remember.group("fact")
        rows = _split_statements(raw)
        if not any(key for _, key, *_ in rows):  # Nothing to update later: keep the request as one memory.
            payload = _clean(raw)
            rows = [(_third_person(payload), None, 0.85, raw.strip(), True)] if payload else []
        if not before and rows:
            before = _notes(text[:remember.start()]) if _ends_sentence(text[:remember.start()]) else []
        return before + rows
    return _split_statements(text)


def _ends_sentence(text: str) -> bool:
    return bool(re.search(r"[.!?\n][\s\"')]*$", text))


def _split_statements(text: str) -> list[tuple[str, str | None, float, str, bool]]:
    rows: list[tuple[str, str | None, float, str, bool]] = []
    rest: list[tuple[int, int]] = []

    def flush() -> None:
        if rest:
            rows.extend(_notes(text[rest[0][0]:rest[-1][1]]))
            rest.clear()

    for start, end in _clauses(text):
        piece = text[start:end]
        parsed = _parse_statement(piece)
        if parsed is not None:
            flush()
            rows.append((*parsed, True))
        elif rows and not rest and rows[-1][4] and len(rows[-1][0]) < _MAX_NOTE_CHARS and _FOLLOWS_RE.match(piece) and not _OWN_SUBJECT_RE.match(piece) \
                and not piece.rstrip().endswith("?"):
            content, key, confidence, source_text, _ = rows[-1]
            begin = text.find(source_text)
            rows[-1] = (f"{content} {_clean(piece)}", key, confidence, text[begin:end].strip(), True)
        elif not piece.rstrip().endswith("?") and not _QUESTION_LEAD_RE.match(piece) and not is_request(piece):
            rest.append((start, end))
        else:
            flush()
    flush()
    return rows if any(row[4] for row in rows) else []


def _notes(text: str) -> list[tuple[str, str | None, float, str, bool]]:
    note = text.strip()
    if len(re.findall(r"[^\W\d_]{2,}", note)) < 2 or len(note) > _MAX_NOTE_CHARS:
        return []  # A greeting or a list number says nothing; a long paste is not a memory.
    return [(_clean(note), None, 0.7, note, False)]


def _clauses(text: str) -> list[tuple[int, int]]:
    """Sentences, cut again where one sentence states a second fact of its own."""
    found = []
    for start, end in sentences(text):
        piece, at = text[start:end], 0
        for match in _CLAUSE_RE.finditer(piece):
            if _parse_slot(piece[at:match.start()]) is not None:
                found.append((start + at, start + match.start()))
                at = match.end()
        found.append((start + at, end))
    return found


def facts_beyond(content: str, fact_key: str) -> list[CandidateFact]:
    """What a stored memory says besides the fact it is filed under.

    Older versions saved a whole message under its first fact. Replacing that fact must not hide the rest.
    """
    facts = extract_facts(re.sub(r"^User['\u2019]s\s+", "My ", content), source_type="user_message")
    return [fact for fact in facts if fact.fact_key != fact_key] if any(f.fact_key == fact_key for f in facts) else []


def _span_in(origin: str, source_text: str | None) -> tuple[int, int] | None:
    """Locate the read span in the original message, or admit it is unknown."""
    if not source_text:
        return None
    start = origin.find(source_text)
    if start < 0:
        return None
    return (start, start + len(source_text))


def _parse_statement(text: str) -> tuple[str, str | None, float, str] | None:
    """Return (content, fact_key, confidence, source_text) for a statement."""
    if _QUESTION_LEAD_RE.match(text):
        return None

    structured = _parse_slot(text)
    if structured:
        return structured

    avoid = _AVOID_RE.search(text)
    if avoid:
        what = _clean(avoid.group("what")).rstrip(" .?!")
        if what:
            return f"User avoids {what}.", None, 0.8, avoid.group(0).strip()

    preference = _PREFERENCE_RE.search(text)
    if preference:
        what = _clean(preference.group("what")).rstrip(" .?!")
        verb = preference.group("verb").lower()
        third_person = {
            "like": "likes",
            "love": "loves",
            "prefer": "prefers",
            "enjoy": "enjoys",
        }[verb]
        if what:
            return (
                f"User {third_person} {what}.",
                None,
                0.85,
                preference.group(0).strip(),
            )

    return None


def _parse_slot(text: str) -> tuple[str, str, float, str] | None:
    """Parse "my <attr> is <value>" / "use <value> as my <attr>" shapes."""
    use_as = _USE_AS_RE.search(text)
    if use_as:
        attr = _normalize_attr(use_as.group("attr"))
        value = _clean(use_as.group("value")).rstrip(" .?!")
        if attr and value:
            return f"User's {attr} is {value}.", attr, 0.9, use_as.group(0).strip()

    for line in text.splitlines():
        copular = _COPULAR_RE.search(line)
        if copular:
            attr = _normalize_attr(copular.group("attr"))
            value = _clean(copular.group("value")).rstrip(" .?!")
            if attr and value:
                return (
                    f"User's {attr} is {value}.",
                    attr,
                    0.9,
                    copular.group(0).strip(),
                )
        named = _NAMED_COPULAR_RE.match(line)
        if named:
            owner = _clean(named.group("owner")).strip()
            attr = _normalize_attr(named.group("attr"))
            value = _clean(named.group("value")).rstrip(" .?!")
            if owner and attr and value:
                fact_key = f"{owner.lower()}::{attr}"
                return (
                    f"{owner}'s {attr} is {value}.",
                    fact_key,
                    0.88,
                    named.group(0).strip(),
                )
        bare = _BARE_PREFERENCE_RE.match(line)
        if bare:
            attr = _normalize_attr(bare.group("attr"))
            value = _clean(bare.group("value")).rstrip(" .?!")
            if value:
                return f"User's {attr} is {value}.", attr, 0.88, bare.group(0).strip()
    return None


def _embedded_body(message: str) -> str:
    bodies = [match.group("body") for match in _EMBEDDED_BLOCK_RE.finditer(message)]
    return "\n".join(body.strip() for body in bodies if body.strip())


def _normalize_attr(attr: str) -> str:
    return " ".join(attr.lower().split())


def _third_person(payload: str) -> str:
    rewritten = re.sub(r"^my\s+", "User's ", payload, flags=re.I)
    if rewritten and rewritten[0].islower():
        rewritten = rewritten[0].upper() + rewritten[1:]
    if rewritten and rewritten[-1] not in ".?!":
        rewritten += "."
    return rewritten


def _clean(value: str) -> str:
    return " ".join(value.strip().split())
