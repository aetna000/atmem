# Session-history retrieval: cocomem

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
- **cocomem**: cocomem 0.1.5 (cocoindex 1.4.0). Search: `cocomem search <query> --all -n <limit> --json`.
  - Command: `python -m benchmarks.session_history.run --bench-dir /Volumes/MEM0/tmp/sessbench --systems cocomem --cocomem-venv /Volumes/MEM0/tmp/sessbench/cocomem-venv --jobs 4 --run-name v1s-full`

## Results

| System | Query | n | R_any@1 | R_any@3 | R_any@5 | R_any@10 | R_all@5 | R_all@10 | MRR@10 | R_any@5 95% CI | No hits | Search p50 | Search p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cocomem | question | 470 | 84.9 | 92.1 | 94.3 | 96.8 | 81.5 | 87.4 | 0.891 | 92.1–96.4 | 0 | 1.89 s | 2.34 s |
| cocomem | keywords | 470 | 88.1 | 94.7 | 96.0 | 98.1 | 79.6 | 86.0 | 0.917 | 94.0–97.7 | 0 | 1.82 s | 2.34 s |

Recall and the interval are percentages of questions. The interval is a percentile bootstrap of the mean (2,000 resamples, fixed seed).

## Indexing

| System | Questions | Index time p50 | Index time p95 | Index time total | Index size mean | Index size total |
|---|---|---|---|---|---|---|
| cocomem | 500 | 7.97 s | 9.41 s | 67.5 min | 4.5 MiB | 2250.4 MiB |

Index time is a build from nothing of one question's history (about 50 sessions, about 500 turns), wall clock, including any daemon or process start. Size is the index directory on disk after the build.

## By question type (R_any@5)

| Type | n | cocomem / question | cocomem / keywords |
|---|---|---|---|
| knowledge-update | 72 | 100.0 | 100.0 |
| multi-session | 121 | 94.2 | 96.7 |
| single-session-assistant | 56 | 100.0 | 100.0 |
| single-session-preference | 30 | 66.7 | 76.7 |
| single-session-user | 64 | 100.0 | 98.4 |
| temporal-reasoning | 127 | 92.1 | 94.5 |

## Serial latency sample

A fixed random sample of 50 questions (seed 20261219), run one at a time
(`--jobs 1 --sample 50 --run-name v1s-latency`), so no other question competes for the
machine. Use the 470-question table above for recall; this sample is for timing.

| System | Query | n | R_any@1 | R_any@3 | R_any@5 | R_any@10 | R_all@5 | R_all@10 | MRR@10 | R_any@5 95% CI | No hits | Search p50 | Search p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cocomem | question | 47 | 93.6 | 97.9 | 100.0 | 100.0 | 78.7 | 93.6 | 0.959 | 100.0–100.0 | 0 | 1.33 s | 1.45 s |
| cocomem | keywords | 47 | 91.5 | 97.9 | 97.9 | 97.9 | 80.9 | 93.6 | 0.943 | 93.6–100.0 | 0 | 1.28 s | 1.43 s |

| System | Questions | Index time p50 | Index time p95 | Index time total | Index size mean | Index size total |
|---|---|---|---|---|---|---|
| cocomem | 50 | 5.84 s | 6.18 s | 4.8 min | 4.6 MiB | 227.9 MiB |

Starting the cocomem CLI and printing its help takes about 0.8 s on this machine
(`cocomem --help`, three runs: 0.89, 0.81, 0.79 s), so most of the 1.3 s per search is
process start-up, not the FTS query.

## Checks on the raw results

- All 500 indexes built, and each held exactly as many sessions as the question's history.
- No search returned an error, and no search returned zero hits.
- cocomem found no event with all the words, and widened to any word, on 498 of 500
  question-text searches and 441 of 500 keyword searches.

Raw results: `/Volumes/MEM0/tmp/sessbench/results/v1s-full/cocomem.jsonl` and
`v1s-latency/cocomem.jsonl` (not committed: they quote dataset questions).
