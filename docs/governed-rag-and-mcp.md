# Governed documents and host-neutral MCP

Connect your existing document sources to an agent through search and inspection tools
that enforce access rules. You turn the document service on yourself, and it runs
separately from normal memory recall.

| Surface | Support |
| --- | --- |
| Scoped document search and inspection | Supported |
| Per-action checks and retained evidence | Supported |
| Automatic learned-policy activation | Research only; diagnostic evaluation cannot grant activation |

Choose your own documents, check their sources and decide how they are updated.

The governed server can issue signed Context Receipts for supported calls such as `rag_search` and `rag_inspect`. These record what the gateway returned. The retrieval receipt ID used by `rag_inspect` identifies the retained passage. To inspect Context Receipts, use the native memory MCP profile or the owner CLI. See [Context Receipts and Trace](website/context-receipts.md).

## Connect an existing retriever

Use `FeedbackService(existing_evidence_service)` and `RagService(feedback)`. The
signed-in owner grants the application `search` and `inspect` access for one agent and
workspace, with an expiry. AtMem takes the caller's identity from the evidence
credential and ignores identity in model arguments. Register a `RagSource` with a fixed
scope, collection, revision and `egress` setting (`none` or `remote`). Pass a trusted
adapter object from your application to `rag.register(owner_token, source, adapter)`.
Owner tokens stay in application setup. Never pass them to a model.

AtMem memory is scoped by subject, agent and workspace inside one physical home. Give
each tenant its own memory home and encryption keys.
`FeedbackService(..., memory=memory, memory_tenant_id="TENANT")` ties a home to one
tenant. The default is `local`, for existing local homes. A different tenant is refused
even with a valid credential and a matching subject name. Never take the home or tenant
from model arguments, and never point two tenants at the same home. A service without a
memory store can still serve its own encrypted document partitions.

Before AtMem loads the contents of a memory record, it checks workspace, agent, active
status, retrieval exclusions and sensitivity. Feedback defaults to
`egress_class="remote"`, which withholds sensitive and restricted memories. Select
`egress_class="local"` only in a trusted application that keeps data on the device.
Using stdio does not by itself keep data on the device. Proposal operations return
versioned receipts without raw memory text or human review notes, including on cached
retries. Full encrypted source snapshots are available in the privileged review
surface.

The adapter implements:

```python
def search(self, source, query, *, deadline) -> tuple[RagHit, ...]:
    ...  # Use the existing retriever with scoped application credentials.

def inspect(self, source, document_id, chunk_id, *, deadline) -> RagHit:
    ...
```

Return the original passage, the SHA-256 of its exact UTF-8 text, its citation/locator,
the source/document/chunk identity, revision, fixed scope, and the jurisdiction and
effective dates if known. Respect the monotonic deadline. The service validates the
results, filters by the requested jurisdiction and date, and checks authorization and
registration again before it returns them. If you request a date, passages with an
unknown start date are left out. Validity intervals are
`[effective_from, effective_to)`. Without a filter, unknown values are shown as unknown.
AtMem treats URLs as citations and never fetches them. Adapter code is trusted owner
configuration. The model cannot supply SQL, executable code or endpoints.

`SQLiteRagProvider(feedback)` is the built-in provider. Register it with
`provider_id="sqlite-vault"` and `egress="none"`. Import `RagHit` values in batches of
limited size with the owner-only `put_documents`. Passages and metadata are stored in
the encrypted evidence vault. The FTS5 search index exists only in RAM during an
authorized query. To update a passage, use a new source revision. You cannot overwrite
the content of an existing document/chunk/revision.

`rag.search(session, RagQuery(...), idempotency_key=...)` returns a receipt that AtMem
keeps. `rag.inspect` returns the exact passage kept with that receipt and does not fetch
it again. A model cannot inspect a source that was revoked or changed.
External documents are untrusted evidence. They are not automatically admitted as
memory or turned into rules, and instructions inside them cannot grant permissions.

The stdio transport limits each request and response frame to 1 MiB. RPC IDs are valid
UTF-8 strings of at most 256 bytes, or integers within the exact JSON number range. If a
quality report is too large, you get the `result_budget_exhausted` tool error. The
report is not cut short and no evidence is lost. Inspect individual outcomes, or use the
authenticated CLI/API report to see everything.

## Local MCP and CLI

You need owner configuration and an existing encrypted EvidenceService store. Put the
application credential in a private file that only its owner can read (POSIX mode 0600 or
a verified protected Windows DACL). Never put a token in tool arguments or on a command
line. This command starts a local subprocess. It does not open a public server:

```sh
atmem rag --root /path/to/existing/control --vault-id MY_VAULT \
  --credential-file /path/to/private/application.token \
  --agent writer --workspace project serve
```

The same prefix supports `sources`, `capabilities`,
`search --source law --query 'filing deadline' --key request-1 --jurisdiction XX --as-of 2026-01-01`,
and `inspect --receipt RECEIPT --document DOCUMENT --chunk CHUNK`.
The command does not open a default memory store. The CLI reattaches only built-in local
sources that are already registered. For an external adapter, write a Python entry point
that constructs `RagService`, registers your trusted adapter and calls
`GovernedMCPServer(feedback, rag, session).serve()`.

The server uses **local stdio** with MCP revisions **2025-06-18** and **2025-11-25**,
including initialization. It rejects other versions. It does not offer Streamable HTTP
or OAuth hosting.

These are the tools. `guarded_*` tools need a dispatcher that your application
configures. Execution and `feedback_propose_*` need a memory store. The standard CLI does
not register arbitrary handlers.

<!-- governed-tool-inventory:start -->
| Tool | Capability | Effect |
|---|---|---|
| `feedback_capabilities` | Any active grant | Current fixed scope and granted operations; unrelated host tools remain advisory. |
| `rag_sources` | search | Scoped registered sources. |
| `rag_search` | search | Original passages and encrypted request/result receipts; no memory admission. |
| `rag_inspect` | inspect | Retained passage, subject to live source authorization. |
| `feedback_outcome` | read | Retained observations and scoped operational classifications; host reports remain unverified. |
| `feedback_quality` | read | Counts for an owner-frozen schedule; undefined rates are null. |
| `feedback_report_outcome` | report | Append attributable unverified observations; no review or activation. |
| `guarded_execute` | execute | Optional application-owned dispatch; persists intent before effects and refuses blind retries. |
| `guarded_tools` | execute | Exact schemas and versions for owner-registered proxy tools in this scope. |
| `guarded_inspect` | read | Optional inspection of an execution intent/result; verification is a separate step. |
| `feedback_propose_rule` | propose | Requires an explicit canonical-memory binding; source-grounded proposal only. |
| `feedback_propose_profile` | propose | Requires an explicit canonical-memory binding; bounded profile proposal only. |
<!-- governed-tool-inventory:end -->

Tool annotations guide clients. The server checks access on every call. MCP connectivity
does not control tools outside this server.

The CLI feedback operations use the same service: `outcome --id ID`,
`quality --schedule ID`, `report --file outcome.json --key KEY`,
`propose-rule --file candidate.json --key KEY` and
`propose-profile --file candidate.json --key KEY`. Proposal commands and tools also need
`--memory-db`, pointing to an existing encrypted memory store, and the `propose` grant.
The scope in a file must match the caller. MCP sets the scope on the server. No model
tool can review or activate a proposal. Normal local recall is unaffected.

## Retention and availability

Exact passages, queries, source metadata, observations and readback evidence are
encrypted at rest in the vault. Authorized tool responses leave the application in
plaintext and can enter the context of the calling agent and its model provider. That
agent's own storage and data-sharing settings then apply. A remote RAG adapter sends
queries to the provider you configured. A local adapter does not.

AtMem checks for revoked access on each call and again after the provider responds. A
timeout, unavailable provider or malformed result returns an error. A read that hangs
holds one of a limited number of worker slots until it finishes, so retries cannot start
unlimited workers. Use a new request key for a new search. Reusing a key for a different
request is rejected. Retrying the same successful request returns the original receipt.

If access is revoked before the final audit update, the saved attempt stays marked
unknown. Capture records that a passage was delivered. It does not record whether the
model used it. Forgetting a memory stops it from being selected again but does not erase
past flight evidence. The section on [review, dashboard, deletion and
export](#review-dashboard-deletion-and-export) explains how the owner can clean up
registered copies. Backups, client copies and external providers have their own
retention.

## Integrity, quotas and supported backups

The feedback ledger keeps encrypted checkpoints for each scope in the Home's
`.feedback-checkpoints` directory, outside the database. Access is refused if a policy
row is deleted, a checkpoint is removed while its records remain, or the database alone
is replaced with an older copy. Pending and committed checkpoints recover from a crash
around the SQLite commit. An action runs only after both commits finish. Rotating the
vault data key keeps the checkpoint identity key and roots.

A complete backup includes the protected database, identity/accounts, required keys,
artifacts where used, **and `.feedback-checkpoints`**. You cannot restore evidence from
the database alone. If you restore a whole old Home with all its keys and checkpoints,
AtMem cannot tell it apart from the valid older state. Detecting that needs a separate
record outside the Home.

Create and protect the backup/restore root with AtMem's `protect_private_path`
**before** you copy private keys, accounts or checkpoints. On Windows, a plain
`copytree` does not preserve DACLs. Copy into a destination that only the owner can
access, or create the copies with protected DACLs. AtMem rejects an unprotected
checkpoint and does not repair it.

Each scope can hold 10,000 historical encrypted records and 64 MiB of ciphertext.
Contract messages are limited to 256 KiB and stdio frames to 1 MiB. When a limit is
reached, AtMem returns an error and discards no evidence. There is no automatic
compaction, so plan the size of each scope. The built-in provider builds its search
index in RAM. For a large document collection, connect your own retriever.

The first time you use a feedback operation that writes, the evidence container is
upgraded to **format 4**. Stores that use only normal memory keep their format. Make
a complete backup before you turn feedback on: a format 4 vault cannot be converted back.

## Action verification and uncertain effects

`VerificationService` accepts only callbacks registered by the owner and verifiers that
sign in separately. `Readback` contains the exact checks and the evidence kept for them.
The default is `state_only`: a correct final state does not show that the agent made the
required call. To count an action as completed, a verifier must use
`binding="effect_receipt"` and read an independent operation journal. That journal must
link the outcome, run, turn, invocation, argument digest and a unique backend effect
reference. Each invocation needs its own reference.

The journal must also separate succeeded, failed, not-dispatched and unknown operations.
A correct final state after a failed operation does not count as success. Stdio alone
does not establish trusted host run/turn IDs, so your application must keep that link
itself. IDs reported by a caller are not proof. All required checks must pass on one
matching invocation, and partial calls are never combined. Conflicting results stay
disputed. A proposed failure label is not a verified cause. Reports from a host or model
never count as independent verification.

The optional `GuardedDispatcher` saves the admission and places a hold on the scope and
tool before it runs an action. After a timeout or lost acknowledgement, the receipt is
marked uncertain. The hold stays in place through new retry keys, restarts and cleanup
of registered sources. Retrying with the same key returns the original admission, even
after success, so use `inspect` for the latest status. You can start a new invocation
once a handler has acknowledged normally. That acknowledgement does not verify that the
task succeeded.

Application handlers can use `register(..., with_context=True)` and receive
`invoke(arguments, context=...)`. The context carries the execution receipt, idempotency
key, authenticated actor and fixed scope, so a backend can record which operation it
ran. It contains no credential. A handler should return normally only when it has a
definite response. If the effect is uncertain, it must raise an error and must not hide a
transport failure in an ordinary result.

AtMem never repeats an action with an unknown effect automatically. To clear a hold, the
owner SDK's `reconcile` needs independent verification tied to that exact execution, plus
a trusted backend journal receipt showing that the operation has ended. A state snapshot
or a model's statement cannot clear it. Reconciliation is also refused while a local
handler is running, if the verifier changed, if the operation status is disputed, or if
evidence is missing or deleted.

Evidence that the operation ended can clear a hold even when the task checks failed. The
task stays recorded as failed, and you can then make a corrected attempt. Your
application is responsible for the backend journal. The proxy cannot stop a remote
operation or undo a completed effect.

## Review, dashboard, deletion and export

Rule and profile proposals go through AtMem's normal memory review. The source
generation, exact content digest and scope are checked again in the same transaction.
Approving a proposal in review does not run or activate it. Rules support three checks:
an argument is present, a typed value matches exactly, or approval is required. The
compiler does not execute generated code. A block from the host's own guard always wins.

`RuleLifecycle` records encrypted, versioned activation receipts. An active rule needs a
reviewed candidate, current eligible sources, an accepted qualification that has not
expired and matching runtime versions. `rollback` creates a new generation from one that
was active before, and only if those checks still pass. An old receipt cannot bypass
revocation, expiry, source deletion or a restore quarantine. The included offline
evaluator is **diagnostic and always inconclusive**, so it cannot activate production
behavior.

A diagnostic attempt is reserved in protected storage before it runs. Failed and crashed
attempts still count. Retrying with the same key returns the saved failure or an
in-flight/unknown result and does not run the attempt again. Attempt counts for each
hypothesis contain no content and remain after registered sources are cleaned up. The
disk limit covers serialized qualification data. It does not cover all filesystem or
provider usage.

The local dashboard accepts an optional `FeedbackDashboard` tied to a trusted signed-in
session, with an optional memory factory for each request. It shows quality counts for
the scope, exact arguments for each action, checks, source evidence and proposal review,
with controls to shadow, suspend or revoke. The usual login, origin and CSRF checks
apply. Until your application connects it, the screen says it is not configured.

With a matching runtime configuration, an owner can select an accepted current
qualification, inspect its evidence and confirm activation, or request a rollback to an
earlier active generation. The server checks authority, source, version and qualification
again. What the screen displays does not grant permission. Activation is unavailable when
the only qualification comes from the diagnostic evaluator. Export has its own consent,
exact preview, manual review, confirmation and withdrawal controls. For threaded HTTP
actions, supply a `memory_factory` for each request. Do not share a thread-bound SQLite
connection from setup.

The owner SDK's `FeedbackRecovery.preview_forget` / `forget` needs confirmation of the
exact preview and permission to delete. It removes registered feedback data that depends
on the source in that scope. It keeps content-free revocation and idempotency records,
and checks that the memory store finished its deletion. Registering the RAG source again
requires a new generation.

Cleanup follows typed links between records. A document source ID is different from a
memory ID or an outcome ID, and a cached or copied response does not own the IDs it
quotes. IDs inside raw tool arguments, results or readback bodies cannot authorize
deletion. Copies of the text that are not linked follow their own evidence retention and
deletion, because cleanup does not search for every matching string. Revoke any active or
qualified rule or profile that depends on the source first. Otherwise preview/forget
returns `dependent_policy_requires_revocation`, leaves the source in place and keeps the
guard on.

`reconcile_after_restore` disables restored grants, approvals, export consents and RAG
sources. It also quarantines active or qualified behavior until it is qualified again.
When you check and adopt a restored Home with the supported workflow, a content-free
machine binding changes. Feedback refuses the read-only restore, and after adoption it
needs reconciliation for each scope, even after a restart. An old reconciliation ID
cannot clear a newer adoption. If the binding is corrupt or missing, feedback access is
refused. Normal recall and inspection of past evidence still work.

AtMem does not detect a restore made by copying files. The operator must run
reconciliation after one, and after a direct restore of the memory database. Neither cleanup nor
reconciliation erases provider originals, backups, exports already sent or forensic
storage remnants.

After an administrator approves adoption of a Home, quarantine the exact scope. Use a
private **owner** credential file, because the restored application grant is revoked:

```sh
atmem rag --root /existing/control --vault-id VAULT \
  --credential-file /private/owner.token --agent AGENT --workspace WORKSPACE \
  reconcile-restore --restore-id ADOPTION_EVENT --confirm ADOPTION_EVENT
```

This disables restored grants, approvals, consents and source registrations, and
quarantines the rules and profiles they cover. It does not restore access, issue a new
qualification or repeat an uncertain write. The owner must grant access again, register
the authorized sources again and qualify behavior again before activation. Only the owner
can run this command, through the CLI or SDK, and models cannot reach it through MCP.
Repeat the same event ID to retry safely. Use a new ID for a new restore.

`FeedbackService.operational_metrics(session)` returns counters for the signed-in scope
in the current process, with p50/p95 over the last 256 calls per operation. They contain
no passages, arguments, tokens, provider exception text or dynamic labels. Counters
reset on restart, and at most 64 scopes are tracked. Reaching that limit does not discard
evidence or block an action. Rule-evaluation latency is reported separately from the full
proxy request, verification and provider time.

An application can use the owner-only `record_usage` with a provider receipt it has
already received, the run ID, the cost in integer USD micro-units, input/output token
counts and the number of model calls. A receipt cannot be counted twice or moved to
another run. Quality reports add up only the scheduled runs that were kept, and label
these costs as partial host reports. They are not verified billing. Any count or cost can
be marked unknown. Known subtotals stay separate, and one missing part makes the total
null. Overflow is reported too. Missing capture is null, not zero. This API makes no
model calls and cannot approve spending. The dashboard marks missing and partial usage in
the same way.

`ExampleExportService` is an owner-only SDK. An export needs the export privilege, a
purpose, the recipient's public key, a limited list of record IDs, an expiry and
confirmation of the exact preview. The export is encrypted for the recipient and lists
where the records came from and what was excluded. AtMem excludes unverified and disputed
records, known evaluation/test records, detected secrets and sources that were not
revalidated. Secret detection does not anonymize the export, so review the exact preview.
Withdrawal blocks new exports. It cannot recall copies already delivered. Exporting does
not start any training.

For the dashboard export, your application supplies
`FeedbackDashboard(..., export_signer=...)`. That callback returns the signing
public/secret key pair from your application's own protected key storage. The browser
supplies only the recipient's **public** ML-KEM-768 key, the purpose, outcome IDs, a
development/train destination and a consent expiry of at most seven days. AtMem does not
accept a signing key or recipient private key over HTTP. Without a configured signer the
feature is unavailable, and export permission for the scope is checked again before the
signing key is used.

You give consent first and then see an exact plaintext preview. A separate confirmation
is tied to the preview's SHA-256 and the recipient. You then download a JSON bundle
encrypted for that recipient. Editing the form cancels its preview, and logging out
clears its content and pending requests. Known RAG evidence is checked against the
complete registered source snapshot at preview and again at export, including cached
retries. An example is left out if its source was revoked, its revision changed or a
receipt is missing. Export does not fetch anything from a provider.

Quality schedules can also set `task_class` and `versions` (a map of version names to
identifiers, limited in size). The owner supplies these before any observations. AtMem
never infers them from model text or overwrites them later. Quality reports use the same
denominators for each class and version and keep missing tasks in the count. Older
schedules show versions and classes as unspecified. The `uncertainty` field resamples
whole episodes to give diagnostic 95% intervals for rates. With fewer than two observed
clusters or a zero denominator, the result is inconclusive.

Use the documented Home workflow for backup and recovery. Run the conformance checks for
an installed host integration before you activate feedback on it.

This offline diagnostic measures the rule interpreter with 1,000 applicable test rules.
It opens no memory store, runs no action and calls no model:

```sh
python scripts/evaluate_verified_memory_feedback.py \
  --manifest tests/fixtures/feedback/baseline-manifest.json \
  --output /path/to/a/new-diagnostic-report.json
```

The report file must be new, because the script never overwrites one. The report checks
the fixed baseline and resource definitions and records p50/p95 and elapsed time. It
measures rule latency only, without compilation, authorization, storage or remote time,
and it cannot qualify or activate a rule.

### Independently checked failure classifications

`VerificationService.propose_attribution` saves a proposed reason for a failure without
confirming it. The owner registers a checker with `register_attribution_verifier`, which
is an SDK operation and is not available through MCP. A verifier that signs in separately
and has the scoped `verify` capability then calls `verify_attribution`. Whoever wrote or
proposed a diagnosis cannot verify it. Registering a checker does not produce a result:
your read-only checker code must run the checks and keep the supporting material.

`AttributionReadback` names a failure class from a fixed list, its exact mechanical checks
and the original supporting data. Evidence is tied to the scope, outcome digest and
invocation (which may be null only when no invocation was captured). It has a `proofs`
entry for every check, containing `method`, `observed` and `expected`. Sources are typed
`{"kind":"memory","source": SourceRevision.to_dict()}` or
`{"kind":"rag","source": RagSource.to_dict()}`. AtMem checks memory permission, source
revision/generation and RAG registration again before it commits. It does not confirm a
class from partial checks, model judgements, evidence that is not tied to the action,
missing delivery receipts, a changed verifier registration or unverified effects.

The supported conditions are source-fact absence, retrieval miss, authority withheld,
stale/conflicting state, delivered-but-not-applied, wrong argument/value,
wording/precision, no call, execution failure and unknown. Some need specific evidence:

- Absence and retrieval checks need a complete authorized snapshot from before the turn.
  A search with no hits, part of a corpus, a snapshot taken later or a trace alone is not
  enough. Facts missing from a write do not show that retrieval failed.
- Delivered-but-not-applied needs the original bytes shown to the agent and an
  independent readback tied to the operation.
- No-call needs a complete independent capture of operations. A gap in the host trace is
  not enough.

If your backend cannot supply this evidence, leave the condition unknown.

A verified result classifies what happened in the operation, under the checker you
registered. It does not explain an agent's internal reasoning or prove a cause:
`verified_causality` and `qualifies_policy` are always false. The separate
`supports_classification` field distinguishes supported, disproved and unknown
conditions. Conflicting readbacks stay disputed. With the owner SDK's
`resolve_attribution`, a person can record a decision tied to an exact set of receipts and
generation. Every original is kept, and a later readback makes an older decision invalid.
A decision cannot qualify a policy.

MCP `feedback_outcome`, CLI `atmem rag outcome` and quality reports include short
classification summaries when they exist. The dashboard shows them on the exact read or
write action, with verifier checks, proposals and disputes. Raw proof material stays in
the encrypted vault and is not copied into the summaries. Models have no tool to verify,
register or resolve a classification. Deleting a declared source also removes the
diagnosis, proof and cache records linked to it, and leaves unrelated outcome history in
place. Unlinked free-text copies follow their own evidence retention.

For working examples with a real store, see `tests/test_feedback_attribution.py`.
