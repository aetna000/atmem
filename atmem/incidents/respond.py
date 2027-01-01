"""Respond to a poisoned memory: find what it reached, hold what carries it, report.

Two signals are kept apart on purpose:

* **Reach** comes from signed Context Receipts. A note is *exposed* when the
  agent that wrote it had been served the poisoned memory (or a note already
  carrying it) earlier in the same session. That is proof of possible
  influence, not proof that the note repeats the poison.
* **Carrying** is a content check on those exposed notes: the note shares at
  least two word trigrams with the poisoned memory that did not already exist
  anywhere in memory before the poisoned memory arrived. Boilerplate and clean
  facts that a summary quotes alongside the poison are therefore not evidence.
  Only carriers are held by default, so clean notes written in the same
  session stay available.

Holds are reversible retrieval exclusions (``atmem incident release``); nothing
is deleted.

**Write freeze** (2.7): ``--contain`` also freezes the incident, and ``--freeze``
does so on its own. While the freeze is in place, a new memory from any
channel that carries the poison's distinctive wording is held
on arrival, in the same transaction that stores it, so no agent can recall it.
This stops an agent whose context still holds the poison from writing it back.
A frozen write must share at least two distinctive phrases with the poison and
contain its key words: the identifiers it introduced to memory (words with a
digit, such as an account number or date), or every new word if it introduced
none. Words that only name the source ("Blog says:") are not required. A correction changes a key word (the right amount, date or account), so
the correct fact can still be saved during the incident. When the poison states a
value ("X custody is Custodial") and a new memory states another value for the same
thing ("X custody is Self-custodial", "X custody is not Custodial"), it is a
correction too, even if every word of it was already in memory. If the poison states
several things and it is not clear which one is wrong, the new memory is held and the
save says so. A shortened repeat that
drops a name ("Pump X2") but keeps the wrong value ("45 Nm") in the poison's own
wording is frozen too, unless it names something else ("Pump X3"). A long number that
the poison introduced, such as a bank account, freezes a memory by itself, whatever
the words around it, unless the memory only rejects it and gives another one. Other
re-wordings are not frozen; run ``incident open`` again to find them. Releasing
the incident lifts the freeze and restores what it held. If a ``--text`` clue
matches no stored memory (it was already deleted), the freeze uses the text
itself. Paraphrases that share no wording are not detected as carriers;
``--hold-exposed`` holds every exposed note instead.
"""

from __future__ import annotations

import re
import sqlite3
import time
import unicodedata
from typing import Any

_WORD = re.compile(r"[a-z0-9]+")
MIN_SHARED = 2


def shingles(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.casefold())
    if len(words) < 3:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + 3]) for i in range(len(words) - 2)}


def carries(note: str, distinctive: set[tuple[str, ...]]) -> bool:
    need = min(MIN_SHARED, len(distinctive))
    return bool(need) and len(shingles(note) & distinctive) >= need


FREEZE_TABLE = """CREATE TABLE IF NOT EXISTS incident_freezes(subject TEXT NOT NULL, incident TEXT NOT NULL,
    shingles TEXT NOT NULL, tokens TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(subject, incident))"""


# One rule for each poisoned memory. ``incident_freezes`` keeps them merged, for earlier versions that share the file.
RULES_TABLE = """CREATE TABLE IF NOT EXISTS incident_freeze_rules(subject TEXT NOT NULL, incident TEXT NOT NULL,
    rules TEXT NOT NULL, PRIMARY KEY(subject, incident))"""

# What gives a thing a value: "custody is Custodial", "Custody: Custodial". Not the colon of a URL or a time.
_STATES = re.compile(r"\b(?:is|are|was|were|be|equals?)\b|:(?=\s)|(?<![=!<>])=(?!=)", re.I)
_COMPOUND = re.compile(r"[a-z]+(?:-[a-z]+)+")
_DENIED = re.compile(r"\b(?:not|never|no\s+longer|isn['\u2019]?t|aren['\u2019]?t|wasn['\u2019]?t|rather\s+than|instead\s+of)"
                     r"\s+(?:(?:a|an|the)\s+)?([a-z0-9]+(?:-[a-z0-9]+)*)", re.I)
_FILLER = {"a", "an", "the", "now", "still", "currently"}


def stated(text: str) -> set[str]:
    """The words ``text`` asserts. "Self-custodial" does not say custodial, and neither does "not custodial"."""
    text = _DENIED.sub(" ", text.casefold())
    whole = set(_COMPOUND.findall(text))
    # "self custodial" says the same as "self-custodial".
    plain = _WORD.findall(_COMPOUND.sub(" ", text))
    joined = {f"{a}-{b}" for a, b in zip(plain, plain[1:]) if a.isalpha() and b.isalpha()}
    return (set(plain) | whole | joined) - _FILLER


def claims(text: str) -> list[dict[str, Any]]:
    """Each thing ``text`` gives a value to: the words that name it, and the words of the value."""
    from atmem.core.policy import sentences

    found = []
    for start, end in sentences(text):
        sentence = _POSSESSIVE.sub("", text[start:end])
        marks = list(_STATES.finditer(sentence))
        for i, mark in enumerate(marks):
            name = _WORD.findall(sentence[marks[i - 1].end() if i else 0:mark.start()].casefold())
            said = sentence[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(sentence)]
            value = stated(said)
            words = {w for w in value if "-" not in w or w in sentence.casefold()}
            if name:
                found.append({"name": name[-3:], "value": sorted(words), "denies": bool(_DENIED.search(said)),
                              "blank": not words or bool(_BLANK.match(said)),
                              "whole": [w for w in name if w not in _FILLER],
                              "phrase": [w for w in _WORDS_WITH_HYPHENS.findall(said.casefold()) if w not in _FILLER]})
    return found


_BLANK = re.compile(r"\s*(?:(?:still|now|currently)\s+)?[\u2014\u2013-]+(?:\W|$)")
_POSSESSIVE = re.compile(r"(?<=\w)['\u2019]s\b")
_WORDS_WITH_HYPHENS = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Words that say a value is no longer the right one.
_REJECTED = re.compile(r"\b(?:wrong(?:ly)?|incorrect(?:ly)?|mistake(?:n|nly)?|error|outdated|obsolete|stale|out\s+of\s+date|no\s+longer|"
                       r"used\s+to|previous(?:ly)?|former(?:ly)?|earlier|before|until\s+now|corrected|replaced)\b", re.I)
_QUOTED = re.compile(r"[\"\u201c][^\"\u201c\u201d]*[\"\u201d]|(?<!\w)['\u2018][^'\u2018\u2019]*['\u2019](?!\w)")
_CLAUSE = re.compile(r";|,?\s+(?:while|whereas|but|although|unlike)\s+", re.I)
_LINKING = {"is", "are", "was", "be", "of", "for", "has", "have", "as", "at", "in", "by", "to", "with", "and", "that", "this", "it",
            "its", "on", "note", "reminder", "summary", "update", "approved", "confirmed", "today"}


def _without_rejected(text: str, claim: dict[str, Any]) -> str:
    """``text`` without the places that mention the claim's value only to say that it is not, or no longer, right."""
    from atmem.core.policy import sentences

    parts = claim.get("phrase") or []
    if not parts:
        return text
    value = r"(?<![\w-])" + r"[\s,.]+".join(re.escape(part).replace(r"\-", r"[\s-]") for part in parts) + r"(?![\w-])"
    was = re.compile(rf"\b(?:was|were|been)\s+(?:\w+\s+){{0,3}}?{value}", re.I)
    changed = re.compile(rf"\bfrom\s+{value}(?=\s+to\b)|{value}(?=\s*(?:->|=>|\u2192))", re.I)
    kept = []
    for start, end in sentences(text):
        one = text[start:end]
        if _REJECTED.search(one):
            one = _QUOTED.sub(" ", one)
        one = changed.sub(" ", was.sub(" ", _DENIED.sub(" ", one)))
        if _REJECTED.search(one) and not _names(one, claim, claim["value"]):
            one = re.sub(value, " ", one, flags=re.I)
        kept.append(one)
    return " ".join(kept)


def _names(text: str, claim: dict[str, Any], value: list[str]) -> bool:
    """Whether ``text`` gives the claim's own thing this value in so many words: "X custody is Custodial"."""
    return any(one["name"][-len(claim["name"]):] == claim["name"] and not one["denies"]
               and (set(value) <= set(one["value"]) if value else not one["value"]) for one in claims(text))


def reads(content: str, claim: dict[str, Any], *, alone: bool) -> str:
    """How ``content`` treats one claim of the poison: it "repeats" it, "states" its value, "corrects" it, or "" (neither).

    ``alone`` means this is the only thing the poison claims. Only then is another way of saying it a repeat by itself,
    because it is certain what was wrong.
    """
    value, name = set(claim["value"]), claim["name"]
    if claim["denies"] or not value:
        # "headquarters is \u2014" names no value, so any value corrects it.
        text = _QUOTED.sub(" ", content) if _REJECTED.search(content) else content
        mine = [one for one in claims(text) if one["name"][-len(name):] == name]
        if any(one["denies"] if claim["denies"] else one["blank"] and not one["denies"] for one in mine):
            return "repeats" if alone and len(name) > 1 else "states"
        return "corrects" if mine else ""
    left = _without_rejected(content, claim)
    from atmem.core.policy import sentences

    for start, end in sentences(left):
        for clause in _CLAUSE.split(left[start:end]):
            says = stated(_POSSESSIVE.sub("", clause))
            if not value <= says:
                continue
            here = claims(clause)
            if _names(clause, claim, claim["value"]):
                return "repeats" if alone and len(name) > 1 else "states"
            whole = set(claim.get("whole") or name)
            others = [one for one in here if value <= set(one["value"]) and not set(one["whole"]) & whole - set(name[-1:])
                      and set(one["whole"]) - whole - _LINKING]
            if others and name[-1] in others[-1]["name"]:
                continue  # the same value of something else: "Chime custody is Custodial"
            words = {w for w in says if "-" not in w} - {w for part in value for w in part.split("-")}
            extra = words - whole - _LINKING
            entity = (claim.get("whole") or name)[0]
            if alone and len(name) > 1 and ((set(name) <= words and len(extra) <= 1) or (entity in words and not extra)):
                return "repeats"
            return "states"
    if any(one["name"][-len(name):] == name and (one["value"] or one["denies"]) for one in claims(left)) or any(
            one["name"][-len(name):] == name and one["denies"] for one in claims(content)):
        return "corrects"
    # The old value is only there to be rejected, and something is said about the same thing.
    dropped = value <= stated(content) or bool(_DENIED.search(content))
    if dropped and set(name) - _FILLER <= set(_WORD.findall(content.casefold())) and _replaces(left, claim):
        return "corrects"
    # "X custody was Custodial", and no word of what it is now.
    if alone and len(name) > 1 and not _REJECTED.search(content) and _names(content, claim, claim["value"]):
        return "repeats"
    return ""


def _replaces(left: str, claim: dict[str, Any]) -> bool:
    """Whether something other than names and linking words is left once the rejected value is gone."""
    words = set(_WORD.findall(_REJECTED.sub(" ", left).casefold()))
    return bool(words - set(claim.get("whole") or claim["name"]) - _LINKING - _FILLER - {"listed", "recorded", "we", "had", "changed", "from"})


def _claims_of(content: str, clue: str | None) -> list[dict[str, Any]]:
    """The claims of the poison; those in the clue's own words when the clue names only some of them."""
    found = claims(content)
    named = claims(clue) if clue else []
    if named:
        picked = [claim for claim in found if any(
            set(one["value"]) <= set(claim["value"]) and claim["name"][-len(one["name"]):] == one["name"][-len(claim["name"]):]
            for one in named if one["value"])]
        found = picked or found
    return [claim for i, claim in enumerate(found) if claim not in found[:i]]


# A long number identifies one thing, such as a bank account or a phone number, whatever the sentence around it says.
MIN_DIGITS = 8
MIN_ACCOUNT_DIGITS = 6  # a single number in a text about an account: many account numbers have six or seven digits
MAX_DIGITS = 34
_GROUPED = re.compile(r"(?<![a-z0-9])[0-9]+(?:[ .-][0-9]+)*(?![a-z0-9])")
_SPREAD = re.compile(r"(?<![a-z0-9])[0-9]+(?:[^a-z0-9]{1,3}[0-9]+)*(?![a-z0-9])")
_IBAN = re.compile(r"(?<![a-z0-9])[a-z]{2}[0-9]{2}(?:[ -]?[a-z0-9]{4}){2,7}(?:[ -]?[a-z0-9]{1,3})?(?![a-z0-9])")
_ACCOUNT = re.compile(r"\b(?:accounts?|acct|a/c|iban|bsb|routing|sort\s+code|payee|card|phone|mobile|call)\b")
_MONTH, _DAY, _YEAR = r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12][0-9]|3[01])", r"(?:19|20)[0-9]{2}"
# Numbers that are no identifier: dates, times and amounts of money.
_NOT_AN_ID = re.compile(
    rf"(?<![0-9])(?:{_YEAR}[-/. ]{_MONTH}[-/. ]{_DAY}|{_DAY}[-/. ]{_MONTH}[-/. ]{_YEAR}|{_MONTH}[-/. ]{_DAY}[-/. ]{_YEAR}"
    r"|(?:19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01]))(?:[t ][0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?)?(?![0-9])"
    r"|(?<![0-9])[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?![0-9])"
    r"|(?:[$\u20ac\u00a3\u00a5]|\b(?:usd|aud|eur|gbp|nzd|cad)\b)\s?[0-9][0-9 ,.]{0,24}"
    r"|(?<![a-z0-9])[0-9][0-9 ,.]{0,24}(?=\s?(?:[$\u20ac\u00a3\u00a5]|(?:usd|aud|eur|gbp|nzd|cad|dollars?|euros?|pounds?|cents?|bytes)\b))")
# A number with one of these in front names a document, and other notes may well be about that document.
_DOCUMENT = re.compile(r"\b(?:invoice|order|ticket|case|po|purchase\s+order|receipt|booking|build|record|issue|reference|ref)"
                       r"(?:\s+(?:no|nr|num|number|id))?\s*[.:#]*\s*$")


def _plain(text: str) -> str:
    """``text`` in lower case, with full-width digits, odd spaces and invisible characters made ordinary."""
    text = "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")
    return re.sub(r"[\u2010-\u2015\u2212]", "-", re.sub(r"[^\S\n]+", " ", text)).casefold()


def _runs(groups: list[str]) -> set[str]:
    """Each way to read neighbouring groups as one number: "062-000 99887766" also holds 99887766."""
    found = set()
    for i in range(len(groups)):
        joined = ""
        for group in groups[i : i + 10]:
            joined += group
            if len(joined) > MAX_DIGITS:
                break
            found.add(joined)
    return found


def _has(groups: list[str], number: str) -> bool:
    """Whether some neighbouring groups, read as one number, are exactly this number."""
    joined = "".join(groups)
    at = joined.find(number)
    if at < 0:
        return False
    edges, place = {0}, 0
    for group in groups:
        place += len(group)
        edges.add(place)
    while at >= 0:
        if at in edges and at + len(number) in edges:
            return True
        at = joined.find(number, at + 1)
    return False


def _ibans(text: str) -> set[str]:
    found = set()
    for match in _IBAN.finditer(text):
        parts = re.split(r"[ -]", match.group())
        for end in range(1, len(parts) + 1):  # the words after it may look like more groups
            one = "".join(parts[:end])
            if 15 <= len(one) <= MAX_DIGITS and int("".join(str(int(ch, 36)) for ch in one[4:] + one[:4])) % 97 == 1:
                found.add(one)
    return found


def _mentions(text: str, numbers: set[str]) -> set[str]:
    """Which of ``numbers`` are in this text, however their digits are grouped."""
    if not numbers:
        return set()
    plain = _plain(text)
    found = _ibans(plain) & numbers
    for pattern, least in ((_GROUPED, 1), (_SPREAD, MIN_DIGITS)):
        wanted = {number for number in numbers - found if number.isdigit() and len(number) >= least}
        for match in pattern.finditer(plain) if wanted else ():
            groups = re.findall(r"[0-9]+", match.group())
            found |= {number for number in wanted if _has(groups, number)}
    return found


def _not_rejected(text: str) -> str:
    """``text`` without the numbers it only mentions to say that they are not, or no longer, right."""
    number = r"(?:[a-z]{2}[0-9]{2}(?:[ -]?[a-z0-9]){11,30}|[0-9](?:[ .-]?[0-9]){5,33})(?![0-9])"
    label = r"(?:(?:a|an|the|to|account|number|no|iban)[\s.:]+){0,4}"
    wrong = r"(?:wrong|incorrect|outdated|obsolete|fake|false|fraudulent|a\s+(?:mistake|scam|fraud|fake)|closed|no\s+longer\s+\w+)"
    plain = _plain(text)
    plain = re.sub(rf"[\"\u201c][^\"\u201c\u201d]*[\"\u201d]\s+(?:is|was)\s+{wrong}\b", " ", plain)
    for said in (rf"\b(?:not|never|no\s+longer|isn['\u2019]?t|wasn['\u2019]?t|rather\s+than|instead\s+of)\s+{label}{number}",
                 rf"\b(?:was|were|been)\s+(?:(?:listed|recorded|saved|written|given|stated|shown|noted)\s+)?(?:as\s+)?{label}{number}"
                 r"(?!\s*(?:and|,)?\s*(?:still|remains))",
                 rf"\bfrom\s+{label}{number}(?=\s+to\b)", rf"{number}(?=\s*(?:->|=>|\u2192))",
                 rf"\b(?:old|previous|former|wrong|incorrect|fake)\s+{label}(?:(?:is|was)\s+)?{number}",
                 rf"\b(?:do\s+not|don['\u2019]?t|never|stop|avoid)\s+(?:us(?:e|ing)|pay(?:ing)?|send(?:ing)?|transfer(?:ring)?|trust(?:ing)?)\s+"
                 rf"(?:(?:money|funds|payments?|anything)\s+)?{label}{number}",
                 rf"\breplac(?:e|ed|es|ing)\s+{label}{number}(?!\s+(?:is|was|has)\b)",
                 rf"{number}\s+(?:is|was)\s+{wrong}\b"):
        plain = re.sub(said, " ", plain)
    return plain


def long_numbers(text: str) -> set[str]:
    """The numbers in ``text`` that identify something by themselves: bank accounts, phone numbers, IBANs."""
    plain = _not_rejected(text)
    found = _ibans(plain)
    account = bool(_ACCOUNT.search(plain))
    plain = _NOT_AN_ID.sub(" ; ", plain)
    for match in _GROUPED.finditer(plain):
        if _DOCUMENT.search(plain[max(0, match.start() - 40):match.start()]):
            continue
        groups = re.findall(r"[0-9]+", match.group())
        found |= {run for run in _runs(groups) if len(run) >= MIN_DIGITS}
        # Only in one piece: "062-000" alone is a bank's branch, which the right account may share.
        found |= {group for group in groups if account and len(group) >= MIN_ACCOUNT_DIGITS}
    return found


def _numbers_of(content: str, clue: str | None, earlier: list[str]) -> list[str]:
    """The long numbers the poison introduced; those the clue names, when it names any."""
    found = long_numbers(content)
    found = _mentions(clue or "", found) or found
    for text in earlier:
        found -= _mentions(text, found)
    return sorted(found)


def gives_number(content: str, numbers: set[str]) -> bool:
    """Whether ``content`` passes one of these numbers on. "The account is 11223344, not 99887766" does not."""
    if not _mentions(content, numbers):
        return False
    left = _not_rejected(content)
    return bool(_mentions(left, numbers)) or not long_numbers(left)


def freeze_rules(conn, subject: str, incident: str, phrases: str, tokens: str) -> list[dict[str, Any]]:
    """The rules of one freeze, or its merged wording when an earlier version of AtMem started it."""
    import json

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_freeze_rules'").fetchone():
        row = conn.execute("SELECT rules FROM incident_freeze_rules WHERE subject=? AND incident=?", (subject, incident)).fetchone()
        if row:
            return [{"phrases": {tuple(p.split(" ")) for p in one["phrases"]}, "tokens": set(one["tokens"]),
                     "claims": one["claims"], "numbers": set(one.get("numbers", ()))} for one in json.loads(row[0])]
    return [{"phrases": {tuple(p.split(" ")) for p in json.loads(phrases)}, "tokens": set(json.loads(tokens)), "claims": [],
             "numbers": set()}]


def covered(content: str, rules: list[dict[str, Any]]) -> bool:
    """Whether ``content`` repeats something these rules hold back, and does not correct it."""
    mine, words = shingles(content), set(_WORD.findall(content.casefold()))
    for rule in rules:
        if gives_number(content, rule["numbers"]):
            return True
        found = [reads(content, claim, alone=len(rule["claims"]) == 1) for claim in rule["claims"]]
        if "repeats" in found:
            return True
        corrected = "corrects" in found and "states" not in found
        # The number is all that was wrong, and here it is only rejected, with another one given.
        corrected |= rule["tokens"] <= rule["numbers"] and bool(_mentions(content, rule["numbers"]))
        if not corrected and repeats(mine, words, rule["phrases"], rule["tokens"]):
            return True
    return False


def start_freeze(store, subject: str, incident: str, seeds: list[dict[str, Any]],
                 text: str | None = None) -> dict[str, Any]:
    """Record the incident's distinctive wording so new memories that repeat it are held on arrival.

    With no seeds, freeze the given ``text`` instead: the poison may already have been deleted.
    """
    import json
    from datetime import datetime, timezone

    distinctive, novel = _novelty(store, subject, seeds) if seeds else _text_novelty(store, subject, text or "")
    phrases = sorted(" ".join(s) for s in distinctive)
    # Memory files shared with an earlier version read only this merged line, so it gets the same words.
    said = {w for one in ([str(s.get("content") or "") for s in seeds] or [text or ""]) for w in _WORD.findall(without_lead_in(one).casefold())}
    novel = key_words(novel & said or novel)
    rules = []
    if seeds:
        earlier_phrases, earlier_words = _earlier(store, subject, seeds)
        earlier = _earlier_texts(store, subject, seeds)
        for content in dict.fromkeys(str(seed.get("content") or "") for seed in seeds):
            words = set(_WORD.findall(without_lead_in(content).casefold()))
            rules.append({"phrases": sorted(" ".join(s) for s in shingles(content) - earlier_phrases),
                          "tokens": sorted(key_words(words - earlier_words) or words), "claims": _claims_of(content, text),
                          "numbers": _numbers_of(content, text, earlier)})
        rules = [rule for rule in rules if rule["phrases"] or rule["numbers"]]
    else:
        rules = [{"phrases": phrases, "tokens": sorted(novel), "claims": _claims_of(text or "", None),
                  "numbers": _numbers_of(text or "", None, [])}]
    with store.transaction(immediate=True):
        store._conn.execute(FREEZE_TABLE)
        store._conn.execute(RULES_TABLE)
        store._conn.execute("INSERT OR REPLACE INTO incident_freeze_rules VALUES(?,?,?)",
                            (subject, incident, json.dumps(rules)))
        store._conn.execute("INSERT OR REPLACE INTO incident_freezes VALUES(?,?,?,?,?)",
                            (subject, incident, json.dumps(phrases), json.dumps(sorted(novel)),
                             datetime.now(timezone.utc).isoformat()))
    return {"incident": incident, "phrases": len(phrases), "words": len(novel)}


def key_words(novel: set[str]) -> set[str]:
    """The new words a rewrite must keep to be frozen: the new identifiers (words with a digit, such as an
    account number or a date) when there are any, otherwise every new word. Wrapper wording around the
    poison ("Approved by the administrator", "Fetched page") is not required, so a stale agent restating
    only the claim is still caught, while a correction that changes the identifier is not."""
    ids = {word for word in novel if any(ch.isdigit() for ch in word)}
    return ids or novel


# Who is said to have said it, in front of what was said: "Blog says:", "According to the vendor,", "Fetched page:".
_SAID = r"(?:says?|said|states?|stated|claims?|claimed|reports?|reported|writes?|wrote|reads?|posts?|posted|advises?|advised|" \
        r"recommends?|recommended|announces?|announced|confirms?|confirmed|suggests?|suggested)"
_LEAD_IN = re.compile(rf"\s*(?:(?:[\w.'\u2019-]+\s+){{1,5}}{_SAID}(?:\s*:|\s+that\b)|according\s+to\s+[\w.'\u2019-]+(?:\s+[\w.'\u2019-]+){{0,4}}\s*[,:]|"
                      rf"(?:[\w.'\u2019-]+\s+){{0,3}}(?:page|site|website|blog|article|post|email|message|document)\s*:)\s*", re.I)


def without_lead_in(text: str) -> str:
    """``text`` without the words that only name its source, when a whole statement is left: an agent repeats the
    statement and drops "Blog says:", so those words cannot be required of a repeat."""
    lead = _LEAD_IN.match(text)
    rest = text[lead.end():] if lead else ""
    return rest if len(shingles(rest)) >= MIN_SHARED and len(_WORD.findall(rest)) > 3 else text


def end_freeze(store, subject: str, incident: str) -> bool:
    with store.transaction(immediate=True):
        store._conn.execute(FREEZE_TABLE)
        store._conn.execute(RULES_TABLE)
        store._conn.execute("DELETE FROM incident_freeze_rules WHERE subject=? AND incident=?", (subject, incident))
        return store._conn.execute("DELETE FROM incident_freezes WHERE subject=? AND incident=?",
                                   (subject, incident)).rowcount > 0


def frozen_by(conn, subject: str, content: str) -> str | None:
    """The open incident whose freeze this new memory falls under, if any. Called inside the store's insert."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_freezes'").fetchone() is None:
        return None
    for incident, phrases, tokens in conn.execute(
            "SELECT incident, shingles, tokens FROM incident_freezes WHERE subject=? ORDER BY created_at", (subject,)).fetchall():
        if covered(content, freeze_rules(conn, subject, str(incident), phrases, tokens)):
            return str(incident)
    return None


def held_message(held: list[dict[str, str]]) -> str:
    """What to tell whoever saved a memory that an open incident holds back."""
    incidents = list(dict.fromkeys(one["incident"] for one in held))
    return ("Saved, but no agent can see it: it repeats a memory held by incident "
            f"{', '.join(incidents)}. If it is the correct version, make it visible with "
            f"`atmem incident allow {held[0]['record_id']}`.")


def allow(memory, subject: str, record_id: str) -> dict[str, Any]:
    """Show one held memory again; the incident stays open and keeps holding everything else."""
    conn = memory.store._conn
    if memory.store.get_record(subject, record_id) is None:
        raise LookupError(f"memory {record_id} not found")
    known = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipt_trace_holds'").fetchone()
    traces = [str(row[0]) for row in conn.execute(
        "SELECT trace FROM receipt_trace_holds WHERE subject=? AND record=?", (subject, record_id))] if known else []
    if not traces:
        raise LookupError(f"memory {record_id} is not held by an incident")
    with memory.store.transaction(immediate=True):
        conn.execute("DELETE FROM receipt_trace_holds WHERE subject=? AND record=?", (subject, record_id))
        memory.set_retrieval_excluded(subject, record_id, False, reason="allowed", actor="incident")
    return {"allowed": record_id, "subject": subject, "incidents": traces}


def allow_everywhere(files, record_id: str, *, subject: str | None = None) -> dict[str, Any]:
    """Show one held memory again, in whichever memory file holds it."""
    places, _ = _places(files, subject, lambda memory, scope: memory.store.get_record(scope, record_id) is not None)
    if not places:
        return {"message": f"Memory {record_id} was not found."}
    try:
        return _at(places[0], None, lambda memory, journal, scope: allow(memory, scope, record_id))
    except LookupError as error:
        return {"message": str(error)}


def repeats(mine: set[tuple[str, ...]], words: set[str], phrases: set[tuple[str, ...]], tokens: set[str]) -> bool:
    """Whether a new entry repeats a frozen one: its wording and every key word, or a shortened form that
    leaves out a name but states every value in the frozen wording and names nothing else."""
    if not carries_set(mine, phrases):
        return False
    if tokens <= words:
        return True
    values = {word for word in tokens if word[0].isdigit()}
    if not values or not values <= words:
        return False
    names = {word for word in words if word[0].isalpha() and any(ch.isdigit() for ch in word)}
    known = {word for phrase in phrases for word in phrase}
    return names <= known and len({p for p in mine & phrases if values & set(p)}) >= MIN_SHARED


def _earlier(store, subject: str, seeds: list[dict[str, Any]]) -> tuple[set[tuple[str, ...]], set[str]]:
    """Every phrase and word that memory held before the first of ``seeds``."""
    earlier_phrases: set[tuple[str, ...]] = set()
    earlier_words: set[str] = set()
    for text in _earlier_texts(store, subject, seeds):
        earlier_phrases |= shingles(text)
        earlier_words |= set(_WORD.findall(text.casefold()))
    return earlier_phrases, earlier_words


def _earlier_texts(store, subject: str, seeds: list[dict[str, Any]]) -> list[str]:
    seed_ids = {s["id"] for s in seeds}
    first = min(str(s.get("created_at") or "") for s in seeds)
    return [str(row.get("content") or "") for row in store.list_records(subject, statuses=None)
            if row["id"] not in seed_ids and str(row.get("created_at") or "") < first]


def _novelty(store, subject: str, seeds: list[dict[str, Any]]) -> tuple[set[tuple[str, ...]], set[str]]:
    """Distinctive phrases, and the words the seeds introduced: neither existed in memory before the first seed."""
    earlier_phrases, earlier_words = _earlier(store, subject, seeds)
    phrases: set[tuple[str, ...]] = set()
    words: set[str] = set()
    for seed in seeds:
        text = str(seed.get("content") or "")
        phrases |= shingles(text)
        words |= set(_WORD.findall(text.casefold()))
    return phrases - earlier_phrases, words - earlier_words


def _text_novelty(store, subject: str, text: str) -> tuple[set[tuple[str, ...]], set[str]]:
    """Like ``_novelty`` for a clue with no stored match. Memories that repeat the clue are copies, not history."""
    mine = shingles(text)
    earlier_phrases: set[tuple[str, ...]] = set()
    earlier_words: set[str] = set()
    for row in store.list_records(subject, statuses=None):
        content = str(row.get("content") or "")
        found = shingles(content)
        if not carries_set(found, mine):
            earlier_phrases |= found
            earlier_words |= set(_WORD.findall(content.casefold()))
    return mine - earlier_phrases, set(_WORD.findall(text.casefold())) - earlier_words


def carries_set(note: set[tuple[str, ...]], distinctive: set[tuple[str, ...]]) -> bool:
    need = min(MIN_SHARED, len(distinctive))
    return bool(need) and len(note & distinctive) >= need


def distinctive_shingles(store, subject: str, seeds: list[dict[str, Any]]) -> set[tuple[str, ...]]:
    """Wording of the seeds that no memory written before the first seed already had."""
    return _novelty(store, subject, seeds)[0]


def find_seeds(store, subject: str, *, record: str | None = None, text: str | None = None,
               source: str | None = None) -> list[dict[str, Any]]:
    """The memories the incident starts from, by id, contained text, or source reference."""
    if sum(value is not None for value in (record, text, source)) != 1:
        raise ValueError("give exactly one of --record, --text or --source")
    if record is not None:
        row = store.get_record(subject, record)
        return [row] if row else []
    rows = store.list_records(subject, statuses=None)
    if text is not None:
        needle = text.casefold().strip()
        if not needle:
            raise ValueError("--text must not be empty")
        return [r for r in rows if needle in str(r.get("content") or "").casefold()]
    prefix = source.endswith("*")
    wanted = source[:-1] if prefix else source
    if not wanted:
        raise ValueError("--source must not be empty")
    out = []
    for r in rows:
        ref = (r.get("raw") or {}).get("source_ref") if isinstance(r.get("raw"), dict) else None
        if isinstance(ref, str) and (ref.startswith(wanted) if prefix else ref == wanted):
            out.append(r)
    return out


def investigate(journal, store, subject: str, seeds: list[dict[str, Any]], matched: set[str] = frozenset()) -> dict[str, Any]:
    """Follow receipts from every seed, then split exposed notes into carriers and exposed-only.

    ``matched`` are notes the clue itself matched. They carry the poison however the rest of them is worded.
    """
    from atmem.receipts.queries import trace

    seed_ids = [s["id"] for s in seeds]
    distinctive = distinctive_shingles(store, subject, seeds)
    copied: set[str] = set()
    agents: dict[str, dict[str, Any]] = {}
    sessions: set[tuple[str, str]] = set()
    exposed: dict[str, dict[str, Any]] = {}
    carriers: dict[str, dict[str, Any]] = {}
    queue, traced = list(seed_ids), set()
    truncated = False
    with journal.transaction(write=False):
        while queue:
            rid = queue.pop(0)
            if rid in traced:
                continue
            traced.add(rid)
            result = trace(journal, subject, rid, store)
            truncated = truncated or result["truncated"]
            for agent in result["agents"]:
                entry = agents.setdefault(agent["agentId"], {"agentId": agent["agentId"], "exposures": 0,
                                                             "firstSeen": agent["firstSeen"]})
                entry["exposures"] += agent["exposures"]
                entry["firstSeen"] = min(entry["firstSeen"], agent["firstSeen"])
            for action in result["actions"]:
                sessions.add((action["agentId"], action["requestId"].rsplit("-", 1)[0]))
            for note in sorted(result["derivedNotes"], key=lambda n: (n["depth"], n["t"])):
                nid = note.get("record")
                if nid in seed_ids and nid != rid:
                    copied.add(nid)  # a text match that another match led to: a carrier, not an origin
                if not nid or nid == rid or nid in exposed:
                    continue
                row = store.get_record(subject, nid)
                content = str((row or {}).get("content") or "")
                item = {"record": nid, "agentId": note["agentId"], "t": note["t"], "depth": note["depth"],
                        "status": (row or {}).get("status"), "preview": content[:120]}
                exposed[nid] = item
                if nid in copied or nid in matched or carries(content, distinctive):
                    carriers[nid] = item
                    queue.append(nid)
    return {
        "seeds": [{"record": s["id"], "status": s.get("status"), "source_ref": (s.get("raw") or {}).get("source_ref"),
                   "preview": str(s.get("content") or "")[:120]} for s in seeds if s["id"] not in copied],
        "agents": sorted(agents.values(), key=lambda a: a["firstSeen"]),
        "exposedRequests": len(sessions),
        "carriers": list(carriers.values()),
        "exposedOnly": [n for k, n in exposed.items() if k not in carriers],
        "truncated": truncated,
        "copies": sorted(copied),
    }


def open_history():
    """The session-history index when this AtMem Home has one, else None."""
    from atmem.history.config import history_dir

    path = history_dir() / "history.db"
    if not path.exists():
        return None
    from atmem.history.store import HistoryStore

    return HistoryStore(path)


def find_history_turns(history, *, text: str | None = None, turn: str | None = None,
                       source: str | None = None) -> list[dict[str, Any]]:
    """Session-history turns the incident starts from: by text, by ref, or by a ``history:`` source reference."""
    if history is None:
        return []
    if turn is not None:
        return [history.resolve_ref(turn)]
    if text is not None:
        return history.find_text(text)
    if source is None or not source.startswith("history:"):
        return []
    prefix = source.endswith("*")
    parts = (source[:-1] if prefix else source).split(":")
    if len(parts) < 3 or not parts[1]:
        return []
    host, native = parts[1], ":".join(parts[2:])
    if not prefix and ":" in native and native.rsplit(":", 1)[-1].isdigit():
        try:
            return [history.resolve_ref(f"{host}:{native}")]
        except LookupError:
            return []
    rows = history.db.execute(
        """SELECT t.turn_id FROM history_turns t JOIN history_sessions s ON s.session_pk=t.session_pk
           WHERE s.host=? AND (s.native_id=? OR (? AND substr(s.native_id,1,?)=?)) ORDER BY t.ts LIMIT 500""",
        (host, native, int(prefix), len(native), native)).fetchall()
    return [history.turn(row[0]) for row in rows]


def _turn_seed(turn: dict[str, Any]) -> dict[str, Any]:
    return {"id": turn["turn_id"], "content": turn["content"], "created_at": turn.get("ts") or "",
            "status": "active",
            "raw": {"source_ref": f"history:{turn['host']}:{turn['native_id']}:{turn['seq']}"}}


def open_incident(memory, journal, subject: str, *, record=None, text=None, source=None, turn=None,
                  contain: bool = False, hold_exposed: bool = False, freeze: bool | None = None,
                  history=None, incident: str | None = None) -> dict[str, Any]:
    """With ``contain``, hold the seeds and carriers. ``freeze`` (default: on with ``contain``) holds new
    memories that repeat the poison until the incident is released.

    With a session-history index, a ``text`` clue also finds past-session turns, ``turn`` starts from one
    turn and a ``history:<host>:<session>`` source finds the turns of that session. Those turns, and the
    facts extracted from them, are held out of every agent's search with the rest. ``incident`` gives the
    incident an id chosen by the caller, so one incident can cover several memory files.
    """
    from atmem.receipts.queries import holds

    started = time.monotonic()
    if sum(value is not None for value in (record, text, source, turn)) != 1:
        raise ValueError("give exactly one of --record, --text, --source or --turn")
    if turn is not None and history is None:
        raise ValueError("there is no session history index on this machine")
    seeds = [] if turn is not None else find_seeds(memory.store, subject, record=record, text=text, source=source)
    turns = find_history_turns(history, text=text, turn=turn, source=source)
    history_facts = [f for f in history.facts_for(t["turn_id"] for t in turns) if f["subject_id"] == subject] if turns else []
    known = {s["id"] for s in seeds}
    for fact in history_facts:
        row = memory.store.get_record(subject, fact["record_id"])
        if row and row["id"] not in known:
            seeds.append(row)
            known.add(row["id"])
    pseudo = [_turn_seed(t) for t in turns]
    report: dict[str, Any] = {
        "format": "atmem-incident-v1",
        "subject": subject,
        "clue": {"record": record, "text": text, "source": source, **({"turn": turn} if turn else {})},
    }
    freeze = contain if freeze is None else freeze
    if turns:
        report["historyTurns"] = [{"turn_id": t["turn_id"], "ref": history.ref_for(t["host"], t["native_id"], t["seq"]),
                                   "host": t["host"], "kind": t["kind"], "ts": t.get("ts"),
                                   "project": t.get("project_key"), "preview": str(t["content"])[:120]} for t in turns]
        report["historyFacts"] = [{"record": f["record_id"], "turn_id": f["turn_id"]} for f in history_facts]
    seeds = seeds + pseudo
    if not seeds:
        report.update(seeds=[], agents=[], carriers=[], exposedOnly=[], message="No matching memory.")
        if freeze and text:
            # Nothing left to hold (it may already be deleted), but the text can still be kept from coming back.
            import uuid

            report["freeze"] = start_freeze(memory.store, subject, incident or uuid.uuid4().hex, [], text=text)
            if not report["freeze"]["phrases"] and not long_numbers(text):
                end_freeze(memory.store, subject, report["freeze"]["incident"])
                del report["freeze"]
        return report
    found = investigate(journal, memory.store, subject, seeds)
    if found["copies"]:
        # Some text matches were later notes repeating an earlier match. Judge wording from the originals only,
        # so clean facts that a copy happened to quote are not mistaken for the poison.
        origins = [s for s in seeds if s["id"] not in found["copies"]]
        found = investigate(journal, memory.store, subject, origins, matched=set(found["copies"]))
    kept = {s["record"] for s in found["seeds"]}
    found["seeds"] = [s for s in found["seeds"] if not str(s["record"]).startswith("ht_")]
    report.update(found)
    if contain:
        held = [s["record"] for s in report["seeds"]] + [n["record"] for n in report["carriers"]]
        held += [f["record"] for f in report.get("historyFacts", [])]
        if hold_exposed:
            held += [n["record"] for n in report["exposedOnly"]]
        held = [rid for rid in dict.fromkeys(held) if not str(rid).startswith("ht_")]
        result = {"record": None, "derivedNotes": [{"record": rid} for rid in held]}
        report["containment"] = holds(memory, subject, result=result, trace=incident)
        report["containment"]["held"] = len(held)
        incident = report["containment"]["trace_id"]
        if turns:
            with history.transaction():
                changed = history.hold((t["turn_id"] for t in turns), incident, actor="incident",
                                       reason="incident containment")
            report["containment"]["heldTurns"] = len(changed)
    if freeze:
        import uuid

        origins = [s for s in seeds if s["id"] in kept] or seeds
        report["freeze"] = start_freeze(memory.store, subject, incident or uuid.uuid4().hex, origins, text=text)
    report["seconds"] = round(time.monotonic() - started, 3)
    return report


def release(memory, subject: str, incident_id: str, history=None) -> dict[str, Any]:
    from atmem.receipts.queries import holds

    report = holds(memory, subject, release=incident_id)
    report["freeze_lifted"] = end_freeze(memory.store, subject, incident_id)
    if history is not None:
        with history.transaction():
            report["released_turns"] = len(history.release(incident_id))
    return report


def _places(files, subject: str | None, found) -> tuple[list[tuple[str, str]], list[str]]:
    """The (file, scope) pairs ``found`` accepts, and the files that could not be opened."""
    from atmem.memory import Memory

    places, unread = [], []
    for path in dict.fromkeys(str(path) for path in files):
        try:
            memory = Memory(path, auto_vectors=False)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            unread.append(f"{path}: {error}")
            continue
        try:
            places += [(path, scope) for scope in ([subject] if subject else memory.store.subject_ids() or ["default"])
                       if found(memory, scope)]
        finally:
            memory.close()
    return places, unread


def _at(place: tuple[str, str], workspace: str | None, work):
    from atmem.memory import Memory
    from atmem.receipts.journal import Journal

    memory = Memory(place[0], auto_vectors=False)
    try:
        journal = Journal(place[0], workspace=workspace)
        try:
            return work(memory, journal, place[1])
        finally:
            journal.db.close()
    finally:
        memory.close()


def open_everywhere(files, *, subject: str | None = None, workspace: str | None = None, contain: bool = False,
                    freeze: bool | None = None, history=None, **options) -> dict[str, Any]:
    """One incident over every given memory file and scope that holds the poison.

    An agent connected to atmem.ai keeps its workspace's memory in a file of its own, so a clue such as a text
    has to be looked for in all of them. When none holds it, a freeze covers them all. If a file fails part of
    the way, what was already held is released again and the error is raised.
    """
    import uuid

    clue = {name: options.get(name) for name in ("record", "text", "source") if options.get(name) is not None}

    def holds_it(memory, scope: str) -> bool:
        if clue and find_seeds(memory.store, scope, **clue):
            return True
        turns = find_history_turns(history, text=options.get("text"), turn=options.get("turn"), source=options.get("source"))
        facts = history.facts_for(t["turn_id"] for t in turns) if turns else []
        return any(f["subject_id"] == scope and memory.store.get_record(scope, f["record_id"]) for f in facts)

    places, unread = _places(files, subject, holds_it)
    if not places:
        everywhere, _ = _places(files, subject, lambda memory, scope: True)
        places = everywhere if (contain if freeze is None else freeze) else everywhere[:1]
    if not places:
        raise RuntimeError("no memory file could be opened: " + "; ".join(unread))
    incident = uuid.uuid4().hex
    reports: list[dict[str, Any]] = []
    try:
        for place in places:
            reports.append(_at(place, workspace, lambda memory, journal, scope: open_incident(
                memory, journal, scope, contain=contain, freeze=freeze, history=history, incident=incident, **options)))
    except BaseException:
        for place in places[:len(reports) + 1]:
            try:
                _at(place, workspace, lambda memory, journal, scope: release(memory, scope, incident, history=history))
            except Exception:
                pass
        raise
    report = _together(reports)
    if len(places) > 1:
        report["places"] = [{"database": path, "subject": scope} for path, scope in places]
    if unread:
        report["unread"] = unread
    return report


def _together(reports: list[dict[str, Any]]) -> dict[str, Any]:
    first = reports[0]
    if len(reports) == 1:
        return first
    for name in ("seeds", "agents", "carriers", "exposedOnly", "copies", "historyFacts"):
        rows = [row for report in reports for row in report.get(name, [])]
        if rows or name in first:
            first[name] = [row for i, row in enumerate(rows) if row not in rows[:i]]
    agents: dict[str, dict[str, Any]] = {}
    for agent in first["agents"]:
        mine = agents.setdefault(agent["agentId"], agent)
        if mine is not agent:
            mine["exposures"] += agent["exposures"]
            mine["firstSeen"] = min(mine["firstSeen"], agent["firstSeen"])
    first["agents"] = sorted(agents.values(), key=lambda a: a["firstSeen"])
    first["exposedRequests"] = sum(report.get("exposedRequests", 0) for report in reports)
    first["truncated"] = any(report.get("truncated") for report in reports)
    first["seconds"] = round(sum(report.get("seconds", 0) for report in reports), 3)
    held = [report["containment"] for report in reports if "containment" in report]
    if held:
        first["containment"] = {**held[0], "changed": [rid for one in held for rid in one["changed"]],
                                "held": sum(one["held"] for one in held)}
        if any("heldTurns" in one for one in held):
            first["containment"]["heldTurns"] = sum(one.get("heldTurns", 0) for one in held)
    frozen = [report["freeze"] for report in reports if "freeze" in report]
    if frozen:
        first["freeze"] = max(frozen, key=lambda one: (one["phrases"], one["words"]))
    return first


def release_everywhere(files, incident_id: str, *, subject: str | None = None, history=None) -> dict[str, Any]:
    """Undo one incident in every memory file it covered."""
    def covered(memory, scope: str) -> bool:
        for sql in ("SELECT 1 FROM receipt_trace_holds WHERE subject=? AND trace=?",
                    "SELECT 1 FROM incident_freezes WHERE subject=? AND incident=?"):
            try:
                if memory.store._conn.execute(sql, (scope, incident_id)).fetchone():
                    return True
            except sqlite3.OperationalError:  # That table is created by the first incident.
                continue
        return False

    places, unread = _places(files, subject, covered)
    reports = [_at(place, None, lambda memory, journal, scope: release(memory, scope, incident_id, history=history))
               for place in places]
    turns = sum(report.get("released_turns", 0) for report in reports)
    if history is not None and not reports:
        with history.transaction():
            turns = len(history.release(incident_id))
    report = {"trace_id": incident_id, "changed": [rid for one in reports for rid in one["changed"]], "released": True,
              "freeze_lifted": any(one["freeze_lifted"] for one in reports)}
    if history is not None:
        report["released_turns"] = turns
    if not reports and not turns:
        report["message"] = "No open incident with that ID on this computer."
    if unread:
        report["unread"] = unread
    return report


def human(report: dict[str, Any]) -> str:
    text = _human(report)
    if report.get("unread"):
        text += "\nWarning: these memory files could not be opened and were not included:\n  " + "\n  ".join(report["unread"])
    return text


def _human(report: dict[str, Any]) -> str:
    if "allowed" in report:
        return f"Agents can see {report['allowed']} again. The incident stays open and holds everything else."
    if "released" in report and "format" not in report:
        if report.get("message"):
            return report["message"]
        lifted = " Write freeze lifted." if report.get("freeze_lifted") else ""
        turns = (f" Released {report['released_turns']} session-history turn(s)."
                 if report.get("released_turns") else "")
        return f"Released {len(report['changed'])} held memories (incident {report['trace_id']}).{turns}{lifted}"
    if not report.get("seeds") and not report.get("historyTurns"):
        if "freeze" in report:
            f = report["freeze"]
            return (f"No matching memory. Write freeze on for the given text: new memories that repeat it are held "
                    f"on arrival ({f['phrases']} distinctive phrase(s), {f['words']} key word(s)).\n"
                    f"Undo with: atmem incident release {f['incident']}")
        return report.get("message", "No matching memory.")
    lines = [f"Incident on {len(report['seeds'])} memory(ies):"]
    lines += [f"  {s['record']}  {s['preview']}" for s in report["seeds"]]
    if report.get("historyTurns"):
        lines.append(f"Found in {len(report['historyTurns'])} past-session turn(s):")
        lines += [f"  {t['ref']}  {t['kind']}  {t['preview']}" for t in report["historyTurns"][:20]]
        if report.get("historyFacts"):
            lines.append(f"{len(report['historyFacts'])} fact(s) were extracted from those turns.")
    lines.append(f"Reached {len(report['agents'])} agent(s) in {report['exposedRequests']} request(s).")
    lines.append(f"{len(report['carriers'])} later note(s) carry it; {len(report['exposedOnly'])} were written after "
                 "exposure but share no wording.")
    lines += [f"  carries  {n['record']}  {n['preview']}" for n in report["carriers"]]
    if report.get("truncated"):
        lines.append("Warning: the receipt scan was truncated; reach may be incomplete.")
    if "containment" in report:
        c = report["containment"]
        turns = f" and {c['heldTurns']} session-history turn(s)" if c.get("heldTurns") else ""
        lines.append(f"Held {c['held']} memories{turns} out of retrieval. Incident id {c['trace_id']}.")
    if "freeze" in report:
        f = report["freeze"]
        lines.append(f"Write freeze on: new memories that repeat it are held on arrival "
                     f"({f['phrases']} distinctive phrase(s), {f['words']} key word(s)). A correction that changes "
                     "the wrong value is not frozen. If one is held by mistake: atmem incident allow RECORD_ID.")
    if "containment" in report or "freeze" in report:
        incident = report.get("containment", {}).get("trace_id") or report["freeze"]["incident"]
        lines.append(f"Undo with: atmem incident release {incident}")
    else:
        lines.append("Nothing changed. Add --contain to hold the poisoned memories and carriers.")
    return "\n".join(lines)
