# Generic agent runtime adapter

AtMem's generic control plane starts in shadow mode. It records candidate
memory and agent-flight evidence, but `control_prepare` always returns
`inject: false` until an operator activates AtMem.

## Start the runtime and operator trust surfaces

```bash
atmem control shadow --host generic --memory-db ~/.atmem/memories.db
atmem control mcp
```

For a generic adapter, the host MCP offers these tools:

- Memory and evidence: `control_capture`, `control_sync_memory`,
  `control_prepare`, `control_exposure_shown`, `control_record_blackbox_event`
  and `control_status`.
- [Governed task state](governed-task-state.md): `control_prepare_task_context`,
  `control_task_exposure_shown`, `control_observe_task_step`,
  `control_propose_task_delta` and `control_request_task_lifecycle`.

It cannot approve memory, acknowledge findings, export evidence, or activate
AtMem.

Point `--memory-db` at the same database used by `atmem mcp`. Saved memories and
shadow candidates then appear together in dashboard, CLI, and operator MCP
search and audit views. If you omit the option in the Python API, AtMem creates a
separate database inside the control directory. Approving a shadow candidate
saves that exact reviewed fact to this database, and later context receipts use
its record ID. Rejecting it leaves no active record.

Operators use the CLI, the dashboard, or the operator MCP:

```bash
atmem control operator-mcp
atmem dashboard daemon start
```

The CLI and operator MCP both cover memory, flights, verification,
acknowledgement, topology, activation, and return to shadow. Installing an
adapter and running OpenClaw restore drills are separate commands for each
adapter.

## Turn contract

For every turn the adapter must:

1. assign stable `agent_id`, `workspace_id`, `session_id`, `run_id`, and
   `turn_id` values;
2. call `control_capture` for authenticated user memory candidates;
3. call `control_prepare` before the model request;
4. inject the returned context only when `inject` is exactly `true`;
5. call `control_exposure_shown` after placing that exact context in the model
   request;
6. emit `control_record_blackbox_event` for turn input, context disposition,
   model input/output, every tool request/completion, and turn termination;
7. attach an `outcome_id` when an independent system proves a consequential
   real-world result.

MCP carries memory and evidence but does not see the model request. Your runtime
hook must report accurately what reached the model.

## Multi-agent topology

```json
[
  {"agent_id":"main","name":"Main","workspace":"shared","is_default":true},
  {"agent_id":"research","name":"Research","workspace":"shared"},
  {"agent_id":"private","workspace":"private","parent_workspace":"shared"}
]
```

```bash
atmem control configure-agents agents.json
atmem control agents
```

Agents using the same workspace share a memory subject. Different workspaces
receive separate subjects. A nested workspace records its parent relationship
but remains isolated. A temporary child run may reuse an existing registered
workspace by reporting that workspace and subject; this does not create a new
memory scope. Register a child as an agent when it needs a stable
identity or its own persistent workspace. AtMem rejects agent/workspace/subject
combinations that point to different scopes and rejects cyclic nesting.

## CLI/operator MCP parity

The CLI and operator MCP cover:

- memory sync/status, search, review queue, record inspection, audit
  search/export, and review decisions;
- agent and workspace topology;
- adapter verification;
- flight list, verified detail, concise story, export, and acknowledgement;
- activation and return to shadow;
- portable flight evidence through CLI export or the returned MCP report.

The dashboard shows the same control state, evidence chains and memory records.

## Optional delegated context-provider mode

Use delegated mode when an external system must choose the context while AtMem
handles host delivery and flight evidence. The provider signs one inject or
withhold result for the exact run, turn, session, agent, user, and workspace.
AtMem records the provider's authorization separately from its own observation
that the host delivered the approved bytes.

OpenClaw, Pydantic AI and LangGraph have built-in exact delivery. Generic runtimes
can send the `control_prepare` binding fields and must confirm delivery of the one
exact segment themselves. See the
[delegated context-provider v1 contract](contracts/delegated-context-provider-v1.md)
for the schema, signed fixtures, replay rules, and conformance cases.

## Hermes and callback recipe

Create `CallbackAtMemAdapter(manager, identity, framework="hermes")`. Call `begin` after authenticating the run identity; replace the model message list with the value returned by `model_input`; mirror tool request/completion; record `model_output`; and always call `finish` in a `finally` block. Pass `cancelled=True` for cancellation and `error=exc` for failures. Use the returned context as it is; never rebuild it or inject it a second time.
