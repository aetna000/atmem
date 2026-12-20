# Recall parity: AtMem vs Mem0 OSS at the memory API

LongMemEval V1-S (`xiaowu0162/longmemeval-cleaned` @ `98d7416c24c7`, `longmemeval_s_cleaned.json`, sha256 `d6f21ea9d60a0d56…`). Selection: 10 per question type, seed 20261220; 60 questions scored by every system below. Granularity: one memory per user turn (the user's text, `metadata={"session_id": ...}`); `search(question, limit=10)`; each session ranks by its best hit. No model reads anything; no paid API.

## Results

| system | r_any@1 | r_any@3 | r_any@5 | r_any@10 | r_all@5 | r_all@10 | MRR@10 | no-hit | add / question | search p50 | search p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| atmem-2.7.0 | 78.3 | 90.0 | 91.7 | 91.7 | 81.7 | 85.0 | 0.837 | 0.0 | 7.0 s | 109 ms | 576 ms |
| atmem-2.8.0 | 75.0 | 81.7 | 83.3 | 85.0 | 80.0 | 81.7 | 0.790 | 1.7 | 7.5 s | 966 ms | 1.9 s |
| atmem-2.9-hashing (before fixes, 5f742e8) | 75.0 | 81.7 | 83.3 | 85.0 | 80.0 | 81.7 | 0.790 | 1.7 | 5.5 s | 710 ms | 1.4 s |
| atmem-2.9-ollama (before fixes, 5f742e8) | 85.0 | 91.7 | 95.0 | 95.0 | 91.7 | 95.0 | 0.891 | 0.0 | 24.3 s | 1.9 s | 4.6 s |
| atmem-2.9-ollama (ffebb4f, fused order) | 80.0 | 90.0 | 90.0 | 93.3 | 85.0 | 88.3 | 0.849 | 0.0 | 20.3 s | 2.0 s | 3.4 s |
| atmem-2.9-hashing (search fix) | 78.3 | 90.0 | 90.0 | 91.7 | 83.3 | 85.0 | 0.838 | 0.0 | 6.7 s | 785 ms | 1.4 s |
| atmem-2.9-ollama (final search) | 85.0 | 91.7 | 95.0 | 95.0 | 91.7 | 95.0 | 0.891 | 0.0 | 32.7 s | 3.2 s | 4.8 s |
| atmem-2.9-ollama-native (final recall) | 81.7 | 91.7 | 95.0 | 96.7 | 95.0 | 96.7 | 0.877 | 0.0 | 31.0 s | 2.4 s | 3.9 s |
| atmem-2.9-hashing-native (final recall) | 78.3 | 90.0 | 90.0 | 90.0 | 83.3 | 83.3 | 0.836 | 0.0 | 7.7 s | 734 ms | 1.9 s |
| mem0-ollama | 78.3 | 93.3 | 93.3 | 95.0 | 81.7 | 85.0 | 0.853 | 0.0 | 55.0 s | 114 ms | 1.4 s |
| mem0-ollama-hybrid | 83.3 | 90.0 | 93.3 | 96.7 | 90.0 | 95.0 | 0.879 | 0.0 | 119.3 s | 501 ms | 2.5 s |

Recall columns are percentages of questions. 95% bootstrap intervals for r_any@5: atmem-2.7.0 [83.3, 98.3]; atmem-2.8.0 [73.3, 91.7]; atmem-2.9-hashing (before fixes, 5f742e8) [73.3, 91.7]; atmem-2.9-ollama (before fixes, 5f742e8) [88.3, 100.0]; atmem-2.9-ollama (ffebb4f, fused order) [81.7, 96.7]; atmem-2.9-hashing (search fix) [81.7, 96.7]; atmem-2.9-ollama (final search) [88.3, 100.0]; atmem-2.9-ollama-native (final recall) [90.0, 100.0]; atmem-2.9-hashing-native (final recall) [81.7, 96.7]; mem0-ollama [86.7, 98.3]; mem0-ollama-hybrid [86.7, 98.3].

- **mem0-default**: not run. It cannot start without a paid key: `OpenAIError: Missing credentials. Please pass an `api_key`, `workload_identity`, `admin_api_key`, or set the `OPENAI_API_KEY` or `OPENAI_ADMIN_KEY` environment variable.`

Memories stored (of given): atmem-2.7.0 14718/14815 (not stored: duplicate 95, not_stored 2); atmem-2.8.0 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-hashing (before fixes, 5f742e8) 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-ollama (before fixes, 5f742e8) 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-ollama (ffebb4f, fused order) 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-hashing (search fix) 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-ollama (final search) 14722/14815 (not stored: exact_duplicate 91, screening_refused 2); atmem-2.9-ollama-native (final recall) 14718/14815 (not stored: exact_duplicate 95, screening_refused 2); atmem-2.9-hashing-native (final recall) 14718/14815 (not stored: exact_duplicate 95, screening_refused 2); mem0-ollama 14815/14815; mem0-ollama-hybrid 14815/14815.

## Head to head against mem0-ollama

Per question: a win is a higher score than the baseline on the same question.

| system | r_any@5 W/T/L | r_any@10 W/T/L | MRR@10 W/T/L |
|---|---|---|---|
| atmem-2.7.0 | 1/57/2 | 1/56/3 | 7/44/9 |
| atmem-2.8.0 | 0/54/6 | 0/54/6 | 5/44/11 |
| atmem-2.9-hashing (before fixes, 5f742e8) | 0/54/6 | 0/54/6 | 5/44/11 |
| atmem-2.9-ollama (before fixes, 5f742e8) | 1/59/0 | 1/58/1 | 8/48/4 |
| atmem-2.9-ollama (ffebb4f, fused order) | 0/58/2 | 1/57/2 | 7/47/6 |
| atmem-2.9-hashing (search fix) | 0/58/2 | 1/56/3 | 7/46/7 |
| atmem-2.9-ollama (final search) | 1/59/0 | 1/58/1 | 8/48/4 |
| atmem-2.9-ollama-native (final recall) | 1/59/0 | 2/57/1 | 9/45/6 |
| atmem-2.9-hashing-native (final recall) | 1/56/3 | 1/55/4 | 7/46/7 |
| mem0-ollama-hybrid | 1/58/1 | 2/57/1 | 8/49/3 |

## By question type (r_any@5 / r_any@10)

| type | n | atmem-2.7.0 | atmem-2.8.0 | atmem-2.9-hashing (before fixes, 5f742e8) | atmem-2.9-ollama (before fixes, 5f742e8) | atmem-2.9-ollama (ffebb4f, fused order) | atmem-2.9-hashing (search fix) | atmem-2.9-ollama (final search) | atmem-2.9-ollama-native (final recall) | atmem-2.9-hashing-native (final recall) | mem0-ollama | mem0-ollama-hybrid |
|---|---:|---|---|---|---|---|---|---|---|---|---|---|
| knowledge-update | 10 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| multi-session | 10 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| single-session-assistant | 10 | 80.0 / 80.0 | 60.0 / 70.0 | 60.0 / 70.0 | 90.0 / 90.0 | 80.0 / 80.0 | 80.0 / 80.0 | 90.0 / 90.0 | 80.0 / 90.0 | 80.0 / 80.0 | 80.0 / 80.0 | 90.0 / 90.0 |
| single-session-preference | 10 | 80.0 / 80.0 | 50.0 / 50.0 | 50.0 / 50.0 | 90.0 / 90.0 | 70.0 / 90.0 | 70.0 / 80.0 | 90.0 / 90.0 | 100.0 / 100.0 | 70.0 / 70.0 | 90.0 / 90.0 | 80.0 / 100.0 |
| single-session-user | 10 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| temporal-reasoning | 10 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 90.0 | 90.0 / 100.0 | 90.0 / 90.0 |

## Setup

- **atmem-2.7.0**: pip install atmem==2.7.0; remember(force=True)/recall (2.7 has no Mem0-style add/search). Package: package atmem, version 2.7.0. Interpreter `<work>/atmem270-venv/bin/python`. Config `{"api": "native", "force": true, "embedder": "default"}`. Wall time of the last invocation 4.0 min with 2 workers.
- **atmem-2.8.0**: pip install atmem==2.8.0; add(infer=False)/search, default install. Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem280/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "default"}`. Wall time of the last invocation 4.8 min with 2 workers.
- **atmem-2.9-hashing (before fixes, 5f742e8)**: 2.9 working tree with ATMEM_EMBEDDER=hashing: what 2.9 falls back to with no Ollama and no built-in model (the 2.8-era hashing default). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "default"}`. Worktree release/2.9 @ 5f742e835c (26 uncommitted files). Wall time of the last invocation 3.6 min with 2 workers.
- **atmem-2.9-ollama (before fixes, 5f742e8)**: 2.9 working tree + Ollama nomic-embed-text epoch (the `atmem semantic setup` build). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ 5f742e835c (15 uncommitted files). Wall time of the last invocation 14.6 min with 2 workers.
- **atmem-2.9-ollama (ffebb4f, fused order)**: 2.9 working tree + Ollama nomic-embed-text epoch (the `atmem semantic setup` build). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ ffebb4f9e0 (26 uncommitted files). Wall time of the last invocation 12.3 min with 2 workers.
- **atmem-2.9-hashing (search fix)**: 2.9 working tree with ATMEM_EMBEDDER=hashing: what 2.9 falls back to with no Ollama and no built-in model (the 2.8-era hashing default). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "default"}`. Worktree release/2.9 @ 5f742e835c (27 uncommitted files). Wall time of the last invocation 4.2 min with 2 workers.
- **atmem-2.9-ollama (final search)**: 2.9 working tree + Ollama nomic-embed-text epoch (the `atmem semantic setup` build). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ ffebb4f9e0 (27 uncommitted files). Wall time of the last invocation 19.9 min with 2 workers.
- **atmem-2.9-ollama-native (final recall)**: 2.9 working tree + Ollama nomic-embed-text, remember(force=True)/recall (what AtMem's MCP tools use). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "native", "force": true, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ 0993e0421d (26 uncommitted files). Wall time of the last invocation 18.1 min with 2 workers.
- **atmem-2.9-hashing-native (final recall)**: 2.9 working tree, hashing only, remember(force=True)/recall. Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "native", "force": true, "embedder": "default"}`. Worktree release/2.9 @ 0993e0421d (26 uncommitted files). Wall time of the last invocation 4.8 min with 2 workers.
- **mem0-ollama**: pip install mem0ai ollama; add(infer=False)/search; Ollama nomic-embed-text, local Qdrant (no spaCy/fastembed, so semantic search only). Package: package mem0ai, version 2.2.1, qdrant-client 1.20.1, ollama 0.6.5. Interpreter `<work>/recall_parity/venvs/mem0/bin/python`. Config `{"mode": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434", "dims": 768}`. Wall time of the last invocation 28.2 min with 2 workers.
- **mem0-ollama-hybrid**: pip install 'mem0ai[nlp]' ollama fastembed + en_core_web_sm; same, with Mem0's BM25 keyword and entity signals switched on. Package: package mem0ai, version 2.2.1, qdrant-client 1.20.1, spacy 3.8.21, en_core_web_sm 3.8.0, fastembed 0.10.0, ollama 0.6.5. Interpreter `<work>/recall_parity/venvs/mem0hy/bin/python`. Config `{"mode": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434", "dims": 768}`. Wall time of the last invocation 31.5 min with 4 workers.
- **mem0-default**: pip install mem0ai; Memory() with its out-of-the-box config, no API key set. Package: . Interpreter `<work>/recall_parity/venvs/mem0/bin/python`. Config `{"mode": "default"}`.
- Machine: Apple M2, 8 cores, 16 GiB, macOS 26.5.2; Ollama 0.40.2, nomic-embed-text digest `0a109f422b47`.
- Command (last system started): `python -m benchmarks.recall_parity.run --bench-dir <work>/recall_parity/bench --per-type 10 --jobs 2 --systems atmem-2.7.0,atmem-2.8.0,atmem-2.9,mem0-default`

## What this does and does not measure

- Memory-level retrieval of LongMemEval's evidence sessions: whether a memory from an evidence session is among the 10 returned. It is not answer accuracy; no model reads the hits. The 30 abstention questions are left out, as in LongMemEval.
- Every system stores the same strings: each user turn verbatim. Assistant turns are not stored (AtMem's Mem0-style `add` only admits user-authored text), so evidence that lives only in an assistant reply is reachable only through its session's user turns. AtMem 2.7.0 has no Mem0-style `add`; it gets `remember(text, force=True)`, which keeps the text as a note when its rules extract nothing, else the extracted facts.
- Each system uses its own default search threshold (0.1 in both AtMem and Mem0) and its own scoring. AtMem 2.9 adds the nomic `search_query:`/`search_document:` prefixes; Mem0's Ollama embedder sends raw text. Ollama truncates input past the model context.
- `add / question` is wall time to add every memory of one question (about 250) plus, for AtMem with Ollama, the semantic index build; embedding time dominates it. Several workers shared one Ollama, so per-question times are not single-user latencies.
- The 2.9 rows come from an editable install of a working tree that was still changing.
