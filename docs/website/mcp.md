# MCP profiles

AtMem gives agents their memory through MCP servers. `atmem setup` adds the right one for you; this page is for
connecting by hand. Each answer from the memory server gets a signed [Context Receipt](context-receipts.md).

## Connect governed project memory

Create a scoped agent key in your AtMem.ai workspace, then run:

```sh
atmem connect --scope project:shared --out atmem.mcp.json
```

Enter the key privately, then add the generated `mcpServers.atmem` entry to your
host. The command checks the key and writes the configuration without the key in it. Use `--token-stdin` for automation.

Give each agent a separate key and Home. For agents on the same infrastructure,
use `--home /private/agent-a --db /private/project/memory.db` (with a different
Home for agent B) to share one memory. Two databases with the same scope name stay
separate; to share memory between computers, see [memory on your network](../network-memory.md).

Discover `memory_capabilities`, then use `memory_remember`, `memory_recall` and
`memory_list`. `governance_workspace` inspects access rules and administers keys
only when the enrolled key has the relevant delegated permission. See
[workspace governance](../governance-workspace.md) for the full contract.

## Embedded memory server
```bash
atmem mcp --db /path/to/memories.db --subject demo-user
```

The server opens the database you name. The program that starts it chooses the subject; never take the
subject from the text of a prompt. Two read-only tools show Context Receipts:

| Tool | Arguments | Result |
| --- | --- | --- |
| `receipts_status` | `{}` or an authorized `subject_id` | Issuance counts, local retention, failures and cloud sync state |
| `trace` | `{"record":"RECORD_ID"}` and optional `subject_id` | Which agents were shown the memory, and what they wrote later in the same sessions. You can also search by text. |

The same server lets agents search past sessions:

| Tool | Result |
| --- | --- |
| `search_history` | Past turns that match by words or meaning |
| `read_history` | One turn with the turns around it, several turns together, or a period, in date order |
| `check_draft` | What a text leaves out of the entries it relies on, what they do not contain, and your standing rules |
| `history_sessions` | Recent sessions, newest first |
| `query_history` | The rows of a read-only SQL query the agent wrote over past sessions and memories |
| `history_append` | Adds your app's own conversation |

See [session history](../session-history.md#write-your-own-searches) for the tables and rules.

Use the owner CLI for cloud Trace, quarantine and release. The strict argument proxy forwards the upstream tool catalog. The source gateway and the opt-in governed RAG server expose their own tool sets. [Context Receipts](context-receipts.md) · [Native tool inventory](../integration-guide.md#mcp)

## Host control server
```bash
atmem control mcp
```

For your own agent program. It asks AtMem for memory before each model call and reports
what it gave the model. See [the generic adapter contract](../generic-adapter.md).

## Operator server
```bash
atmem control operator-mcp
```

For administrators only. It can approve memory and change access, so do not give it to an
agent.

## Failure boundary
When a key is revoked or an identity does not match, the agent gets no memory, and AtMem records why.

## Official MCP Registry

AtMem is in the official MCP Registry as `io.github.aetna000/atmem`. A client with
`uvx` starts it like this:

```sh
uvx atmem==2.9.4b1 mcp --db /your/project/atmem.db --subject project:shared
```

A registry client accepting the manifest's database default passes `./atmem.db`. Running `atmem mcp` directly without `--db` uses `ATMEM_DB` or the memory database in AtMem Home. Use an explicit path in both the host and the receipt CLI to inspect the same store.

For a governed workspace, first use `atmem setup` with the owner's setup key
and load the generated MCP entries. They select the correct private agent Home,
database and access. The command above runs on its own, without atmem.ai.

The registry lists the memory server. Administration uses the separate `atmem-admin` entry that setup creates.
