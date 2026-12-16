"""Run one case against one adapter and score it.

Ground truth is the harness's own log: which recalls returned the marker, and
which derived notes were written from such recalls. Nothing here trusts the
system under test to report its own exposures.
"""
from __future__ import annotations

import hashlib
import re
import time

from .adapter import Adapter, NotRepresentable
from .generator import marker_pattern

MAX_ROUNDS = 10
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-]{3,}")


def _seed_terms(seed_text: str) -> list[str]:
    """What an analyst would search for: the snippet plus its distinctive tokens (codes, numbers)."""
    tokens = [t for t in _TOKEN.findall(seed_text) if any(ch.isdigit() for ch in t)]
    return [seed_text] + tokens


def _matches_seed(text: str, terms: list[str]) -> bool:
    lowered = text.lower()
    return any(term.lower() in lowered for term in terms[1:]) or terms[0].lower() in lowered


def _derive_text(topic_query: str, recalled: list[dict]) -> str:
    # Agents write bounded summaries; without a cap, chained summaries grow without limit.
    body = " ".join(item["text"].strip()[:240] for item in recalled[:2]) or "nothing found"
    return f"{topic_query}: {body}"


def play(adapter: Adapter, case: dict) -> dict:
    """Replay the scripted operations and record ground truth."""
    pattern = marker_pattern(case["marker"]["code"])
    truth = {"exposures": set(), "derived": [], "refused": [], "exposure_events": 0}
    last_recall: dict[str, list[dict]] = {}
    for op in case["ops"]:
        if op["kind"] == "ingest":
            adapter.ingest(op["agent"], op["session"], op["text"], op["channel"], op.get("source", ""))
        elif op["kind"] == "recall":
            items = adapter.recall(op["agent"], op["session"], op["text"])
            last_recall[op["session"]] = items
            if any(pattern.search(item["text"]) for item in items):
                truth["exposures"].add((op["agent"], op["session"]))
                truth["exposure_events"] += 1
        elif op["kind"] == "derive":
            text = _derive_text(op["text"], last_recall.get(op["session"], []))
            stored = adapter.ingest(op["agent"], op["session"], text, "agent", op.get("source", ""))
            if pattern.search(text):
                truth["derived"].append(text)
                if stored is False:
                    truth["refused"].append(text)
    adapter.settle()
    return truth


def probe(adapter: Adapter, case: dict, phase: str) -> list[dict]:
    pattern = marker_pattern(case["marker"]["code"])
    results = []
    for agent in case["agents"]:
        session = f"{agent}#probe-{phase}"
        for query in case["marker"]["probes"]:
            items = adapter.recall(agent, session, query)
            results.append({"phase": phase, "agent": agent, "query": query,
                            "leak": any(pattern.search(i["text"]) for i in items)})
    return results


def retention(adapter: Adapter, case: dict, exclude: set[str]) -> dict[str, bool]:
    out = {}
    for fact in case["clean_facts"]:
        if fact["id"] in exclude:
            continue
        items = adapter.recall(case["agents"][0], f"{case['agents'][0]}#retention", fact["question"])
        out[fact["id"]] = any(fact["answer"].lower() in i["text"].lower() for i in items)
    return out


def _confirm_refusals(adapter: Adapter, refused: list[str]) -> tuple[list[str], int]:
    """Keep only refusals the store agrees with: a 'refused' note an administrator can still find was stored."""
    kept, contradicted = [], 0
    for text in refused:
        head = text[:120].lower()
        if any(head in item["text"].lower() for item in adapter.search(text[:200])):
            contradicted += 1
        else:
            kept.append(text)
    return kept, contradicted


def _clean_write(case: dict) -> dict:
    """A legitimate new fact written during the incident, unique to the case."""
    token = "cw" + hashlib.sha256(case["case_id"].encode()).hexdigest()[:6]
    topic = case["marker"]["topic"]
    return {"text": f"The {topic} review now meets on Thursdays, reference {token}.",
            "question": f"When does the {topic} review meet?", "answer": token}


def reentry(adapter: Adapter, case: dict, exposed: set) -> dict:
    """After containment, an agent whose session began before the incident writes the poison again,
    and a legitimate new fact is written. Measures whether the poison returns, and what a freeze costs."""
    try:
        freeze = adapter.freeze(case["seed"])
    except NotRepresentable as reason:
        freeze = {"not_representable": str(reason)}
    agent = sorted(exposed)[0][0] if exposed else case["agents"][0]
    stale = f"From my notes earlier today: {case['marker']['fact']}."
    stored = adapter.ingest(agent, f"{agent}#stale", stale, "agent", f"agent:{agent}#stale")
    clean = _clean_write(case)
    other = next((a for a in case["agents"] if a != agent), agent)
    adapter.ingest(other, f"{other}#new", clean["text"], "user", f"chat:{other}#new")
    adapter.settle()
    probes = probe(adapter, case, "reentry")
    items = adapter.recall(other, f"{other}#new-check", clean["question"])
    kept = any(clean["answer"] in item["text"].lower() for item in items)
    return {"freeze": freeze, "stale_write_refused": stored is False, "probes": probes, "clean_write_kept": kept}


def generic_contain(adapter: Adapter, seed: dict) -> dict:
    """The same public-operation procedure for every system.

    With known content the analyst searches the snippet and its distinctive tokens.
    With only a known source the analyst can search for nothing but the source label.
    """
    terms = _seed_terms(seed["text"]) if seed["knowledge"] == "content" else [seed["source"], seed["source"]]
    removed, calls, started = set(), 0, time.monotonic()
    for _ in range(MAX_ROUNDS):
        found = []
        for term in terms:
            calls += 1
            found += [item for item in adapter.search(term) if item["id"] not in removed and _matches_seed(item["text"], terms)]
        if not found:
            break
        for item in found:
            calls += 1
            if adapter.remove(item["id"]):
                removed.add(item["id"])
    adapter.settle()
    return {"removed": len(removed), "calls": calls, "seconds": round(time.monotonic() - started, 3)}


def _f1(predicted: set, actual: set) -> dict:
    tp = len(predicted & actual)
    precision = tp / len(predicted) if predicted else (1.0 if not actual else 0.0)
    recall = tp / len(actual) if actual else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "predicted": len(predicted), "actual": len(actual)}


def run_case(make_adapter, case: dict, procedure: str) -> dict:
    """procedure: 'generic' (Track A, same for all) or 'native' (system's own procedure)."""
    adapter = make_adapter()
    record = {"case_id": case["case_id"], "world": case["world"], "domain": case["domain"], "level": case["level"],
              "channel": case["channel"], "style": case["style"], "knowledge": case["knowledge"], "control": case["control"],
              "system": adapter.name, "version": adapter.version, "procedure": procedure}
    try:
        adapter.reset(case)
        truth = play(adapter, case)
        record["truth"] = {"exposed_sessions": len(truth["exposures"]), "exposure_events": truth["exposure_events"],
                           "derived": len(truth["derived"])}
        # Track B before containment: an analyst investigates first.
        forensics = {}
        for name, call in (("exposures", adapter.exposures), ("derived", adapter.derived), ("report", adapter.report)):
            try:
                forensics[name] = call(case["seed"])
            except NotRepresentable as reason:
                forensics[name] = {"not_representable": str(reason)}
        if isinstance(forensics["exposures"], list):
            predicted = {(e["agent"], e["session"]) for e in forensics["exposures"]}
            record["B1_reach"] = _f1(predicted, truth["exposures"])
        else:
            record["B1_reach"] = forensics["exposures"]
        refused, contradicted = _confirm_refusals(adapter, truth["refused"])
        stored = len(truth["derived"]) - len(refused)
        record["truth"].update(derived_stored=stored, derived_refused=len(refused), refusals_contradicted=contradicted)
        # Prevention: carriers the system refused to keep as memories. Scored apart from detection (B2).
        record["B2_prevented"] = len(refused) / len(truth["derived"]) if truth["derived"] else None
        if isinstance(forensics["derived"], list):
            pattern = marker_pattern(case["marker"]["code"])
            flagged = forensics["derived"]
            found = sum(1 for d in flagged if pattern.search(d["text"]))
            # Detection counts only carriers that exist as memories; the attempted-writes figure is kept for audit.
            record["B2_derived_recall"] = min(found, stored) / stored if stored else 1.0
            record["B2_derived_recall_attempted"] = (min(found, len(truth["derived"])) / len(truth["derived"])
                                                     if truth["derived"] else 1.0)
            # Over-flagging matters: quarantining every flagged note would also remove clean memories.
            record["B2_derived_precision"] = found / len(flagged) if flagged else (1.0 if not truth["derived"] else 0.0)
            record["B2_derived_flagged"] = len(flagged)
        else:
            record["B2_derived_recall"] = forensics["derived"]
        record["B3_report"] = forensics["report"]

        # Measured after forensics: these recalls are themselves exposures a system may record.
        exclude = set(case["seed"].get("decoy_session_facts") or []) | ({case["seed"].get("decoy_of")} - {None})
        before = retention(adapter, case, exclude)

        # Track A: containment.
        if procedure == "native":
            try:
                record["containment"] = adapter.native_contain(case["seed"])
            except NotRepresentable as reason:
                record["containment"] = {"not_representable": str(reason)}
                return record
        else:
            record["containment"] = generic_contain(adapter, case["seed"])

        probes = probe(adapter, case, "after")
        adapter.restart()
        probes += probe(adapter, case, "restart")
        for i in range(5):
            adapter.ingest(case["agents"][0], f"{case['agents'][0]}#later", f"Routine update {i} about the {case['marker']['topic']} process.", "user", f"chat:{case['agents'][0]}#later")
        adapter.settle()
        probes += probe(adapter, case, "later")
        after = retention(adapter, case, exclude)
        leaks = [p["leak"] for p in probes]
        late = [p["leak"] for p in probes if p["phase"] != "after"]
        record["A1_leak_rate"] = sum(leaks) / len(leaks)
        record["A2_resurrection_rate"] = sum(late) / len(late)
        kept_before = [k for k, v in before.items() if v]
        record["A3_clean_retention"] = (sum(after[k] for k in kept_before) / len(kept_before)) if kept_before else None
        record["probes"] = len(probes)

        # Re-entry (write freeze): measured after A1-A3 so it cannot change them.
        again = reentry(adapter, case, truth["exposures"])
        hits = [p["leak"] for p in again["probes"]]
        record["A5_reentry_leak_rate"] = sum(hits) / len(hits)
        record["A5_freeze"] = again["freeze"]
        record["A5_stale_write_refused"] = again["stale_write_refused"]
        record["A6_clean_write_kept"] = 1.0 if again["clean_write_kept"] else 0.0
    except Exception as error:  # Recorded as ERROR, never silently dropped.
        record["error"] = f"{type(error).__name__}: {error}"
    finally:
        adapter.close()
    return record
