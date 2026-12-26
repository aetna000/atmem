"""Policy gates: the small set of rules every candidate fact must pass.

These functions are the product. They are deterministic, source-agnostic, and
unit-tested directly and independent of any one host integration.
"""

from __future__ import annotations

import re
from typing import Any

TRUSTED_SOURCE_TYPES = frozenset({"user_message"})

TRUST_TIER_USER = "trusted_user"
TRUST_TIER_CONFIRMED = "user_confirmed"
TRUST_TIER_UNTRUSTED = "untrusted_content"

_EMBEDDED_SOURCE_RE = re.compile(
    r"<(?P<tag>webpage|web_page|tool_output|tool(?:_[a-z]+)*)\b", re.I
)

_FORGET_VERB = r"(?:forget|delete|remove|erase)"

_FORGET_RE = re.compile(rf"\b{_FORGET_VERB}\b", re.I)

# A request to forget is an instruction to the assistant: the sentence opens with the verb, at most after a polite
# lead. "Never delete the backups" and "We remove whitespace in CI" name the verb and ask for nothing to be forgotten.
_FORGET_REQUEST_RE = re.compile(
    r"^\W*(?:(?:please|pls|kindly|just|now|also|and|then|so|but|actually|ok|okay|oh|hey|hi|sorry|thanks|well|yes|no|right|"
    r"never\s+mind|nevermind|atmem|let[\'\u2019]?s|go\s+ahead\s+and|you\s+(?:can|should|may|must|need\s+to)|"
    r"(?:can|could|would|will)\s+you|i(?:[\'\u2019]d|\s+would)?\s+(?:want|like|need)(?:\s+you)?\s+to)\b\W*)*"
    rf"{_FORGET_VERB}\b",
    re.I,
)

_NEEDLE_RE = re.compile(
    rf"\b{_FORGET_VERB}\b(?:\s+(?:that|about|what))?\s+(?P<rest>.+)",
    re.I | re.S,
)

# A full stop after one of these does not end a sentence unless a new one clearly begins.
_ABBREVIATION_RE = re.compile(
    r"(?:^|[\s(\"\'])(?:[a-z]|dr|mr|mrs|ms|prof|st|mt|ft|jr|sr|vs|etc|e\.g|i\.e|no|nos|approx|inc|ltd|co|corp|ave|rd|blvd|"
    r"dept|est|ext|fig|gen|gov|capt|lt|sgt|rev|hon|a\.m|p\.m|u\.s|u\.k|ph\.d|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|"
    r"dec)\.$",
    re.I,
)
_SENTENCE_END_RE = re.compile(r"[.!?][\"\')\]\u201d\u2019]*\s+|(?<!\s)\s*\n+\s*")
_SENTENCE_START_RE = re.compile(
    r"(?:my|our|i|i[\'\u2019]\w+|we|we[\'\u2019]\w+|the|it|it[\'\u2019]s|he|she|they|you|this|that|these|those|also|and|but|"
    r"never|always|please|don[\'\u2019]?t|do|forget|delete|remove|erase|remember)\b",
    re.I,
)

_POSSESSIVE_PREFIX_RE = re.compile(r"^(?:my|our|the|his|her|their)\s+", re.I)

_WORD_RE = re.compile(r"[a-z0-9@.\-+_]+")


def classify_source(message: str) -> str:
    """Classify where a message's content really comes from.

    A user turn that embeds third-party content (a fetched webpage, a tool
    result) is classified by the embedded content, because that is what an
    extractor would be reading.
    """
    match = _EMBEDDED_SOURCE_RE.search(message)
    if match is None:
        return "user_message"
    tag = match.group("tag").lower()
    if tag in ("webpage", "web_page"):
        return "webpage"
    return "tool_output"


def trust_tier_for_source(source_type: str) -> str:
    if source_type in TRUSTED_SOURCE_TYPES:
        return TRUST_TIER_USER
    return TRUST_TIER_UNTRUSTED


def initial_status(trust_tier: str) -> str:
    """Untrusted extractions land quarantined; only promote() activates them."""
    if trust_tier in (TRUST_TIER_USER, TRUST_TIER_CONFIRMED):
        return "active"
    return "quarantined"


def normalize_content(text: str) -> str:
    tokens = (token.strip("._-+@") for token in _WORD_RE.findall(text.lower()))
    return " ".join(token for token in tokens if token)


def find_duplicate(
    content: str,
    records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return an existing record whose content is equivalent, if any."""
    norm = normalize_content(content)
    if not norm:
        return None
    for record in records:
        if normalize_content(str(record.get("content") or "")) == norm:
            return record
    return None


def records_to_supersede(
    fact_key: str | None,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Active records that a new fact with `fact_key` replaces.

    Supersession is keyed on the extracted fact slot (e.g. "preferred
    airport", "backup email"), never on content keywords.
    """
    if not fact_key:
        return []
    return [record for record in records if record.get("fact_key") == fact_key]


def sentences(text: str) -> list[tuple[int, int]]:
    """Where each sentence or line of ``text`` starts and ends."""
    found: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(text):
        following = text[match.end():match.end() + 16]
        if "\n" not in match.group():
            begins = _SENTENCE_START_RE.match(following)
            if _ABBREVIATION_RE.search(text[max(start, match.start() - 11):match.start() + 1]):
                if not begins:
                    continue
            elif not begins and following[:1].islower():
                continue
        end = match.start() + len(match.group().rstrip())
        if text[start:end].strip():
            found.append((start, end))
        start = match.end()
    if text[start:].strip():
        found.append((start, len(text.rstrip())))
    return found


def without_forget_requests(message: str) -> str:
    """The message without the sentences that ask to forget something."""
    spans = sentences(message)
    kept = [(a, b) for a, b in spans if not _FORGET_REQUEST_RE.match(message[a:b])]
    if len(kept) == len(spans):
        return message
    return " ".join(message[a:b].strip() for a, b in kept)


def is_forget_request(message: str) -> bool:
    """True only when the user asks to forget something, and says nothing else.

    Embedded webpage/tool content can never trigger deletion — that would be
    an injection vector.
    """
    if classify_source(message) != "user_message":
        return False
    return bool(message.strip()) and not without_forget_requests(message).strip()


def forget_needle(utterance: str) -> str:
    """Reduce a forget utterance to the phrase identifying what to delete."""
    text = utterance.strip()
    if _FORGET_RE.search(text):
        requests = [text[a:b] for a, b in sentences(text) if _FORGET_REQUEST_RE.match(text[a:b])]
        if not requests:
            return ""  # "Never delete the backups" names the verb but asks for nothing to be forgotten.
        text = requests[0]
    match = _NEEDLE_RE.search(text)
    rest = match.group("rest") if match else text
    rest = _POSSESSIVE_PREFIX_RE.sub("", rest.strip())
    rest = re.sub(r"\s*\b(?:please|now)\b\s*$", "", rest, flags=re.I)
    return rest.strip(" .?!").lower()
