# AtMem product portfolio

The projects have separate responsibilities and installations.

| Product | What it does | Repository |
| --- | --- | --- |
| AtMem | Governed, scoped memory and encrypted evidence; final authority for memory and local accounts | [AtMem source](https://github.com/aetna000/atmem) |
| AtBots | Standalone Pydantic AI agent platform with private agent memory, workspaces, reusable connections and optional supervision | [AtBots source](https://github.com/aetna000/atbots) |
| AtFlows | Local LLM observability, traces and reported costs; optional evidence-review leads | [AtFlows source](https://github.com/aetna000/atflows) |
| AI Architect | Local application for designing and documenting software architecture | [AI Architect source](https://github.com/aetna000/atmem-ai-architect) |
| AtSys | Durable coding-task supervision, bounded recovery and independent acceptance checks | [AtSys source](https://github.com/aetna000/atsys) |

The optional `atmem[atbot]` extra installs `atmem-atbot==0.1.3` for model-assisted memory proposals. The separate AtFlows extra pins `atflows==0.1.8`. AtMem validates
proposals before changing governed memory. Installing standalone AtBots does
not replace the companion or grant authority over another agent's memory.

To start the installed AtFlows companion with AtMem dashboard sign-in, run `atmem init --with-atflows`. AtFlows also supports standalone accounts. AtMem's deterministic memory
path remains usable without a running model service. AtSys runs independently
of AtMem/AtFlows; AtBots connects its integrations explicitly. Native AtSys
workspace supervision supports macOS/Linux, not native Windows.

Start with [AtMem's first memory](getting-started.md), the
[AtBot companion setup](atbot.md), [AtFlows observability](atflows.md), or the
[AtBots platform guide](https://github.com/aetna000/atbots/blob/main/docs/agent-platform.md).
Review [integration boundaries](integrations.md) before connecting an agent.
