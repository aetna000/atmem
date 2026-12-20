"""Worker for the recall-parity benchmark. Runs inside one system's own virtualenv.

    <venv>/bin/python -I worker.py --adapter atmem|mem0 --config JSON \
        --tasks TASKS.jsonl --out PART.jsonl --work DIR

Standard library only (plus the system under test), so it runs in any venv without the
AtMem repository on ``sys.path``. For every task (one LongMemEval question) it builds a
fresh store under ``--work``, adds the question's memories through the system's public
memory API, runs one search for the question, and appends one JSON line to ``--out``.
Questions already in ``--out`` are skipped, so a killed run resumes. The store is
deleted after each question.

``--probe`` only constructs the system once (no data) and prints a JSON status line:
used to record that a configuration cannot start (for example Mem0's default config
without an OpenAI key).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

USER_ID = "bench-user"
WARMUP_QUERY = "warm up the search path"


# --------------------------------------------------------------------- AtMem
class AtMemAdapter:
    """AtMem through ``Memory.add/search`` (2.8+) or ``remember/recall`` (2.7).

    config keys:
      api       "mem0" (add/search, 2.8+) or "native" (remember/recall, 2.7)
      infer     add(..., infer=...) for api=mem0 (default False: verbatim, as Mem0 infer=False)
      force     remember(..., force=...) for api=native (default True: keep text as a note)
      embedder  "default" (whatever the install does by itself) or "ollama"
      model, endpoint   for embedder=ollama
    """

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        import atmem  # noqa: F401

    def describe(self) -> dict[str, Any]:
        import importlib.metadata as md

        import atmem

        return {"package": "atmem", "version": md.version("atmem"), "module": atmem.__file__}

    def probe(self, work: Path) -> None:
        from atmem import Memory

        m = Memory(str(work / "probe.db"))
        m.close()

    def run(self, task: dict[str, Any], qdir: Path) -> dict[str, Any]:
        from atmem import Memory

        cfg = self.config
        api = cfg.get("api", "mem0")
        db = str(qdir / "atmem.db")
        id_to_session: dict[str, str] = {}
        reasons: Counter[str] = Counter()
        stored = 0
        t0 = time.perf_counter()
        m = Memory(db)
        try:
            for mem in task["memories"]:
                sid = mem["session_id"]
                if api == "mem0":
                    res = m.add(
                        mem["text"],
                        user_id=USER_ID,
                        metadata={"session_id": sid},
                        infer=bool(cfg.get("infer", False)),
                    )
                    for item in res.get("results") or []:
                        id_to_session.setdefault(str(item["id"]), sid)
                        stored += 1
                    for skip in res.get("skipped") or []:
                        reasons[str(skip.get("reason") or skip.get("outcome"))] += 1
                        for eid in skip.get("existing_ids") or []:
                            id_to_session.setdefault(str(eid), sid)
                else:
                    res = m.remember(
                        USER_ID, mem["text"], session_id=sid, force=bool(cfg.get("force", True))
                    )
                    for rec in res.get("records") or []:
                        id_to_session.setdefault(str(rec["id"]), sid)
                        stored += 1
                    if not res.get("records"):
                        reasons[str(res.get("reason") or res.get("outcome")
                                    or ("duplicate" if res.get("duplicate_ids") else "not_stored"))] += 1
                    for eid in res.get("duplicate_ids") or []:
                        id_to_session.setdefault(str(eid), sid)
        finally:
            m.close()  # flushes the install's default vector projection, as a real session end does
        add_s = time.perf_counter() - t0

        index_s = 0.0
        index_detail: dict[str, Any] = {"after_add": _active_epoch(db)}
        if cfg.get("embedder", "default") == "ollama":
            # The library equivalent of `atmem semantic setup DB --subject U --provider ollama
            # --model nomic-embed-text`: build an Ollama epoch over the stored memories and
            # activate it. Later recall uses it automatically.
            from atmem.semantic import SemanticIndex, create_embedder, default_index_path

            t1 = time.perf_counter()
            m = Memory(db, auto_vectors=False)
            index = SemanticIndex(default_index_path(db), policy=m.policy)
            try:
                embedder = create_embedder(
                    "ollama",
                    cfg.get("model", "nomic-embed-text"),
                    endpoint=cfg.get("endpoint", "http://127.0.0.1:11434"),
                )
                built = index.build(m, USER_ID, embedder, batch_size=int(cfg.get("batch_size", 64)))
                epoch = index.active_epoch(USER_ID) or {}
                index_detail = {
                    **index_detail,
                    "entries": built.get("entry_count") if isinstance(built, dict) else None,
                    "epoch_provider": (epoch.get("identity") or {}).get("provider"),
                    "epoch_dimensions": epoch.get("dimensions"),
                }
            finally:
                index.close()
                m.close()
            index_s = time.perf_counter() - t1

        m = Memory(db)
        try:
            self._search(m, WARMUP_QUERY, api)
            t2 = time.perf_counter()
            hits = self._search(m, task["question"], api)
            search_s = time.perf_counter() - t2
        finally:
            m.close()
        mapped = []
        for hit in hits:
            sid = (hit.get("metadata") or {}).get("session_id") or id_to_session.get(str(hit["id"]))
            mapped.append({"id": str(hit["id"]), "session": sid, "score": hit.get("score")})
        return {
            "memories_given": len(task["memories"]),
            "memories_stored": stored,
            "not_stored": dict(reasons),
            "add_s": add_s,
            "index_s": index_s,
            "index": index_detail,
            "search_s": search_s,
            "hits": mapped,
        }

    def _search(self, m: Any, query: str, api: str) -> list[dict[str, Any]]:
        limit = int(self.config.get("limit", 10))
        if api == "mem0":
            return list(m.search(query, user_id=USER_ID, limit=limit).get("results") or [])
        rows = m.recall(USER_ID, query, limit=limit, include_scores=True)
        return [
            {"id": r["id"], "score": r.get("score"),
             "metadata": {"session_id": r.get("source_session_id") or r.get("session_id")}}
            for r in rows
        ]


def _active_epoch(db: str) -> dict[str, Any] | None:
    """Which vector epoch the install itself left active for the user (None if unknown)."""
    try:
        from atmem import Memory
        from atmem.semantic import SemanticIndex, default_index_path

        if not Path(default_index_path(db)).exists():
            return None
        m = Memory(db, auto_vectors=False)
        try:
            index = SemanticIndex(default_index_path(db), policy=m.policy)
            try:
                epoch = index.active_epoch(USER_ID)
            finally:
                index.close()
        finally:
            m.close()
        if not epoch:
            return None
        ident = epoch.get("identity") or {}
        return {"provider": ident.get("provider") or epoch.get("provider"),
                "model": ident.get("model") or epoch.get("model"),
                "dimensions": epoch.get("dimensions"), "entries": epoch.get("entry_count")}
    except Exception as exc:  # noqa: BLE001 - diagnostic only
        return {"error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------- Mem0
class Mem0Adapter:
    """Mem0 OSS ``Memory`` with ``add(..., infer=False)`` and ``search``.

    config keys:
      mode      "ollama" (Ollama embedder + local Qdrant) or "default" (``Memory()``)
      model, endpoint, dims
    """

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        import mem0  # noqa: F401

    def describe(self) -> dict[str, Any]:
        import importlib.metadata as md

        out: dict[str, Any] = {"package": "mem0ai", "version": md.version("mem0ai")}
        for pkg in ("qdrant-client", "spacy", "en_core_web_sm", "fastembed", "ollama"):
            try:
                out[pkg] = md.version(pkg)
            except md.PackageNotFoundError:
                out[pkg] = None
        return out

    def _config(self, qdir: Path) -> dict[str, Any]:
        cfg = self.config
        url = cfg.get("endpoint", "http://127.0.0.1:11434")
        dims = int(cfg.get("dims", 768))
        return {
            "vector_store": {
                "provider": "qdrant",
                "config": {
                    "collection_name": "bench",
                    "path": str(qdir / "qdrant"),
                    "embedding_model_dims": dims,
                },
            },
            "embedder": {
                "provider": "ollama",
                "config": {
                    "model": cfg.get("model", "nomic-embed-text"),
                    "ollama_base_url": url,
                    "embedding_dims": dims,
                },
            },
            # Never called: every add uses infer=False and search does not use the LLM.
            # Set so that constructing Memory needs no OpenAI key.
            "llm": {"provider": "ollama", "config": {"model": "unused-no-llm", "ollama_base_url": url}},
            "history_db_path": str(qdir / "history.db"),
        }

    def _memory(self, qdir: Path) -> Any:
        from mem0 import Memory

        if self.config.get("mode", "ollama") == "default":
            return Memory()
        return Memory.from_config(self._config(qdir))

    def probe(self, work: Path) -> None:
        qdir = work / "probe"
        qdir.mkdir(parents=True, exist_ok=True)
        m = self._memory(qdir)
        _close_mem0(m)

    def run(self, task: dict[str, Any], qdir: Path) -> dict[str, Any]:
        id_to_session: dict[str, str] = {}
        stored = 0
        t0 = time.perf_counter()
        m = self._memory(qdir)
        try:
            for mem in task["memories"]:
                res = m.add(mem["text"], user_id=USER_ID, metadata={"session_id": mem["session_id"]},
                            infer=False)
                for item in res.get("results") or []:
                    id_to_session.setdefault(str(item["id"]), mem["session_id"])
                    stored += 1
            add_s = time.perf_counter() - t0
            limit = int(self.config.get("limit", 10))
            m.search(WARMUP_QUERY, top_k=limit, filters={"user_id": USER_ID})
            t2 = time.perf_counter()
            hits = list(m.search(task["question"], top_k=limit, filters={"user_id": USER_ID})
                        .get("results") or [])
            search_s = time.perf_counter() - t2
        finally:
            _close_mem0(m)
        mapped = []
        for hit in hits:
            sid = (hit.get("metadata") or {}).get("session_id") or id_to_session.get(str(hit["id"]))
            mapped.append({"id": str(hit["id"]), "session": sid, "score": hit.get("score")})
        return {
            "memories_given": len(task["memories"]),
            "memories_stored": stored,
            "not_stored": {},
            "add_s": add_s,
            "index_s": 0.0,
            "index": {},
            "search_s": search_s,
            "hits": mapped,
        }


def _close_mem0(m: Any) -> None:
    client = getattr(getattr(m, "vector_store", None), "client", None)
    if client is not None and hasattr(client, "close"):
        client.close()
    db = getattr(m, "db", None)
    if db is not None and hasattr(db, "close"):
        db.close()


ADAPTERS = {"atmem": AtMemAdapter, "mem0": Mem0Adapter}


def done_ids(path: Path) -> set[str]:
    out: set[str] = set()
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if not row.get("error"):
                    out.add(row["question_id"])
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", required=True, choices=sorted(ADAPTERS))
    p.add_argument("--config", default="{}")
    p.add_argument("--tasks")
    p.add_argument("--out")
    p.add_argument("--work", required=True)
    p.add_argument("--probe", action="store_true")
    args = p.parse_args()
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    config = json.loads(args.config)

    if args.probe:
        try:
            adapter = ADAPTERS[args.adapter](config)
            info = adapter.describe()
            adapter.probe(work)
            print(json.dumps({"ok": True, "describe": info, "python": sys.version}))
        except Exception as exc:  # noqa: BLE001 - report, do not crash
            print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}",
                              "trace": traceback.format_exc()[-1500:], "python": sys.version}))
        return

    adapter = ADAPTERS[args.adapter](config)
    out = Path(args.out)
    done = done_ids(out)
    with open(args.tasks, encoding="utf-8") as f:
        tasks = [json.loads(line) for line in f if line.strip()]
    for task in tasks:
        if task["question_id"] in done:
            continue
        qdir = work / task["question_id"]
        shutil.rmtree(qdir, ignore_errors=True)
        qdir.mkdir(parents=True)
        row: dict[str, Any] = {"question_id": task["question_id"],
                               "question_type": task["question_type"]}
        start = time.perf_counter()
        try:
            row.update(adapter.run(task, qdir))
        except Exception as exc:  # noqa: BLE001 - record and keep going
            row["error"] = f"{type(exc).__name__}: {exc}"
            row["trace"] = traceback.format_exc()[-2000:]
        row["wall_s"] = time.perf_counter() - start
        shutil.rmtree(qdir, ignore_errors=True)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        r = row.get("hits")
        print(f"{task['question_id']} {'ERROR ' + row['error'] if 'error' in row else 'ok'} "
              f"hits={len(r) if r is not None else '-'} wall={row['wall_s']:.1f}s", flush=True)


if __name__ == "__main__":
    main()
