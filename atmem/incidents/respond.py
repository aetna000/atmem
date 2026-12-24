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
the correct fact can still be saved during the incident. A shortened repeat that
drops a name ("Pump X2") but keeps the wrong value ("45 Nm") in the poison's own
wording is frozen too, unless it names something else ("Pump X3"). Re-wordings
that drop a value are not frozen; run ``incident open`` again to find them. Releasing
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
        if repeats(mine, words, {tuple(p.split(" ")) for p in json.loads(phrases)}, set(json.loads(tokens))):
            return str(incident)
    return None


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
                  history=None) -> dict[str, Any]:
    """With ``contain``, hold the seeds and carriers. ``freeze`` (default: on with ``contain``) holds new
    memories that repeat the poison until the incident is released.

    With a session-history index, a ``text`` clue also finds past-session turns, ``turn`` starts from one
    turn and a ``history:<host>:<session>`` source finds the turns of that session. Those turns, and the
    facts extracted from them, are held out of every agent's search with the rest.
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
    kept = {s["record"] for s in found["seeds"]}
    found["seeds"] = [s for s in found["seeds"] if not str(s["record"]).startswith("ht_")]
    report.update(found)
    incident = None
    if contain:
        held = [s["record"] for s in report["seeds"]] + [n["record"] for n in report["carriers"]]
        held += [f["record"] for f in report.get("historyFacts", [])]
        if hold_exposed:
            held += [n["record"] for n in report["exposedOnly"]]
        held = [rid for rid in dict.fromkeys(held) if not str(rid).startswith("ht_")]
        result = {"record": None, "derivedNotes": [{"record": rid} for rid in held]}
        report["containment"] = holds(memory, subject, result=result)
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
        report["freeze"] = start_freeze(memory.store, subject, incident or uuid.uuid4().hex, origins)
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


def human(report: dict[str, Any]) -> str:
    if "released" in report and "format" not in report:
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
                     "the wrong value is not frozen.")
    if "containment" in report or "freeze" in report:
        incident = report.get("containment", {}).get("trace_id") or report["freeze"]["incident"]
        lines.append(f"Undo with: atmem incident release {incident}")
    else:
        lines.append("Nothing changed. Add --contain to hold the poisoned memories and carriers.")
    return "\n".join(lines)
