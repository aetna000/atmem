# Examples you can try

## Set up AtMem for your situation
The [recipes](../recipes.md) cover one memory for all your agents, keeping clients
apart, two computers, a wrong memory and more, each with a local and an atmem.ai setup.

## No model or API key
Start with the [first-memory Python example](getting-started.md). It verifies both
a positive retrieval and separation between two subjects, then removes its temporary data.

## Follow a shared memory across agents

In the [three-agent receipt walkthrough](context-receipts.md#try-it-with-three-agents-on-one-laptop), one agent saves a fact, a second retrieves it and writes a note, and a third retrieves the note. Use Trace to inspect the recorded exposures and the owner CLI to hold or release the later note.

## Connect a real runtime
These examples require the corresponding installed host and configured model.
Your model provider may charge for them.
- [OpenClaw onboarding](../examples/onboarding/openclaw.md)
- [Pydantic AI lifecycle](../framework-adapters.md#pydantic-ai)
- [LangGraph lifecycle](../framework-adapters.md#langgraph-and-langchain)
- [HTTP onboarding](../examples/onboarding/http.md)

## Read an API exchange
This page sends no request.

```http
GET /v1/health
Authorization: Bearer <local-credential>
```

The response describes the local service health. Without a valid credential the
request is refused.
Use the [HTTP reference](../http-api.md) for the actual response contract and
[troubleshooting](troubleshooting.md) for authentication failures.

## Verify what reached a model
After a supported host turn, inspect Sessions in the local dashboard. Follow the
request, the memory the agent got, the model's answer and the tools it used. See the
[Agent Black Box](../agent-blackbox.md).

## Cleanup and side effects
The first-memory example deletes its temporary files automatically. Agent examples
create persistent memory/evidence and may call configured model services.
Return to shadow to stop future injection; this does not undo past tool actions.

## Measured memory adaptation (opt-in)

The [study guide](../measured-memory-adaptation.md) has an example that needs no model, and a
study on a public database that uses a paid model, with a spending limit.
