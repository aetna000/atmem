# Using AtMem in a SaaS product

This guide explains how to use AtMem for memory and evidence in a multi-user SaaS
application. It covers what AtMem supplies, the security your SaaS must supply,
and how to roll out from memory only to auditable agent activity.

## Start with the correct integration model

Choose the path that matches your product:

### Your SaaS runs OpenClaw

Install AtMem beside each OpenClaw runtime:

```bash
python -m pip install --upgrade atmem==2.9.4b2
atmem openclaw install
atmem dashboard daemon start
```

The installer begins in **shadow mode**. It copies and continuously verifies
OpenClaw's native memory without changing the context sent to the model. After
the dashboard reports that the copy and restore path are healthy, activate it:

```bash
atmem control verify
atmem control activate
```

Use `atmem control restore` to return to the saved OpenClaw configuration.
OpenClaw is the host where AtMem automates the whole switch: finding and copying
native memory, installing lifecycle hooks, activating, and restoring the exact
native state.

### Your SaaS has its own agent runtime

Use the generic control adapter for shadow and active mode and Agent Black Box
evidence. Use the embedded Python engine or `atmem mcp` to read and write memory
directly:

```bash
atmem control shadow --host generic --memory-db /srv/atmem/tenant/memories.db
atmem control mcp
```

Your host adapter must authenticate users, supply agent/workspace/session/run/
turn identity, inject only context returned with `inject=true`, confirm the
exact exposure, and record the model and tool lifecycle it observes. Operators
can use CLI, the loopback dashboard, or `atmem control operator-mcp` against the
same state.

An MCP process alone does not give you complete Black Box evidence, because it
cannot see the model request or external systems. Your runtime must report what
reached the model, and an independent check must report the outcome.

## Recommended SaaS architecture

```text
Authenticated request
        |
        v
Tenant and user resolver  ---> authorization and deletion policy
        |
        v
Agent runtime             ---> model and tool provider
        |
        +-- recall/capture ---> AtMem memory engine
        |                       one isolated database per tenant
        |
        +-- outcome ID ----> system-of-record verifier
                                email, payment, CRM, database, etc.
```

Treat AtMem as an internal service. Do not expose its MCP process, SQLite file,
or loopback dashboard directly to customers.

## Tenant isolation

AtMem scopes records and audit events by `subject_id`, but `subject_id` is a
logical data scope. It does not authenticate or authorize anyone.

For production SaaS deployments:

1. Derive tenant and user identity from your authenticated server session.
   Never trust a `subject_id` supplied by a browser or model.
2. Prefer one database per tenant. Within that database, use one opaque
   `subject_id` per user or account whose memories may be recalled together.
3. Keep the tenant-to-database mapping in your application control plane, not
   in model-visible prompts or tool arguments.
4. Use opaque internal identifiers. Avoid putting email addresses or customer
   names in database paths, subject IDs, session IDs, or logs.
5. Apply authorization before every remember, recall, inspect, export, promote,
   or forget operation.

A shared database with values such as `tenant-id:user-id` works for
development, but it increases the impact of an application authorization bug.
Do not rely on it to isolate tenants.

## Minimal embedded integration

The following is application-layer pseudocode. `authenticated_user` must come
from your SaaS authentication middleware, never from the model:

```python
from pathlib import Path
from atmem import Memory


def run_agent_turn(authenticated_user, session_id, turn_id, user_text):
    tenant_db = (
        Path("/srv/atmem/tenants")
        / authenticated_user.tenant_db_name
        / "memories.db"
    )
    subject_id = authenticated_user.opaque_subject_id
    memory = Memory(tenant_db, retain_query_text=False)

    try:
        # Record trusted user input through AtMem's admission pipeline.
        memory.capture(
            subject_id,
            "user",
            user_text,
            session_id=session_id,
            turn_id=turn_id,
        )

        # Produce a bounded, audited block. Inject this exact block into the
        # model request; do not silently append different records afterward.
        context = memory.build_recall_block(
            subject_id,
            user_text,
            session_id=session_id,
            max_records=5,
            max_chars=2_000,
            min_score=0.3,
        )

        response_text = call_model(
            user_text=user_text,
            memory_context=context["block"],
            session_id=session_id,
            turn_id=turn_id,
        )

        # AtMem stores a response digest and bounded metadata, not the response
        # text, on this evidence path.
        memory.capture(
            subject_id,
            "assistant",
            response_text,
            session_id=session_id,
            turn_id=turn_id,
        )
        return response_text
    finally:
        memory.close()
```

Check the returned context object in your installed version before wiring it to
the prompt. Your host must send the model the **exact** block that AtMem records as
injected.

For an MCP-based integration, run a private process with an application-chosen
default subject:

```bash
atmem mcp \
  --db /srv/atmem/tenants/TENANT_DB/memories.db \
  --subject OPAQUE_SUBJECT_ID
```

Use a separate MCP process or an authorization-enforcing broker for each tenant
boundary. Do not allow a model to choose another customer's `subject_id`.

## Capture the complete agent lifecycle

For useful audit evidence, assign stable identifiers before the model
call and carry them through every hook:

| Identifier | Meaning |
| --- | --- |
| `tenant_id` | Authenticated customer boundary; keep it outside model control. |
| `subject_id` | The memory owner or shared account inside that tenant. |
| `session_id` | Conversation or workflow instance. |
| `turn_id` | One user-request/model-response cycle. |
| `run_id` | One agent execution or retry. |
| `tool_call_id` | One requested tool invocation and its completion. |
| `outcome_id` | Receipt from the independent system that proves the result. |

For a custom host adapter, observe at least:

1. the user request digest and accepted request time;
2. memory candidates, returned records, and the exact injected context block;
3. model provider, model name, start/end time, token usage, and response digest;
4. every tool request and exactly one matching completion or timeout;
5. the final turn status: succeeded, failed, cancelled, or incomplete;
6. independently verified outcomes for consequential actions.

`Memory.capture()` can record user, assistant, tool-call, and tool-result
activity on the memory audit chain. A full custom Black Box adapter must also
meet the lifecycle and correlation requirements described in
[the integration guide](integration-guide.md).

## Prove outcomes outside the model

A successful tool return is not proof that the real-world action happened.
Verify consequential outcomes against the owning system:

- email: provider message ID and delivery/bounce event;
- payment: processor transaction ID and final state;
- database: transaction or change ID read back from the database;
- CRM: object ID, version, and updated field read back through the CRM API;
- file/object storage: object version, digest, and storage receipt.

Store the full receipt in your protected evidence store. Bind only its opaque
ID, digest, status, and safe metadata to AtMem, for example:

```python
memory.log_action(
    subject_id,
    "outcome.verified",
    {
        "outcome_id": receipt.id,
        "receipt_sha256": receipt.sha256,
        "system": "email-provider",
        "status": "delivered",
    },
    session_id=session_id,
    turn_id=turn_id,
    actor="outcome-verifier",
)
```

Do not put access tokens, full tool parameters, raw provider responses, or
customer secrets in audit metadata.

## Privacy, retention, and deletion

- Keep `retain_query_text=False` unless your privacy review permits
  storing raw recall queries.
- The Black Box timeline holds digests and metadata, but memory records contain
  the saved memory text, and the encrypted evidence vault can hold exact content.
  Treat the databases and backups as customer data.
- Use AtMem forget operations and retain the returned deletion receipt.
- Forgetting a memory does not remove it from independent backups, provider logs, or
  host-controlled media. Your SaaS retention job must expire those copies
  separately.
- Stop writers or use SQLite's online backup mechanism before you back up. Do not
  copy a live SQLite file.
- Anchor audit checkpoints outside the AtMem database if you need evidence of
  tail truncation, for example in object-lock storage or a transparency system.
- SQLCipher is part of the default install, but `Memory(path)` creates a plain
  SQLite file at a new path of your own, as in the example above. For encrypted
  tenant databases, pass `encrypted=True` or create each one first with
  `atmem household init PATH --encrypted`. Check a database with
  `atmem household status PATH`.
- To encrypt an existing plaintext database, stop all writers and run
  `atmem household migrate PATH`. Migration checks integrity and table counts,
  replaces the file atomically in the same directory, and then removes its
  temporary plaintext backup. If it is interrupted, access is refused until you
  run it again. If a verified plaintext backup is left behind, `status` reports
  it and the next `migrate` removes it.
- Test backup and recovery with the exact SQLCipher build you use in production.
- Removing a file does not erase it from the disk. APFS/NTFS snapshots, Time
  Machine, volume snapshots and external backups can retain the old plaintext and
  must follow your retention policy.

See [data storage and backup](data-storage-and-backup.md) and the
[audit log specification](audit-log-spec.md).

## Production controls your SaaS must add

Your application provides these controls:

- authentication, tenant-aware authorization, and administrator roles;
- network policy and TLS for your own service boundary;
- secrets management and model/provider credential isolation;
- rate limits, quotas, abuse controls, and cost limits;
- high availability, database placement, replication, and disaster recovery;
- customer retention policies, legal holds, data export, and backup expiry;
- independent monitoring and alert delivery;
- system-of-record verification for external outcomes.

The bundled dashboard listens only on loopback. Exact evidence and user
administration require a local account, but some operator actions do not require
sign-in. Keep it on a trusted local machine and do not offer it to customers. If
customers need audit access, build an authenticated SaaS view that reads only the
reports that tenant may see and redacts sensitive fields.

## Staged rollout

### Stage 1: development

- Use a test tenant and test data.
- Integrate authenticated subject, session, and turn IDs.
- Test remember, recall, response capture, forget, and verification.
- Confirm that no model-controlled value can select another tenant database.

### Stage 2: shadow observation

- Continue using your existing production memory as the source of truth.
- Mirror eligible changes into AtMem without injecting AtMem recall.
- Compare recall quality, latency, token cost, and deletion behavior.
- Verify backups and restore in an isolated environment.

For a custom SaaS host, you must implement this shadow path. The automatic
shadow/activate/restore commands are specific to OpenClaw.

### Stage 3: limited activation

- Enable AtMem recall for internal users or a small tenant cohort.
- Refuse access when tenant identity is ambiguous.
- Decide whether the agent continues without memory or stops when memory is
  unavailable. Document that policy and do not change it per request.
- Alert on incomplete turns, unmatched tools, integrity failures, latency/token
  anomalies, provider/model changes, and missing outcome receipts.

### Stage 4: production

- Set measurable acceptance thresholds and expand as you meet them.
- Run audit-chain verification and externally anchor checkpoints on a schedule.
- Test tenant export, deletion, backup expiry, key recovery, and disaster
  recovery regularly.
- Keep a versioned host-adapter contract and run a fresh evidence flight after
  every model SDK, provider, or agent-runtime upgrade.

## Go-live checklist

- [ ] Authenticated server identity determines tenant and subject.
- [ ] Tenant storage is isolated and paths use opaque identifiers.
- [ ] Exact injected context is correlated with the model response.
- [ ] Every tool request closes with success, error, timeout, or cancellation.
- [ ] Model/provider and token/latency telemetry are recorded.
- [ ] Consequential outcomes have independent receipts.
- [ ] Raw evidence has a retention limit and is encrypted where required.
- [ ] Forget returns a receipt and backup expiry is tested.
- [ ] Audit chains are verified and checkpoints are anchored externally.
- [ ] Restore and disaster recovery are tested.
- [ ] Customer-facing audit access is authenticated and tenant-filtered.
- [ ] Customers can read what each evidence record shows.

## What “full AtMem coverage” means today

With OpenClaw, AtMem supplies the automated shadow migration, Black Box hooks,
verified activation, dashboard, and restore workflow.

With a custom SaaS agent, AtMem supplies:

- the memory engine, with recall, provenance, lifecycle records, deletion receipts
  and integrity checks;
- generic shadow and active control, and workspace scopes for multiple agents;
- Black Box event storage, and flight inspection, export and acknowledgement;
- the CLI, dashboard, and MCP and Python interfaces.

Your host adapter must provide authenticated identity, accurate reports of what
reached the model, a completion for every tool call, telemetry, and independent
outcome evidence. Your SaaS must provide multi-tenant authentication and storage
isolation.
