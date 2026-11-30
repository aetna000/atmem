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
See the [tool inventory](../integration-guide.md#mcp).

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
