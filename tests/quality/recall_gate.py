"""Recall quality gate: a fixed LongMemEval subset scored through AtMem's own API.

Every release must keep recall at or above the locked baseline in
``recall_baseline.json``. The same harness as ``benchmarks/recall_parity``
(one memory per user turn, evidence-session recall), shrunk to 24 questions
(4 per question type) so it runs inside the normal test suite.

Modes:
  lexical   no learned embeddings (``ATMEM_EMBEDDER=hashing``); always runs.
  semantic  learned embeddings: the built-in nomic-embed-text model
            (``ATMEM_QUALITY_SEMANTIC=onnx``, the default install) or Ollama
            ``nomic-embed-text`` (``ATMEM_QUALITY_SEMANTIC=ollama``). Release runs set
            ``ATMEM_QUALITY_SEMANTIC`` so this mode is never skipped there.

Run by hand: ``python -m tests.quality.recall_gate --mode lexical --write``
re-measures and (with ``--write``) updates the baseline after a deliberate,
reviewed improvement. Never lower a baseline to make a release pass.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "longmemeval_gate.json.gz"
BASELINE = HERE / "recall_baseline.json"
USER_ID = "gate"
APIS = ("search", "recall")
# A drop of one question (of 24) in recall@5 is allowed as noise; more fails.
RECALL_TOLERANCE = 1 / 24 + 1e-9
MRR_TOLERANCE = 0.02


def questions() -> list[dict[str, Any]]:
    with gzip.open(FIXTURE, "rb") as stream:
        return json.loads(stream.read())["questions"]


def _sessions(hits: list[dict[str, Any]], id_to_session: dict[str, str]) -> list[str]:
    seen: list[str] = []
    for hit in hits:
        sid = (hit.get("metadata") or {}).get("session_id") or id_to_session.get(str(hit["id"]))
        if sid and sid not in seen:
            seen.append(sid)
    return seen


def _score(ranked: list[str], evidence: list[str]) -> dict[str, float]:
    first = next((i for i, sid in enumerate(ranked[:10], start=1) if sid in evidence), None)
    return {
        "r_any@5": float(any(sid in evidence for sid in ranked[:5])),
        "r_all@5": float(all(sid in ranked[:5] for sid in evidence)),
        "mrr@10": 1.0 / first if first else 0.0,
    }


def _build_semantic(db: str, provider: str) -> None:
    from atmem import Memory
    from atmem.semantic import SemanticIndex, create_embedder, default_index_path

    memory = Memory(db, auto_vectors=False)
    index = SemanticIndex(default_index_path(db), policy=memory.policy)
    try:
        if provider == "ollama":
            embedder = create_embedder("ollama", "nomic-embed-text",
                                       endpoint=os.environ.get("ATMEM_OLLAMA_URL", "http://127.0.0.1:11434"))
            index.build(memory, USER_ID, embedder, batch_size=64)
    finally:
        index.close()
        memory.close()


def evaluate(mode: str, *, work: Path | None = None, limit: int | None = None) -> dict[str, Any]:
    """Recall metrics per API for ``mode`` ('lexical' or 'semantic')."""
    from atmem import Memory

    provider = os.environ.get("ATMEM_QUALITY_SEMANTIC", "onnx") if mode == "semantic" else None
    if provider in {"1", "default", "true", "yes"}:
        provider = "onnx"
    previous = os.environ.get("ATMEM_EMBEDDER")
    if mode == "lexical":
        os.environ["ATMEM_EMBEDDER"] = "hashing"
    elif provider == "onnx":
        # The built-in model (download it first: `atmem semantic download`).
        os.environ["ATMEM_EMBEDDER"] = "onnx"
    totals = {api: {"r_any@5": 0.0, "r_all@5": 0.0, "mrr@10": 0.0} for api in APIS}
    epochs: set[str] = set()
    items = questions()[:limit] if limit else questions()
    try:
        with tempfile.TemporaryDirectory(dir=work) as root:
            for number, task in enumerate(items):
                db = str(Path(root) / f"q{number}" / "memories.db")
                Path(db).parent.mkdir(parents=True)
                id_to_session: dict[str, str] = {}
                memory = Memory(db)
                try:
                    for item in task["memories"]:
                        result = memory.add(item["text"], user_id=USER_ID,
                                            metadata={"session_id": item["session_id"]}, infer=False)
                        for row in result.get("results") or []:
                            id_to_session.setdefault(str(row["id"]), item["session_id"])
                        for skip in result.get("skipped") or []:
                            for existing in skip.get("existing_ids") or []:
                                id_to_session.setdefault(str(existing), item["session_id"])
                finally:
                    memory.close()
                if provider == "ollama":
                    _build_semantic(db, provider)
                memory = Memory(db)
                try:
                    epochs.add(_epoch_provider(memory, db))
                    found = {
                        "search": memory.search(task["question"], user_id=USER_ID, limit=10)["results"],
                        "recall": [
                            {"id": row["id"], "metadata": {"session_id": row.get("source_session_id")}}
                            for row in memory.recall(USER_ID, task["question"], limit=10)
                        ],
                    }
                finally:
                    memory.close()
                for api, hits in found.items():
                    for key, value in _score(_sessions(hits, id_to_session), task["evidence_sessions"]).items():
                        totals[api][key] += value
    finally:
        if mode == "lexical" or provider == "onnx":
            if previous is None:
                os.environ.pop("ATMEM_EMBEDDER", None)
            else:
                os.environ["ATMEM_EMBEDDER"] = previous
    count = len(items)
    return {
        "mode": mode,
        "questions": count,
        "embedding": sorted(epochs),
        **{api: {key: round(value / count, 4) for key, value in metrics.items()} for api, metrics in totals.items()},
    }


def _epoch_provider(memory: Any, db: str) -> str:
    try:
        from atmem.semantic import SemanticIndex, default_index_path

        path = default_index_path(db)
        if not path.exists():
            return "none"
        index = SemanticIndex(path, policy=memory.policy)
        try:
            epoch = index.active_epoch(USER_ID) or {}
        finally:
            index.close()
        return str((epoch.get("identity") or {}).get("provider") or "none")
    except Exception:  # pragma: no cover - diagnostic only
        return "unknown"


# Latency limits (milliseconds) for one store of ~250 memories, warm process.
# Generous so slow CI runners and Windows pass; 2.8.0 measured ~650 ms p50 here
# and the 2.9 fix ~20 ms, so a regression of that kind fails.
LATENCY_LIMITS_MS = {"p50": 150.0, "p95": 400.0, "first": 3000.0}


def latency(*, work: Path | None = None) -> dict[str, dict[str, float]]:
    """p50/p95 of search() and recall() over the 24 gate questions on one store, plus the first query."""
    from atmem import Memory

    previous = os.environ.get("ATMEM_EMBEDDER")
    os.environ["ATMEM_EMBEDDER"] = "hashing"
    try:
        with tempfile.TemporaryDirectory(dir=work) as root:
            db = str(Path(root) / "memories.db")
            items = questions()
            memory = Memory(db)
            try:
                for item in items[0]["memories"]:
                    memory.add(item["text"], user_id=USER_ID, metadata={"session_id": item["session_id"]},
                               infer=False)
            finally:
                memory.close()
            memory = Memory(db)
            out: dict[str, dict[str, float]] = {}
            try:
                calls = {"search": lambda q: memory.search(q, user_id=USER_ID, limit=10),
                         "recall": lambda q: memory.recall(USER_ID, q, limit=10)}
                for api, call in calls.items():
                    times = []
                    for task in items:
                        start = time.perf_counter()
                        call(task["question"])
                        times.append((time.perf_counter() - start) * 1000)
                    first = times[0]
                    times.sort()
                    out[api] = {"first": round(first, 1), "p50": round(times[len(times) // 2], 1),
                                "p95": round(times[min(len(times) - 1, int(0.95 * len(times)))], 1)}
            finally:
                memory.close()
            return out
    finally:
        if previous is None:
            os.environ.pop("ATMEM_EMBEDDER", None)
        else:
            os.environ["ATMEM_EMBEDDER"] = previous


def slow(measured: dict[str, dict[str, float]]) -> list[str]:
    return [f"{api} {key} {values[key]} ms > {limit} ms" for api, values in measured.items()
            for key, limit in LATENCY_LIMITS_MS.items() if values[key] > limit]


def learned(provider: str) -> bool:
    return provider not in {"none", "unknown", "hashing", "hashing-diagnostic", "hash", "deterministic-hashing"}


def regressions(measured: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    problems = []
    for api in APIS:
        for key in ("r_any@5", "r_all@5"):
            if measured[api][key] < baseline[api][key] - RECALL_TOLERANCE:
                problems.append(f"{api} {key}: {measured[api][key]:.3f} < baseline {baseline[api][key]:.3f}")
        if measured[api]["mrr@10"] < baseline[api]["mrr@10"] - MRR_TOLERANCE:
            problems.append(f"{api} mrr@10: {measured[api]['mrr@10']:.3f} < baseline {baseline[api]['mrr@10']:.3f}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("lexical", "semantic"), required=True)
    parser.add_argument("--write", action="store_true", help="store the measurement as the new baseline")
    args = parser.parse_args()
    result = evaluate(args.mode)
    print(json.dumps(result, indent=2))
    if args.write:
        data = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
        data[args.mode] = result
        BASELINE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
