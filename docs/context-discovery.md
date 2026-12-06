# Discover context implementations

Inspect the context interfaces in your installed AtMem package without opening
your stores or contacting providers.

```sh
atmem provider capabilities --json
```

The memory MCP server also exposes a no-argument `memory_capabilities` tool.
Python consumers can call the same source of truth

```python
from atmem.contracts.context_capabilities import context_capabilities

inventory = context_capabilities()
```

Discovery lists native memory, document RAG, Mem0, LangGraph, Pydantic AI and
custom delegated context implementations. Storage backends are listed separately.
Mem0's adapter advertises retrieval only; that is not a write/delete interface.

No provider instances, credentials, records or external networks are inspected.
Health is `not_checked`. The response is not authorization, provider configuration,
proof of sharing or proof of host delivery. The inventory identifies the external governance control plane and its enrollment support. For current workspace entitlements and managed worker regions, use `atmem workspace entitlements --json`. [Source gateway](source-gateway.md) Existing initialization, trust registration,
identity/scope validation and per-operation authorization remain required.
