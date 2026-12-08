# Connect your runtime

Choose the integration for your runtime. Each row describes the evidence its adapter can supply.

| Runtime | Start here | Important boundary |
| --- | --- | --- |
| Coding agents | [AtMem Code](../atmem-code.md) | Optional shared project memory; automatic hooks and on-demand MCP are separate |
| OpenClaw | [Setup](../openclaw-setup.md) | Supported hook profile includes full-fidelity multimodal capture |
| Hermes | [Setup](integrations/hermes.md) | Reversible isolated shadow mode by default; active recall and sharing are explicit |
| Pydantic AI | [Capability adapter](../framework-adapters.md#pydantic-ai) | Keeps framework history and model selection |
| LangChain / LangGraph | [Middleware](../framework-adapters.md#langgraph-and-langchain) | Keeps checkpoints and workflow state |
| Native memory MCP | [MCP profiles](mcp.md) | Signed Context Receipts cover supported tool responses |
| Source gateway | [Source grants](../source-gateway.md) | Each agent needs a grant for the source and operation |
| Custom host | [Generic adapter](../generic-adapter.md) | Host must report actual delivery truthfully |
| Python application | [Embedded memory](python.md) | Retrieval alone is not model-input evidence |
| HTTP application | [HTTP API](../http-api.md) | Local authentication and scope still apply |
| Context provider | [Delegation](../delegated-context-provider.md) | HMAC request auth and signed decisions |

## Before activation
Use persistent authenticated subject, agent and workspace identities. IDs supplied
by an untrusted prompt do not grant authority. Shadow mode observes and prepares
without injecting. Review [the control plane](../control-plane.md) before activation.

## Provider versus host
A host adapter delivers context to the model and reports lifecycle events.
A delegated provider chooses context for a registered scope. AtMem authenticates
the request, verifies the signed response and records authorization/delivery.
Provider delegation does not imply that the provider stores every agent session.

## Compatibility
AtMem 2.5.1 pairs with OpenClaw bridge 2.5.1 and installs the AtBot companion
`atmem-atbot==0.1.3`. AtFlows 0.1.8 is optional.

The locked OpenClaw
conformance profile uses 2026.8.1, not a promise about every future host.
Framework exact-delivery support does not imply the same durable multimodal capture
coverage as OpenClaw. See [release compatibility](../releases/v2.5.1.md).
