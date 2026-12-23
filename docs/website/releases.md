# Releases

## Current stable release 2.9.1b11

AtMem 2.9.1b11 installs on a company computer: the Windows installer needs no administrator, Python or PowerShell. Your agent searches its memory before asking you about your preferences or earlier decisions, and saves a lasting preference without being asked. The atmem.ai dashboard shows a connected agent as running instead of "Not reporting". `atmem setup` ends with a short plain summary; `--json` keeps the full result. [AtMem 2.9.1b11 release notes](../releases/v2.9.1b11.md)

## Previous stable release 2.9.0

AtMem 2.9.0 gives a plain install the strongest AtMem. Learned semantic recall is built in: a local nomic-embed-text model, no API key, and on 470 LongMemEval questions it ranks the right past session first 90.5% of the time against Mem0's 86.7% with the same model. Your coding agents can search their past sessions across Claude Code, Codex, Gemini CLI, Antigravity, GitHub Copilot and Cursor. The memory store is encrypted by default, search is about 20 times faster, and `atmem discover` shows what your agents remember and who shares it. [AtMem 2.9.0 release notes](../releases/v2.9.0.md)

## Previous stable release 2.8.0

AtMem 2.8.0 focuses on three jobs: better recall, stopping poisoned memory, and keeping every agent under your control. Mem0 code works with a one-line import change. Facts are no longer dropped silently, recall understands paraphrases, and the default install needs only one dependency. AtBot, AtFlows, OpenClaw and Hermes are optional add-ons. [AtMem 2.8.0 release notes](../releases/v2.8.0.md)

## Previous stable release 2.7.0

AtMem 2.7.0 adds a write freeze to `atmem incident`. After containment, an agent that still has the poison in context can write it back; while the freeze is on, such writes are held on arrival, and corrections and unrelated writes are saved normally. [AtMem 2.7.0 release notes](../releases/v2.7.0.md)

## Previous stable release 2.6.0

AtMem 2.6.0 adds `atmem incident`. Start from a poisoned memory's id, some of its text, or the source it came from. AtMem finds the agents that were shown it and the later notes that repeat its wording, then holds them out of retrieval in one reversible step. Memories can now carry a `source_ref`. [AtMem 2.6.0 release notes](../releases/v2.6.0.md)

## Previous stable release 2.5.1

AtMem 2.5.1 fixes the LangChain/LangGraph and Pydantic AI quick starts, which failed on the first model call when no task was bound. It also adds a Claude Code plugin and clearer trace output. [AtMem 2.5.1 release notes](../releases/v2.5.1.md)

## Previous stable release 2.5.0

Context Receipts record what the gateway showed an agent. Trace identifies exposed agents and lets the owner hold later notes out of retrieval. [AtMem 2.5.0 release notes](../releases/v2.5.0.md)

For the OpenClaw status check after upgrading, run `atmem openclaw memory status`. Run `atmem control verify` to verify the connection.

## Previous stable release 2.4.0

AtMem 2.4.0 introduced source-specific read and write grants for agents sharing a gateway. [AtMem 2.4.0 release notes](../releases/v2.4.0.md)

## Other 2.3 releases

- [2.3.19](../releases/v2.3.19.md) added visible setup progress and workspace recovery.
- [2.3.18](../releases/v2.3.18.md) updated agent-first setup and Windows MCP.
- [2.3.17](../releases/v2.3.17.md) added agent-first context and governance.

## Previous stable release 2.3.16

[AtMem 2.3.16](../releases/v2.3.16.md) adds independently authorized agent handoffs, correction replay and source-linked engineering outcomes.


[AtMem 2.3.16b3 beta](../releases/v2.3.16b3.md) adds opt-in duplicate-read context reduction for the Python SDK.

## Previous stable release 2.3.15

[AtMem 2.3.15](../releases/v2.3.15.md) adds an explicitly invoked
[measured memory-adaptation study](../measured-memory-adaptation.md): objective
outcomes, frozen train/validation/test boundaries, simple memory baselines and
persistent cost ceilings. Governed RAG/MCP and verified feedback remain opt-in.

The historical [2.3.15b1](../releases/v2.3.15b1.md) introduced governed RAG/MCP,
independent per-action verification and feedback inspection.

## Previous stable: 2.3.14

[AtMem 2.3.14](../releases/v2.3.14.md) refreshes the local AtMem dashboard with the
AtMem.ai pink branding (light by default) and pins stable AtFlows 0.1.8,
legacy companion 0.1.1 and OpenClaw bridge 2.3.14. Memory behavior is unchanged.
Ordinary memory/context defaults are retained. Action-routing and standing-fact
research remain explicit opt-ins described in the release note.
The routed-v4 DolphinBench result is [479/600 (79.8%)](https://huggingface.co/datasets/atmem/dolphinbench-routed-v4-20261101),
recorded on its documented frozen research artifact.

## Historical releases

- [2.3.13](../releases/v2.3.13.md): Architecture Canvas dashboard and AtFlows 0.1.6.

- [2.3.12](../releases/v2.3.12.md): stable promotion with AtFlows 0.1.5.
- [2.3.11b1](../releases/v2.3.11b1.md): historical opt-in research candidate.
- [2.3.10](../releases/v2.3.10.md): bounded evidence discovery and its
  [promotion qualification](../releases/v2.3.10-qualification.md).
- [2.3.9](../releases/v2.3.9.md): shared coding memory.
- [2.3.8](../releases/v2.3.8.md): governed context and Hermes setup.

Historical artifacts retain their original versions and qualification limits.
Use current stable install commands unless reproducing a named older artifact.
