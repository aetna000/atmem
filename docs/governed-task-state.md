# Governed Task State

Durable memory answers *what do we know about this person?*. Governed Task State answers
*what is this agent doing right now, what is left, and is it allowed to finish?*

The two are kept apart so that temporary progress does not become permanent personal
memory. The host keeps its own conversation, checkpoints, planner and session state.
AtMem adds the current state of the work.

Governed Task State is **disabled by default**, for existing installations and new ones.
Upgrading AtMem does not turn it on.

## The shape of a task

A task has a stable id, an `AuthorityScope`, a versioned profile, a goal, a lifecycle, a
current revision and a policy generation. Its lifecycle is `open`, `paused`, `completed`,
`cancelled` or `expired`. The last three are final.

A task contains **items**, which are the units of work. Each item has one status:
`pending`, `ready`, `running`, `blocked`, `completed`, `skipped` or `failed`. It also has
dependencies, reasons for being blocked or skipped, evidence and an assurance class. A
task can also hold constraints and a checklist of sources to inspect.

Every state is an **immutable revision**. A change adds a new revision and leaves the
earlier one as it was.

## Who may do what

AtMem's code enforces this table. Permissions come from a role. A caller that names
itself administrator gains nothing.

| Actor | Read | Propose | Commit | Correct | Register profile | Lifecycle | Expire | Deliver | Delete |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AtMem authority | yes | yes | **yes** | yes | yes | yes | no | yes | yes |
| Scoped policy evaluator | no | no | no | no | no | no | **yes** | no | no |
| AtBot intelligence | yes | yes | no | no | no | no | no | no | no |
| Host agent | yes | yes | no | no | no | no | no | no | no |
| Operator | yes | yes | no | yes | no | yes | no | no | no |
| Administrator | yes | yes | no | yes | yes | yes | no | no | yes |
| Registered verifier | yes | yes | no | no | no | no | no | no | no |
| Auditor | yes | no | no | no | no | no | no | no | no |
| Delegated context provider | no | no | no | no | no | no | no | no | no |

**AtMem is the only role that commits**, so a model or host can propose a change but
cannot write one. **The policy evaluator holds `expire_task` and nothing else**, so an
expired task is always recorded as expired and never as cancelled by an agent or
overridden by an operator.

## Proposals, decisions, and the four outcomes

A proposal is a *typed delta* against an exact base revision. You cannot replace the
whole state, because that could overwrite work the proposer never saw. The available
operations are: set a phase, set an item's status, add an item, set item content, set a
blocker, add or satisfy a constraint, mark a source inspected and lock the schema.

Every workflow step AtMem sees has exactly one outcome:

| Outcome | Meaning |
| --- | --- |
| `accepted` | Valid and committed; the head advanced by exactly one revision. |
| `rejected` | Refused with a stable reason; the head did not move. |
| `conflict` | The base revision is stale. The proposal may be fine; the world moved. |
| `no_change` | Nothing actually differs. No new revision is written. |

A snapshot has a *semantic digest* that leaves out timestamps and revision details. Two
snapshots that mean the same thing have the same digest, so AtMem can answer
`no_change` without writing a revision.

Reason codes come from a fixed list, and a decision with an unknown code is rejected. You
can rely on the list in scripts.

## Concurrency

Every proposal that changes a task names its base revision.

- **Each revision has at most one accepted successor.** A unique index on
  `(task_id, parent_revision)` enforces this in the database.
- **A stale proposal is refused** with `stale_base_revision` and changes nothing. AtMem
  does not retry it for the proposer.

Sending the same idempotency key again returns the original decision and does not add a
revision. Reusing a key with a different delta is an error.

## Assurance: saying only what is actually known

Each role has a limit on the assurance it may claim:

| Role | Ceiling |
| --- | --- |
| AtBot intelligence | `model_interpreted` |
| Host agent | `host_reported` |
| Operator / administrator | `operator_confirmed` |
| Registered verifier | `independently_verified` |

When a host reports that its tool succeeded, that is useful evidence but not independent
proof. A model may not claim a verification it did not perform. When an item is marked
completed, AtMem records the strongest assurance behind the claim. A provenance query
reports `independently_verified: false` unless a registered verifier supplied it.

To complete an item, a proposal needs cited evidence or an actor whose assurance class is
high enough to make the claim alone.

## Expiry: two clocks that behave differently

A profile may set a maximum absolute age, a maximum no-progress age, or both. The rule
and a trusted UTC clock are fixed **when the task starts**. Editing a profile later does
not expire work that is already running.

- **Absolute age** runs from creation and continues while the task is paused, so a task
  cannot stay parked forever.
- **No-progress age** counts only active time. Finished pauses and any current pause are
  subtracted, so pausing work does not count as failing to progress.

Pause time is stored as a running total. It can be rebuilt from the immutable lifecycle
revisions for audit, and the two must agree.

AtMem checks expiry before a read, a list, a proposal and a lifecycle change, and during a
maintenance scan that is safe to repeat. A due task gets one `expired` revision that names
the rule and the time it was checked, and it is not delivered after that. Finished tasks
are not checked again.

## Task context: data at a model boundary

When an adapter is about to call a model and has an **exact task id**, AtMem builds a
UTF-8 block of limited size and delivers it once. The block is separate from standing
instructions and from recalled long-term memory.

**The block is data.** Task content comes from users, tools and models, and any of it may
look like a command. AtMem strips control characters, neutralizes sequences that look like
fences, flattens newlines so an item cannot forge a field, and wraps the block in a fence
that the content cannot produce. The opening text labels it as data. The host controls how
the model receives and uses it.

**The same task gives the same bytes.** Identical scope, revision, profile version, policy
generation and serializer version produce identical bytes and digest. The cache key uses
all five.

**The block is never cut short.** If it is over budget, whole optional fields are dropped
in the order the profile sets. If the required part still does not fit, AtMem withholds
the block with `task_context_budget_exceeded`.

### Selection is explicit

AtMem never guesses an active task from the scope and never chooses among open tasks.

| Situation | Reason code |
| --- | --- |
| No task id supplied | `task_context_selection_required` |
| Unknown, terminal, paused, or out-of-scope task id | `task_context_not_eligible` |
| Scope disabled | `task_state_disabled` |
| Scope in shadow mode | `task_state_shadow_mode` |
| Mandatory content over budget | `task_context_budget_exceeded` |

AtMem gives the same answer for an unknown task, a finished or paused one, and one that
belongs to someone else, so a caller cannot find out whether another scope's work exists.
A withheld block contains no task data and creates no record of delivery.

## Guards: what AtMem noticed

AtMem can see that an agent has repeated an equivalent action several times without
progress, that work is waiting on unfinished dependencies, or that an agent is trying to
finish with required items outstanding.

AtMem detects and explains these cases but does not stop the action, because the host
controls execution. `enforced` stays false unless an adapter reports that it blocked
something. No adapter does this today, and the runtime capability response says so.

Action fingerprints include the target, so repeating one action across different items
does not count as a stuck loop. The repeat window resets at the last accepted progress.

## Provenance

AtMem keeps four linked levels: task, field and item, transition, and delivery. Every value
records its source, actor, method, interpreter where there is one, assurance, time, the
revision that introduced it and the revision it replaced.

Corrections keep the earlier history. A provenance query answers in words before it shows a
hash:

> Changed by an accepted typed delta by an authenticated operator
> (ops@example.com) at 2026-09-05T12:31:00+00:00; confirmed by an authenticated
> operator. This replaced the value from revision 3.

## Observability

Three levels (overview, task detail and evidence) show lifecycle counts, transition
outcomes, reason-code counters, guard totals, latency distributions, prepared and exposed
context, freshness, overdue tasks and the integrity of the revision chain.

All of it is filtered by scope and contains no content. Goals, item titles, blocker text,
prompts and tool payloads do not appear in any snapshot.

## The CLI

```bash
# Nothing runs until a scope is explicitly enabled.
atmem task enable memories.db --subject user-1 --agent agent-1 --workspace ws-1

atmem task start memories.db --task-id task-1 --goal "Ship the migration" \
    --actor you@example.com --required-item review="Review the change" \
    --item notify="Notify the team" \
    --subject user-1 --agent agent-1 --workspace ws-1

atmem task list    memories.db --subject user-1 --agent agent-1 --workspace ws-1
atmem task show    memories.db task-1 --subject user-1 --agent agent-1 --workspace ws-1
atmem task health  memories.db --subject user-1 --agent agent-1 --workspace ws-1
atmem task verify  memories.db --subject user-1 --agent agent-1 --workspace ws-1

atmem task correct memories.db task-1 --actor you@example.com \
    --item review --status completed --reason "Reviewed offline" \
    --expected-revision 1 --yes \
    --subject user-1 --agent agent-1 --workspace ws-1

atmem task complete memories.db task-1 --actor you@example.com --yes \
    --subject user-1 --agent agent-1 --workspace ws-1
```

The exit codes are:

| Exit | Meaning |
| --- | --- |
| `0` | A successful read, an accepted action, or `no_change`. |
| `1` | Rejected, conflict, unavailable, or integrity outcome, with a typed reason code. |
| `2` | CLI usage or input-schema error. |

In `--json` mode, stdout receives exactly one JSON document, including for failures, so a
script can always parse it. Diagnostics go to stderr. Human mode shows the outcome first
and prints one `Next:` command. `cancel`, `correct`, `forget` and profile registration
require `--yes` when no terminal is attached. Without it, the command is refused.

`atmem task profile register` stores an immutable, versioned set of rules. It does not turn
that profile on or change an existing task. Registering the same version with different
rules is refused.

## The dashboard

Task information appears in the dashboard's existing workspaces when the runtime reports
the feature. Disabled, shadow, empty, conflict and finished states are explained in plain
language, and the card says whether any task context is reaching an agent.

Use **Settings → Governed task state** to enable or disable the agent/workspace scope
shown. Use the task card in Decisions to inspect checklists, lifecycle, context delivery
and linked flights. Before you enable a scope, a preview explains that only conversations
you have bound to a task can receive task context. Disabling a scope stops delivery and
keeps tasks, history and evidence. Both actions require a same-origin CSRF token, the exact
scope echoed back and your confirmation.

Every change shows its exact scope, task, revision and effect before you confirm.
**AtMem never retries a conflict automatically.** It shows you what changed, and you submit
a new request.

## Hosts and adapters

`AtMemAdapterIdentity` accepts an optional `task_id` when it is constructed, for backward
compatibility. Pydantic AI can override it for each run with `atmem_task_id`,
`atmem_turn_id` and `atmem_session_id` in native dependencies. LangGraph can supply the same
fields in `configurable` or runtime context. Without a task id, no task context is delivered
and AtMem does not look for an open task. `identity.for_task("task-1")` is the simplest
fixed binding.

Pydantic AI capabilities and LangGraph middleware check the digest, then add the task block
as a separate user-data message at each model call. They do not change dependencies, model
selection, tools, message history, graph state or checkpoints. They also link tool outcomes
and typed task observations to the bound task.

The OpenClaw bridge prepares and records the block in the same way. OpenClaw supplies no
`taskId`, so the bridge finds the task through a **conversation binding**, described below.
Older hosts and unbound conversations receive memory only. The bridge does not look for an
open task and does not report guard enforcement.

You can call AtBot through its authenticated loopback
`/api/companion/task-state/propose` route. It receives only the exact snapshot AtMem
authorized, and it cannot approve a change. AtMem checks the task ID, base revision,
referenced items/constraints/sources/phases, operation, assurance and policy against the
current revision. Only AtMem commits.

The runtime response reports which capabilities are available:

```json
"governed_task_state": true,
"governed_task_state_delivery": true,
"governed_task_guard_detection": true,
"governed_task_guard_enforcement": false
```

Some capabilities depend on the host. `governed_task_session_binding_adapters`,
`governed_task_host_proposal_adapters` and `governed_task_agent_delta_tool_adapters` list
the adapters that have each one. An adapter reads its own availability from these lists and
not from the global flags. Schemas, `docs/capabilities.json` and adapter replies follow the
runtime response.

`governed_task_guard_enforcement` comes from a registry. It is true only while at least one
adapter has registered a real way to block actions through
`atmem.task_state.enforcement.register_enforcer`, which requires a checkable
`blocked_actions()`. The registry is empty today, so the flag is false. It becomes true when
an enforcing adapter registers.

## Binding a conversation to a task

OpenClaw's plugin hooks tell AtMem the channel, session and run, but not the task. With a
**binding**, an operator says once that a conversation belongs to a task. AtMem records it
and looks it up on later turns. AtMem does not guess a task.

```bash
atmem task bind memories.db migrate \
  --subject user-1 --agent agent-1 --workspace ws-1 \
  --actor you@example.com --reason "drive the migration from this chat" \
  --host-type openclaw --session-key CONVERSATION --session-epoch GENERATION --yes
```

Inside OpenClaw, the owner can use `task_binding_status` to see what the current
conversation is bound to, without handling a session key.

**How AtMem finds the task.** It uses this fixed order:

1. The task id the host supplied.
2. An active binding for this exact conversation.
3. No task: context is withheld.

If the first two disagree, AtMem withholds context with `task_binding_conflict`, so that
someone can correct the wrong one.

**The binding key** is
`(subject, agent, workspace, host_type, session_key, session_epoch)`. The `task_id` is the
target and is not part of the key. Several conversations can therefore work on one task. To
point a conversation at another task, revoke the binding and register a new one. Each step
has its own authority, reason and evidence.

**Conversation resets.** `session_epoch` is the host's session generation. OpenClaw changes
`sessionId` when a conversation is reset, so a reused session key does not match an active
binding. Context is withheld with `task_binding_stale_session` until an operator confirms
again. A profile may also set `binding_lifetime_ms` as an extra expiry. It cannot replace
the session generation, because it does not notice a reset that happens before it runs out.
A host that supplies neither a generation nor a reliable session start is reported as unable
to bind.

**Missing identity fields.** OpenClaw declares `sessionId`, `sessionKey` and
`senderIsOwner` as optional. If part of the identity is missing, the request is refused. If
the owner signal is missing, the sender is treated as *not* the owner.

## Reporting progress from a host

A host can report progress in two ways.

**Observation.** The adapter submits one authenticated workflow step of limited size. It
says what it saw and does not propose a delta. AtMem authorizes the step, sends it to AtBot
for interpretation, and checks the returned delta against the current revision before it
commits. If AtBot is unavailable, AtMem records `no_change`.

**Explicit typed delta.** The model calls a tool that the host registered, naming an item
and its new status. In OpenClaw this tool is `task_report_progress`. Nothing is interpreted.
If the tool is not registered, the model cannot see it and the capability response does not
list it.

The adapter never creates a delta from a tool result by itself.

**A conversation may only write to its own task.** Each submission is resolved through its
own session, and its `task_id` must match the task that session resolves to. This also
applies to other tasks in the same scope. The refusal reads the same whether or not the
named task exists.

**What a host agent may do.** It may propose a change and request a lifecycle change. It may
not correct state, skip required work, cancel, delete, override policy, register a profile
or bind a session. AtMem refuses these *before* it looks at the delta content, so malformed
and well-formed requests get the same answer. The host lifecycle contract has no
cancellation.

**Disabled and shadow scopes.** A disabled scope refuses at once and reveals nothing. A
shadow scope evaluates the request fully and records the decision it would have made, but
commits nothing. Use shadow mode to rehearse.

**Idempotency** uses stable host identifiers such as a run id and a tool-call id. It never
uses payload content, a clock or random values. A retried hook, a duplicated tool result and
a replayed turn give one decision.

## Fallback

Task state works locally. Without AtBot, semantic services or a network, AtMem still
validates typed host and operator changes, records `no_change`, delivers the current state
and applies the completion checks. A failure does not widen scope, add progress, unlock a
schema or skip a check.

The offline `run_task_state_benchmark()` check covers ten status, lifecycle, guard, overflow
and instruction-containment cases using the production serializers and policy helpers. It
uses no model or network and returns a machine-readable report with a digest.

## Deletion and rollback

Forgetting a task removes its current state, revisions and their content, provenance,
proposals, steps and delivery records. A receipt remains with counts and a digest of the
goal, never the goal text. Deleting a subject clears its tasks along with its memory.

History can be erased this way but never rewritten. Database triggers stop any update to
revision and provenance rows.

The schema change only adds to the database, in migrations `0070`–`0077`. Existing columns
keep their shape. If an upgrade is interrupted, AtMem completes it the next time.

## Boundaries

- AtMem returns state, decisions, guards, and evidence. The host plans, schedules, selects
  and executes actions.
- Guard *enforcement* is unavailable. AtMem detects a problem, and the host decides whether
  to stop.
- A host-reported tool result is evidence, not independent proof. Stronger claims need a
  registered verifier.
- Text in task data that looks like an instruction is contained structurally, not
  semantically. It cannot break out of the block, but the model can still read it.
- The measured p95 below 25 ms covers single-writer transition and context overhead on the
  supported SQLite profile. It excludes model, tool and verifier time.
- Task progress is not saved as personal memory. To keep a fact, propose it through the
  normal memory path.
- AtMem cannot check from outside the host whether `sessionId`, `sessionKey` or the owner
  signal is filled in at runtime. If one is missing, access is refused.
- When no task was found, there is no delivery record. Those turns appear in health as a
  count of unbound conversations.
