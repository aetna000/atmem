# Context Receipts and Trace

A solo developer can inspect which of three agents saw an incorrect memory, find later notes and undo a retrieval hold. A team with a shared store can correlate the same item across gateway installations using the optional governance witness.

## Acceptance criteria

- Every classified read produces one signed ordered pack, including empty and denied reads. The normal MCP result and budget checks are preserved if the journal fails. Every admitted write commits its stored item. A multi-record write produces one signed write per item.
- The gateway uses the ctxproof v1 domains, RFC 8785 encoding, Ed25519 signatures and RFC 9162 tree. AtMem additionally signs the MCP tool name. Original protocol vectors remain reproducible without that extension.
- Each store owns a 32-byte workspace key. Each install owns a signing key. Commitments survive process restarts. Concurrent writers serialize sequence assignment, the previous digest and Merkle append in one transaction.
- Trace walks forward from the first exposure across all retained versions. At most 50,000 receipt rows enter the traversal. A write can name the 20 most recent distinct read packs in its own subject, agent and connection within 30 minutes.
- Owner commands support text and JSON, record IDs and ambiguous searches. Quarantine and release use the canonical retrieval-exclusion API. Existing owner exclusions and overlapping traces survive release.
- Local retention defaults to seven days. The optional background outbox sends signed envelopes, ordered commitments and signed heads, in batches of at most 20 and at most 16 KiB. Signed wire timestamps use Unix milliseconds.
- Added p50 overhead on a 10-item read should be at most 5 ms on a laptop. The regression test allows 25 ms of CI overhead.
- The public guide covers local and shared-store setup, evidence limits, plan retention and file privacy.

See [tool classification](tools.md), [reference protocol](protocol.md), [plan](plan.md), [tasks](tasks.md) and [validation results](validation.md).
