# Checking the AtMem broker

Use the draft GMES suite from gmes-org/brain PR 14. The AtMem maintainer leads the proposal.
Revision `5d9f064dd276275aa819fa8202194536a138ff9d` includes the identity checks and the server crash callback.
Earlier revisions can give the same score while exercising fewer checks.

From the AtMem checkout, use a Python environment with AtMem dependencies installed.
Set SUITE to the checkout's `research/memory-broker` directory.

```sh
python -m pytest tests/broker -q
python benchmarks/memory_broker/adapter.py --suite "$SUITE" --blocks 2
(
  ulimit -Sn 4096
  python benchmarks/memory_broker/adapter.py --suite "$SUITE" --json results.json
)
```

The full run uses 96 blocks per test, eight workers and up to four simultaneous tests.
Each simulated agent opens a separate SQLite connection. The subshell raises the soft file
descriptor limit for this run on systems where 256 descriptors are insufficient.

The adapter exits with a nonzero status if any test is missing or fails. Check each row in
the JSON. SQLite has no replica and the adapter reports test 13 as missing. No server is
killed in this configuration. These are scripted checks with local connections. They do
not measure live agents or cross-machine operation.

## PostgreSQL including server failure

Set PG_BIN to a local directory containing initdb, postgres, pg_basebackup and pg_ctl.
Use a non-root user with psycopg installed. The adapter creates fresh data directories,
private Unix sockets and a synchronous standby for each test. It accepts no existing
database endpoint or server PID. Use a host with space for the base backups.

```sh
(
  ulimit -Sn 4096
  python benchmarks/memory_broker/adapter.py --suite "$SUITE" --postgres-bin "$PG_BIN" \
    --at-once 2 --blocks 96 --json postgres-all.json
)
```

For a shorter failover check add `--tests 13` and change the block count to 8. Each batch
of eight workers shares one primary failure. The suite kills the active PostgreSQL
postmaster after each worker has confirmed four records. A local supervisor observes
process exit, promotes the standby and provisions another synchronous standby. Calls
with an uncertain outcome are retried by the suite under the same request ID. The
benchmark uses 12 failures for 96 blocks. A host outage or network partition would
require a separate experiment.

## Optional integration tests

Use disposable services. The Kafka test creates and deletes two randomly named topics.
The JetStream test creates and deletes one randomly named stream. The PostgreSQL test
creates its own temporary database pair. To exercise all three install the kafka and
jetstream extras and set the variables below to your local test endpoints.

```sh
ATMEM_TEST_KAFKA=127.0.0.1:9092 ATMEM_TEST_NATS=nats://127.0.0.1:4222 \
  ATMEM_TEST_PG_BIN="$PG_BIN" python -m pytest tests/broker -q
```

## Live recipient pilot

With Ollama already running locally and the named model installed, run
`python benchmarks/memory_broker/live.py --model qwen2.5:1.5b --json live.json`
from an environment with AtMem installed. The pilot sends synthetic dispatches through
SQLite using the seven sharing patterns. Writers and routing are scripted. Eleven local
model decisions use only the delivered records and a task instruction. Acknowledgment
means the receiver handled the input, even when the model chose the wrong action.
This small diagnostic has no independent baseline and is separate from GMES scoring.

In a local development run with Qwen 2.5 1.5B the initial instruction yielded 9/11
correct decisions. A more explicit instruction with different codes yielded 10/11.
In both runs a non-owner chose a dispatch intended for another recipient. The one-to-many
case deliberately delivers to both, so routing alone cannot enforce responsibility.
Treat these as exploratory observations. Never give a model authority to execute solely
on the basis of its answer.
