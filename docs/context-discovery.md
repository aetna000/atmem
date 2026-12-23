# Discover context implementations

List the memory and context interfaces in your installed AtMem package. The command does not open your
stores or contact any provider.

```sh
atmem provider capabilities --json
```

The memory MCP server has a `memory_capabilities` tool that takes no arguments and returns the same list.
In Python:

```python
from atmem.contracts.context_capabilities import context_capabilities

inventory = context_capabilities()
```

The list covers AtMem's own memory, document RAG, Mem0, LangGraph, Pydantic AI and custom delegated context.
Storage backends are listed separately. The Mem0 adapter shown here retrieves only; it cannot write to or delete
from Mem0.

The command reads no credentials or records and makes no network calls, so health is always `not_checked`. It shows
what the package supports. To use a provider you still initialize it, register trust and grant a scope, and AtMem
authorizes every operation.

The list also names the atmem.ai governance service and says that you can enroll with it. For your workspace's
current limits and managed regions, run `atmem workspace entitlements --json`. See [Source gateway](source-gateway.md).
