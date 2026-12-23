# Development measurements, September 2026

These small runs (6 to 12 questions) guided work on AtMem 2.3. The current results, on 470 questions with AtMem 2.9,
are in [benchmarks](../benchmarks.md). The September runs stay here with their original outcomes, including those
where Mem0 or no retrieval scored higher.

## Comparison with Mem0 OSS 2.0

The 2.0.19 manifest and result below are **historical**. A separate 2.3.3b1
candidate campaign pins Mem0 OSS 2.0.20 and records its exploratory
[pre-change 12-case baseline](../implementation-evidence/031/baseline.md).
The [corrected matched-input calibration comparison](../implementation-evidence/031/matched-v2.md)
separates semantic-only Mem0 from an enabled-hybrid run, and first versus
repeated search from corpus ingestion/index time. 2.3.4b1 ships unchanged
retrieval defaults. Manifest filenames are fixed experiment identities, not
package versions. See [the release scope](../releases/v2.3.4b1.md).

For the 2.3.3b1 development comparison, use the checked-in
[frozen manifest](../../atmem/benchmark/data/mem0-head-to-head-2.3.3b1-v1.json)
and a separate environment for Mem0 2.0.20. AtMem's optional
`semantic-accelerated` extra adds compiled NumPy vector math without changing
the base install. Report it as an **accelerated AtMem profile**, never silently
as base-install performance. The runner records first-search, repeated-warm
and corpus-admission/index durations separately:

```bash
python -m pip install -e '.[semantic-accelerated]'
python tools/run_longmemeval_retrieval.py \
  --backend atmem --dataset /path/to/longmemeval_s_cleaned.json \
  --manifest atmem/benchmark/data/mem0-head-to-head-2.3.3b1-v1.json \
  --partition calibration --matched-inputs --warm-repeats 10 \
  --work-dir /tmp/atmem-calibration \
  --output /tmp/atmem-calibration.json

python -m venv /tmp/mem0-2.0.20
/tmp/mem0-2.0.20/bin/python -m pip install mem0ai==2.0.20 ollama==0.6.2
/tmp/mem0-2.0.20/bin/python tools/run_longmemeval_retrieval.py \
  --backend mem0 --dataset /path/to/longmemeval_s_cleaned.json \
  --manifest atmem/benchmark/data/mem0-head-to-head-2.3.3b1-v1.json \
  --partition calibration --matched-inputs --warm-repeats 10 \
  --work-dir /tmp/mem0-calibration \
  --output /tmp/mem0-calibration.json
```

For a separate prebuilt-index repeated-query profile after those index builds, rerun each
backend against its **own** work directory with `--reuse-existing
--warm-repeats 10` and different output files. Do not compare a prebuilt run
with a fresh-build run, or semantic-only Mem0 with its separately installed
spaCy/fastembed hybrid profile without naming the difference. The fresh-build
report supplies the dataset digest; the reused-index check guards the existing index.

The reproducibility manifest pins `mem0ai==2.0.19`, its wheel digest and source
revision. Create a separate environment so Mem0's dependencies cannot change
AtMem's base installation:

```bash
python -m venv .venv-mem0-benchmark
.venv-mem0-benchmark/bin/python -m pip install mem0ai==2.0.19 ollama==0.6.2
```

### Recorded LongMemEval-S retrieval campaign

The checked-in result is
[`longmemeval-s-retrieval-12-v1.json`](../examples/longmemeval-s-retrieval-12-v1.json).
It uses 12 deterministically selected questions—two from every LongMemEval-S
question category—against Mem0 OSS 2.0.19. Both systems receive the same raw
1,600-character chunks, query text, top-five cutoff, and local
`nomic-embed-text:latest` embeddings. The upstream dataset is pinned to commit
`98d7416c24c778c2fee6e6f3006e7a073259d48f` and SHA-256
`d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`.

| Metric | AtMem | Mem0 OSS 2.0.19 | Winner |
|---|---:|---:|---|
| Any evidence-session recall@5 | 1.000 | 1.000 | Tie |
| All evidence-session recall@5 | 1.000 | 1.000 | Tie |
| Evidence-session MRR@5 | 0.958 | 1.000 | Mem0 |
| Search latency p50 | 130.0 ms | 47.8 ms | Mem0 |
| Search latency p95 | 193.1 ms | 57.9 ms | Mem0 |

**Outcome: Mem0 performed better than AtMem on this benchmark.** Both systems
found every required evidence session in the top five; Mem0 placed the first
relevant session slightly higher and returned results faster.

To rerun the historical method, check out the source commit recorded in the
historical report in a separate worktree, obtain its pinned
`longmemeval_s_cleaned.json` file, and start Ollama with the recorded
`nomic-embed-text:latest` model digest. Running current development source is a
**new** experiment, not an exact reproduction of the old result:

```bash
python -m venv /tmp/atmem-mem0-bench
/tmp/atmem-mem0-bench/bin/python -m pip install mem0ai==2.0.19 ollama==0.6.2

python tools/run_longmemeval_retrieval.py \
  --backend atmem --dataset /path/to/longmemeval_s_cleaned.json \
  --work-dir /tmp/longmemeval-atmem --output /tmp/atmem-result.json

PYTHONPATH="$PWD" /tmp/atmem-mem0-bench/bin/python \
  tools/run_longmemeval_retrieval.py \
  --backend mem0 --dataset /path/to/longmemeval_s_cleaned.json \
  --work-dir /tmp/longmemeval-mem0 --output /tmp/mem0-result.json

atmem benchmark compare /tmp/atmem-result.json /tmp/mem0-result.json
```

This campaign isolates semantic evidence-session retrieval with raw ingestion.
It does not replace the deterministic extraction, contradiction, injection,
privacy, poisoning, fallback, token, and cost release gate, and it is not the
complete 500-question answer-generation evaluation.

### LongMemEval-V2 development qualification

The 2026-09-27 qualification uses the real LongMemEval-V2 small-tier
trajectories through the upstream `Memory` interface and untouched
deterministic scorers. Ten question IDs were frozen without reading answers:
two static, two dynamic, and one procedure question per domain, selected by
`SHA-256(question_id)`.

| Arm | Correct | Accuracy | Tokens |
|---|---:|---:|---:|
| No retrieval | 2 / 10 | 20% | 6,948 |
| AtMem `core-rrf-v1` | 1 / 10 | 10% | 28,969 |

**Outcome: the no-retrieval baseline performed better on this development
slice.** AtMem retrieved nearby application and trajectory evidence but often
missed the exact dynamic UI fact. Raw per-question evidence
is retained outside the source tree because it contains licensed benchmark
questions, answers, prompts and context; only content-free aggregate results
belong in repository documentation.

The run uses local `qwen3:4b`, a text-only trajectory view and deterministic
questions only, rather than the full leaderboard workload and fixed reader/judge
configuration.

### Supporting-evidence ranking validation

The implementation recorded on 2026-09-02 adds deterministic, bounded support
signals after AtMem has authorized canonical candidates. Those signals feed
AtBot reranking in the product path, and AtMem still revalidates every returned
record ID before constructing context. If AtBot is unavailable, the aggregate
order is the local safe fallback.

The external LongMemEval runner deliberately measures the pre-AtBot stage:
vector candidates followed by supporting-chunk aggregation. On the fixed
12-case selection it retained recall-any@5 `1.000`, recall-all@5 `1.000`, and
MRR@5 `0.9583`. A separate, non-overlapping held-out selection—the third
SHA-256-ordered eligible case from each question category—scored `1.000` on all
three measures across six cases.

The focused temporal case `gpt4_d31cdae3` remained at reciprocal rank `0.5`.
Its generic travel decoy also has several highly similar supporting chunks, so
raising a repetition bonus would strengthen the wrong source. Resolving “a few
years ago” versus “last summer” belongs to AtBot's semantic/temporal reranking
stage, not to authorization or vector weighting. The case is not hard-coded, and
AtMem's authority boundary stays unchanged.

The compact checked-in evidence is
[`longmemeval-s-support-ranking-2026-09-02.json`](../examples/longmemeval-s-support-ranking-2026-09-02.json).
The generated external report retains full per-chunk scores and bounded
aggregation signals. Reproduce the focused case with:

```bash
python tools/run_longmemeval_retrieval.py \
  --backend atmem \
  --dataset /path/to/longmemeval_s_cleaned.json \
  --work-dir /tmp/longmemeval-focused \
  --output /tmp/longmemeval-focused.json \
  --case-id gpt4_d31cdae3
```

Repeat `--case-id` to run an explicit held-out set. Explicit selections are
reported separately and never merged into the fixed 12-case result.
