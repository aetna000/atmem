# Shared memory your agents can trust

AtMem gives your AI agents one shared memory. It does four things:

- **Better recall.** Learned semantic search is built in and runs on your
  machine, with no API key. Out of the box, AtMem ranks the right past session
  first for 90.5% of 470 LongMemEval questions; Mem0 reaches 86.7% with the
  same embedding model.
- **Stops poisoned memory.** `atmem incident open --contain` finds a bad
  memory, every agent that was shown it and every note that repeats it, and
  holds them all out of retrieval. On AtMem Bench it fully contains 144 of 144
  poisoning incidents.
- **Every agent under your control.** Each agent gets its own key and access
  rules, and signed [Context Receipts](context-receipts.md) record what each
  agent was shown.
- **Session history.** Claude Code, Codex, Gemini CLI, Antigravity, Copilot and
  Cursor search their own past sessions. See the
  [session history guide](../session-history.md).

Your memory store is encrypted from the first run, and `atmem discover` shows
what all your agents remember, where it is stored and who shares it
([discover guide](../discover.md)). What is new: [AtMem 2.9.1b11](../releases/v2.9.1b11.md).

## Start with a working example
[Install and run your first memory](getting-started.md). The Python example runs
without an API key. Then [connect an agent](integrations.md)
and follow its setup and activation instructions.

## Source-backed discovery

Use source-backed, read-only discovery in explicitly configured SDK or host
integrations. [Evidence discovery guide](../evidence-discovery.md)

## Shared coding memory

Optional AtMem Code connects source-backed project structure with searchable
coding experience. Share authorized project memory across agents, inspect what
was retained, and move encrypted project memory between clones. Start with the
[Code guide](../atmem-code.md).

## Explore the documentation
- [Product portfolio](portfolio.md): AtMem, AtBots, AtFlows, AI Architect and AtSys roles, source repositories and integration boundaries.
- [Getting started](getting-started.md): installation, first memory and troubleshooting.
- [AtBot](atbot.md): optional model-assisted memory proposals governed by AtMem.
- [AtFlows](atflows.md): local observability, optional shared login and evidence-review leads.
- [Integrations](integrations.md): OpenClaw, frameworks, MCP and delegated providers.
- [Reference](reference.md): commands, HTTP, retrieval, evidence and storage.
- [Examples](examples.md): small runnable workflows and expected results.
- [Releases](releases.md): changes, compatibility and upgrade instructions.

## Know what the evidence proves
AtMem retains what supported host boundaries supply. A successful tool return shows
what the host observed; confirming an external purchase or message needs evidence
from that system.
Missing historical content cannot be reconstructed from a hash.
Read [evidence and roles](evidence.md) before choosing a capture profile.

Guides describe stable package behavior and mark opt-in features. For older installations, read that version's release
notes and upgrade instructions; full historic guide sets are not published here.
