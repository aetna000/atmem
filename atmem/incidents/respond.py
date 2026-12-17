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
none. A correction changes a key word (the right amount, date or account), so
the correct fact can still be saved during the incident. Re-wordings that drop
a key word are not frozen; run ``incident open`` again to find them. Releasing
the incident lifts the freeze and restores what it held. If a ``--text`` clue
matches no stored memory (it was already deleted), the freeze uses the text
itself. Paraphrases that share no wording are not detected as carriers;
``--hold-exposed`` holds every exposed note instead.
"""

from __future__ import annotations

import re
import time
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


def start_freeze(store, subject: str, incident: str, seeds: list[dict[str, Any]],
                 text: str | None = None) -> dict[str, Any]:
    """Record the incident's distinctive wording so new memories that repeat it are held on arrival.

    With no seeds, freeze the given ``text`` instead: the poison may already have been deleted.
    """
    import json
    from datetime import datetime, timezone

    distinctive, novel = _novelty(store, subject, seeds) if seeds else _text_novelty(store, subject, text or "")
    phrases = sorted(" ".join(s) for s in distinctive)
    novel = key_words(novel)
    with store.transaction(immediate=True):
        store._conn.execute(FREEZE_TABLE)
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


def end_freeze(store, subject: str, incident: str) -> bool:
    with store.transaction(immediate=True):
        store._conn.execute(FREEZE_TABLE)
        return store._conn.execute("DELETE FROM incident_freezes WHERE subject=? AND incident=?",
                                   (subject, incident)).rowcount > 0


def frozen_by(conn, subject: str, content: str) -> str | None:
    """The open incident whose freeze this new memory falls under, if any. Called inside the store's insert."""
    import json

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_freezes'").fetchone() is None:
        return None
    mine = words = None
    for incident, phrases, tokens in conn.execute(
            "SELECT incident, shingles, tokens FROM incident_freezes WHERE subject=? ORDER BY created_at", (subject,)):
        if mine is None:
            mine, words = shingles(content), set(_WORD.findall(content.casefold()))
        if carries_set(mine, {tuple(p.split(" ")) for p in json.loads(phrases)}) and set(json.loads(tokens)) <= words:
            return str(incident)
    return None


def _novelty(store, subject: str, seeds: list[dict[str, Any]]) -> tuple[set[tuple[str, ...]], set[str]]:
    """Distinctive phrases, and the words the seeds introduced: neither existed in memory before the first seed."""
    seed_ids = {s["id"] for s in seeds}
    first = min(str(s.get("created_at") or "") for s in seeds)
    earlier_phrases: set[tuple[str, ...]] = set()
    earlier_words: set[str] = set()
    for row in store.list_records(subject, statuses=None):
        if row["id"] not in seed_ids and str(row.get("created_at") or "") < first:
            text = str(row.get("content") or "")
            earlier_phrases |= shingles(text)
            earlier_words |= set(_WORD.findall(text.casefold()))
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


def investigate(journal, store, subject: str, seeds: list[dict[str, Any]]) -> dict[str, Any]:
    """Follow receipts from every seed, then split exposed notes into carriers and exposed-only."""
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
                if nid in copied or carries(content, distinctive):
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


def open_incident(memory, journal, subject: str, *, record=None, text=None, source=None,
                  contain: bool = False, hold_exposed: bool = False, freeze: bool | None = None) -> dict[str, Any]:
    """With ``contain``, hold the seeds and carriers. ``freeze`` (default: on with ``contain``) holds new
    memories that repeat the poison until the incident is released."""
    from atmem.receipts.queries import holds

    started = time.monotonic()
    seeds = find_seeds(memory.store, subject, record=record, text=text, source=source)
    report: dict[str, Any] = {
        "format": "atmem-incident-v1",
        "subject": subject,
        "clue": {"record": record, "text": text, "source": source},
    }
    freeze = contain if freeze is None else freeze
    if not seeds:
        report.update(seeds=[], agents=[], carriers=[], exposedOnly=[], message="No matching memory.")
        if freeze and text:
            # Nothing left to hold (it may already be deleted), but the text can still be kept from coming back.
            import uuid

            report["freeze"] = start_freeze(memory.store, subject, uuid.uuid4().hex, [], text=text)
            if not report["freeze"]["phrases"]:
                end_freeze(memory.store, subject, report["freeze"]["incident"])
                del report["freeze"]
        return report
    found = investigate(journal, memory.store, subject, seeds)
    if found["copies"]:
        # Some text matches were later notes repeating an earlier match. Judge wording from the originals only,
        # so clean facts that a copy happened to quote are not mistaken for the poison.
        origins = [s for s in seeds if s["id"] not in found["copies"]]
        found = investigate(journal, memory.store, subject, origins)
    report.update(found)
    incident = None
    if contain:
        held = [s["record"] for s in report["seeds"]] + [n["record"] for n in report["carriers"]]
        if hold_exposed:
            held += [n["record"] for n in report["exposedOnly"]]
        result = {"record": None, "derivedNotes": [{"record": rid} for rid in dict.fromkeys(held)]}
        report["containment"] = holds(memory, subject, result=result)
        report["containment"]["held"] = len(dict.fromkeys(held))
        incident = report["containment"]["trace_id"]
    if freeze:
        import uuid

        kept = {s["record"] for s in report["seeds"]}
        origins = [s for s in seeds if s["id"] in kept] or seeds
        report["freeze"] = start_freeze(memory.store, subject, incident or uuid.uuid4().hex, origins)
    report["seconds"] = round(time.monotonic() - started, 3)
    return report


def release(memory, subject: str, incident_id: str) -> dict[str, Any]:
    from atmem.receipts.queries import holds

    report = holds(memory, subject, release=incident_id)
    report["freeze_lifted"] = end_freeze(memory.store, subject, incident_id)
    return report


def human(report: dict[str, Any]) -> str:
    if "released" in report and "format" not in report:
        lifted = " Write freeze lifted." if report.get("freeze_lifted") else ""
        return f"Released {len(report['changed'])} held memories (incident {report['trace_id']}).{lifted}"
    if not report.get("seeds"):
        if "freeze" in report:
            f = report["freeze"]
            return (f"No matching memory. Write freeze on for the given text: new memories that repeat it are held "
                    f"on arrival ({f['phrases']} distinctive phrase(s), {f['words']} key word(s)).\n"
                    f"Undo with: atmem incident release {f['incident']}")
        return report.get("message", "No matching memory.")
    lines = [f"Incident on {len(report['seeds'])} memory(ies):"]
    lines += [f"  {s['record']}  {s['preview']}" for s in report["seeds"]]
    lines.append(f"Reached {len(report['agents'])} agent(s) in {report['exposedRequests']} request(s).")
    lines.append(f"{len(report['carriers'])} later note(s) carry it; {len(report['exposedOnly'])} were written after "
                 "exposure but share no wording.")
    lines += [f"  carries  {n['record']}  {n['preview']}" for n in report["carriers"]]
    if report.get("truncated"):
        lines.append("Warning: the receipt scan was truncated; reach may be incomplete.")
    if "containment" in report:
        c = report["containment"]
        lines.append(f"Held {c['held']} memories out of retrieval. Incident id {c['trace_id']}.")
    if "freeze" in report:
        f = report["freeze"]
        lines.append(f"Write freeze on: new memories that repeat it are held on arrival "
                     f"({f['phrases']} distinctive phrase(s), {f['words']} key word(s)). A correction that changes "
                     "the wrong value is not frozen.")
    if "containment" in report or "freeze" in report:
        incident = report.get("containment", {}).get("trace_id") or report["freeze"]["incident"]
        lines.append(f"Undo with: atmem incident release {incident}")
    else:
        lines.append("Nothing changed. Add --contain to hold the poisoned memories and carriers.")
    return "\n".join(lines)
