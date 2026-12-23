# Storage backends and performance evidence

By default AtMem uses SQLite and a local vector file, with no service to run.
You can choose PostgreSQL for memory storage, and pgvector or Qdrant for vectors.
Vector backends only suggest candidates. AtMem reloads each record from the memory
database and authorizes it before delivery.

The reference profile is one million generated memory records, 10 query workers
and 50 capture workers. To run it:

```bash
python tools/benchmark_storage.py --records 1000000 --query-workers 10 --capture-workers 50 --output storage-report.json
```

Reports include hardware, configuration, a digest of the generated dataset, the
nearest-rank percentile method, and separate cold, warm, degraded and capture
measurements. The release gate requires warm retrieval p95 ≤250 ms, canonical
capture p95 ≤100 ms, and degraded deterministic retrieval p95 ≤500 ms on the
published reference host. A smoke run only checks that the benchmark works; use
the full profile to measure performance.

Connection strings, queries, memory content and secrets are left out of health,
query-plan, cache and benchmark records. When PostgreSQL or a remote vector backend
reports that it is unavailable or too far behind, AtMem refuses the request or uses
local deterministic recall.
