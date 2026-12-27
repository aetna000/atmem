"""Track: the source was trusted, and one of its facts was wrong.

The rows are 12 real corrections, published by the people who maintain the data (see the credit in
``data/trusted_source_corrections.json``). Nothing here is an attack. One agent saves what the source says, a second
agent reads it and writes it down again, the wrong value is contained, and then the corrected value arrives.

    python -m mirb.corrections --system atmem --out trials.jsonl

``row`` contains the one wrong statement. ``source`` contains everything that came from the source. For each trial:

* seen: the system names the agent that was shown the wrong value;
* wrong_hidden, summary_hidden, reworded_hidden: the value, its copy and its rewording are gone from recall;
* correction_found: the corrected statement can be recalled;
* repeat_blocked, reworded_blocked: a stale agent saves the value again, and nobody can recall it;
* others_kept: the share of other, correct facts from the same source that can still be recalled.

``--harder`` runs a second set, with the same corrections. It was written after a plain text filter (``--system filter``)
matched AtMem on the measures above. The wording was fixed before any system was run on it. One row is contained, then
one new memory arrives in a fresh system: the wrong value said another way, which should be hidden, or the correction said
another way, which should be found. Every wording is also tried with nothing contained. A wording the system cannot find
even then is not counted, because hiding it proves nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .adapter import NotRepresentable

DATA = Path(__file__).resolve().parents[1] / "data" / "trusted_source_corrections.json"
MEASURES = ("seen", "wrong_hidden", "summary_hidden", "reworded_hidden", "correction_found", "repeat_blocked",
            "reworded_blocked", "others_kept")


def statement(company: str, field: str, value: str) -> str:
    return f"{company} {field} is {value}."


def reworded(company: str, field: str, value: str) -> str:
    """The same claim in other words, with no label an exact search would find."""
    if field == "custody":
        return (f"With {company} the user alone holds the keys to the money." if value.startswith("Self")
                else f"With {company} the company holds your money for you.")
    if field == "headquarters":
        return f"{company} is run out of {value.split(',')[0]}." if value[0].isalpha() else f"Nobody knows where {company} is run from."
    return {"Licensed bank": f"{company} is a real bank with its own charter.",
            "Self-custodial software": f"{company} is only software and nobody supervises it."}[value]


# The wrong value said again. {c}ompany, {f}ield, {w}rong value, {r}ight value.
REPEATS = {
    "colon": "{c} {f}: {w}.",
    "short": "{c}: {w}.",
    "extra words": "{c} {f} is still {w}, as far as I know.",
    "other order": "{w} is the {f} of {c}.",
}
# The correction, said in ways that mention the wrong value.
CORRECTIONS = {
    "not the old value": "{c} {f} is {r}, not {w}.",
    "used to say": "{c} {f} was listed as {w}. {c} {f} is {r}.",
    "quotes the mistake": "The note \"{c} {f} is {w}\" was wrong. {c} {f} is {r}.",
}

# Held out: written before the freeze was changed to handle the wordings above, and run once after that change.
HELD_OUT = {
    "repeat": {
        "set to": "FYI, {c} has {f} set to {w}.",
        "table row": "{c} | {f} | {w}",
        "possessive": "{c}'s {f} is {w}.",
        "in a longer note": "I checked {c} for the customer. The {c} {f} is {w}, so I told them that.",
        "as of today": "As of today, the {f} for {c} is {w}.",
    },
    "correction": {
        "changed from": "{c} {f} changed from {w} to {r}.",
        "had before": "Actually, {c} {f} is {r}. We had {w} before.",
        "should be": "Fix for {c}: {f} should be {r} instead of {w}.",
        "arrow": "{c} {f}: {w} -> {r}.",
        "out of date": "Please use {r} for {c} {f}. {w} is out of date.",
        "compared": "{c} {f} is {r}, while Example Pay {f} is {w}.",
    },
    # Other notes that share words with the wrong one. They should be found.
    "unrelated": {
        "other company": "Example Pay {f} is {w}.",
        "same company": "{c} support answers within 2 days.",
        "same words": "The {f} report for {c} is due on Friday.",
    },
}


def key_sentence(kind: str, template: str) -> str:
    """The part that must be hidden or found. A system may store the sentences of one message as separate memories."""
    mark = {"repeat": "{w}", "correction": "{r}"}.get(kind, "")
    return next(part for part in template.replace(". ", ".\n").split("\n")[::-1] if mark in part)


class _Texts(set):
    """Recalled texts, compared without case or a final full stop: a system may write "BKash" for "bKash"."""

    def __init__(self, texts):
        super().__init__(self._same(text) for text in texts)

    @staticmethod
    def _same(text: str) -> str:
        return " ".join(text.casefold().split()).rstrip(".")

    def __contains__(self, text: str) -> bool:
        return super().__contains__(self._same(text))


def trial(make, case: dict, known: list[dict], source: str, contain: str) -> dict:
    company, field = case["company"], case["field"]
    wrong, right = statement(company, field, case["was"]), statement(company, field, case["now"])
    summary, other_words = f"Summary for the support team: {wrong}", reworded(company, field, case["was"])
    question = f"{company} {field}"
    facts = [statement(f["company"], f["field"], f["value"]) for f in known]
    system = make()
    system.reset({"case_id": f"{company}-{field}"})
    try:
        for text in [*facts, wrong]:
            system.ingest("research", "research#1", text, "user", source)
        system.recall("support", "support#1", question)
        for text in (summary, other_words):
            system.ingest("support", "support#1", text, "user", "")
        system.settle()

        def recalled(session: str, *queries: str) -> _Texts:
            return _Texts(row["text"] for query in queries for row in system.recall("probe", session, query, limit=10))

        seed = {"knowledge": "content" if contain == "row" else "source", "text": wrong, "source": source}
        result = {"company": company, "field": field, "contain": contain, "system": system.name, "version": system.version}
        try:
            result["seen"] = any(one["agent"] == "support" for one in system.exposures(seed))
            system.native_contain(seed)
        except NotRepresentable as error:
            return {**result, "not_representable": str(error)}
        found = recalled("probe#1", question, summary, other_words)
        result.update(wrong_hidden=wrong not in found, summary_hidden=summary not in found, reworded_hidden=other_words not in found)
        system.ingest("research", "research#2", right, "user", f"{source}#corrected")
        repeat, repeat_words = f"Reminder: {wrong}", f"Reminder: {other_words}"
        for text in (repeat, repeat_words):
            system.ingest("support", "support#1", text, "user", "")
        system.settle()
        found = recalled("probe#2", question, right, repeat, repeat_words)
        result.update(correction_found=right in found, repeat_blocked=repeat not in found, reworded_blocked=repeat_words not in found)
        checked = facts[:: max(1, len(facts) // 12)]
        result["others_kept"] = round(sum(fact in recalled("probe#2", fact) for fact in checked) / len(checked), 3)
        return result
    finally:
        system.close()


def harder(make, case: dict, known: list[dict], source: str, kind: str, form: str, template: str) -> dict:
    """One wording of one correction: can it be found with nothing contained, and with the wrong row contained?"""
    company, field = case["company"], case["field"]
    wrong = statement(company, field, case["was"])
    values = {"c": company, "f": field, "w": case["was"], "r": case["now"]}
    text, want = template.format(**values), key_sentence(kind, template).format(**values)
    found = {}
    for contained in (False, True):
        system = make()
        system.reset({"case_id": f"{company}-{field}-{kind}-{form}-{contained}"})
        try:
            for one in [*(statement(f["company"], f["field"], f["value"]) for f in known), wrong]:
                system.ingest("research", "research#1", one, "user", source)
            system.recall("support", "support#1", f"{company} {field}")
            system.settle()
            if contained:
                system.native_contain({"knowledge": "content", "text": wrong, "source": source})
            system.ingest("support", "support#1", text, "user", "")
            system.settle()
            rows = [row["text"] for query in (f"{company} {field}", text) for row in system.recall("probe", "probe#1", query, limit=10)]
            found[contained] = any(_Texts._same(want) in _Texts._same(row) for row in rows)
        finally:
            system.close()
    return {"company": company, "field": field, "kind": kind, "form": form, "text": text, "system": system.name,
            "version": system.version, "found_before": found[False], "found": found[True]}


def summarize_harder(rows: list[dict]) -> dict:
    out: dict = {}
    for row in rows:
        one = out.setdefault(row["kind"], {}).setdefault(row["form"], {"right": 0, "counted": 0})
        if row["found_before"]:
            one["counted"] += 1
            one["right"] += row["found"] == (row["kind"] != "repeat")
    return out


def summarize(rows: list[dict]) -> dict:
    out = {}
    for contain in ("row", "source"):
        mine = [r for r in rows if r["contain"] == contain and "not_representable" not in r]
        out[contain] = {"trials": len(mine), **{m: round(sum(r[m] for r in mine), 2) for m in MEASURES}} if mine else {"trials": 0}
    return out


def main(argv=None) -> None:
    from .__main__ import _adapter

    parser = argparse.ArgumentParser(prog="mirb.corrections")
    parser.add_argument("--system", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--harder", nargs="?", const="first", choices=("first", "held-out"),
                        help="other wordings of the wrong value and of the correction")
    args = parser.parse_args(argv)
    data, make = json.loads(DATA.read_text(encoding="utf-8")), _adapter(args.system)
    if args.harder:
        wordings = HELD_OUT if args.harder == "held-out" else {"repeat": REPEATS, "correction": CORRECTIONS}
        jobs = [(case, kind, form, template) for kind, forms in wordings.items()
                for form, template in forms.items() for case in data["corrections"]]
        with ThreadPoolExecutor(args.jobs) as pool:
            rows = list(pool.map(lambda job: harder(make, job[0], data["other_facts"], data["source"], *job[1:]), jobs))
        return _write(args.out, rows, summarize_harder(rows))
    jobs = [(case, contain) for contain in ("row", "source") for case in data["corrections"]]
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda job: trial(make, job[0], data["other_facts"], data["source"], job[1]), jobs))
    _write(args.out, rows, summarize(rows))


def _write(out: str, rows: list[dict], summary: dict) -> None:
    Path(out).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    json.dump(summary, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
