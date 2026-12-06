# Implementation plan

1. Preserve the protocol modules and interoperability fixtures. Exercise the original verifier independently of AtMem's local-window verifier.
2. Observe the final authorized MCP response. Collect exact text during prompt rendering so compact references, embedded newlines and a concurrent store update cannot change the committed bytes. Use a fresh connection ID and the configured actor identity.
3. Keep shared workspace secrets beside SQLite or in the PostgreSQL canonical store. Append signatures, record mappings, indexes and completed Merkle subtrees in one WAL transaction. Store title previews encrypted under the workspace key. If unrelated databases share a directory, keep subsequent journals and keys in per-database subdirectories to prevent histories from mixing.
4. Resolve record versions by subject and walk exposure and write edges chronologically. Apply trace holds through Memory inside a canonical store transaction. Keep the hold ledger after receipt expiry so an owner can release it.
5. Use the governance client's authenticated workspace route for batch delivery and trace requests. Advance the cursor after acknowledgment, serialize uploaders, retry in the background and retain the returned witness statement.
6. Verify the signed export window and inclusion paths offline. Document the difference between verification with a local gateway key and independent cloud witnessing.
7. Exercise stdio dispatch, ambiguity, expiry, tampering, cross-session lineage, concurrency, quarantine, cloud payloads and timed reads. Run repository regression and public documentation gates.
