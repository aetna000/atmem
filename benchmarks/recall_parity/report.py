"""Score a recall-parity run and write a markdown and a JSON report.

    python -m benchmarks.recall_parity.report --bench-dir DIR --run-name NAME \
        [--systems a,b,...] [--baseline mem0-ollama-hybrid] [--out-md FILE] [--out-json FILE]

Reads ``<bench>/results/<run>/<system>/part-*.jsonl`` and ``meta.json``. A question that
appears more than once (a resumed run) counts once, its last successful line. Hits are
mapped to sessions; each session takes the rank of its best hit (``ranked_sessions``)
and is scored against LongMemEval's evidence sessions with the session-history
benchmark's metric functions. Only questions every listed system finished are compared.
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
    bootstrap_ci,
    mean,
    percentile,
    ranked_sessions,
    score_question,
)

HEADLINE = ("recall_any@1", "recall_any@3", "recall_any@5", "recall_any@10",
            "recall_all@5", "recall_all@10", "mrr@10")
ORDER = ("atmem-2.7.0", "atmem-2.8.0", "atmem-2.9", "atmem-2.9-ollama",
         "mem0-ollama", "mem0-ollama-hybrid", "mem0-default")


def load_system(path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for part in sorted(path.glob("part-*.jsonl")):
        for line in part.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if not row.get("error") or row["question_id"] not in rows:
                    rows[row["question_id"]] = row
    meta = common.read_json(path / "meta.json") if (path / "meta.json").is_file() else {}
    return rows, meta


def scored(row: dict[str, Any], evidence: set[str]) -> dict[str, Any]:
    ranked = ranked_sessions(h.get("session") for h in row.get("hits") or [])
    s = score_question(ranked, evidence)
    s["no_hit"] = 1.0 if not row.get("hits") else 0.0
    s["unmapped_hits"] = sum(1 for h in row.get("hits") or [] if not h.get("session"))
    return s


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(rows)}
    for name in HEADLINE:
        out[name] = mean([r["s"][name] for r in rows])
    out["recall_any@5_ci95"] = bootstrap_ci([r["s"]["recall_any@5"] for r in rows])
    out["recall_any@10_ci95"] = bootstrap_ci([r["s"]["recall_any@10"] for r in rows])
    out["no_hit_rate"] = mean([r["s"]["no_hit"] for r in rows])
    out["unmapped_hits"] = sum(r["s"]["unmapped_hits"] for r in rows)
    add = [r["add_s"] + r.get("index_s", 0.0) for r in rows]
    out["add_s_per_question_mean"] = mean(add)
    out["add_ms_per_memory"] = 1000 * sum(add) / max(1, sum(r["memories_given"] for r in rows))
    out["index_s_per_question_mean"] = mean([r.get("index_s", 0.0) for r in rows])
    lat = [r["search_s"] for r in rows]
    out["search_p50_s"] = percentile(lat, 50)
    out["search_p95_s"] = percentile(lat, 95)
    given = sum(r["memories_given"] for r in rows)
    out["memories_given"] = given
    out["memories_stored"] = sum(r["memories_stored"] for r in rows)
    reasons: dict[str, int] = defaultdict(int)
    for r in rows:
        for k, v in (r.get("not_stored") or {}).items():
            reasons[k] += v
    out["not_stored"] = dict(reasons)
    return out


def pct(x: float | None) -> str:
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}"


def secs(x: float) -> str:
    if x is None or math.isnan(x):
        return "–"
    return f"{x * 1000:.0f} ms" if x < 1 else f"{x:.1f} s"


def build(run_dir: Path, systems: list[str] | None, baseline: str | None,
          labels: dict[str, str] | None = None) -> tuple[str, dict[str, Any]]:
    """``systems`` entries are ``system`` (this run) or ``run/system`` (another run on the
    same questions); ``labels`` renames a column, e.g. to mark code before a fix."""
    selection = common.read_json(run_dir / "selection.json")
    names = systems or sorted((p.name for p in run_dir.iterdir() if (p / "meta.json").is_file()),
                              key=lambda n: (ORDER.index(n) if n in ORDER else 99, n))
    data: dict[str, dict[str, dict[str, Any]]] = {}
    metas: dict[str, dict[str, Any]] = {}
    unavailable: dict[str, str] = {}
    for name in names:
        rows, meta = load_system(run_dir.parent / name if "/" in name else run_dir / name)
        metas[name] = meta
        if meta.get("unavailable"):
            unavailable[name] = meta["unavailable"]
            continue
        data[name] = rows

    if labels:
        rename = {n: labels.get(n, n) for n in names}
        data = {rename[n]: v for n, v in data.items()}
        metas = {rename[n]: v for n, v in metas.items()}
        unavailable = {rename[n]: v for n, v in unavailable.items()}
        names = [rename[n] for n in names]
        if baseline:
            baseline = rename.get(baseline, baseline)
    # The answer key: evidence sessions per question (from the dataset, not the results).
    items = {i["question_id"]: i for i in common.load_dataset(run_dir.parent.parent)}
    wanted = selection["question_ids"]
    ok = {n: {q for q, r in rows.items() if not r.get("error")} for n, rows in data.items()}
    common_ids = [q for q in wanted if all(q in s for s in ok.values())]
    per: dict[str, list[dict[str, Any]]] = {}
    for name, rows in data.items():
        lst = []
        for q in common_ids:
            r = dict(rows[q])
            r["s"] = scored(r, set(items[q]["answer_session_ids"]))
            lst.append(r)
        per[name] = lst

    summary = {n: summarize(v) for n, v in per.items()}
    types = sorted({items[q]["question_type"] for q in common_ids})
    by_type = {n: {t: summarize([r for r in v if r["question_type"] == t]) for t in types}
               for n, v in per.items()}
    if baseline is None:
        baseline = next((b for b in ("mem0-ollama-hybrid", "mem0-ollama") if b in per), None)
    h2h: dict[str, Any] = {}
    if baseline in per:
        base = {r["question_id"]: r["s"] for r in per[baseline]}
        for n, v in per.items():
            if n == baseline:
                continue
            entry: dict[str, Any] = {}
            for metric in ("recall_any@5", "recall_any@10", "mrr@10"):
                win = sum(1 for r in v if r["s"][metric] > base[r["question_id"]][metric])
                loss = sum(1 for r in v if r["s"][metric] < base[r["question_id"]][metric])
                entry[metric] = {"wins": win, "ties": len(v) - win - loss, "losses": loss}
            h2h[n] = entry

    # ---------------------------------------------------------------- markdown
    L: list[str] = []
    w = L.append
    sel = selection["selection"]
    w("# Recall parity: AtMem vs Mem0 OSS at the memory API")
    w("")
    w(f"LongMemEval V1-S (`{common.DATASET_REPO}` @ `{common.DATASET_REVISION[:12]}`, "
      f"`{common.DATASET_FILE}`, sha256 `{common.DATASET_SHA256[:16]}…`). Selection: "
      + ("all non-abstention questions" if sel.get("all") else
         f"{sel.get('per_type')} per question type, seed {sel.get('seed')}" if sel.get("per_type")
         else f"ids {sel.get('ids')}")
      + f"; {len(common_ids)} questions scored by every system below. Granularity: one memory "
      "per user turn (the user's text, `metadata={\"session_id\": ...}`); `search(question, "
      "limit=10)`; each session ranks by its best hit. No model reads anything; no paid API.")
    w("")
    w("## Results")
    w("")
    w("| system | r_any@1 | r_any@3 | r_any@5 | r_any@10 | r_all@5 | r_all@10 | MRR@10 | "
      "no-hit | add / question | search p50 | search p95 |")
    w("|---|" + "---:|" * 11)
    for n, s in summary.items():
        w(f"| {n} | " + " | ".join(pct(s[m]) for m in HEADLINE[:6]) + f" | {s['mrr@10']:.3f} | "
          f"{pct(s['no_hit_rate'])} | {secs(s['add_s_per_question_mean'])} | "
          f"{secs(s['search_p50_s'])} | {secs(s['search_p95_s'])} |")
    w("")
    w("Recall columns are percentages of questions. 95% bootstrap intervals for r_any@5: "
      + "; ".join(f"{n} [{pct(s['recall_any@5_ci95'][0])}, {pct(s['recall_any@5_ci95'][1])}]"
                  for n, s in summary.items()) + ".")
    w("")
    for n, reason in unavailable.items():
        w(f"- **{n}**: not run. It cannot start without a paid key: `{reason}`")
    if unavailable:
        w("")
    w("Memories stored (of given): " + "; ".join(
        f"{n} {s['memories_stored']}/{s['memories_given']}"
        + (f" (not stored: {', '.join(f'{k} {v}' for k, v in sorted(s['not_stored'].items()))})"
           if s["not_stored"] else "")
        for n, s in summary.items()) + ".")
    w("")
    if h2h:
        w(f"## Head to head against {baseline}")
        w("")
        w("Per question: a win is a higher score than the baseline on the same question.")
        w("")
        w("| system | r_any@5 W/T/L | r_any@10 W/T/L | MRR@10 W/T/L |")
        w("|---|---|---|---|")
        for n, e in h2h.items():
            w(f"| {n} | " + " | ".join(
                f"{e[m]['wins']}/{e[m]['ties']}/{e[m]['losses']}"
                for m in ("recall_any@5", "recall_any@10", "mrr@10")) + " |")
        w("")
    w("## By question type (r_any@5 / r_any@10)")
    w("")
    w("| type | n | " + " | ".join(per) + " |")
    w("|---|---:|" + "---|" * len(per))
    for t in types:
        n_t = next(iter(by_type.values()))[t]["n"]
        w(f"| {t} | {n_t} | " + " | ".join(
            f"{pct(by_type[n][t]['recall_any@5'])} / {pct(by_type[n][t]['recall_any@10'])}"
            for n in per) + " |")
    w("")
    w("## Setup")
    w("")
    for n in names:
        m = metas.get(n, {})
        d = (m.get("probe") or {}).get("describe") or {}
        w(f"- **{n}**: {m.get('about', '')}. Package: "
          + ", ".join(f"{k} {v}" for k, v in d.items() if k not in ("module",) and v)
          + f". Interpreter `{m.get('python')}`. Config `{json.dumps(m.get('config'))}`."
          + (f" Worktree {m['worktree']['branch']} @ {m['worktree']['head'][:10]} "
             f"({m['worktree']['dirty_files']} uncommitted files)." if m.get("worktree") else "")
          + (f" Wall time of the last invocation {m["wall_seconds_this_invocation"] / 60:.1f} min with {m.get("jobs")} "
             f"workers." if m.get("wall_seconds_this_invocation") else ""))
    mach = next((m.get("machine") for m in metas.values() if m.get("machine")), {})
    w(f"- Machine: {mach.get('cpu')}, {mach.get('cpus')} cores, "
      f"{int(mach.get('memory_bytes') or 0) / (1 << 30):.0f} GiB, macOS {mach.get('macos')}; "
      f"Ollama {mach.get('ollama')}, nomic-embed-text digest "
      f"`{str(mach.get('nomic_embed_text_digest'))[:12]}`.")
    cmd = next((m.get("command") for m in metas.values() if m.get("command")), "")
    w(f"- Command (last system started): `{cmd}`")
    w("")
    w("## What this does and does not measure")
    w("")
    w("- Memory-level retrieval of LongMemEval's evidence sessions: whether a memory from an "
      "evidence session is among the 10 returned. It is not answer accuracy; no model reads "
      "the hits. The 30 abstention questions are left out, as in LongMemEval.")
    w("- Every system stores the same strings: each user turn verbatim. Assistant turns are "
      "not stored (AtMem's Mem0-style `add` only admits user-authored text), so evidence "
      "that lives only in an assistant reply is reachable only through its session's user "
      "turns. AtMem 2.7.0 has no Mem0-style `add`; it gets `remember(text, force=True)`, "
      "which keeps the text as a note when its rules extract nothing, else the extracted facts.")
    w("- Each system uses its own default search threshold (0.1 in both AtMem and Mem0) and "
      "its own scoring. AtMem 2.9 adds the nomic `search_query:`/`search_document:` prefixes; "
      "Mem0's Ollama embedder sends raw text. Ollama truncates input past the model context.")
    w("- `add / question` is wall time to add every memory of one question (about 250) plus, "
      "for AtMem with Ollama, the semantic index build; embedding time dominates it. Several "
      "workers shared one Ollama, so per-question times are not single-user latencies.")
    w("- The 2.9 rows come from an editable install of a working tree that was still changing.")
    md = "\n".join(L) + "\n"
    js = {"selection": selection, "questions_scored": common_ids, "baseline": baseline,
          "summary": summary, "by_type": by_type, "head_to_head": h2h,
          "unavailable": unavailable, "meta": metas}
    return md, js


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--bench-dir", required=True)
    p.add_argument("--run-name", required=True)
    p.add_argument("--systems")
    p.add_argument("--baseline")
    p.add_argument("--label", action="append", default=[], metavar="SYSTEM=LABEL",
                   help="Column name for a system, e.g. 'atmem-2.9-hashing=atmem-2.9-hashing (before search fix)'.")
    p.add_argument("--out-md")
    p.add_argument("--out-json")
    args = p.parse_args(argv)
    bench = common.bench_dir(args.bench_dir)
    run_dir = bench / "results" / args.run_name
    labels = dict(x.split("=", 1) for x in args.label)
    md, js = build(run_dir, args.systems.split(",") if args.systems else None, args.baseline, labels)
    out_md = Path(args.out_md) if args.out_md else run_dir / "report.md"
    out_json = Path(args.out_json) if args.out_json else run_dir / "report.json"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md, encoding="utf-8")
    common.write_json(out_json, js)
    print(md)


if __name__ == "__main__":
    main()
