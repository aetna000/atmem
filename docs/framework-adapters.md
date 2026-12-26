# Pydantic AI and LangGraph adapters

Pydantic AI and LangChain/LangGraph get automatic capture, recall, exact context
delivery and Black Box evidence, while OpenClaw also records exact prompts and
media and replays events that were not delivered.

The adapters handle capture, retrieval, injection, exposure proof, and lifecycle
evidence for you. They call AtMem directly and never call AtBot, the optional
companion that AtMem itself can use for inference and ranking.

Both adapters preserve the framework's own conversation history, checkpoints,
workflow state, tools, and model selection. AtMem adds cross-session
memory and lifecycle evidence. For these frameworks the evidence
holds digests and metadata. [Agent Black Box](agent-blackbox.md) explains what
each adapter records.

Delegated context is off until you enable a registration that matches the
authenticated scope. See [delegated context](delegated-context-provider.md).

## Install

Choose one framework or install both:

```bash
python -m pip install 'atmem[pydantic-ai]==2.9.4b2'
python -m pip install 'atmem[langgraph]==2.9.4b2'
python -m pip install 'atmem[frameworks]==2.9.4b2'
```

Initialize the generic control plane and register persistent agents before
running an adapter. Shadow mode captures and prepares previews but never injects
memory. Activate AtMem only after reviewing the dashboard:

```bash
atmem control shadow --host generic --memory-db ~/.atmem/memory.db
atmem dashboard
```

## Identity boundary

Every adapter instance needs an authenticated persistent identity. Session,
run, and turn IDs correlate evidence but never grant access:

```python
from atmem.adapters import AtMemAdapterIdentity

identity = AtMemAdapterIdentity(
    subject_id="customer-42",
    agent_id="support-agent",
    workspace_id="ws_support",
    session_id="conversation-17",
    user_id="authenticated-customer-42",
)
```

The identity must match the topology registered in AtMem. On a mismatch,
access is refused before any memory content is returned. `subject_id` selects native AtMem
memory; `user_id` is a distinct authenticated application principal used for
delegated-provider scope. Never derive it from prompt text, model output, or a
tool argument.

For applications whose principal changes per run, supply
`atmem_authenticated_user_id` through Pydantic AI dependencies or LangGraph's
trusted runtime context/configurable values. The adapters ignore a
generic `user_id` field. They also accept per-run `atmem_session_id` and
`atmem_turn_id`. These values are read without modifying framework state.

## Pydantic AI

Pydantic AI 2.x exposes native run, model-request, and tool-execution hooks.
Add AtMem's capability to the agent:

```python
from pydantic_ai import Agent

from atmem.adapters.pydantic_ai import PydanticAIAtMemAdapter
from atmem.control import ControlPlaneManager

manager = ControlPlaneManager()
memory = PydanticAIAtMemAdapter(manager, identity).capability()

agent = Agent(
    "openai:gpt-5-mini",
    capabilities=[memory],
)

result = agent.run_sync("What drink do I prefer?")
```

The capability captures the authenticated prompt once, prepares memory before
the model boundary, appends authorized memory as a user-data message, confirms
the exact exposure, and records model/tool completion or failure. It does not
modify the agent's dependencies or stored message history.

When an AtMem delegated-provider registration is enabled and matches the full
workspace/agent/user scope, this same capability delivers the provider's context:
AtMem sends an HMAC-authenticated request containing the exact prompt, verifies
the provider's signed decision, and appends an authorized `inject` as exactly one
unchanged `UserPromptPart`. If the provider withholds or fails, nothing is
appended, unless you enabled native fallback on the registration.

## LangGraph and LangChain

LangChain agents run on LangGraph and expose the model/tool lifecycle through
`AgentMiddleware`:

```python
from langchain.agents import create_agent

from atmem.adapters.langgraph import create_langgraph_middleware
from atmem.control import ControlPlaneManager

manager = ControlPlaneManager()
memory = create_langgraph_middleware(manager, identity)

agent = create_agent(
    model="openai:gpt-5-mini",
    tools=[...],
    middleware=[memory],
)

result = agent.invoke({
    "messages": [{"role": "user", "content": "What drink do I prefer?"}]
})
```

The middleware uses `before_agent`, sync/async model wrappers, sync/async tool
wrappers, and `after_agent`. It does not replace LangGraph state, checkpointing,
or its cross-thread store. Raw low-level `StateGraph` applications can use
`AtMemTurnLifecycle` from `atmem.adapters` around their existing entry, model,
tool, and terminal nodes. Both packaged adapters use this same lifecycle.

When a delegated registration matches, the middleware adds the context as one
unchanged `HumanMessage` in the sync or async model wrapper. Immediately before
calling the model handler, it checks that the accepted bytes occur as exactly one
complete message segment. It then confirms delivery and erases the temporary
context.

## Security and fallback behavior

- AtMem authorizes before any candidate content reaches AtBot or a framework.
- Adapters inject context only when `inject` is exactly `true`.
- Retrieved memory is added as data, never to the system prompt.
- Exposure is confirmed when the context reaches the model input.
- Delegated provider authorization and host delivery are separate Black Box
  events. They do not show whether the model used the context.
- A matching delegated turn is not saved to AtMem memory. A
  nonmatching scope continues through normal native capture and retrieval.
- Delegated failures with the default policy inject nothing. Native fallback is
  possible only when you set it on the provider registration, and it is labeled
  `atmem_fallback`.
- Shadow mode never injects or confirms exposure.
- AtBot failure falls back to AtMem's deterministic capture and hybrid ranking.
- MCP is also available for tools only. It cannot confirm by itself what reached
  the model.

## Other framework adapters

OpenAI Agents, Microsoft Agent Framework, Google ADK, smolagents and CrewAI use the shared `CallbackAtMemAdapter` boundary. Install only the matching optional extra. The `capabilities()` response lists what each adapter supports. MCP works for tools only: it does not see the exact model input or every tool and end-of-run event.
