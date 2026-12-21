# Session-history retrieval: AtMem 2.9 vs cocomem

A free, model-free comparison of how well two systems find the right past session when
an agent searches its own Claude Code history:

- **AtMem 2.9 session history** (`atmem history sync`, `atmem history search --json`,
  or `Memory.history.search`), and
- **cocomem** ([github.com/cocoindex-io/cocomem](https://github.com/cocoindex-io/cocomem),
  Apache-2.0), which indexes Claude Code and Codex session logs with SQLite FTS5.

## What is measured

Each LongMemEval V1-S question carries its own history of 38 to 62 chat sessions. The
harness writes that history as Claude Code session files in a fake home, one home per
question, has each system index it, and asks the system the question. For every
question it records whether an **evidence session** (LongMemEval's `answer_session_ids`)
is among the first k distinct sessions returned:

- `recall_any@k` (k = 1, 3, 5, 10): at least one evidence session in the top k.
- `recall_all@k`: all evidence sessions in the top k.
- `mrr@10`: mean of 1 / rank of the first evidence session (0 past rank 10).
- Index build time (from nothing, wall clock), index size on disk, and wall time per
  search call.

This is retrieval of the evidence session. It is not answer accuracy: no model reads
the hits and nothing is graded. The 30 abstention questions (`_abs`) are left out of the
scores, as in LongMemEval's own retrieval evaluation.

Two query variants, the same strings for both systems:

- `question`: the question text, unchanged.
- `keywords`: the question reduced by a fixed rule (`keywords.py`): NFKC, lower case,
  English clitics dropped, split on non-alphanumerics, stop words and past-pointing words
  (remember, mentioned, previous, last, ...) removed, one-letter non-digits removed,
  duplicates removed, order kept. Example: "What degree did I graduate with?" becomes
  `degree graduate`.

Hits are turns. A session takes the rank of its best hit. Each search asks for 100 hits;
`report.py --max-hits N` re-scores any run as if each search had returned only its first
N hits, which gives a matched budget if one system caps its results (AtMem's plan caps
the MCP tool at 20).

## cocomem baseline (2026-12-19)

cocomem 0.1.5 (cocoindex 1.4.0) from PyPI, all 500 V1-S questions, 470 scored, Apple M2,
macOS 26.5.2. Full report: [`reports/cocomem-v1s-baseline.md`](reports/cocomem-v1s-baseline.md).

| Query | R_any@1 | R_any@3 | R_any@5 | R_any@10 | R_all@5 | R_all@10 | MRR@10 |
|---|---|---|---|---|---|---|---|
| question | 84.9 | 92.1 | 94.3 | 96.8 | 81.5 | 87.4 | 0.891 |
| keywords | 88.1 | 94.7 | 96.0 | 98.1 | 79.6 | 86.0 | 0.917 |

Index build per question: 8.0 s median with 4 questions at once (5.8 s run alone),
4.5 MiB on disk. Search: 1.3 s median run alone, of which about 0.8 s is CLI start-up.
Weakest type: single-session-preference (66.7 / 76.7 R_any@5). At a 20-hit budget
(`--max-hits 20`) R_any@1 to @5 are unchanged and R_any@10 drops by at most 0.4 points.

## Files

| File | Role |
|---|---|
| `common.py` | Dataset pin (revision, sha256), bench-directory layout, guard against real user folders |
| `convert.py` | LongMemEval question -> fake home with Claude Code session files + answer key |
| `keywords.py` | Deterministic keyword queries |
| `metrics.py` | recall_any/all/frac@k, MRR@10, bootstrap interval |
| `systems/base.py` | The `SessionSearchSystem` interface and the isolated environment |
| `systems/cocomem.py` | cocomem runner |
| `systems/atmem.py` | AtMem adapter (CLI or Python mode; every command is a template) |
| `run.py` | Convert, index, query, score; one JSON line per question; resumable |
| `report.py` | Markdown report |
| `reports/` | Committed reports (no raw results) |

Tests: `tests/benchmarking/test_session_history_bench.py` (converter shape, leaks,
keywords, metrics, AtMem adapter against a stub CLI and a stub `Memory`, report).

## Layout of the bench directory

Everything lives outside the repository, in one bench directory (`--bench-dir` or
`$ATMEM_SESSION_BENCH_DIR`). Never commit anything from it.

```
<bench>/data/longmemeval_s_cleaned.json          dataset (277 MB)
<bench>/w/<qid>/home/.claude/projects/-work/*.jsonl   the question's history (HOME, CLAUDE_CONFIG_DIR)
<bench>/w/<qid>/key.json                          answer key: which session uuids are evidence
<bench>/w/<qid>/idx/<system>/                     the system's index (deleted after scoring unless --keep-index)
<bench>/results/<run-name>/<system>.jsonl         one line per question: index stats, per-query hits and scores
<bench>/results/<run-name>/meta-<system>.json     dataset, versions, machine, command
<bench>/results/<run-name>/report.md              written by report.py
```

## The conversion

Follows cocomem's own LongMemEval harness (`bench/longmemeval/convert.py`, `common.py`),
re-implemented here with attribution:

- one `<uuid>.jsonl` per haystack session, uuid = uuid5 of `<qid>/<index>/<session id>`
  in cocomem's namespace, so session ids are identical in both harnesses;
- one `user` or `assistant` record per turn, `parentUuid` chain, `cwd` `/work`,
  timestamps at the session's `haystack_dates` value (UTC) plus one second per turn;
- the envelope fields current Claude Code writes on every message record (`version`,
  `gitBranch`, `entrypoint`, `userType`, `isSidechain`) and the core assistant `message`
  fields (`id`, `type`, `model`, `content`, `stop_reason`, `stop_sequence`, `usage`).
  The record structure was checked against real session files on the author's Mac by
  key name and value type only; no content was read or copied. The opt-in test
  `ATMEM_BENCH_PROBE_REAL_CLAUDE=1 pytest -k local` repeats that check on any machine.
- The dataset's session ids, `has_answer` flags and `answer_session_ids` never reach a
  session file; the answer key sits beside the fake home, not in it. `convert.check`
  verifies text, roles, file count and the absence of those fields.

## Isolation and telemetry

- Every system process gets a cleared environment: `HOME` and `CLAUDE_CONFIG_DIR` point
  at the question's fake home, `CODEX_HOME` and `XDG_*` inside it, `TMPDIR` beside it,
  and a minimal `PATH`. `common.assert_not_real_home` refuses any path in the real
  `~/.claude`, `~/.codex` or `~/.cocomem`.
- cocomem: `COCOMEM_DIR` per question with a `settings.yml` naming the fake home's
  `projects` folder as its only source. `COCOINDEX_DISABLE_USAGE_TRACKING=1` (CocoIndex's
  documented opt-out; cocomem sends nothing of its own). Searches run with
  `COCOMEM_NO_DAEMON=1`. The daemon is stopped after each build.
- AtMem: `ATMEM_HOME` per question. AtMem sends no telemetry.

## How to run

```bash
B=/Volumes/MEM0/tmp/sessbench            # any folder outside the repo
mkdir -p $B/data
curl -L -o $B/data/longmemeval_s_cleaned.json \
  https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/98d7416c24c778c2fee6e6f3006e7a073259d48f/longmemeval_s_cleaned.json
shasum -a 256 $B/data/longmemeval_s_cleaned.json   # d6f21ea9...a3c442

# cocomem in its own environment (Python 3.11+, macOS or Linux)
uv venv -p 3.12 $B/cocomem-venv && uv pip install -p $B/cocomem-venv/bin/python cocomem

# from the repository root
python -m benchmarks.session_history.run --bench-dir $B --systems cocomem \
  --cocomem-venv $B/cocomem-venv --jobs 4 --run-name v1s-full
python -m benchmarks.session_history.report --bench-dir $B --run-name v1s-full
```

Options: `--sample N --seed S` for a fixed random sample, `--ids a,b` for named
questions, `--variants question,keywords`, `--limit` hits per search (default 100),
`--keep-index`. A rerun with the same `--run-name` skips questions already done.

Latency under `--jobs 4` includes contention between the four workers. For clean
latency, run a sample serially: `--jobs 1 --sample 50 --run-name v1s-latency`.

### AtMem, once the 2.9 core branch lands

Install AtMem 2.9 into its own environment, then run the same command with
`--systems atmem` (or `--systems cocomem,atmem` in a new run name) into the same run
directory as the cocomem results:

```bash
python -m benchmarks.session_history.run --bench-dir $B --systems atmem \
  --atmem-command "$B/atmem-venv/bin/atmem" --jobs 4 --run-name v1s-full
python -m benchmarks.session_history.report --bench-dir $B --run-name v1s-full
python -m benchmarks.session_history.report --bench-dir $B --run-name v1s-full \
  --max-hits 20 --out $B/results/v1s-full/report-20hits.md
```

The adapter's defaults follow the 2.9 plan:

| Step | Default | Override |
|---|---|---|
| consent / setup | none | `--atmem-setup '["init --history yes"]'` (JSON list) |
| index | `atmem history sync --host claude --full` | `--atmem-sync "..."` |
| search | `atmem history search {query} --host claude --limit {limit} --json` | `--atmem-search "..."` |
| Python mode | `atmem:Memory().history.search(q, host="claude", limit=n)` in one warm worker | `--atmem-mode python --atmem-python PY --atmem-factory mod:callable` |
| hit cap | none | `--atmem-max-limit 20` |

Hit-to-session mapping takes a session field (`native_session`, `session_id`, `session`,
`sessionId`) or else the `ref` `claude:<sid8>:<seq>`, matched by prefix against the
question's own session uuids; unmapped hits are counted in each result line. If the
plan's consent rule makes `sync` refuse without `atmem init --history yes`, pass that
as a setup command; the failure text is recorded in the result line and the report.

Things to check when the core lands: the real `--json` shape (the adapter accepts a list
or `{"hits"|"results"|"items"|"turns": [...]}`), whether `--limit` is capped at 20 (then
compare with `report.py --max-hits 20`), and that the plan's recency factor is flat here
(all LongMemEval dates are in 2023, so every turn sits at the 0.5 floor).

## Caveats that affect the numbers

- cocomem's `search` requires every word and, when nothing matches all of them, widens
  to any word. A full question almost always widens. Both variants are reported.
- cocomem cuts prompts and answers at 16,000 characters before indexing, and redacts
  text that looks like a secret. Its own harness reports both as rare on V1-S.
- CLI latency includes Python start-up of the CLI process, which is most of cocomem's
  search time here. AtMem's Python mode measures a warm in-process call; compare like
  with like (CLI with CLI).
- cocomem's index time includes starting and stopping its daemon.

## The paid answer-accuracy comparison (not run)

The retrieval numbers say which system puts the evidence in front of the agent. Whether
the agent then answers correctly needs cocomem's paid harness
(`bench/longmemeval/run.py` and `grade.py` in the cocomem repository, see its
`specs/benchmark_plan.md`). To add AtMem to it:

1. Use cocomem's slice (`bench/longmemeval/slice.json`, 60 questions, seed 20261208) and
   its frozen prompts; keep its judge (the LongMemEval yes/no prompts, Opus 5.5).
2. Add an arm "B3 AtMem installed": the history in `~/.claude/projects/-work/` (cocomem's
   "home" layout), `atmem history connect claude --apply` (or the AtMem Claude Code
   plugin) instead of `cocomem install claude-code`, the index built with
   `atmem history sync` in the same sandbox, and the same init-event checks (AtMem's
   MCP server and SessionStart hook must be present, nothing else).
3. Run B2 (cocomem installed) and B3 side by side, three runs per question, on the
   same Claude Code version, model and effort.

Their harness runs every agent in `bwrap`, which is Linux only; on this Mac it needs a
Linux VM or container. It also needs a `claude setup-token` token in a 0600 file.

Cost, from cocomem's published per-run figures (Claude Code's API-price estimate, median
per run, out-of-the-box arm B2 on V1-S): Sonnet 5.5 $0.020, Opus 5.5 $0.049; judge
about $0.006 per verdict ($9 for 1,440 verdicts in their section 16).

| Scope | Runs (2 arms × 3 runs) | Sonnet | Opus |
|---|---|---|---|
| cocomem's 60-question slice | 360 | about $9 | about $20 |
| All 500 V1-S questions | 3,000 | about $80 | about $165 |

Medians understate means, so budget about 1.5 times these figures. V1-M runs cost about
25 % more per run (B2 Sonnet $0.025, Opus $0.065).

## Attribution

The conversion approach (file layout, uuid5 namespace and naming, per-turn record
shape, timestamps) comes from cocomem's LongMemEval harness, Copyright 2026 CocoIndex
Inc, licensed under the Apache License 2.0
(<https://www.apache.org/licenses/LICENSE-2.0>). The code here is a re-implementation
with changes (extra envelope fields, a fake home per question, an answer key outside
it). The cost figures above are quoted from cocomem's `specs/benchmark_plan.md`.
LongMemEval (Wu et al., 2024) is MIT licensed.
