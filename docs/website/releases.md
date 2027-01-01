# Releases

## 2.9.6b2 beta

[AtMem 2.9.6b2](../releases/v2.9.6b2.md) adds local and distributed memory subscriptions. It also improves preference corrections, containment of blocked account numbers and access to encrypted chat history. Classic remains the default.

## 2.9.6b1 beta

[Shared records and delivery receipts](../releases/v2.9.6b1.md) are opt-in.

## 2.9.5, current release

AtMem 2.9.5 lets a correction through while the wrong memory is held. In a test with 12 real corrections, all 12 are found and every exact repeat of the old value stays hidden. An agent is told when a save is held, and `atmem incident allow` shows one held memory again. [AtMem 2.9.5 release notes](../releases/v2.9.5.md)

## 2.9.4

AtMem 2.9.4 keeps open chats up to date when you change something in another one, including Codex and Claude Cowork on Windows. You can let an agent read shared memory without changing it, connect your own Mem0 server, and find a poisoned memory in every workspace with one command. The AtMem you installed last is the one that runs, and an ended key is reported. [AtMem 2.9.4 release notes](../releases/v2.9.4.md)

## 2.9.3

AtMem 2.9.3 lets your agents search past chats by meaning and with read-only SQL they write themselves. You choose which projects each workspace can search. The write freeze now holds shortened repeats of a blocked memory, and new recipes cover eight common situations. [AtMem 2.9.3 release notes](../releases/v2.9.3.md)

## 2.9.2

AtMem 2.9.2 installs with every extra on Python 3.15 and has clearer documentation. It includes everything in 2.9.1. [AtMem 2.9.2 release notes](../releases/v2.9.2.md)

## 2.9.1

AtMem 2.9.1 gives Claude Code, Codex, GitHub Copilot and Antigravity your current memory with each message, so an open chat knows what you changed in another one. `atmem setup` connects more agents with one command, a Windows installer works without an administrator, Python or PowerShell, and you can see, correct or forget any memory by its ID. Workspace memory is encrypted. [AtMem 2.9.1 release notes](../releases/v2.9.1.md)

## 2.9.0

AtMem 2.9.0 gives a plain install the strongest AtMem. Learned semantic recall is built in: a local nomic-embed-text model, no API key, and on 470 LongMemEval questions it ranks the right past session first 90.5% of the time against Mem0's 86.7% with the same model. Your coding agents can search their past sessions across Claude Code, Codex, Gemini CLI, Antigravity and GitHub Copilot. The memory store is encrypted by default, search is about 20 times faster, and `atmem discover` shows what your agents remember and who shares it. [AtMem 2.9.0 release notes](../releases/v2.9.0.md)

## 2.8.0

AtMem 2.8.0 focuses on three jobs: better recall, stopping poisoned memory, and keeping every agent under your control. Mem0 code works with a one-line import change. Facts are no longer dropped silently, recall understands paraphrases, and the default install needs only one dependency. AtBot, AtFlows, OpenClaw and Hermes are optional add-ons. [AtMem 2.8.0 release notes](../releases/v2.8.0.md)

## 2.7.0

AtMem 2.7.0 adds a write freeze to `atmem incident`. After containment, an agent that still has the poison in context can write it back; while the freeze is on, such writes are held on arrival, and corrections and unrelated writes are saved normally. [AtMem 2.7.0 release notes](../releases/v2.7.0.md)

## 2.6.0

AtMem 2.6.0 adds `atmem incident`. Start from a poisoned memory's id, some of its text, or the source it came from. AtMem finds the agents that were shown it and the later notes that repeat its wording, then holds them out of retrieval in one reversible step. Memories can now carry a `source_ref`. [AtMem 2.6.0 release notes](../releases/v2.6.0.md)

## 2.5.1

AtMem 2.5.1 fixes the LangChain/LangGraph and Pydantic AI quick starts, which failed on the first model call when no task was bound. It also adds a Claude Code plugin and clearer trace output. [AtMem 2.5.1 release notes](../releases/v2.5.1.md)

## 2.5.0

Context Receipts record what the gateway showed an agent. Trace identifies exposed agents and lets the owner hold later notes out of retrieval. [AtMem 2.5.0 release notes](../releases/v2.5.0.md)

For the OpenClaw status check after upgrading, run `atmem openclaw memory status`. Run `atmem control verify` to verify the connection.

## 2.4.0

AtMem 2.4.0 introduced source-specific read and write grants for agents sharing a gateway. [AtMem 2.4.0 release notes](../releases/v2.4.0.md)

## Other 2.3 releases

- [2.3.19](../releases/v2.3.19.md) added visible setup progress and workspace recovery.
- [2.3.18](../releases/v2.3.18.md) updated agent-first setup and Windows MCP.
- [2.3.17](../releases/v2.3.17.md) added agent-first context and governance.

## 2.3.16

[AtMem 2.3.16](../releases/v2.3.16.md) adds agent handoffs, corrections that carry over to later work, and engineering outcomes linked to their source.

## 2.3.15

[AtMem 2.3.15](../releases/v2.3.15.md) adds governed RAG and MCP, verified feedback, and a
[study guide](../measured-memory-adaptation.md) for measuring whether memory instructions help your agent.

## 2.3.14

[AtMem 2.3.14](../releases/v2.3.14.md) gives the local dashboard its light AtMem.ai design and adds AtFlows 0.1.8.

## Earlier releases

- [2.3.13](../releases/v2.3.13.md): Architecture Canvas dashboard.
- [2.3.12](../releases/v2.3.12.md): AtFlows 0.1.5.
- [2.3.10](../releases/v2.3.10.md): evidence discovery ([test record](../releases/v2.3.10-qualification.md)).
- [2.3.9](../releases/v2.3.9.md): shared coding memory.
- [2.3.8](../releases/v2.3.8.md): governed context and Hermes setup.
