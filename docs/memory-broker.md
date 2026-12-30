# Shared records between agents

The experimental broker in the 2.9.6b1 worktree keeps exact records, access rules, delivery
attempts and confirmations in one database. SQLite works on one machine without a service
or account. The PostgreSQL backend accepts a writable endpoint or a multi-host libpq DSN.

## Try a local handoff

Use a fresh, private directory. The broker uses its own unencrypted SQLite file. Keep it
separate from existing AtMem stores. Install this checkout in a virtual environment first.

```sh
mkdir -m 700 broker-demo
cd broker-demo
atmem broker --db team.db create lab
atmem broker --db team.db enrol lab writer --rights write --key-file writer.key
atmem broker --db team.db enrol lab reviewer --rights read --key-file reviewer.key
echo '{"body":{"task":"Review the draft"},"agents":["reviewer"],"request_id":"job-1"}' |
  atmem broker --db team.db call --key-file writer.key share --stdin
atmem broker --db team.db call --key-file reviewer.key pull
```

After handling the task, replace RECEIPT with the returned receipt.

```sh
echo '{"receipt":"RECEIPT"}' | atmem broker --db team.db call --key-file reviewer.key confirm --stdin
echo '{"receipt":"RECEIPT"}' | atmem broker --db team.db call --key-file writer.key status --stdin
```

The default lease lasts 60 seconds. After three unconfirmed attempts and the final lease
expiry, an administrator can list failures and recover a delivery with its receipt and agent.
A write retried by the same author with the same request ID and payload returns the original
receipt. Reusing that ID for a different payload raises a conflict.

## MCP over standard input and output

Run `atmem broker --db team.db mcp --key-file reviewer.key` in a trusted host process.
The key binds every tool to one broker identity. The MCP client receives no owner tools.
Revoking a key with `atmem broker --db team.db revoke lab reviewer` affects the next call.
A group change takes effect immediately. Group membership grants access to new records.
A group block applies to that exact target.

The host owns the files and database connection. Keep database credentials, the SQLite
file and other key files outside an untrusted client's filesystem and shell access.
A process that can read the database directly can bypass broker permissions. Broker keys
are separate from hosted account credentials. This profile has no public network listener.

## PostgreSQL

Replace `--db team.db` with `--postgres` and provide ATMEM_BROKER_DSN to the trusted host.
Use a dedicated database and configure synchronous standbys, leader election and fencing
in the PostgreSQL deployment. The client selects writable servers and requests remote
apply on commit. PostgreSQL needs synchronous_standby_names configured for that request
to wait for a replica. Loss of all synchronous standbys may block commits.

A stale connection can reconnect before a transaction starts. If a write loses its response,
retry with its original request ID. The backend serializes changes with one transaction
advisory lock per database. Measure throughput before deploying at scale. The local test
supervisor only manages disposable child processes on one machine.

## Kafka and optional JetStream

Use `pip install '.[kafka]'` or `pip install '.[jetstream]'` from the checkout.
The application explicitly starts each connector. Neither starts when a broker opens.

For Kafka input, give one dedicated write-only identity to each source cluster and route.
Keep the topic, recipient list and consumer group fixed. Incoming JSON is untrusted.
Use separate input and export topics. This example assumes a disposable local Kafka server
and a broker session called writer.

```python
from atmem.broker.kafka import KafkaSource

source = KafkaSource(writer, "incoming", ["reviewer"],
                     {"bootstrap.servers": "localhost:9092", "group.id": "lab-ingest"})
try:
    while True:
        source.poll(1.0)
finally:
    source.close()
```

The connector stores each record before committing the Kafka offset. Replaying a topic,
partition and offset under the same author reuses the receipt. Use a fresh identity if a
topic is recreated with reset offsets. Invalid input stops the consumer without committing
that offset. Resolve the event before resuming. The connector does not skip poison records.

For export, enrol a dedicated read-only identity per destination. Include it in the intended
audience. Its inbox is the durable outbox. Each call publishes at most one receipt ID. No
record body is sent. The sink confirms only its own delivery after transport acknowledgment.
Consumers must deduplicate receipts and use their own authorized session to open records.
A reader's lost access prevents future pulls. Previously published notices can remain.

```python
from atmem.broker.kafka import KafkaSink

sink = KafkaSink(kafka_reader, "receipts", {"bootstrap.servers": "localhost:9092"})
sink.publish()
```

JetStream requires an existing stream and a connected nats-py JetStream context. In an
async worker, call the sink with a concrete subject covered by that stream.

```python
from atmem.broker.jetstream import JetStreamSink

async def notify(js, nats_reader):
    sink = JetStreamSink(nats_reader, "lab.receipts", "LAB")
    return await sink.publish(js)
```

Keep timeouts below the delivery lease. Configure transport authentication, TLS and topic
or subject permissions in your clients and servers. Test instructions are in
[the GMES adapter guide](../benchmarks/memory_broker/README.md).

## Remote agents on a private network

The host can add a dedicated SQLite broker to its existing TLS memory service.
Use the same agent name when enrolling the reader and issuing the network invite.
Run the server and the owner commands in separate terminals on the host.

```sh
atmem serve --broker-db team.db --broker-workspace lab
atmem serve invite reviewer
```

Follow the printed join command on the remote computer. After the invite has been
redeemed, bind its identity on the host.

```sh
atmem broker --db team.db bind lab reviewer --key-file reviewer.key
```

The host stores a private copy of the matching broker key for that specific network
credential. The remote client keeps its network credential. The invite also grants
normal shared-memory access on the host. Only invite an agent allowed to use both
services. A fresh join requires another binding. Use `atmem serve revoke reviewer`
to remove network access or `atmem broker --db team.db revoke lab reviewer` to
remove only broker access. Client tools are listed when joining a broker-enabled host.

## Optional AtMem.ai reporting

On deployments with broker reporting enabled, use a scoped workspace credential
that has both Update policy and Manage keys. Use the private connection file created
by the governance login. Keep this credential on the broker host.

```sh
atmem broker --db team.db sync lab --credential-file /private/path/connection.json
```

Each invocation reports active agent names, group memberships, rights, blocks,
database type, synchronous replica count when available and the latest 100 attempted
deliveries with receipt IDs and attempt counts. It omits record bodies and credentials.
Up to 100 agents and 500 group blocks are supported. The first sync binds this broker
workspace to the connected account workspace. The dashboard shows the last report.

Only add `--allow-changes` when the account owner is trusted to manage broker
permissions, including admin rights. The owner can queue one access change or recovery
at a time. Run sync with this option again to apply it. Changed access invalidates a
pending decision against the previous access list. Local-only deployments never run sync.
