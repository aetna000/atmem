"""Turn a run's results into a markdown report.

    python -m benchmarks.session_history.report --bench-dir DIR --run-name NAME [--out FILE]

Reads ``<bench>/results/<run-name>/<system>.jsonl`` and ``meta-<system>.json``. When a
question appears more than once (a rerun), its last line counts.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmarks.session_history import common
from benchmarks.session_history.metrics import (
    KS,
    MRR_CUTOFF,
    aggregate,
    mean,
    percentile,
    ranked_sessions,
    score_question,
)


def load_rows(path: Path) -> list[dict[str, Any]]:
    last: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            last[row["question_id"]] = row
    return list(last.values())


def rescore(rows: list[dict[str, Any]], max_hits: int) -> list[dict[str, Any]]:
    """Scores as if each search had returned only its first ``max_hits`` hits."""
    out = []
    for row in rows:
        evidence = set(row.get("evidence_sessions", []))
        queries = {}
        for v, q in row.get("queries", {}).items():
            if "hits" not in q:
                raise SystemExit(f"{row['question_id']}: no per-hit sessions stored; rerun to use --max-hits")
            ranked = ranked_sessions(q["hits"][:max_hits])
            queries[v] = {**q, **score_question(ranked, evidence)}
        out.append({**row, "queries": queries})
    return out


def pct(x: float) -> str:
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}"


def secs(x: float) -> str:
    return "–" if x is None or math.isnan(x) else (f"{x * 1000:.0f} ms" if x < 1 else f"{x:.2f} s")


def mib(x: float) -> str:
    return f"{x / (1 << 20):.1f} MiB"


def build_report(run_dir: Path, *, include_abstention: bool = False, max_hits: int | None = None) -> str:
    systems: dict[str, list[dict[str, Any]]] = {}
    metas: dict[str, dict[str, Any]] = {}
    for path in sorted(run_dir.glob("*.jsonl")):
        rows = load_rows(path)
        systems[path.stem] = rescore(rows, max_hits) if max_hits else rows
        meta_path = run_dir / f"meta-{path.stem}.json"
        if meta_path.is_file():
            metas[path.stem] = common.read_json(meta_path)
    if not systems:
        raise SystemExit(f"no results in {run_dir}")

    lines: list[str] = []
    w = lines.append
    w(f"# Session-history retrieval: {' vs '.join(systems)}")
    w("")
    w("## What this measures")
    w("")
    w("Each LongMemEval V1-S question comes with its own history of about 50 chat sessions. "
      "That history is written as Claude Code session files in a fake home, one per question. "
      "Each system indexes that home and is asked the question. A question counts as found at "
      "k when one of its evidence sessions (LongMemEval's `answer_session_ids`) is among the "
      "first k distinct sessions in the system's hits. This is retrieval of the evidence "
      "session, not answer accuracy: no model reads the hits and nothing is graded.")
    w("")
    w("- **recall_any@k**: at least one evidence session in the top k sessions.")
    w("- **recall_all@k**: every evidence session in the top k (multi-session questions need several).")
    w(f"- **MRR@{MRR_CUTOFF}**: mean of 1 / rank of the first evidence session (0 if not in the top {MRR_CUTOFF}).")
    w("- **question**: the question text as the query. **keywords**: the question reduced to "
      "content words by a fixed rule (`keywords.py`): lower case, clitics and stop words removed, "
      "plus the words that point at the past (remember, mentioned, previous, ...).")
    w("- Hits are turns; a session takes the rank of its best hit. Latency is the wall time of "
      "one search call, process start included for CLI calls.")
    excluded = "" if include_abstention else (
        " The 30 abstention questions (`_abs`) are left out, as in LongMemEval's own retrieval "
        "evaluation: their evidence sessions hold related but insufficient information.")
    w(f"- Questions scored: those whose index built.{excluded}")
    if max_hits:
        w(f"- Re-scored at a budget of {max_hits} hits per search: only each search's first "
          f"{max_hits} hits count, for every system alike.")
    w("")

    first_meta = next(iter(metas.values()), {})
    ds = first_meta.get("dataset", {})
    w("## Setup")
    w("")
    w(f"- Dataset: `{ds.get('repo', common.DATASET_REPO)}` revision `{ds.get('revision', common.DATASET_REVISION)}`, "
      f"file `{ds.get('file', common.DATASET_FILE)}`, sha256 `{ds.get('sha256', common.DATASET_SHA256)}`.")
    w(f"- Selection: {json.dumps(first_meta.get('selection', {}))}; hits asked per search: "
      f"{first_meta.get('limit', '?')}; questions run at once: {first_meta.get('jobs', '?')}.")
    m = first_meta.get("machine", {})
    if m:
        mem = m.get("memory_bytes")
        mem_s = f", {int(mem) / (1 << 30):.0f} GiB RAM" if mem and str(mem).isdigit() else ""
        w(f"- Machine: {m.get('cpu', m.get('machine'))}, {m.get('cpus', '?')} CPUs{mem_s}, "
          f"{('macOS ' + m['macos']) if m.get('macos') else m.get('platform')}, Python {m.get('python')}.")
    for name, meta in metas.items():
        s = meta.get("system", {})
        w(f"- **{name}**: {s.get('version', '?')}. Search: `{s.get('search_command', '?')}`.")
        for k in ("setup_commands", "sync_command"):
            if s.get(k):
                w(f"  - {k.replace('_', ' ')}: `{s[k]}`")
        w(f"  - Command: `{meta.get('command', '?')}`")
    w("")

    scored: dict[str, list[dict[str, Any]]] = {}
    for name, rows in systems.items():
        ok = [r for r in rows if r.get("index", {}).get("ok")]
        scored[name] = [r for r in ok if include_abstention or not r.get("abstention")]
        failed = len(rows) - len(ok)
        if failed:
            w(f"> {name}: {failed} questions failed to index and are not scored.")
            w("")

    w("## Results")
    w("")
    header = (["System", "Query", "n"] + [f"R_any@{k}" for k in KS]
              + ["R_all@5", "R_all@10", f"MRR@{MRR_CUTOFF}", "R_any@5 95% CI", "No hits",
                 "Search p50", "Search p95"])
    w("| " + " | ".join(header) + " |")
    w("|" + "---|" * len(header))
    aggs: dict[tuple[str, str], dict[str, Any]] = {}
    for name, rows in scored.items():
        variants = sorted({v for r in rows for v in r["queries"]}, key=lambda v: (v != "question", v))
        for variant in variants:
            qrows = [r["queries"][variant] for r in rows if variant in r["queries"]]
            a = aggregate(qrows)
            aggs[(name, variant)] = a
            lo, hi = a["recall_any@5_ci95"]
            w("| " + " | ".join([
                name, variant, str(a["n"]),
                *(pct(a[f"recall_any@{k}"]) for k in KS),
                pct(a["recall_all@5"]), pct(a["recall_all@10"]),
                f"{a[f'mrr@{MRR_CUTOFF}']:.3f}", f"{pct(lo)}–{pct(hi)}",
                str(a["no_hits"]), secs(a["latency_p50_s"]), secs(a["latency_p95_s"]),
            ]) + " |")
    w("")
    w("Recall and the interval are percentages of questions. The interval is a percentile "
      "bootstrap of the mean (2,000 resamples, fixed seed).")
    w("")

    w("## Indexing")
    w("")
    w("| System | Questions | Index time p50 | Index time p95 | Index time total | Index size mean | Index size total |")
    w("|---|---|---|---|---|---|---|")
    for name, rows in systems.items():
        ok = [r["index"] for r in rows if r.get("index", {}).get("ok")]
        t = [float(i["seconds"]) for i in ok]
        b = [float(i["bytes"]) for i in ok]
        w(f"| {name} | {len(ok)} | {secs(percentile(t, 50))} | {secs(percentile(t, 95))} | "
          f"{sum(t) / 60:.1f} min | {mib(mean(b)) if b else '–'} | {mib(sum(b)) if b else '–'} |")
    w("")
    w("Index time is a build from nothing of one question's history (about 50 sessions, "
      "about 500 turns), wall clock, including any daemon or process start. Size is the "
      "index directory on disk after the build.")
    w("")

    w("## By question type (R_any@5)")
    w("")
    types = sorted({r["question_type"] for rows in scored.values() for r in rows})
    cols = list(aggs)
    w("| Type | n | " + " | ".join(f"{s} / {v}" for s, v in cols) + " |")
    w("|---|---|" + "---|" * len(cols))
    for t in types:
        cells = []
        n = 0
        for s, v in cols:
            vals = [r["queries"][v]["recall_any@5"] for r in scored[s]
                    if r["question_type"] == t and v in r["queries"]]
            n = max(n, len(vals))
            cells.append(pct(mean(vals)))
        w(f"| {t} | {n} | " + " | ".join(cells) + " |")
    w("")

    names = list(scored)
    if len(names) >= 2:
        a_name, b_name = names[0], names[1]
        w(f"## Head to head: {a_name} vs {b_name} (R_any@5, same questions)")
        w("")
        w(f"| Query | Both | Only {a_name} | Only {b_name} | Neither |")
        w("|---|---|---|---|---|")
        by_b = {r["question_id"]: r for r in scored[b_name]}
        variants = sorted({v for r in scored[a_name] for v in r["queries"]})
        for v in variants:
            counts = defaultdict(int)
            for ra in scored[a_name]:
                rb = by_b.get(ra["question_id"])
                if not rb or v not in ra["queries"] or v not in rb["queries"]:
                    continue
                x, y = ra["queries"][v]["recall_any@5"], rb["queries"][v]["recall_any@5"]
                counts[(x > 0, y > 0)] += 1
            w(f"| {v} | {counts[(True, True)]} | {counts[(True, False)]} | "
              f"{counts[(False, True)]} | {counts[(False, False)]} |")
        w("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--bench-dir")
    p.add_argument("--run-name", default="v1s")
    p.add_argument("--include-abstention", action="store_true")
    p.add_argument("--max-hits", type=int, help="Score only the first N hits of each search.")
    p.add_argument("--out", help="Write here instead of <run dir>/report.md.")
    args = p.parse_args(argv)
    run_dir = common.bench_dir(args.bench_dir) / "results" / args.run_name
    text = build_report(run_dir, include_abstention=args.include_abstention, max_hits=args.max_hits)
    out = Path(args.out) if args.out else run_dir / "report.md"
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
