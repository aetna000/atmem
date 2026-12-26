# Connect your runtime

For Claude Code, Claude Cowork, Codex, GitHub Copilot and Antigravity, one command connects
your agent: `atmem setup`. For another agent that uses MCP, it prints what to add. See [connect your agent](../install.md#connect-your-agent).

For everything else, choose a row:

| Runtime | Start here | Good to know |
| --- | --- | --- |
| Coding agents | [AtMem Code](../atmem-code.md) | Shared memory for one code project |
| OpenClaw | [Setup](../openclaw-setup.md) | Records text, images, audio and video |
| Hermes | [Setup](integrations/hermes.md) | Starts in shadow mode; you turn on recall and sharing |
| Pydantic AI | [Capability adapter](../framework-adapters.md#pydantic-ai) | Keeps framework history and model selection |
| LangChain / LangGraph | [Middleware](../framework-adapters.md#langgraph-and-langchain) | Keeps checkpoints and workflow state |
| Native memory MCP | [MCP profiles](mcp.md) | Each answer gets a signed Context Receipt |
| Source gateway | [Source grants](../source-gateway.md) | Each agent needs a grant for the source and operation |
| Custom host | [Generic adapter](../generic-adapter.md) | Your program reports what it gave the model |
| Python application | [Embedded memory](python.md) | Call memory directly from your code |
| HTTP application | [HTTP API](../http-api.md) | Uses local sign-in and access rules |
| Context provider | [Delegation](../delegated-context-provider.md) | Another provider chooses the context; requests and answers are signed |

## Before activation
OpenClaw and custom hosts start in shadow mode, where AtMem records and the agent gets no memory yet.
Take user, agent and workspace IDs from your sign-in, never from the text of a prompt. Then activate
[the control plane](../control-plane.md).

## Provider versus host
A host adapter gives the context to the model and reports what happened. A delegated provider chooses
the context. AtMem checks who is asking, verifies the signed answer and records the delivery. The
provider gets the requests you delegate to it, and no other sessions.

## Compatibility
AtMem 2.9.4b2 pairs with OpenClaw bridge 2.9.4-beta.2. The AtBot companion
`atmem-atbot==0.1.3` (`atmem[atbot]`) and AtFlows 0.1.8 are optional.

See the [release notes](../releases/v2.9.4b2.md).
