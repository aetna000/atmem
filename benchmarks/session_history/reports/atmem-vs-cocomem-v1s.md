# Session-history retrieval: atmem vs cocomem

## What this measures

Each LongMemEval V1-S question comes with its own history of about 50 chat sessions. That history is written as Claude Code session files in a fake home, one per question. Each system indexes that home and is asked the question. A question counts as found at k when one of its evidence sessions (LongMemEval's `answer_session_ids`) is among the first k distinct sessions in the system's hits. This is retrieval of the evidence session, not answer accuracy: no model reads the hits and nothing is graded.

- **recall_any@k**: at least one evidence session in the top k sessions.
- **recall_all@k**: every evidence session in the top k (multi-session questions need several).
- **MRR@10**: mean of 1 / rank of the first evidence session (0 if not in the top 10).
- **question**: the question text as the query. **keywords**: the question reduced to content words by a fixed rule (`keywords.py`): lower case, clitics and stop words removed, plus the words that point at the past (remember, mentioned, previous, ...).
- Hits are turns; a session takes the rank of its best hit. Latency is the wall time of one search call, process start included for CLI calls.
- Questions scored: those whose index built. The 30 abstention questions (`_abs`) are left out, as in LongMemEval's own retrieval evaluation: their evidence sessions hold related but insufficient information.

## Setup

- Dataset: `xiaowu0162/longmemeval-cleaned` revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, file `longmemeval_s_cleaned.json`, sha256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`.
- Selection: {"all": true}; hits asked per search: 100; questions run at once: 4.
- Machine: Apple M2, 8 CPUs, 16 GiB RAM, macOS 26.5.2, Python 3.12.13.
- **atmem**: the 2.9 session-history code (branch `release/2.9`, commit `468485b`; its package version still reads 2.8.0 until the release bump). Search: `atmem history search '{query}' --host claude --limit '{limit}' --json`.
  - setup commands: `['atmem history enable claude --json']`
  - sync command: `atmem history sync --host claude --full`
  - Command: `python -m benchmarks.session_history.run --bench-dir /Volumes/MEM0/tmp/sessbench --systems atmem --atmem-command /Volumes/MEM0/tmp/venv-29int/bin/atmem --atmem-setup '["history enable claude --json"]' --jobs 4 --run-name v1s-full`
- **cocomem**: cocomem 0.1.5 (cocoindex 1.4.0). Search: `cocomem search <query> --all -n <limit> --json`.
  - Command: `python -m benchmarks.session_history.run --bench-dir /Volumes/MEM0/tmp/sessbench --systems cocomem --cocomem-venv /Volumes/MEM0/tmp/sessbench/cocomem-venv --jobs 4 --run-name v1s-full`

## Results

| System | Query | n | R_any@1 | R_any@3 | R_any@5 | R_any@10 | R_all@5 | R_all@10 | MRR@10 | R_any@5 95% CI | No hits | Search p50 | Search p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| atmem | question | 470 | 88.3 | 94.3 | 96.0 | 97.7 | 83.4 | 90.0 | 0.916 | 94.0–97.7 | 0 | 850 ms | 1.03 s |
| atmem | keywords | 470 | 90.4 | 95.7 | 96.8 | 98.1 | 86.8 | 92.1 | 0.932 | 95.1–98.3 | 0 | 792 ms | 967 ms |
| cocomem | question | 470 | 84.9 | 92.1 | 94.3 | 96.8 | 81.5 | 87.4 | 0.891 | 92.1–96.4 | 0 | 1.89 s | 2.34 s |
| cocomem | keywords | 470 | 88.1 | 94.7 | 96.0 | 98.1 | 79.6 | 86.0 | 0.917 | 94.0–97.7 | 0 | 1.82 s | 2.34 s |

Recall and the interval are percentages of questions. The interval is a percentile bootstrap of the mean (2,000 resamples, fixed seed).

## Indexing

| System | Questions | Index time p50 | Index time p95 | Index time total | Index size mean | Index size total |
|---|---|---|---|---|---|---|
| atmem | 500 | 1.63 s | 2.42 s | 14.8 min | 1.7 MiB | 856.3 MiB |
| cocomem | 500 | 7.97 s | 9.41 s | 67.5 min | 4.5 MiB | 2250.4 MiB |

Index time is a build from nothing of one question's history (about 50 sessions, about 500 turns), wall clock, including any daemon or process start. Size is the index directory on disk after the build.

## By question type (R_any@5)

| Type | n | atmem / question | atmem / keywords | cocomem / question | cocomem / keywords |
|---|---|---|---|---|---|
| knowledge-update | 72 | 100.0 | 100.0 | 100.0 | 100.0 |
| multi-session | 121 | 96.7 | 98.3 | 94.2 | 96.7 |
| single-session-assistant | 56 | 100.0 | 100.0 | 100.0 | 100.0 |
| single-session-preference | 30 | 70.0 | 83.3 | 66.7 | 76.7 |
| single-session-user | 64 | 100.0 | 96.9 | 100.0 | 98.4 |
| temporal-reasoning | 127 | 95.3 | 95.3 | 92.1 | 94.5 |

## Head to head: atmem vs cocomem (R_any@5, same questions)

| Query | Both | Only atmem | Only cocomem | Neither |
|---|---|---|---|---|
| keywords | 447 | 8 | 4 | 11 |
| question | 440 | 11 | 3 | 16 |

