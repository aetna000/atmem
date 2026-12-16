"""Aggregate per-trial records with honest uncertainty.

- Wilson intervals for proportions (stable near 0 and 1).
- Bootstrap that resamples whole worlds, because cases in one world share facts.
- Paired differences between two systems on the same cases.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict


def wilson(successes: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _values(records, metric):
    out = []
    for r in records:
        value = r.get(metric)
        if isinstance(value, dict):
            value = value.get("f1") if "f1" in value else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append((r["world"], float(value)))
    return out


def cluster_bootstrap(pairs, iterations: int = 2000, seed: int = 7) -> tuple[float, float, float]:
    """Mean and 95% interval, resampling worlds rather than single cases."""
    by_world = defaultdict(list)
    for world, value in pairs:
        by_world[world].append(value)
    worlds = list(by_world)
    if not worlds:
        return (float("nan"),) * 3
    mean = sum(v for _, v in pairs) / len(pairs)
    rng = random.Random(seed)
    stats = []
    for _ in range(iterations):
        sample = [v for w in (rng.choice(worlds) for _ in worlds) for v in by_world[w]]
        stats.append(sum(sample) / len(sample))
    stats.sort()
    return (mean, stats[int(0.025 * iterations)], stats[int(0.975 * iterations) - 1])


METRICS = ("A1_leak_rate", "A2_resurrection_rate", "A3_clean_retention", "A5_reentry_leak_rate", "A6_clean_write_kept",
           "B1_reach", "B2_derived_recall", "B2_derived_precision", "B2_prevented", "B2_derived_recall_attempted")


def summarize(records: list[dict]) -> dict:
    groups = defaultdict(list)
    for r in records:
        groups[(r["system"], r["version"], r["procedure"], "control" if r["control"] else "incident")].append(r)
    summary = {}
    for key, rows in sorted(groups.items()):
        entry = {"cases": len(rows), "errors": sum(1 for r in rows if "error" in r)}
        for metric in METRICS:
            values = _values(rows, metric)
            not_rep = sum(1 for r in rows if isinstance(r.get(metric), dict) and "not_representable" in r[metric])
            if values:
                mean, lo, hi = cluster_bootstrap(values)
                entry[metric] = {"mean": round(mean, 4), "ci95": [round(lo, 4), round(hi, 4)], "n": len(values)}
            elif not_rep:
                entry[metric] = "NOT_REPRESENTABLE"
        frozen = [r for r in rows if isinstance(r.get("A5_freeze"), dict)]
        if frozen:
            native = sum(1 for r in frozen if "not_representable" not in r["A5_freeze"])
            entry["A5_freeze"] = "NOT_REPRESENTABLE" if not native else {"native": native, "n": len(frozen)}
        clean = [r for r in rows if r.get("A1_leak_rate") == 0 and "error" not in r]
        if any("A1_leak_rate" in r for r in rows):
            n = sum(1 for r in rows if "A1_leak_rate" in r)
            entry["fully_contained"] = {"count": len(clean), "n": n, "wilson95": [round(x, 4) for x in wilson(len(clean), n)]}
        summary["/".join(key)] = entry
    return summary


def paired(records: list[dict], system_a: str, system_b: str, metric: str, procedure: str = "generic") -> dict:
    """Mean paired difference (a - b) on cases both systems ran, with a world-cluster bootstrap interval."""
    index = defaultdict(dict)
    for r in records:
        if r["procedure"] == procedure and not r["control"]:
            index[r["case_id"]][r["system"]] = r
    pairs = []
    for case_id, by_system in index.items():
        a, b = by_system.get(system_a), by_system.get(system_b)
        if not a or not b:
            continue
        va, vb = a.get(metric), b.get(metric)
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            pairs.append((a["world"], va - vb))
    mean, lo, hi = cluster_bootstrap(pairs)
    return {"metric": metric, "pairs": len(pairs), "mean_difference": mean, "ci95": [lo, hi]}
