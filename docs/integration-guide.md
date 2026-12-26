# Integration guide

You can use AtMem from Python, over MCP, or through an adapter for your agent
framework. All of them use the same memory engine, which works with any model.

## Python

```python
from atmem import Memory

memory = Memory("memories.db")
memory.remember("user-1", "My preferred editor is Vim.", session_id="s1")
records = memory.recall("user-1", "preferred editor", limit=5)
report = memory.audit("user-1")
memory.close()
```

AtMem searches by meaning with a built-in local model, so you need no embedding
provider or API key. Until the model is downloaded, it matches keywords. See
[Semantic search](semantic-search.md) to choose another model.

## MCP

```bash
atmem mcp --db ~/.atmem/memories.db --subject user-1
```

| Tool | Purpose |
| --- | --- |
| `receipts_status` | Inspect issuance, retention, the last tree head and cloud sync status. |
| `trace` | Find agents shown a record and notes written after exposure. Use the owner CLI to quarantine or release notes. |
| `memory_capabilities` | Discover implemented context providers and storage boundaries; does not open stores or check instance health. |
| `governance_workspace` | Inspect or administer workspace policies and keys once enrolled and given permission on the server. It cannot reach payments or sign-in accounts. |
| `memory_remember` | Save authenticated text after policy and source checks. |
| `memory_observe` | Save a typed text observation of media the host controls; it starts in quarantine. |
| `memory_recall` | Older diagnostic search; its results are not approved for use in a prompt. |
| `memory_recall_decision` | Decide which memories may be used for a query and return the rechecked context. |
| `memory_form_episode` | Propose typed memories linked to their source from episode parts with digests; normal review and activation still apply. |
| `memory_get_record` | Read one stored record by ID. |
| `memory_get_source` | Read the source episode associated with a record. |
| `memory_recall_block` | Render recalled memories, up to a size limit, ready to add to context. |
| `memory_persona` | Render a short persona of the subject. |
| `memory_context_pack` | Render persona and recalled memories as one context pack that suits prompt caching. |
| `memory_capture` | Record an interpreted memory and bind it to source evidence. |
| `memory_list` | List stored memories and their lifecycle status. |
| `memory_forget` | Forget matching memories and return a receipt. |
| `memory_forget_artifact` | Forget all memory derived from one media file, identified by the digest of its exact bytes. |
| `memory_promote` | Approve a quarantined memory for recall. |
| `memory_audit` | Read the evidence timeline for a subject. |
| `memory_verify` | Verify audit and storage integrity. |
| `memory_graph_status` | Inspect the derived graph index. |
| `memory_graph_merges` | List graph merge proposals waiting for a reviewer. |
| `memory_graph_history` | Inspect graph entity and merge history. |
| `memory_log_action` | Bind a host action or response digest to the audit timeline. |
| `add_memory` | Mem0-style add: store text or `{role, content}` messages with optional `metadata`, `agent_id`, `run_id` and `expires_at`; reports anything not stored in `skipped`. |
| `search_memory` | Mem0-style search: relevance-scored memories with a default `threshold` of 0.1 and Mem0 `filters`. |
| `list_memories` | Mem0-style get_all: a user's active, unexpired memories, newest first, with optional `filters`. |
| `update_memory` | Correct one memory by id. The old version stops being used. |
| `forget_memory` | Forget one memory by id, with its earlier versions: the text is erased and a receipt stays. Mem0's name `delete_memory` is accepted too. |
| `get_profile` | Supermemory-style profile: a compact persona built live from active memories. |
| `search_history` | Search past agent sessions (Claude Code, Codex, other hosts and app conversations); each hit has a ref. |
| `read_history` | Read a past-session turn by ref with the turns around it, several refs together, or a period, in date order. |
| `check_draft` | Compare a text with the past-session entries it relies on before it is sent. |
| `history_sessions` | List recent past sessions, newest first. |
| `query_history` | Run your own read-only SQL over past sessions and saved memories, and keep searches to run again. |
| `history_append` | Add an app's conversation events to session history (idempotent per key). |

`memory_remember` also accepts `metadata`, `agent_id`, `run_id` and
`expires_at`; `memory_recall` and `memory_list` accept `filters`, `agent_id` and
`run_id`. The six Mem0- and Supermemory-style tools are in the default tool set and
use the same screening, quarantine, receipts and audit chain as the `memory_*`
tools. See [Mem0 compatibility](mem0-compatibility.md).

The four session-history tools are also in the default set. See
[Session history](session-history.md).

An MCP connection does not authenticate the user or show that returned context reached the model. The host must supply the authenticated identity and record the context it delivered and the response.

## Generic control adapter

```bash
atmem control shadow --host generic --memory-db ~/.atmem/memories.db
atmem control mcp
```

The generic host MCP records authenticated memory candidates, decides which context
may be used, confirms exactly what was shown, and records model, tool and turn
events. It starts in shadow mode and returns `inject: false` until an operator
activates it. `atmem control operator-mcp` covers search, review, verification,
export, acknowledgement, topology, activation and return to shadow. Run it only from
a trusted operator process.

The MCP process cannot see the model request. The host must report events accurately
and inject only the exact context AtMem authorized. See the
[generic adapter contract](generic-adapter.md).

## OpenClaw control adapter

```bash
atmem openclaw install
atmem control status
atmem control activate
atmem control restore
```

The OpenClaw adapter finds all native memory, copies its history and keeps it in sync
in shadow mode. It links prompts to responses, interprets memory with a model,
protects the native memory paths and verifies the gateway. `restore` puts the exact
native state back.

## Pydantic AI and LangGraph

AtMem has optional adapters for Pydantic AI and for LangChain agents running on
LangGraph. They capture and supply memory automatically. See the
[framework adapter guide](framework-adapters.md) for installation, identity,
capture, injection, exposure, tool, failure, and multi-agent examples.

## AtBot intelligence companion

AtBot is an optional add-on that uses a model to interpret memory. It is never
installed automatically. `pip install "atmem[atbot]==2.9.4b1"` installs
`atmem-atbot==0.1.3`. You choose the model and whether it may send data to a remote
provider.

AtBot is a separate package and runs as a separate process, so model frameworks
never load inside AtMem. Its source is in this repository under `packages/atbot`. To
install both from source:

```bash
# From this repository
python -m pip install -e './packages/atbot' -e '.'
atmem atbot setup
```

AtMem finds and calls AtBot over loopback. AtBot does not import AtMem or open its
database. When AtBot is unavailable, AtMem captures memory with its own rules and
continues hybrid retrieval.

## Building another host adapter

A complete adapter must implement:

1. authenticated user and session identity;
2. enumeration and verified copy of all existing host memory;
3. shadow synchronization without changing model context;
4. capture of what the user meant, using a model, instead of keyword matching on the transcript;
5. size-limited recall and proof of the context actually injected;
6. response/tool receipt binding;
7. atomic activation with capability checks;
8. restore material captured before mutation;
9. verified restore, including handling divergent files or state;
10. a report of any evidence the host cannot expose.

The generic adapter supplies the control and evidence protocol. Your adapter must
report accurately what it covers. Describe native-state
migration and restore as complete only when the host adapter also meets the
copy, mutation, and restore requirements above.
