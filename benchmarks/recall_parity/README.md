# Recall parity: AtMem vs Mem0 OSS at the memory API

A free, model-free check of what a user gets from each system's memory API:
store a conversation history as memories, ask one question, and see whether a memory
from the right session comes back. No LLM is called and no paid API is used; the only
model is a local Ollama `nomic-embed-text`, used by the systems that are set up for it.

## Systems

Each runs in its own virtualenv, through `worker.py` in a subprocess.

| name | install | API used |
|---|---|---|
| `atmem-2.7.0` | `pip install atmem==2.7.0` | `remember(text, session_id=..., force=True)` / `recall` (2.7 has no Mem0-style API) |
| `atmem-2.8.0` | `pip install atmem==2.8.0` | `add(text, user_id, metadata, infer=False)` / `search(q, user_id, limit=10)` |
| `atmem-2.9` | editable install of this working tree | same as 2.8.0 |
| `atmem-2.9-ollama` | same, plus an Ollama `nomic-embed-text` epoch | same; the epoch is built with the library call behind `atmem semantic setup DB --subject U --provider ollama --model nomic-embed-text` |
| `mem0-ollama` | `pip install mem0ai ollama` | `add(text, user_id, metadata, infer=False)` / `search(q, top_k=10, filters={"user_id": ...})`; Ollama `nomic-embed-text` (768-d), local Qdrant |
| `mem0-ollama-hybrid` | `pip install "mem0ai[nlp]" ollama fastembed` + `en_core_web_sm` | same, with Mem0's BM25 keyword and entity signals on (they need spaCy and fastembed) |
| `mem0-default` | `pip install mem0ai` | `Memory()` out of the box: needs an OpenAI key (LLM and embedder), so it is probed and recorded as unavailable |

Mem0 is given an Ollama "LLM" entry only so that constructing `Memory` needs no OpenAI
key; with `infer=False` it is never called.

## Data and method

LongMemEval V1-S cleaned (`xiaowu0162/longmemeval-cleaned` @ `98d7416c…`,
`longmemeval_s_cleaned.json`, sha256 `d6f21ea9…`), loaded and verified with
`benchmarks/session_history/common.py`. Per question:

1. A fresh store (new database / Qdrant folder, deleted afterwards).
2. Every **user turn** of the question's 38 to 62 history sessions is added as one memory
   (about 250 per question), its text verbatim, with `metadata={"session_id": ...}`.
   Assistant turns are not stored: AtMem's Mem0-style `add` admits only user-authored
   text, so storing them would give the systems different inputs. The same strings go to
   every system.
3. One warm-up search, then one timed `search(question, limit=10)`.
4. Hits map back to sessions (metadata, else the id returned by `add`); each session
   ranks by its best hit; `benchmarks/session_history/metrics.py` scores
   recall_any@1/3/5/10, recall_all@5/10 and MRR@10 against `answer_session_ids`.

The 30 abstention (`_abs`) questions are skipped, as in LongMemEval. `--per-type N` takes
N questions per question type with seed 20261220; `--all` takes all 470.

## Running

```sh
unset NODE_OPTIONS
B=/Volumes/MEM0/tmp/recall_parity/bench        # bench dir; data/longmemeval_s_cleaned.json inside
python -m benchmarks.recall_parity.run --bench-dir $B --per-type 10 --jobs 2 \
    --systems atmem-2.7.0,atmem-2.8.0,atmem-2.9,atmem-2.9-ollama,mem0-ollama,mem0-ollama-hybrid,mem0-default
python -m benchmarks.recall_parity.report --bench-dir $B --run-name per-type-10
```

Each system's interpreter defaults to a venv under `/Volumes/MEM0/tmp` (see `SYSTEMS` in
`run.py`); `--python atmem-2.9=/path/to/venv/bin/python` points a system at another venv,
for example after reinstalling the working tree. Results go to
`$B/results/<run>/<system>/part-*.jsonl` (one line per question) and a rerun skips
questions already done. `report.py` writes `report.md` and `report.json` next to them and
compares only questions every listed system finished.

## Caveats

- This is memory-level retrieval of the evidence session, not answer accuracy.
- Each system keeps its own default score threshold and ranking. AtMem adds nomic's
  `search_query:`/`search_document:` prefixes; Mem0's Ollama embedder does not.
- Timings come from workers sharing one Ollama on one machine.
