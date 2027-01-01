# Shared AI memory with governance

AtMem gives your AI agents one shared memory, and gives you control of it. It does four things:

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
- **Session history.** Claude Code, Codex, Gemini CLI, Antigravity and Copilot
  search their own past sessions by words and by meaning, or with
  queries they write themselves. See the
  [session history guide](../session-history.md).

Your memory store is encrypted from the first run, and `atmem discover` shows
what all your agents remember, where it is stored and who shares it
([discover guide](../discover.md)). What is new: [AtMem 2.9.5](../releases/v2.9.5.md).

## Start with a working example
[Install and run your first memory](getting-started.md). The Python example runs
without an API key. Then [connect an agent](integrations.md), or pick
your situation from the [recipes](../recipes.md).

## Memory for one code project

AtMem Code lets your coding agents search a project's structure, earlier decisions
and test results. You can inspect what it keeps and move it, encrypted, to another
clone. Start with the [Code guide](../atmem-code.md).

To let an agent look up original source passages while it works, see
[evidence discovery](../evidence-discovery.md).

## Explore the documentation
- [Product portfolio](portfolio.md): AtMem, AtBots, AtFlows, AI Architect and AtSys, and where to find each one.
- [Getting started](getting-started.md): installation, first memory and troubleshooting.
- [AtBot](atbot.md): an optional helper that suggests and ranks memories.
- [AtFlows](atflows.md): see your model calls, tokens and costs on your own computer.
- [Integrations](integrations.md): OpenClaw, frameworks, MCP and delegated providers.
- [Reference](reference.md): commands, HTTP, retrieval, evidence and storage.
- [Examples](examples.md): small workflows you can run.
- [Releases](releases.md): changes, compatibility and upgrade instructions.

## What the records show
AtMem records the memory each agent was shown and what its program reported. A payment
or a message is confirmed by the system that sent it. See
[evidence and roles](evidence.md) to choose what is recorded.

These guides cover stable AtMem 2.9.5. See the [2.9.6b2 beta](../releases/v2.9.6b2.md) for Rust subscriptions, preference corrections and the shared broker. For an older version, read
[its release notes](releases.md).
