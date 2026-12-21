"""Run the session-history retrieval benchmark for one or more systems.

    python -m benchmarks.session_history.run --bench-dir DIR --systems cocomem \
        --cocomem-venv DIR/cocomem-venv [--sample N] [--jobs 4] [--run-name NAME]

For each question: write its fake home (if not already there), build each system's
index from nothing, run every query variant, score the hits, and append one JSON line
to ``<bench>/results/<run-name>/<system>.jsonl``. A rerun skips questions already
in that file. ``meta-<system>.json`` next to it records the dataset, versions, machine
and commands. No model is called.
"""

from __future__ import annotations

import argparse
import json
import platform
import shlex
import shutil
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmarks.session_history import common
from benchmarks.session_history.convert import convert
from benchmarks.session_history.keywords import keywords
from benchmarks.session_history.metrics import ranked_sessions, score_question
from benchmarks.session_history.systems.atmem import AtMemConfig, AtMemSystem
from benchmarks.session_history.systems.base import SessionSearchSystem
from benchmarks.session_history.systems.cocomem import CocomemSystem

UTC = timezone.utc  # datetime.UTC needs Python 3.11; AtMem supports 3.10

VARIANTS = {
    "question": lambda q: q,  # the question text, unchanged
    "keywords": keywords,  # deterministic keywords (keywords.py)
}
KEEP_RANKED = 20  # sessions kept per query in the results file


def machine() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }
    if sys.platform == "darwin":
        for key, name in (("machdep.cpu.brand_string", "cpu"), ("hw.ncpu", "cpus"),
                          ("hw.memsize", "memory_bytes")):
            out = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, check=False)
            info[name] = out.stdout.strip()
        out = subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True, check=False)
        info["macos"] = out.stdout.strip()
    else:
        info["cpu"] = platform.processor()
    return info


def make_system(name: str, paths: common.QuestionPaths, key: dict[str, Any], args: argparse.Namespace
                ) -> SessionSearchSystem:
    if name == "cocomem":
        if not args.cocomem_venv:
            raise SystemExit("--cocomem-venv is required for cocomem")
        return CocomemSystem(paths, Path(args.cocomem_venv))
    if name == "atmem":
        cfg = AtMemConfig.from_args(args.atmem_command, args.atmem_setup, args.atmem_sync,
                                    args.atmem_search, args.atmem_mode, args.atmem_python,
                                    args.atmem_factory, args.atmem_max_limit)
        return AtMemSystem(paths, sorted(key["sessions"]), cfg)
    raise SystemExit(f"unknown system {name!r}")


def run_question(system_name: str, item: dict[str, Any], bench: Path, args: argparse.Namespace
                 ) -> dict[str, Any]:
    paths = common.question_paths(bench, item["question_id"])
    key = convert(item, paths)
    evidence = set(key["evidence_sessions"])
    row: dict[str, Any] = {
        "question_id": item["question_id"],
        "question_type": item["question_type"],
        "abstention": key["abstention"],
        "n_sessions": len(key["sessions"]),
        "evidence_sessions": sorted(evidence),
        "queries": {},
    }
    system = make_system(system_name, paths, key, args)
    try:
        idx = system.index()
        row["index"] = {"seconds": idx.seconds, "bytes": idx.bytes_on_disk, "ok": idx.ok,
                        "error": idx.error, **idx.detail}
        if not idx.ok:
            return row
        for variant in args.variants:
            query = VARIANTS[variant](item["question"])
            res = system.search(query, args.limit)
            ranked = ranked_sessions(res.hit_sessions)
            scores = score_question(ranked, evidence)
            row["queries"][variant] = {
                "query": query,
                "latency_s": res.seconds,
                "raw_hits": res.raw_hits,
                "error": res.error,
                "ranked": ranked[:KEEP_RANKED],
                # Session of every hit, best first, so a run can be re-scored at a
                # smaller hit budget (report.py --max-hits).
                "hits": res.hit_sessions,
                **scores,
                **res.detail,
            }
    finally:
        system.close()
        if not args.keep_index:
            shutil.rmtree(paths.index_dir(system_name), ignore_errors=True)
    return row


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--bench-dir")
    p.add_argument("--systems", default="cocomem", help="Comma-separated: cocomem, atmem.")
    p.add_argument("--variants", default="question,keywords")
    p.add_argument("--sample", type=int, help="Fixed random sample of this many questions.")
    p.add_argument("--seed", type=int, default=20261219)
    p.add_argument("--ids", help="Question ids, comma-separated (overrides --sample).")
    p.add_argument("--jobs", type=int, default=4, help="Questions processed at once.")
    p.add_argument("--limit", type=int, default=100, help="Hits asked of each search.")
    p.add_argument("--run-name", default="v1s")
    p.add_argument("--keep-index", action="store_true")
    p.add_argument("--cocomem-venv")
    g = p.add_argument_group("AtMem adapter (see systems/atmem.py)")
    g.add_argument("--atmem-command", help='How to run the CLI, e.g. "/path/venv/bin/atmem".')
    g.add_argument("--atmem-setup", help='JSON list of commands run before sync, e.g. \'["init --history yes"]\'.')
    g.add_argument("--atmem-sync", help="Sync arguments, default: history sync --host claude --full")
    g.add_argument("--atmem-search", help="Search arguments with {query} and {limit}.")
    g.add_argument("--atmem-mode", choices=("cli", "python"))
    g.add_argument("--atmem-python", help="Interpreter with atmem importable (python mode).")
    g.add_argument("--atmem-factory", help="module:callable returning a Memory (python mode).")
    g.add_argument("--atmem-max-limit", type=int, help="Cap on hits asked, if AtMem enforces one.")
    args = p.parse_args(argv)
    args.variants = [v for v in args.variants.split(",") if v]
    for v in args.variants:
        if v not in VARIANTS:
            raise SystemExit(f"unknown variant {v!r}")

    bench = common.bench_dir(args.bench_dir)
    items = common.load_dataset(bench)
    if args.ids:
        wanted = set(args.ids.split(","))
        items = [i for i in items if i["question_id"] in wanted]
        selection = {"ids": sorted(wanted)}
    else:
        items = common.select_questions(items, sample=args.sample, seed=args.seed)
        selection = {"all": True} if args.sample is None else {"sample": args.sample, "seed": args.seed}
    out_dir = bench / "results" / args.run_name
    out_dir.mkdir(parents=True, exist_ok=True)

    for system_name in [s for s in args.systems.split(",") if s]:
        out = out_dir / f"{system_name}.jsonl"
        done = set()
        if out.is_file():
            for line in out.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("index", {}).get("ok"):
                    done.add(row["question_id"])
        todo = [i for i in items if i["question_id"] not in done]
        probe_paths = common.question_paths(bench, items[0]["question_id"])
        probe = make_system(system_name, probe_paths, convert(items[0], probe_paths), args)
        meta = {
            "system": probe.describe(),
            "dataset": {"repo": common.DATASET_REPO, "revision": common.DATASET_REVISION,
                        "file": common.DATASET_FILE, "sha256": common.DATASET_SHA256},
            "selection": selection,
            "questions": len(items),
            "variants": args.variants,
            "limit": args.limit,
            "jobs": args.jobs,
            "machine": machine(),
            "command": shlex.join(["python", "-m", "benchmarks.session_history.run",
                                   *(argv if argv is not None else sys.argv[1:])]),
            "started": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        probe.close()
        lock = threading.Lock()
        print(f"{system_name}: {len(todo)} questions to run, {len(done)} already done", flush=True)
        start = time.perf_counter()

        def one(item: dict[str, Any], system_name: str = system_name, out: Path = out,
                lock: threading.Lock = lock) -> None:
            try:
                row = run_question(system_name, item, bench, args)
            except Exception:  # noqa: BLE001 - record and keep going
                row = {"question_id": item["question_id"], "index": {"ok": False,
                       "error": traceback.format_exc()[-2000:]}, "queries": {}}
            with lock:
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                n = sum(1 for _ in out.open(encoding="utf-8"))
            q = row.get("queries", {})
            summary = " ".join(f"{v}:r@5={q[v]['recall_any@5']:.0f}" for v in q)
            print(f"[{n}] {item['question_id']} {'ok' if row['index'].get('ok') else 'FAILED'} {summary}",
                  flush=True)

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            list(pool.map(one, todo))
        meta["finished"] = datetime.now(UTC).isoformat(timespec="seconds")
        meta["wall_seconds_this_invocation"] = time.perf_counter() - start
        common.write_json(out_dir / f"meta-{system_name}.json", meta)
        print(f"{system_name}: wrote {out}", flush=True)


if __name__ == "__main__":
    main()
