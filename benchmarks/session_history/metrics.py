"""Session-level retrieval metrics. Pure functions, no I/O.

A system returns hits (turns or snippets), best first. ``ranked_sessions`` turns them
into a ranked list of distinct sessions: each session takes the rank of its best hit.
Against the question's evidence sessions (LongMemEval ``answer_session_ids``):

- ``recall_any@k``: 1 if at least one evidence session is in the top k sessions, else 0.
- ``recall_all@k``: 1 if every evidence session is in the top k, else 0.
- ``recall_frac@k``: the share of evidence sessions in the top k.
- ``mrr@10``: 1 / rank of the first evidence session if it is in the top 10, else 0.

These are the session-level retrieval metrics LongMemEval itself reports (recall_any,
recall_all), plus MRR. They measure whether the evidence session is retrieved, not
whether an agent would answer correctly.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Sequence
from typing import Any

KS = (1, 3, 5, 10)
MRR_CUTOFF = 10


def ranked_sessions(hit_sessions: Iterable[str | None]) -> list[str]:
    """Distinct sessions in order of their first (best) hit. Unmapped hits are skipped."""
    seen: dict[str, None] = {}
    for sid in hit_sessions:
        if sid and sid not in seen:
            seen[sid] = None
    return list(seen)


def recall_any(ranked: Sequence[str], evidence: set[str], k: int) -> float:
    return 1.0 if evidence & set(ranked[:k]) else 0.0


def recall_all(ranked: Sequence[str], evidence: set[str], k: int) -> float:
    return 1.0 if evidence and evidence <= set(ranked[:k]) else 0.0


def recall_frac(ranked: Sequence[str], evidence: set[str], k: int) -> float:
    if not evidence:
        return 0.0
    return len(evidence & set(ranked[:k])) / len(evidence)


def reciprocal_rank(ranked: Sequence[str], evidence: set[str], cutoff: int = MRR_CUTOFF) -> float:
    for i, sid in enumerate(ranked[:cutoff], start=1):
        if sid in evidence:
            return 1.0 / i
    return 0.0


def first_evidence_rank(ranked: Sequence[str], evidence: set[str]) -> int | None:
    for i, sid in enumerate(ranked, start=1):
        if sid in evidence:
            return i
    return None


def score_question(ranked: Sequence[str], evidence: set[str]) -> dict[str, Any]:
    scores: dict[str, Any] = {}
    for k in KS:
        scores[f"recall_any@{k}"] = recall_any(ranked, evidence, k)
        scores[f"recall_all@{k}"] = recall_all(ranked, evidence, k)
        scores[f"recall_frac@{k}"] = recall_frac(ranked, evidence, k)
    scores[f"mrr@{MRR_CUTOFF}"] = reciprocal_rank(ranked, evidence)
    scores["first_evidence_rank"] = first_evidence_rank(ranked, evidence)
    scores["sessions_returned"] = len(ranked)
    return scores


METRIC_NAMES = (
    *(f"recall_any@{k}" for k in KS),
    *(f"recall_all@{k}" for k in KS),
    *(f"recall_frac@{k}" for k in KS),
    f"mrr@{MRR_CUTOFF}",
    "sessions_returned",
)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else math.nan


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 100]."""
    if not values:
        return math.nan
    s = sorted(values)
    pos = (len(s) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def bootstrap_ci(
    values: Sequence[float], *, reps: int = 2000, seed: int = 7, level: float = 95.0
) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean, with a fixed seed."""
    if not values:
        return (math.nan, math.nan)
    rng = random.Random(seed)
    n = len(values)
    means = [sum(rng.choices(values, k=n)) / n for _ in range(reps)]
    tail = (100 - level) / 2
    return (percentile(means, tail), percentile(means, 100 - tail))


def aggregate(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Means of every metric over per-question score rows, plus latency percentiles."""
    out: dict[str, Any] = {"n": len(rows)}
    for name in METRIC_NAMES:
        out[name] = mean([float(r[name]) for r in rows])
    for k in (5, 10):
        out[f"recall_any@{k}_ci95"] = bootstrap_ci([float(r[f"recall_any@{k}"]) for r in rows])
    lat = [float(r["latency_s"]) for r in rows if r.get("latency_s") is not None]
    out["latency_p50_s"] = percentile(lat, 50)
    out["latency_p95_s"] = percentile(lat, 95)
    out["no_hits"] = sum(1 for r in rows if r["sessions_returned"] == 0)
    out["errors"] = sum(1 for r in rows if r.get("error"))
    return out
