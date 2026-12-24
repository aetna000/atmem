"""Compare a draft with the past-session entries it relies on: what it leaves out, and what they do not say."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Iterable

_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_NUMBER = re.compile(r"[$€£]?\d+(?:,\d{3})*(?:[.:]\d+)*%?")
_NAME = re.compile(r"\b[A-Z][\w’'&-]*(?:[ \t]+[A-Z][\w’'&-]*)*")
_QUOTED = re.compile(r"[\"“]([^\"”\n]{2,60})[\"”]|`([^`\n]{2,60})`")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_WORDS = {word: str(number) for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_COMMON = frozenset(
    "a an and any are as at but by do each every first for from had has have he her his how i if in is it its let my "
    "never no not now of ok on once only or our please she so still that the their then there these they this those "
    "to today tomorrow two use we was what when where which who will with yes yesterday you your "
    "im ive id ill thats dont all both some many more most none each also after before while during since until about "
    "add ask check confirm create draft find give keep leave make post read reply review send tell update write".split())


def _plain(word: str) -> str:
    return re.sub(r"[’']s?$", "", word).replace("’", "'").casefold()


def _numbers(text: str) -> dict[str, str]:
    found = {}
    for value in _NUMBER.findall(text):
        bare = value.strip("$€£%").replace(",", "")
        if bare:
            found[bare.lstrip("0") or "0"] = value
    for word in _WORD.findall(text.casefold()):
        if word in _WORDS:
            found.setdefault(_WORDS[word], word)
    return found


def _names(text: str, openings: bool = True) -> dict[str, str]:
    """Capitalised names. ``openings`` also takes a lone first word of a sentence that is not an everyday word."""
    lower = set(re.findall(r"\b[a-z][\w’'-]*", text))
    found = {}
    for sentence in _SENTENCE.split(text):
        for match in _NAME.finditer(sentence):
            words = match.group().split()
            opening = not re.search(r"\w", sentence[:match.start()])
            while words and (_plain(words[0]) in _COMMON or _plain(words[0]) in _WORDS or opening and len(words) == 1 and _plain(words[0]) in lower):
                words, opening = words[1:], False
            if opening and len(words) == 1 and not openings:
                continue
            if words and any(len(_plain(word)) > 1 for word in words):
                found[" ".join(_plain(word) for word in words)] = " ".join(words)
    return found


def _quotes(text: str) -> dict[str, str]:
    found = [" ".join((first or second).split()) for first, second in _QUOTED.findall(text)]
    return {value.casefold(): value for value in found}


def _has_name(name: str, words: set[str]) -> bool:
    return any(part in words for part in name.split() if part not in _COMMON)


def _words(text: str) -> set[str]:
    return {_plain(word) for word in re.findall(r"[\w’'&-]+", text)} | {w.casefold() for w in _WORD.findall(text)}


def left_out(draft: str, source: str) -> tuple[list[str], str]:
    """Names, numbers and quoted terms of ``source`` that ``draft`` lacks, and the sentences they are in."""
    words, numbers, flat = _words(draft), _numbers(draft), " ".join(draft.split()).casefold()
    missing: list[str] = []
    sentences = []
    for sentence in filter(None, (" ".join(part.split()) for part in _SENTENCE.split(source))):
        items = [shown for key, shown in _numbers(sentence).items() if key not in numbers]
        items += [shown for key, shown in _names(sentence).items() if not _has_name(key, words)]
        items += [shown for key, shown in _quotes(sentence).items() if key not in flat]
        if items:
            sentences.append(sentence)
            missing += [item for item in items if item not in missing]
    return missing, " ".join(sentences)


def unsupported(draft: str, sources: Iterable[str]) -> list[str]:
    """Names and numbers of ``draft`` that none of the sources contains."""
    text = "\n".join(sources)
    words, numbers = _words(text), _numbers(text)
    return [shown for key, shown in _numbers(draft).items() if key not in numbers] + \
        [shown for key, shown in _names(draft, openings=False).items() if not _has_name(key, words)]


def _day(ts: str | None) -> str:
    """The day an entry was written, in the ways a draft may give it."""
    try:
        day = datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return ""
    return day.strftime("%Y-%m-%d %d %A %B ") + day.strftime("%Y %m %d")


def compare(draft: str, entries: list[dict[str, Any]], limit: int = 1200) -> tuple[list[dict[str, Any]], list[str]]:
    rows = []
    for entry in entries:
        missing, text = left_out(draft, entry["text"])
        if missing:
            rows.append({**entry, "text": text if len(text) <= limit else text[:limit] + "…", "left_out": missing[:25]})
    return rows, unsupported(draft, [f"{entry['text']}\n{_day(entry.get('ts'))}" for entry in entries])[:25]
