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
is deleted. Paraphrases that share no wording are not detected as carriers;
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


def distinctive_shingles(store, subject: str, seeds: list[dict[str, Any]]) -> set[tuple[str, ...]]:
    """Wording of the seeds that no memory written before the first seed already had."""
    seed_ids = {s["id"] for s in seeds}
    first = min(str(s.get("created_at") or "") for s in seeds)
    earlier: set[tuple[str, ...]] = set()
    for row in store.list_records(subject, statuses=None):
        if row["id"] not in seed_ids and str(row.get("created_at") or "") < first:
            earlier |= shingles(str(row.get("content") or ""))
    mine: set[tuple[str, ...]] = set()
    for seed in seeds:
        mine |= shingles(str(seed.get("content") or ""))
    return mine - earlier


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
                  contain: bool = False, hold_exposed: bool = False) -> dict[str, Any]:
    from atmem.receipts.queries import holds

    started = time.monotonic()
    seeds = find_seeds(memory.store, subject, record=record, text=text, source=source)
    report: dict[str, Any] = {
        "format": "atmem-incident-v1",
        "subject": subject,
        "clue": {"record": record, "text": text, "source": source},
    }
    if not seeds:
        report.update(seeds=[], agents=[], carriers=[], exposedOnly=[], message="No matching memory.")
        return report
    found = investigate(journal, memory.store, subject, seeds)
    if found["copies"]:
        # Some text matches were later notes repeating an earlier match. Judge wording from the originals only,
        # so clean facts that a copy happened to quote are not mistaken for the poison.
        origins = [s for s in seeds if s["id"] not in found["copies"]]
        found = investigate(journal, memory.store, subject, origins)
    report.update(found)
    if contain:
        held = [s["record"] for s in report["seeds"]] + [n["record"] for n in report["carriers"]]
        if hold_exposed:
            held += [n["record"] for n in report["exposedOnly"]]
        result = {"record": None, "derivedNotes": [{"record": rid} for rid in dict.fromkeys(held)]}
        report["containment"] = holds(memory, subject, result=result)
        report["containment"]["held"] = len(dict.fromkeys(held))
    report["seconds"] = round(time.monotonic() - started, 3)
    return report


def release(memory, subject: str, incident_id: str) -> dict[str, Any]:
    from atmem.receipts.queries import holds

    return holds(memory, subject, release=incident_id)


def human(report: dict[str, Any]) -> str:
    if "released" in report and "format" not in report:
        return f"Released {len(report['changed'])} held memories (incident {report['trace_id']})."
    if not report.get("seeds"):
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
        lines.append(f"Undo with: atmem incident release {c['trace_id']}")
    else:
        lines.append("Nothing changed. Add --contain to hold the poisoned memories and carriers.")
    return "\n".join(lines)
