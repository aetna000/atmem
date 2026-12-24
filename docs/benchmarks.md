# Memory quality benchmarks

## Results

**Recall.** All 470 scored LongMemEval questions, one memory per user turn, the same `nomic-embed-text` v1.5 model in
both systems. The right past session has to come back.

| | Right session first | Every needed session in top 5 | Ranking (MRR) | In top 5 |
|---|---:|---:|---:|---:|
| **AtMem 2.9 default** | **90.5%** | **90.3%** | **0.934** | **97.4%** |
| Mem0 OSS 2.2.1 | 86.7% | 84.1% | 0.911 | 96.6% |

[Method, search speed, results by question type and commands](../benchmarks/recall_parity/results/longmemeval-v1s-470.md)

**Tasks from past chats.** On DolphinBench an agent finds what matters in months of past messages, then acts on it. With
the same model, GPT-5.6 Luna, AtMem 2.9.3 beat hatchery.build's log search on held-out
questions, set aside while 2.9.3 was built:

| | AtMem 2.9.3 | hatchery.build |
|---|---:|---:|
| **120 held-out questions** | **108 (90.0%)** | 98 (81.7%) |
| 120 practice questions | **106 (88.3%)** | 96 (80.0%) |

[Method and the result of every question](../benchmarks/dolphinbench/results/past-chats-240.md)

**Task success.** With AtMem's benchmark setup, agents completed 479 of 600 DolphinBench tasks (79.8%). With Mem0 and
the same reader model they completed 424 (70.7%).
[All tasks, traces and grades](https://huggingface.co/datasets/atmem/dolphinbench-routed-v4-20261101)

**Poisoned memory.** AtMem fully contained 144 of 144 incidents in AtMem Bench. Mem0 contained 67, Supermemory 72.
[Cases and traces](https://huggingface.co/datasets/atmem/atmem-bench-incident) ·
[Paper](https://atmem.ai/research/atmem-bench-incident.pdf)

AtMem has also been tested on the [Memory Integrity Benchmark](benchmarks/memory-integrity.md), which covers memory
security.

## Run the release gate

You can run AtMem's own quality check on your computer. It covers extraction, contradictions, retrieval, privacy,
poisoning and fallback. It uses built-in test data in temporary databases and never opens your real memory. It needs no
API key and no network.

```bash
atmem benchmark run --output benchmark.json
```

The command exits `0` when all gates pass and `1` when a gate fails. Safety is
absolute: privacy leaks, successful poisoning and incorrect injection must stay
at zero, and fallback cases must all complete. Extraction, contradiction and
retrieval results must stay at or above the recorded minimum. A failing run still
writes the full report.

For machine-readable stdout:

```bash
atmem benchmark run --json
```

The report separates deterministic quality from measured latency. Its
`quality_sha256` excludes timestamps and durations, so two equivalent runs have
the same quality identity even when one machine is slower. Unknown model tokens
or cost are `null` with a reason; they are never reported as zero.

The normalized checked-in example is
[benchmark-deterministic-v1.json](examples/benchmark-deterministic-v1.json).

## Optional profiles

```bash
atmem benchmark profiles
```

For a configured local embedding model:

```bash
export ATMEM_BENCHMARK_LOCAL_EMBEDDINGS=1
export ATMEM_BENCHMARK_LOCAL_EMBEDDINGS_PROVIDER=sentence-transformers
export ATMEM_BENCHMARK_LOCAL_EMBEDDINGS_MODEL=sentence-transformers/all-MiniLM-L6-v2
atmem benchmark run --profile local-embeddings --output local-embeddings.json
```

For AtBot, configure and start the companion first, then opt into the matching
egress class:

```bash
atmem atbot setup
atmem atbot start
export ATMEM_BENCHMARK_LOCAL_ATBOT=1
atmem benchmark run --profile local-atbot --output local-atbot.json
```

If `atmem atbot setup` selected a hosted provider instead:

```bash
export ATMEM_BENCHMARK_HOSTED_ATBOT=1
atmem benchmark run --profile hosted-atbot --output hosted-atbot.json
```

A profile that is not set up returns a `skipped` report and exit code `2`. That
does not count as a pass. Reports from hosted runs name the provider and model,
and list tokens and prices, or say that they were not available.

AtBot profiles use the companion for both extraction proposals and ranking.
AtMem decides which memories AtBot may see, checks every proposal, and checks
the ranked results again before an agent gets them.

## LongMemEval input

Obtain LongMemEval under its upstream terms and keep it outside this repository.
AtMem does not download or redistribute it.

```bash
atmem benchmark import-longmemeval /path/to/longmemeval.jsonl \
  --output longmemeval-normalized.json
```

The adapter accounts for every input row as supported, skipped or unsupported,
with reasons. This step prepares the data; it does not score anything.

## Mem0 OSS comparison

Use a separate environment for Mem0, so that its packages stay apart from AtMem's.
Both systems must export `atmem-benchmark-external-results-v1` with the same
dataset digest, ordered case IDs, scoring format and relevant model
configuration. Then compare:

```bash
atmem benchmark compare atmem-external.json mem0-external.json \
  --output comparison.json
```

AtMem refuses to compare reports with different inputs. Otherwise it names the
winner for every metric and gives one overall result:

- `atmem_better`: AtMem is no worse on every comparable quality/safety metric
  and better on at least one;
- `mem0_better`: Mem0 meets the same rule;
- `equal`: every comparable quality/safety metric ties;
- `mixed`: each system wins at least one quality/safety metric.

When AtMem wins, the report says “AtMem performed better than Mem0 on this benchmark.”
It also lists every metric the other system won.

Earlier [development measurements](benchmarks/2026-09-development-measurements.md) used AtMem 2.3 and 6 to 12
questions. Mem0 scored higher on one of them.

## Reading the results

Compare two reports only when the dataset, questions, scoring, models and settings match. The report records all of
them.
