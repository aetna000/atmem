# Memory broker (2.9.6b1)

Agents share exact records with named agents or groups. AtMem decides who may read each one, delivers it until it
is confirmed, and tells the sender what happened. The target is all 15 tests of the draft GMES memory broker suite
(gmes-org/brain, pull request 14), which is led by the maintainer of AtMem. Published results must say so.

## Rules

- The database is the only source of truth. JetStream and Kafka carry notices out of it and never decide access.
- An agent is known by its key. No agent call takes the caller's name.
- One rule, `MAY_READ` in `atmem/broker/core.py`, serves the inbox, opening, search, sharing on and sender status.
- A change of access applies to the next call. It never waits for a cached policy.
- Shared records are kept as written. They are not merged, summarised or removed as duplicates.

## Build order for 2.9.6b1

- [x] [T001] Shared records, inbox, groups, blocks and separate rights in SQLite
- [x] [T002] Retry, dead letters, recovery and receipts to the broker and to the sender
- [x] [T005] Kafka connector with deduplication by topic, partition and offset, validation of incoming events and access checks on export
- [x] [T006] PostgreSQL backend with synchronous replication and automatic local failover in test 13
- [x] [T007] Outbox and opt-in NATS JetStream notices that carry receipts, never text. JetStream is disabled by default.

## Integration and verification

- [x] [T003] Adapter for the 15 tests, with no gateway
- [x] [T004a] Local broker CLI and stdio MCP tools bound to individual broker keys
- [x] [T004b] AtMem identity integration and remote broker access through `atmem serve`
- [x] [T008] atmem.ai: manage agents, groups, rights and blocks; show delivery and failures without record text
- [x] [T009] Live local model recipient pilot across patterns 1 to 7 with scripted writers
- [ ] [T010] Guide, release notes, version pins and release gates for 2.9.6b1

## AtMem.ai and deployment

Keep the full broker open source. Local and self-hosted deployments must work without
an AtMem.ai account, including all 15 GMES tests. Local-only workspaces send no data
to AtMem.ai. The broker enforces access on every deployment.

For 2.9.6b1, plan an optional Memory Broker section in the AtMem.ai dashboard.
Teams can manage agents, groups and permissions, monitor delivery and recover dead
letters without displaying record text. Show broker health, connector settings,
replication and failover status, and audit events for incident investigations.

Managed cloud hosting and central fleet management are the commercial direction.

## Limits today

See [the local guide](../../docs/memory-broker.md). SQLite is unencrypted. Search matches
words. A block covers records shared with exactly the named group. Each transport uses its own
reader inbox for durable notices. The PostgreSQL test supervisor runs on one computer.
Production installations must provide their own cluster management and fencing.
