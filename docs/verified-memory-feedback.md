# Verified memory feedback

The optional feedback tools let you inspect outcomes with their sources and review proposed
changes. They run separately from normal memory, retrieval and workspace access rules.

## Supported operations

- Retrieve and inspect documents, with access granted for each source and identity.
- Keep the outcome of each action and the results of independent checks.
- Review proposed feedback and inspect the source evidence.
- Export approved examples encrypted for a recipient.
- Delete registered copies and reconcile permissions after restoring a backup.

Automatic learned-policy activation is a research feature. The diagnostic evaluator does not
enable it. See the [governed RAG and MCP guide](governed-rag-and-mcp.md) for setup, exact
tools and access requirements.

## Implemented foundation

The offline baseline check validates an evaluation manifest before you use it. It checks the
fixed baseline identities and memory snapshot, the required actions and checks, the
separation of episodes and paraphrases, the time order, the resource limits and the
acceptance thresholds. A manifest cannot give itself permission, claim a measured result or
enable a paid call. The six included contract scenarios contain metadata only. See
`docs/benchmarks/verified-memory-feedback.md` for definitions.

## Hermes requirements

The Hermes feedback bridge needs a patched Hermes source tree. The patch applies to commit
`d0288be5b3330d2442e3907185b8e9d0958297bb`. Use the commit to identify the source, because
the package metadata always gives `hermes-agent` version `0.0.0`. See the
[patch and its instructions](../integrations/hermes/patches/README.md).
Apply it in a separate checkout, never over your installed Hermes.

A normal Hermes `pre_tool_call` hook can block a tool call, and a block wins over an approval
request. That hook alone is not enough to enforce feedback rules on unpatched Hermes:

- If hook dispatch raises an error, `_pre_tool_block` catches the `Exception` and returns
  `(None, ref.args)`. The tool then runs.
- If one hook checks the original arguments and another returns `modify`, the tool runs with
  the rewritten arguments, which the first hook did not check. This happens in
  `_get_pre_tool_call_directive_details`.

The patch adds a read-only `authorize_tool_call` check after the final changes to the
arguments. It blocks the call if dispatch or a callback fails, without ending the
conversation. It keeps earlier blocks, works on a separate copy of the inputs and refuses a
final decision that tries to modify them. This last hook does not issue or use up approvals.
The shared guarded dispatcher uses each approval once and records the intent to act.

The patched Hermes boundary was tested on macOS with Python 3.14.7. It has not been tested on
Linux or Windows, on other Hermes versions, or with tools outside this boundary.

`atmem.adapters.hermes.feedback_guard.HermesFeedbackGuard` works with the action-guard plugin
through the optional `register(ctx, feedback_guard=binding)` argument. The ordinary plugin
passes no binding and behaves as before. Run the checks below against your own Hermes source
before you activate a rule. Do not run Hermes with a temporary `HERMES_HOME` for these checks,
because its bootstrap can rewrite your global launchers.

## Reproduce the current checks

From a source checkout with test dependencies installed:

```sh
python -m pytest -q tests/test_feedback_baseline.py
HERMES_SOURCE=/path/to/reviewed/hermes-agent python -m pytest -q \
  tests/test_feedback_hermes_boundary_prerequisites.py
```

Without `HERMES_SOURCE`, the source checks are skipped. They fail if the commit differs or a
pinned file was changed. They use no user memory and make no paid calls. They run the pinned
functions with test substitutes and do not check a complete Hermes installation.

## Opt-in Hermes service bridge

Your application constructs a `HermesFeedbackGuard` with the same scoped `GuardedDispatcher`
that MCP uses, the root of the patched Hermes source and a trusted `session_resolver`. The
resolver links the host's session, task, turn and call identities to a scoped application
credential. It must not return a global owner credential or accept identity from tool
arguments. Register each covered tool through `binding.register_tool(owner_credential,
scope, tool=..., schema_version=..., schema=..., native_guard=...)`, then add it through the
action-guard plugin registration. AtMem does not install this automatically, load plugins
named by a model or capture credentials.

Before registration, the adapter checks the digests of five Hermes files and refuses a host
that does not match. All four host identities must be present. Each call goes through the
shared encrypted intent and idempotency records, reviewed rules, current sources and approval
check. The final hook checks the exact admitted arguments again and can be repeated safely.

A covered tool does not run if its arguments changed, the host blocked it, middleware was
skipped, the tool or batch is unknown, or a component is unavailable. Only tools that the
owner declares read-only bypass the proxy. Never declare a wrapper or write tool as read-only.
A protected call inside another protected call is refused. Calls through a runtime that is not
connected are not covered, and privileged code can still modify its own host or bypass the
adapter.

A write with an unknown result keeps the dispatcher hold. Repeating the call returns the
latest receipt and does not run it again. An optional trusted `approval_resolver` can supply
the ID of an approval that was already issued. The adapter never approves anything itself.
`binding.invocation(...)` gives your approval workflow the binding for an exact call.
`capabilities(session)` signs in again and lists only the tools registered in that scope. It
shows registration separately from qualification. Constructing this adapter does not change
the global task-state enforcement flag.

To test the bridge, use the Python environment of the patched Hermes. Set `PYTHONPATH` to this
checkout and its `tests` directory and run:

```sh
ATMEM_HERMES_CANDIDATE=/path/to/reviewed/candidate python -m pytest -q \
  tests/integration/test_feedback_hermes_installed.py
```

The test imports the real host modules and uses real encrypted AtMem state with test tool
effects. It never runs the Hermes CLI/bootstrap. It uses accepted receipts created for the
test, which the offline evaluator does not issue.

### Frozen comparison readback binding

Register the independent action reader before you freeze an evaluation. The freeze records the
exact registry generation and registration digest as well as the declared version. If you
change or revoke that registration, it can no longer be used for that comparison, even with
the same version string. A new evaluation needs a new frozen manifest identity.

An evaluation needs more than a successful action readback. Your trusted readback code must
inspect its independent backend journal and keep two things. The first is `evaluation_input`,
the original text, whose hash must match the frozen task input. The second is an `evaluation`
object with the exact `manifest_sha256`, `task_id`, `arm`, `input_sha256`,
`configuration_sha256`, `memory_sha256`, `versions`, `environment` and `evidence_contract`
values from the frozen manifest. The code must match those values to the actual execution and
must not copy labels supplied by the agent. The fields stay inside encrypted evidence, and
models have no API to upload scores. Missing or mismatched evidence is recorded as unknown.

The comparison keeps each outcome digest and its verification receipts as an encrypted
`evaluation_trial` row. Independent readbacks that contradict each other stay disputed. Trial
rows and the report share one size limit. It covers serialized data only and does not include
database, encryption, backup or filesystem use. Evaluation counters remain after cleanup. The
service issues diagnostic qualification receipts only.

### Direct canonical database restore

SQLiteStore's `restore_from` records a private, content-free restore marker next to the memory
database (or on the store itself for in-memory databases). The marker is `pending` before the
database is replaced and `complete` only after migration finishes. While a restore is pending,
FeedbackService blocks feedback for that store, including reconciliation. Retry the restore
from a snapshot you know is good.

After the restore completes, feedback stays blocked until the owner runs the scoped
restore-reconciliation SDK/CLI operation. This disables old grants, consents and approvals and
quarantines active policy. It does not approve reactivation. Normal recall stays available.

Backup and restore of an encrypted memory database use SQLCipher and the household's existing
key. The backup stays encrypted, so keep the household key and policy with your recovery
materials. A database-only backup is not a complete backup of the Home, evidence and accounts.
AtMem does not import a plaintext snapshot into an encrypted household. Changing keys or
replacing files directly needs a separate operator procedure. If you roll back the Home, keys,
restore markers and feedback evidence together, AtMem cannot detect it.
