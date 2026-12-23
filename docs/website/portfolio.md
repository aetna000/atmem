# AtMem product portfolio

You can install and use each project on its own.

| Product | What it does | Repository |
| --- | --- | --- |
| AtMem | Shared memory for your agents, with access rules and a record of what each agent was shown | [AtMem source](https://github.com/aetna000/atmem) |
| AtBots | Standalone Pydantic AI agent platform with private agent memory, workspaces, reusable connections and optional supervision | [AtBots source](https://github.com/aetna000/atbots) |
| AtFlows | Local LLM observability, traces and reported costs; links to the AtMem record of the same session | [AtFlows source](https://github.com/aetna000/atflows) |
| AI Architect | Local application for designing and documenting software architecture | [AI Architect source](https://github.com/aetna000/atmem-ai-architect) |
| AtSys | Keeps long coding tasks running, recovers them after a failure and checks the result | [AtSys source](https://github.com/aetna000/atsys) |

`pip install 'atmem[atbot]'` adds AtBot 0.1.3, which suggests and ranks memories; AtMem checks each suggestion.
AtBots is a different project: a platform for building agents. `pip install 'atmem[atflows]'` adds AtFlows 0.1.8.
Run `atmem init --with-atflows` to start it with your AtMem sign-in.

AtSys runs without AtMem or AtFlows. It supervises tasks on macOS and Linux.

Start with [AtMem's first memory](getting-started.md), the
[AtBot companion setup](atbot.md), [AtFlows observability](atflows.md), or the
[AtBots platform guide](https://github.com/aetna000/atbots/blob/main/docs/agent-platform.md).
Review [integration boundaries](integrations.md) before connecting an agent.
