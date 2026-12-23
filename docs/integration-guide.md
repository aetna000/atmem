# Integration guide

AtMem separates the model-agnostic memory engine, a host-neutral control
contract, and automated host-specific adapters.

## Python

```python
from atmem import Memory

memory = Memory("memories.db")
memory.remember("user-1", "My preferred editor is Vim.", session_id="s1")
records = memory.recall("user-1", "preferred editor", limit=5)
report = memory.audit("user-1")
memory.close()
```

The canonical database remains usable without an external embedding provider.
By default AtMem creates a dependency-free local vector sidecar
automatically; installing a higher-quality local embedding provider is optional.

## MCP

```bash
atmem mcp --db ~/.atmem/memories.db --subject user-1
```

| Tool | Purpose |
| --- | --- |
| `receipts_status` | Inspect issuance, retention, the last tree head and cloud sync status. |
| `trace` | Find agents shown a record and notes written after exposure. Use the owner CLI to quarantine or release notes. |
| `memory_capabilities` | Discover implemented context providers and storage boundaries without opening stores or checking instance health. |
| `governance_workspace` | Inspect or administer workspace policies/keys when explicitly enrolled and granted server-side permission; never payments or sign-in accounts. |
| `memory_remember` | Admit authenticated text through policy and provenance checks. |
| `memory_observe` | Admit a typed, quarantined text observation of host-controlled media. |
| `memory_recall` | Legacy diagnostic search; its ranking does not authorize prompt injection. |
| `memory_recall_decision` | Return the shared governed retrieval decision and revalidated context package. |
| `memory_form_episode` | Form source-linked typed proposals from digest-bound episode parts; normal governance and activation still apply. |
| `memory_get_record` | Read one canonical record by ID. |
| `memory_get_source` | Read the source episode associated with a record. |
| `memory_recall_block` | Render bounded recall for direct context injection. |
| `memory_persona` | Render a bounded subject persona. |
| `memory_context_pack` | Render a cache-aware persona and recall context pack. |
| `memory_capture` | Record an interpreted memory and bind it to source evidence. |
| `memory_list` | List canonical memories and lifecycle status. |
| `memory_forget` | Delete matching memory and return a receipt. |
| `memory_forget_artifact` | Delete all memory derived from one exact media byte-stream digest. |
| `memory_promote` | Approve a quarantined memory for recall. |
| `memory_audit` | Read the evidence timeline for a subject. |
| `memory_verify` | Verify audit and storage integrity. |
| `memory_graph_status` | Inspect the derived graph index. |
| `memory_graph_merges` | List reviewer-gated graph merge proposals. |
| `memory_graph_history` | Inspect graph entity and merge history. |
| `memory_log_action` | Bind a host action or response digest to the audit timeline. |
| `add_memory` | Mem0-style add: store text or `{role, content}` messages with optional `metadata`, `agent_id`, `run_id` and `expires_at`; reports anything not stored in `skipped`. |
| `search_memory` | Mem0-style search: relevance-scored memories with a default `threshold` of 0.1 and Mem0 `filters`. |
| `list_memories` | Mem0-style get_all: a user's active, unexpired memories, newest first, with optional `filters`. |
| `update_memory` | Correct one memory by id. The old version stops being used. |
| `forget_memory` | Forget one memory by id, with its earlier versions: the text is erased and a receipt stays. Mem0's name `delete_memory` is accepted too. |
| `get_profile` | Supermemory-style profile: a compact persona built live from active memories. |
| `search_history` | Search past agent sessions (Claude Code, Codex, other hosts and app conversations); each hit has a ref. |
| `read_history` | Read a past-session turn by ref with the turns around it. |
| `history_sessions` | List recent past sessions, newest first. |
| `history_append` | Add an app's conversation events to session history (idempotent per key). |

`memory_remember` also accepts `metadata`, `agent_id`, `run_id` and
`expires_at`; `memory_recall` and `memory_list` accept `filters`, `agent_id` and
`run_id`. The five Mem0/Supermemory-style aliases are part of the default core
tool set and run through the same screening, quarantine, receipts and audit
chain as the `memory_*` tools. See [Mem0 compatibility](mem0-compatibility.md).

The four session-history tools are also in the default set. See
[Session history](session-history.md).

An MCP connection alone does not authenticate the user or prove that returned context reached the model. The host must supply authenticated identity and bind actual context delivery and response evidence.

## Generic control adapter

```bash
atmem control shadow --host generic --memory-db ~/.atmem/memories.db
atmem control mcp
```

The generic host MCP records authenticated memory candidates, returns a bounded
context decision, confirms exact exposure, and records model/tool/turn events.
It starts fail-closed in shadow and returns `inject: false` until an operator
activates it. Use `atmem control operator-mcp` only from a trusted operator
process for search, review, verification, export, acknowledgement, topology,
activation, and return-to-shadow actions.

The MCP process cannot observe the model request by itself. The host must emit
truthful events and inject only the exact context AtMem authorized. See the
[generic adapter contract](generic-adapter.md).

## OpenClaw control adapter

```bash
atmem openclaw install
atmem control status
atmem control activate
atmem control restore
```

The OpenClaw adapter automates the host-specific parts: complete native-memory
discovery, historical copy, ongoing shadow synchronization, prompt and response
binding, semantic model interpretation, native-path protection, gateway
verification, and exact native-state restore.

## Pydantic AI and LangGraph

AtMem ships optional automatic lifecycle adapters for Pydantic AI and
LangChain agents running on LangGraph. See the
[framework adapter guide](framework-adapters.md) for installation, identity,
capture, injection, exposure, tool, failure, and multi-agent examples.

## AtBot intelligence companion

AtBot is maintained in this repository under `packages/atbot`, but ships as a
separate process and wheel so model-framework dependencies never enter AtMem's
authority runtime:

```bash
# From this repository
python -m pip install -e './packages/atbot' -e '.'
atmem atbot setup
```

AtBot is an optional add-on: `pip install "atmem[atbot]==2.9.1b11"` installs `atmem-atbot==0.1.3`. Users explicitly choose a model and whether it may send data to a remote provider. The packages remain separate
wheels and processes, and AtMem authority code does not import AtBot.

AtMem discovers and calls AtBot over its loopback companion protocol. AtBot
does not import AtMem or open its database, and AtMem retains deterministic
capture and hybrid-retrieval fallback when the companion is unavailable.

## Building another host adapter

A complete adapter must implement:

1. authenticated user and session identity;
2. enumeration and verified copy of all existing host memory;
3. shadow synchronization without changing model context;
4. model-semantic capture of user intent rather than transcript keyword scraping;
5. bounded recall and proof of actual context injection;
6. response/tool receipt binding;
7. atomic activation with capability checks;
8. restore material captured before mutation;
9. verified restore, including handling divergent files or state;
10. explicit reporting of any evidence the host cannot expose.

The generic adapter supplies the control and evidence protocol; each implementation
is responsible for reporting its boundaries truthfully. Describe native-state
migration and restore as complete only when the host adapter also meets the
copy, mutation, and restore requirements above.
