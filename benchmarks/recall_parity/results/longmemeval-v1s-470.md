# Recall parity: AtMem vs Mem0 OSS at the memory API

LongMemEval V1-S (`xiaowu0162/longmemeval-cleaned` @ `98d7416c24c7`, `longmemeval_s_cleaned.json`, sha256 `d6f21ea9d60a0d56…`). Selection: all non-abstention questions; 465 questions scored by every system below. Granularity: one memory per user turn (the user's text, `metadata={"session_id": ...}`); `search(question, limit=10)`; each session ranks by its best hit. No model reads anything; no paid API.

## Results

| system | r_any@1 | r_any@3 | r_any@5 | r_any@10 | r_all@5 | r_all@10 | MRR@10 | no-hit | add / question | search p50 | search p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| atmem-2.8.0 | 82.2 | 91.6 | 93.3 | 95.7 | 82.8 | 85.8 | 0.873 | 0.2 | 7.4 s | 857 ms | 3.2 s |
| atmem-2.9-hashing | 87.1 | 94.0 | 95.5 | 96.8 | 83.7 | 86.5 | 0.909 | 0.0 | 9.1 s | 1.5 s | 2.8 s |
| atmem-2.9-ollama | 90.5 | 95.3 | 97.4 | 98.1 | 89.9 | 92.9 | 0.934 | 0.0 | 19.6 s | 990 ms | 3.2 s |
| atmem-2.9-ollama-native | 90.3 | 95.3 | 97.4 | 98.3 | 90.3 | 92.3 | 0.933 | 0.0 | 13.8 s | 300 ms | 1.1 s |
| mem0-ollama | 86.7 | 95.3 | 96.6 | 97.4 | 84.1 | 86.0 | 0.911 | 0.0 | 59.5 s | 101 ms | 1.4 s |

Recall columns are percentages of questions. 95% bootstrap intervals for r_any@5: atmem-2.8.0 [91.0, 95.5]; atmem-2.9-hashing [93.5, 97.2]; atmem-2.9-ollama [95.9, 98.7]; atmem-2.9-ollama-native [95.9, 98.7]; mem0-ollama [94.8, 98.3].

Memories stored (of given): atmem-2.8.0 113004/113665 (not stored: exact_duplicate 629, screening_refused 32); atmem-2.9-hashing 113004/113665 (not stored: exact_duplicate 629, screening_refused 32); atmem-2.9-ollama 113004/113665 (not stored: exact_duplicate 629, screening_refused 32); atmem-2.9-ollama-native 112970/113665 (not stored: exact_duplicate 663, screening_refused 32); mem0-ollama 113665/113665.

## Head to head against mem0-ollama

Per question: a win is a higher score than the baseline on the same question.

| system | r_any@5 W/T/L | r_any@10 W/T/L | MRR@10 W/T/L |
|---|---|---|---|
| atmem-2.8.0 | 5/440/20 | 6/445/14 | 40/359/66 |
| atmem-2.9-hashing | 9/442/14 | 8/446/11 | 43/383/39 |
| atmem-2.9-ollama | 7/455/3 | 7/454/4 | 44/398/23 |
| atmem-2.9-ollama-native | 7/455/3 | 8/453/4 | 46/394/25 |

## By question type (r_any@5 / r_any@10)

| type | n | atmem-2.8.0 | atmem-2.9-hashing | atmem-2.9-ollama | atmem-2.9-ollama-native | mem0-ollama |
|---|---:|---|---|---|---|---|
| knowledge-update | 70 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| multi-session | 119 | 97.5 / 99.2 | 98.3 / 99.2 | 100.0 / 100.0 | 100.0 / 100.0 | 99.2 / 100.0 |
| single-session-assistant | 56 | 89.3 / 92.9 | 94.6 / 94.6 | 94.6 / 96.4 | 92.9 / 96.4 | 94.6 / 94.6 |
| single-session-preference | 30 | 66.7 / 76.7 | 70.0 / 83.3 | 90.0 / 93.3 | 93.3 / 96.7 | 90.0 / 93.3 |
| single-session-user | 63 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 | 98.4 / 98.4 |
| temporal-reasoning | 127 | 90.6 / 93.7 | 94.5 / 95.3 | 95.3 / 96.1 | 95.3 / 96.1 | 93.7 / 95.3 |

## Setup

- **atmem-2.8.0**: pip install atmem==2.8.0; add(infer=False)/search, default install. Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem280/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "default"}`. Wall time of the last invocation 0.3 min with 1 workers.
- **atmem-2.9-hashing**: 2.9 working tree with ATMEM_EMBEDDER=hashing: what 2.9 falls back to with no Ollama and no built-in model (the 2.8-era hashing default). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "default"}`. Worktree release/2.9 @ ffebb4f9e0 (26 uncommitted files). Wall time of the last invocation 94.2 min with 1 workers.
- **atmem-2.9-ollama**: 2.9 working tree + Ollama nomic-embed-text epoch (the `atmem semantic setup` build). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "mem0", "infer": false, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ 1d17903d04 (26 uncommitted files). Wall time of the last invocation 87.9 min with 2 workers.
- **atmem-2.9-ollama-native**: 2.9 working tree + Ollama nomic-embed-text, remember(force=True)/recall (what AtMem's MCP tools use). Package: package atmem, version 2.8.0. Interpreter `<work>/recall_parity/venvs/atmem29/bin/python`. Config `{"api": "native", "force": true, "embedder": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434"}`. Worktree release/2.9 @ 6e1949ca7a (5 uncommitted files). Wall time of the last invocation 58.3 min with 2 workers.
- **mem0-ollama**: pip install mem0ai ollama; add(infer=False)/search; Ollama nomic-embed-text, local Qdrant (no spaCy/fastembed, so semantic search only). Package: package mem0ai, version 2.2.1, qdrant-client 1.20.1, ollama 0.6.5. Interpreter `<work>/recall_parity/venvs/mem0/bin/python`. Config `{"mode": "ollama", "model": "nomic-embed-text", "endpoint": "http://127.0.0.1:11434", "dims": 768}`. Wall time of the last invocation 236.1 min with 2 workers.
- Machine: Apple M2, 8 cores, 16 GiB, macOS 26.5.2; Ollama 0.40.2, nomic-embed-text digest `0a109f422b47`.
- Command (last system started): `python -m benchmarks.recall_parity.run --bench-dir <work>/recall_parity/bench --all --jobs 1 --systems atmem-2.8.0`

## What this does and does not measure

- Memory-level retrieval of LongMemEval's evidence sessions: whether a memory from an evidence session is among the 10 returned. It is not answer accuracy; no model reads the hits. The 30 abstention questions are left out, as in LongMemEval.
- Every system stores the same strings: each user turn verbatim. Assistant turns are not stored (AtMem's Mem0-style `add` only admits user-authored text), so evidence that lives only in an assistant reply is reachable only through its session's user turns. AtMem 2.7.0 has no Mem0-style `add`; it gets `remember(text, force=True)`, which keeps the text as a note when its rules extract nothing, else the extracted facts.
- Each system uses its own default search threshold (0.1 in both AtMem and Mem0) and its own scoring. AtMem 2.9 adds the nomic `search_query:`/`search_document:` prefixes; Mem0's Ollama embedder sends raw text. Ollama truncates input past the model context.
- `add / question` is wall time to add every memory of one question (about 250) plus, for AtMem with Ollama, the semantic index build; embedding time dominates it. Several workers shared one Ollama, so per-question times are not single-user latencies.
- The 2.9 rows come from an editable install of a working tree that was still changing.

## Notes for this run

- 465 of 470 questions are scored. On the other 5 (c8c3f81d, c2ac3c61, ef66a6e5, 4d6b87c8,
  7e974930) atmem-2.8.0 and atmem-2.9-hashing (ffebb4f) raised `ValueError: embedding vector
  has zero magnitude` at `Memory.close()`: a stored memory with no word characters ("?", "...",
  an emoji) hashed to an all-zero vector. Fixed in 164089f. Counting those 5 as misses lowers
  those two rows by about 1 point (r_any@5 92.3 and 94.5 on 470).
- The 2.9 runs are editable installs of a moving tree; each worker loads the code once when it
  starts. atmem-2.9-hashing ran ffebb4f + uncommitted changes; atmem-2.9-ollama ran 1d17903 +
  uncommitted changes; atmem-2.9-ollama-native started after 6e1949c (which includes 164089f
  and 2bca1cf "search ~20x faster"), hence its lower search latency.
- mem0-ollama and the AtMem Ollama runs shared one Ollama for most of the run, so add times
  are throughput under contention, not single-user latency.
