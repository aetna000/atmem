# ctxproof protocol v0 (PRIVATE)

The normative spec for WP1. "MUST" is binding. If something here is ambiguous, the implementer takes the safer reading and lists it in `docs/SPEC-QUESTIONS.md`.

## 1. Roles
- **Gateway:** sits between agents and sources and serves context. It holds the signing key `G` (Ed25519) and the workspace secret `K` (32 random bytes). It may be dishonest.
- **Agent client (shim):** receives context plus a receipt, checks it, and can later audit that the receipt is in the log.
- **Witness:** for example the AtMem cloud. It sees only digests, timestamps and cosigns tree heads, and checks that the log only grows. It's honest-but-curious. More than one witness is allowed.
- **Auditor:** checks a bundle offline. Trusts nothing except the public keys.

## 2. Encoding
- Structured objects: RFC 8785 JSON canonicalization (JCS), UTF-8.
- Hashes: SHA-256. Every hash input starts with an ASCII domain tag ending in `\x00`, for example `ctxproof/block/v1\x00`.
- Byte strings inside JSON: lowercase hex.

## 3. Blocks (content commitments)
A block is one source item version: `meta = {source_id, item_id, version, media_type}` plus `content` bytes.

- `salt = HMAC-SHA256(K, "ctxproof/salt/v1\x00" || JCS(meta) || SHA256(content))`
  - It's stable for identical content, so static blocks keep the same commitment and dedupe.
  - It's unpredictable without `K`, so the witness can't guess low-entropy content by trying values.
  - It differs between workspaces, so there's no equality leak across tenants.
- `commit = SHA256("ctxproof/block/v1\x00" || salt || SHA256(JCS(meta)) || SHA256(content))`
- The gateway sends `salt` along with the content to the agent, so the agent can recompute `commit` without knowing `K`.
- **Erasure:** delete `content` and `salt` and keep `commit`. The proof then says the content is erased, and the commitment still holds.

## 4. Packs
- The leaves are the block commitments, in the exact order served.
- `root` is the RFC 9162 Merkle tree hash over the leaves: leaf = `SHA256(0x00 || commit)`, node = `SHA256(0x01 || L || R)`. The empty pack has the root of the empty tree.
- `policy_hash = HMAC-SHA256(K, "ctxproof/policy/v1\x00" || JCS(policy_snapshot))`, where `policy_snapshot` is the grants in force for this agent at serve time. It's keyed because policies can be sensitive.
- `pack_id = SHA256("ctxproof/pack/v1\x00" || root || policy_hash || parent_pack_id_or_32_zero_bytes || uint64be(n_leaves))`
- **Delta packs:** `parent_pack_id` points to the agent's previous pack for the same session. A delta pack's leaves are the full ordered list. Deltas are a transport optimisation, not a change to the commitment.

## 5. Receipts
`receipt = {v:1, workspace, gateway_key_id, agent_id, session_id, request_id, op, decision, pack_id, parent_pack_id, policy_hash, written_commit?, derived_from?, t_gateway, seq, prev}` signed: `sig = Ed25519(G, "ctxproof/receipt/v1\x00" || JCS(receipt))`.

- `op` is one of `read | write | deny`.
- `decision` is one of `allow | deny`.
- A denied read has a pack with zero leaves, and the denial is still recorded.
- For a **write:**
  - `written_commit` is the commitment of the new block.
  - `derived_from` is the list of `pack_id`s the agent *claims* it used. It's a claim, and the auditor checks that each one was actually served to that agent earlier.
- `seq` increases by exactly 1 with no gaps. `prev` = SHA256 of the previous signed receipt, which gives a hash chain.
- **Signed context timestamp (SCT-like):** the response to the agent carries `(receipt, sig)`. The shim MUST check the signature and recompute `pack_id` from the content and salts it received. On a mismatch it rejects the content.

## 6. Log and witness
- Log entry = `SHA256("ctxproof/entry/v1\x00" || JCS(receipt) || sig)`, appended to an RFC 9162 Merkle log.
- **Signed tree head:** `STH = {size, root, t, gateway_key_id}`, signed by `G`.
- **The witness:**
  - It accepts an STH only together with a consistency proof from the last STH it cosigned.
  - It then cosigns `{STH, t_witness}` with its own Ed25519 key.
  - It keeps only `(size, root)` history.
- **Split view:** two different roots for the same size, or a failed consistency check, count as proof the gateway misbehaved. The verifier outputs a portable *misbehaviour proof*, meaning the two signed conflicting heads.
- **Freshness:** the shim can require the gateway to include a receipt within `MMD` (maximum merge delay, default 60 s). An inclusion proof that's missing after `MMD` is a misbehaviour proof (a signed receipt plus a cosigned STH that doesn't include it).

## 7. Verifier (offline)
Input is a bundle: receipts, signatures, inclusion proofs, STHs, witness cosignatures, public keys, and optionally contents with salts. It checks:
1. Every signature.
2. The hash chain and `seq` continuity.
3. Inclusion of every receipt in a cosigned STH.
4. Consistency between the STHs.
5. Where content is present, that `commit`, `root` and `pack_id` recompute exactly.
6. Every `derived_from` refers to a pack served earlier to the same agent.

Output is `valid` or a list of typed findings, for example `TAMPERED_RECEIPT`, `GAP`, `FORK`, `NOT_INCLUDED`, `LINEAGE_UNSERVED`, `ERASED`.

## 8. Queries used by tracing
- **Exposure:** given a block commitment `c` and a time `T`, return every receipt whose pack contains `c`. Needs a gateway-side index from commitment to receipts, and verification through inclusion proofs.
- **Lineage:** writes whose `derived_from` includes an exposed pack, applied recursively. That's a graph closure over agents and over time.

## 9. Non-goals (v0)
- Proving what the model actually used. Attribution estimates that; trusted hardware or zkML is future work.
- Confidentiality from the gateway itself.
- Post-quantum signatures, noted as future work.
