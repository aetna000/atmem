# MCP profiles

Stable [2.3.16](../releases/v2.3.16.md) adds source-checked agent handoffs and a dashboard replay of a corrected run.
The installation examples below use the current stable package; optional feedback/study features require explicit setup.


MCP is a tool transport, not proof that a model received returned content.

## Connect governed project memory

Create a scoped agent key in your AtMem.ai workspace, then run:

```sh
atmem connect --scope project:shared --out atmem.mcp.json
```

Enter the key privately, then add the generated `mcpServers.atmem` entry to your
host. The command checks identity and access, activates the guard and generates
configuration without including the secret. Use `--token-stdin` for automation.

Give each agent a separate key and Home. For agents on the same infrastructure,
use `--home /private/agent-a --db /private/project/memory.db` (with a different
Home for agent B) to share the same store and permitted scope. Separate stores
are not synchronized by assigning the same scope name.

Discover `memory_capabilities`, then use `memory_remember`, `memory_recall` and
`memory_list`. `governance_workspace` inspects access rules and administers keys
only when the enrolled key has the relevant delegated permission. See
[workspace governance](../governance-workspace.md) for the full contract.

## Embedded memory server
```bash
atmem mcp --db /path/to/memories.db --subject demo-user
```

This process accesses the specified database. Its launcher must authenticate the
user and select an authorized subject. Do not take the subject from prompt text.
Use `receipts_status` to check issuance and `trace` to inspect exposure to a record. See the [Context Receipts guide](context-receipts.md) and [tool inventory](../integration-guide.md#mcp).

## Host control server
```bash
atmem control mcp
```

A custom host uses the governed preparation and lifecycle protocol. It must
report actual model-input delivery, not just that it fetched context.
See [the generic adapter contract](../generic-adapter.md).

## Operator server
```bash
atmem control operator-mcp
```

Reserve this for a trusted operator process. It exposes governance operations;
do not hand its capabilities to an ordinary agent merely to enable retrieval.

## Failure boundary
Identity mismatch, revoked access or an invalid delegated response must not broaden
scope. Investigate the recorded withholding/failure reason instead.

## Official MCP Registry

AtMem publishes native stdio server metadata as `io.github.aetna000/atmem` in
the official MCP Registry. The manifest pins the matching PyPI package version
and represents the `atmem mcp`, `--db` and `--subject` launch options. A client
with `uvx` can launch the pinned release as:

```sh
uvx atmem==2.4.0 mcp --db /your/project/atmem.db --subject project:shared
```

For a governed workspace, first use `atmem setup` with the owner's setup key
and load the generated MCP entries. They select the correct private agent Home,
database and authorized scope. The standalone launch above does not enroll an
agent or activate cloud governance. Each agent needs its own scoped credentials;
matching scope names alone do not synchronize databases on separate machines.

The listing exposes the native memory interface. Administration uses the separate
credential-bound `atmem-admin` profile configured by setup. Operator-only control
interfaces are not included in the registry launch configuration.

Releases validate `server.json`, publish PyPI first, authenticate to the registry
with GitHub OIDC, then verify the exact public version and launch settings through
the registry API. Registry discovery does not imply endorsement or automatic host
configuration.
