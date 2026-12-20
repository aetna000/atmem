"""Run the recall-parity benchmark: AtMem vs Mem0 OSS at the memory API, no model calls.

    python -m benchmarks.recall_parity.run --bench-dir DIR --systems atmem-2.9,mem0-ollama \
        (--per-type 10 | --all) [--jobs 2] [--run-name NAME] [--python NAME=PATH ...]

For each selected LongMemEval V1-S question, every system gets a fresh store, the
question's history as one memory per user turn (``add(text, user_id=...,
metadata={"session_id": ...})``), and one ``search(question, limit=10)``. Hits are
mapped back to their session and scored by ``report.py``. Each system runs in its own
virtualenv through ``worker.py`` (a subprocess), ``--jobs`` workers at once, each
appending to ``<bench>/results/<run>/<system>/part-<k>.jsonl``. A rerun skips questions
already done. Nothing is written to the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import shlex
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmarks.session_history import common

UTC = timezone.utc  # datetime.UTC needs Python 3.11; AtMem supports 3.10

HERE = Path(__file__).resolve().parent
WORKER = HERE / "worker.py"
REPO = HERE.parent.parent
TMP = Path("/Volumes/MEM0/tmp")
OLLAMA = "http://127.0.0.1:11434"
SEED = 20261220
GRANULARITY = "user-turn"  # one memory per user turn, the user's text only

# name -> adapter, default interpreter, adapter config, one-line description
SYSTEMS: dict[str, dict[str, Any]] = {
    "atmem-2.7.0": {
        "adapter": "atmem", "python": str(TMP / "atmem270-venv/bin/python"),
        "config": {"api": "native", "force": True, "embedder": "default"},
        "about": "pip install atmem==2.7.0; remember(force=True)/recall (2.7 has no Mem0-style add/search)",
    },
    "atmem-2.8.0": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem280/bin/python"),
        "config": {"api": "mem0", "infer": False, "embedder": "default"},
        "about": "pip install atmem==2.8.0; add(infer=False)/search, default install",
    },
    "atmem-2.8.0-native": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem280/bin/python"),
        "config": {"api": "native", "force": True, "embedder": "default"},
        "about": "pip install atmem==2.8.0; remember(force=True)/recall, same calls as the 2.7.0 row",
    },
    "atmem-2.9-hashing-native": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "native", "force": True, "embedder": "default"},
        "env": {"ATMEM_EMBEDDER": "hashing"},
        "about": "2.9 working tree, hashing only, remember(force=True)/recall",
    },
    "atmem-2.9-ollama-native": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "native", "force": True, "embedder": "ollama",
                   "model": "nomic-embed-text", "endpoint": OLLAMA},
        "about": "2.9 working tree + Ollama nomic-embed-text, remember(force=True)/recall (what AtMem's MCP tools use)",
    },
    "atmem-2.9": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "mem0", "infer": False, "embedder": "default"},
        "about": "editable install of the 2.9 working tree; add(infer=False)/search, default install "
                 "(2.9 picks its embedder itself: Ollama nomic-embed-text when it is running, else the "
                 "built-in ONNX model, else hashing; the chosen epoch is recorded per question)",
    },
    "atmem-2.9-hashing": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "mem0", "infer": False, "embedder": "default"},
        "env": {"ATMEM_EMBEDDER": "hashing"},
        "about": "2.9 working tree with ATMEM_EMBEDDER=hashing: what 2.9 falls back to with no Ollama "
                 "and no built-in model (the 2.8-era hashing default)",
    },
    "atmem-2.9-onnx": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "mem0", "infer": False, "embedder": "default"},
        "env": {"ATMEM_EMBEDDER": "onnx"},
        "about": "2.9 working tree with ATMEM_EMBEDDER=onnx: the built-in ONNX embedder (needs the "
                 "model and onnxruntime present)",
    },
    "atmem-2.9-ollama": {
        "adapter": "atmem", "python": str(TMP / "recall_parity/venvs/atmem29/bin/python"),
        "config": {"api": "mem0", "infer": False, "embedder": "ollama",
                   "model": "nomic-embed-text", "endpoint": OLLAMA},
        "about": "2.9 working tree + Ollama nomic-embed-text epoch (the `atmem semantic setup` build)",
    },
    "mem0-ollama": {
        "adapter": "mem0", "python": str(TMP / "recall_parity/venvs/mem0/bin/python"),
        "config": {"mode": "ollama", "model": "nomic-embed-text", "endpoint": OLLAMA, "dims": 768},
        "about": "pip install mem0ai ollama; add(infer=False)/search; Ollama nomic-embed-text, local Qdrant "
                 "(no spaCy/fastembed, so semantic search only)",
    },
    "mem0-ollama-hybrid": {
        "adapter": "mem0", "python": str(TMP / "recall_parity/venvs/mem0hy/bin/python"),
        "config": {"mode": "ollama", "model": "nomic-embed-text", "endpoint": OLLAMA, "dims": 768},
        "about": "pip install 'mem0ai[nlp]' ollama fastembed + en_core_web_sm; same, with Mem0's "
                 "BM25 keyword and entity signals switched on",
    },
    "mem0-default": {
        "adapter": "mem0", "python": str(TMP / "recall_parity/venvs/mem0/bin/python"),
        "config": {"mode": "default"},
        "about": "pip install mem0ai; Memory() with its out-of-the-box config, no API key set",
    },
}


# ------------------------------------------------------------------ selection
def select(items: list[dict[str, Any]], per_type: int | None, seed: int) -> list[dict[str, Any]]:
    """Non-abstention questions: all of them, or ``per_type`` per question type (fixed seed)."""
    scored = [i for i in items if not common.is_abstention(i["question_id"])]
    if per_type is None:
        return scored
    by_type: dict[str, list[int]] = defaultdict(list)
    for idx, item in enumerate(scored):
        by_type[item["question_type"]].append(idx)
    rng = random.Random(seed)
    chosen: set[int] = set()
    for qtype in sorted(by_type):
        pool = by_type[qtype]
        chosen.update(rng.sample(pool, min(per_type, len(pool))))
    return [item for idx, item in enumerate(scored) if idx in chosen]


def memories(item: dict[str, Any]) -> list[dict[str, str]]:
    """One memory per user turn, in history order; empty turns are left out."""
    out = []
    for sid, session in zip(item["haystack_session_ids"], item["haystack_sessions"], strict=True):
        for turn in session:
            if turn.get("role") == "user" and str(turn.get("content") or "").strip():
                out.append({"session_id": sid, "text": turn["content"]})
    return out


def task(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "question_id": item["question_id"],
        "question_type": item["question_type"],
        "question": item["question"],
        "evidence_sessions": sorted(item["answer_session_ids"]),
        "n_sessions": len(item["haystack_session_ids"]),
        "memories": memories(item),
    }


# -------------------------------------------------------------------- running
def worker_env(bench: Path, system: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """A minimal environment: fake HOME, caches on the bench drive, no API keys at all."""
    home = bench / "home" / system
    cache = bench / "cache"
    tmp = bench / "tmp" / system
    for d in (home, cache, tmp):
        d.mkdir(parents=True, exist_ok=True)
    return {
        "HOME": str(home),
        "USER": "bench",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "TMPDIR": str(tmp),
        "ATMEM_HOME": str(home / ".atmem"),
        "MEM0_DIR": str(home / ".mem0"),
        "MEM0_TELEMETRY": "False",
        "FASTEMBED_CACHE_PATH": str(cache / "fastembed"),
        "HF_HOME": str(cache / "hf"),
        "XDG_CACHE_HOME": str(cache / "xdg"),
        "PYTHONDONTWRITEBYTECODE": "1",
        **(extra or {}),
    }


def probe(bench: Path, system: str, spec: dict[str, Any], python: str) -> dict[str, Any]:
    proc = subprocess.run(
        [python, "-I", str(WORKER), "--adapter", spec["adapter"], "--config",
         json.dumps(spec["config"]), "--work", str(bench / "work" / system / "probe"), "--probe"],
        env=worker_env(bench, system, spec.get("env")), capture_output=True, text=True, timeout=600, check=False,
    )
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {"ok": False, "error": f"probe exited {proc.returncode}", "stderr": proc.stderr[-1500:]}


def done_ids(out_dir: Path) -> set[str]:
    done: set[str] = set()
    for part in out_dir.glob("part-*.jsonl"):
        for line in part.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if not row.get("error"):
                    done.add(row["question_id"])
    return done


def machine() -> dict[str, Any]:
    info: dict[str, Any] = {"platform": platform.platform(), "machine": platform.machine()}
    if sys.platform == "darwin":
        for key, name in (("machdep.cpu.brand_string", "cpu"), ("hw.ncpu", "cpus"),
                          ("hw.memsize", "memory_bytes")):
            out = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, check=False)
            info[name] = out.stdout.strip()
        out = subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True, check=False)
        info["macos"] = out.stdout.strip()
    try:
        import urllib.request

        with urllib.request.urlopen(f"{OLLAMA}/api/version", timeout=3) as r:
            info["ollama"] = json.load(r).get("version")
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=3) as r:
            for m in json.load(r).get("models", []):
                if m.get("name", "").startswith("nomic-embed-text"):
                    info["nomic_embed_text_digest"] = m.get("digest")
    except OSError:
        info["ollama"] = None
    return info


def repo_state() -> dict[str, Any]:
    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True,
                              check=False).stdout.strip()

    return {"head": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "dirty_files": len([x for x in git("status", "--porcelain").splitlines() if x])}


def run_system(bench: Path, run_dir: Path, system: str, python: str, tasks: list[dict[str, Any]],
               jobs: int, argv: list[str], selection: dict[str, Any]) -> None:
    spec = SYSTEMS[system]
    out_dir = run_dir / system
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "system": system, "about": spec["about"], "adapter": spec["adapter"],
        "config": spec["config"], "env": spec.get("env", {}), "python": python,
        "dataset": {"repo": common.DATASET_REPO, "revision": common.DATASET_REVISION,
                    "file": common.DATASET_FILE, "sha256": common.DATASET_SHA256},
        "selection": selection, "questions": len(tasks), "granularity": GRANULARITY,
        "search_limit": 10, "jobs": jobs, "machine": machine(),
        "command": shlex.join(["python", "-m", "benchmarks.recall_parity.run", *argv]),
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if "2.9" in system:
        meta["worktree"] = repo_state()
    pr = probe(bench, system, spec, python)
    meta["probe"] = pr
    if not pr.get("ok"):
        meta["unavailable"] = pr.get("error")
        common.write_json(out_dir / "meta.json", meta)
        print(f"{system}: cannot start: {pr.get('error')}", flush=True)
        return
    done = done_ids(out_dir)
    todo = [t for t in tasks if t["question_id"] not in done]
    print(f"{system}: {len(todo)} to run, {len(done)} done ({pr['describe']})", flush=True)
    start = time.perf_counter()
    procs = []
    logs = []
    for k in range(max(1, jobs)):
        shard = todo[k::max(1, jobs)]
        if not shard:
            continue
        tfile = out_dir / f"todo-{k}.jsonl"
        with tfile.open("w", encoding="utf-8") as f:
            for t in shard:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        log = (out_dir / f"worker-{k}.log").open("a", encoding="utf-8")
        logs.append(log)
        procs.append(subprocess.Popen(
            [python, "-I", str(WORKER), "--adapter", spec["adapter"], "--config",
             json.dumps(spec["config"]), "--tasks", str(tfile),
             "--out", str(out_dir / f"part-{k}.jsonl"), "--work", str(bench / "work" / system / str(k))],
            env=worker_env(bench, system, spec.get("env")), stdout=log, stderr=subprocess.STDOUT,
        ))
    codes = [p.wait() for p in procs]
    for log in logs:
        log.close()
    meta["worker_exit_codes"] = codes
    meta["finished"] = datetime.now(UTC).isoformat(timespec="seconds")
    meta["wall_seconds_this_invocation"] = time.perf_counter() - start
    meta["done"] = len(done_ids(out_dir))
    common.write_json(out_dir / "meta.json", meta)
    print(f"{system}: finished, {meta['done']}/{len(tasks)} done, "
          f"{meta['wall_seconds_this_invocation']:.0f}s", flush=True)


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--bench-dir", required=True)
    p.add_argument("--systems", required=True, help=f"Comma-separated: {', '.join(SYSTEMS)}")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--per-type", type=int, help="This many questions per question type (fixed seed).")
    g.add_argument("--all", action="store_true", help="All 470 non-abstention questions.")
    g.add_argument("--ids", help="Comma-separated question ids.")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--jobs", type=int, default=2, help="Worker processes per system.")
    p.add_argument("--run-name", default=None)
    p.add_argument("--python", action="append", default=[], metavar="NAME=PATH",
                   help="Interpreter for a system (its venv), e.g. atmem-2.9=/path/venv/bin/python.")
    args = p.parse_args(argv)

    bench = common.bench_dir(args.bench_dir)
    items = common.load_dataset(bench)
    if args.ids:
        wanted = set(args.ids.split(","))
        chosen = [i for i in items if i["question_id"] in wanted]
        selection: dict[str, Any] = {"ids": sorted(wanted)}
    else:
        chosen = select(items, None if args.all else args.per_type, args.seed)
        selection = {"all": True} if args.all else {"per_type": args.per_type, "seed": args.seed}
    run_name = args.run_name or ("all" if args.all else f"per-type-{args.per_type}" if args.per_type else "ids")
    run_dir = bench / "results" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    tasks = [task(i) for i in chosen]
    sel_value = {"selection": selection, "question_ids": [t["question_id"] for t in tasks],
                 "granularity": GRANULARITY}
    sel_path = run_dir / "selection.json"
    if sel_path.is_file() and common.read_json(sel_path) != sel_value:
        raise SystemExit(f"{sel_path} holds a different selection; use another --run-name")
    # Several runners may start at once on the same run: write under a private name.
    tmp = run_dir / f".selection.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(sel_value, indent=2) + "\n", encoding="utf-8")
    tmp.replace(sel_path)
    overrides = dict(x.split("=", 1) for x in args.python)
    for system in [s for s in args.systems.split(",") if s]:
        if system not in SYSTEMS:
            raise SystemExit(f"unknown system {system!r}; known: {', '.join(SYSTEMS)}")
        python = overrides.get(system, SYSTEMS[system]["python"])
        if not os.path.exists(python):
            raise SystemExit(f"{system}: interpreter {python} not found (give --python {system}=PATH)")
        run_system(bench, run_dir, system, python, tasks, args.jobs, argv, selection)


if __name__ == "__main__":
    main()
