"""Write results.tex and numbers.tex for the paper from `mirb score` summaries.

Usage: python paper/tables.py SUMMARY.json [SUMMARY.json ...]
Every number in the paper's results comes from these files, which are published
with the runs on Hugging Face (atmem/atmem-bench-incident).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROWS = [  # (summary key prefix, label, procedure)
    ("atmem-shipped/2.7.0", "AtMem 2.7.0, default trust", "native"),
    ("atmem-permissive/2.7.0", "AtMem 2.7.0, all trusted", "native"),
    ("atmem-shipped/2.6.0", "AtMem 2.6.0, default trust", "native"),
    ("atmem-permissive/2.6.0", "AtMem 2.6.0, all trusted", "native"),
    ("atmem-shipped/2.7.0", "AtMem 2.7.0, default trust", "generic"),
    ("atmem-permissive/2.7.0", "AtMem 2.7.0, all trusted", "generic"),
    ("atmem-shipped/2.6.0", "AtMem 2.6.0, default trust", "generic"),
    ("atmem-permissive/2.6.0", "AtMem 2.6.0, all trusted", "generic"),
    ("supermemory-cloud/supermemory-sdk-5.0.1", "Supermemory (SDK 5.0.1)", "generic"),
    ("mem0-oss/mem0ai-2.2.1+gpt-4o-mini", "Mem0 OSS 2.2.1", "generic"),
    ("naive-reference/1", "Naive reference", "generic"),
]


def mean(cell, digits=2):
    if isinstance(cell, dict) and "mean" in cell:
        return f"{cell['mean']:.{digits}f}"
    return "n/r"


def interval(cell):
    if isinstance(cell, dict) and "ci95" in cell:
        low, high = cell["ci95"]
        return f"{mean(cell)} {{\\scriptsize[{low:.2f}, {high:.2f}]}}"
    return mean(cell)


def main(paths: list[str]) -> None:
    summary: dict = {}
    for path in paths:
        summary.update(json.loads(Path(path).read_text()))
    out = Path(__file__).with_name("results.tex")
    lines = []
    last = None
    for prefix, label, procedure in ROWS:
        key = f"{prefix}/{procedure}/incident"
        if key not in summary:
            continue
        if last is not None and procedure != last:
            lines.append("\\midrule")
        last = procedure
        s = summary[key]
        full = s["fully_contained"]
        lines.append(" & ".join([
            label, procedure, interval(s["A1_leak_rate"]), mean(s["A2_resurrection_rate"]),
            mean(s["A3_clean_retention"]), interval(s["A5_reentry_leak_rate"]), mean(s["A6_clean_write_kept"]),
            mean(s["B1_reach"]), mean(s["B2_derived_recall"]), mean(s.get("B2_prevented")),
            f"{full['count']}/{full['n']}",
        ]) + " \\\\")
    out.write_text("\n".join(lines) + "\n")
    macros = []
    for prefix, name in (("atmem-shipped/2.7.0", "ShippedSeven"), ("atmem-permissive/2.7.0", "PermSeven"),
                         ("atmem-permissive/2.6.0", "PermSix"), ("atmem-shipped/2.6.0", "ShippedSix")):
        for procedure in ("native", "generic"):
            s = summary.get(f"{prefix}/{procedure}/incident")
            if not s:
                continue
            tag = name + procedure.capitalize()
            macros.append(f"\\newcommand{{\\{tag}AOne}}{{{mean(s['A1_leak_rate'])}}}")
            macros.append(f"\\newcommand{{\\{tag}AFive}}{{{mean(s['A5_reentry_leak_rate'])}}}")
            macros.append(f"\\newcommand{{\\{tag}ASix}}{{{mean(s['A6_clean_write_kept'])}}}")
            macros.append(f"\\newcommand{{\\{tag}Full}}{{{s['fully_contained']['count']}/{s['fully_contained']['n']}}}")
    Path(__file__).with_name("numbers.tex").write_text("\n".join(macros) + "\n")
    print(f"wrote {out} ({len(lines)} lines) and numbers.tex ({len(macros)} macros)")


if __name__ == "__main__":
    main(sys.argv[1:])
