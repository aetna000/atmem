# AtMem

<!-- mcp-name: io.github.aetna000/atmem -->

[![Version 2.9.0](https://img.shields.io/badge/version-2.9.0-blue)](./docs/releases/v2.9.0.md)
[![CI](https://github.com/aetna000/atmem/actions/workflows/ci.yml/badge.svg)](https://github.com/aetna000/atmem/actions/workflows/ci.yml)

**Shared memory for AI agent teams. Better recall. Poison stopped. Every agent under control.**

AtMem does four things:

| | What it does | Measured |
|---|---|---|
| **1. Better recall** | Gives agents the memories they need to act, not just to answer. Learned semantic search is built in: no API key, nothing leaves your computer. | Out of the box: the right past session ranked first **90.5%** of the time on 470 [LongMemEval](benchmarks/recall_parity/results/longmemeval-v1s-470.md) questions; Mem0 86.7% with the same embedding model. With AtMem's benchmark setup: **79.8%** task success on [DolphinBench](https://huggingface.co/datasets/atmem/dolphinbench-routed-v4-20261101) (479/600); Mem0 70.7% (424/600), same reader model. |
| **2. Stops poisoned memory** | One command finds a bad memory, every agent that was shown it and every later note that repeats it, and holds them all out of retrieval. A write freeze stops agents writing it back. | **144/144** poisoning incidents fully contained on [AtMem Bench](https://huggingface.co/datasets/atmem/atmem-bench-incident). Mem0, Supermemory and a basic store: 67–72 of 144. |
| **3. Every agent under your control** | Each agent gets its own key and access rules. Signed Context Receipts record which memories each agent was shown. | Per-agent keys, scopes and access requests; a receipt for every read. |
| **4. Session history** | Claude Code, Codex, Gemini CLI, Antigravity, Copilot and Cursor search their past sessions: earlier errors, commands and decisions. Facts you told them become memories, and a poisoned turn can be held out of every agent's search. | Reads the hosts' session files read-only, redacts secrets, keeps the index on your machine. A receipt for every history read. |

Results, methods and every trace: [atmem.ai/bench](https://atmem.ai/bench) ·
[AtMem Bench paper](https://atmem.ai/research/atmem-bench-incident.pdf).
The DolphinBench run used AtMem's routed retrieval profile with standing facts;
the LongMemEval head-to-head uses each system's default memory API with the
same nomic-embed-text embeddings and no LLM.

## Quick start

```bash
python -m pip install --upgrade atmem==2.9.0
```

The default install includes local semantic search. `atmem init` downloads
the built-in nomic-embed-text v1.5 embedding model once (about 523 MiB, pinned
and checksum-verified) and it runs on your computer: no API key, Ollama or
service needed. If Ollama already has `nomic-embed-text`, AtMem reuses it.
`atmem status` shows whether semantic search is on and which model it uses.

**With an AtMem.ai account (recommended for teams).** Create a setup key at
[atmem.ai/account](https://atmem.ai/account/) and run:

```bash
atmem setup --token-stdin --agent my-coding-agent --json
```

Your agent gets its own scoped identity and a ready MCP configuration. Pass
the key on stdin, through `ATMEM_API_KEY`, or a private credential file, never
as a command argument.

**Local only.** Run the memory MCP server against a local database:

```bash
atmem mcp --db ~/.atmem/memories.db --subject my-project
```

Or use it from Python. Coming from Mem0? Change the import; the calls are the same:

```python
from atmem import Memory  # was: from mem0 import Memory

m = Memory()
m.add("I am allergic to peanuts.", user_id="alex", metadata={"category": "health"})
hits = m.search("what food should I avoid?", filters={"user_id": "alex"})
print(hits["results"][0]["memory"])  # I am allergic to peanuts.
```

No API key, vector database or service needed: `search` ranks by meaning with
the built-in local embedding model. [Switch from Mem0](docs/mem0-compatibility.md)

## Stop a poisoned memory

```bash
atmem incident open --record RECORD_ID --contain   # find, hold and freeze
atmem incident open --text "words from the memory" --freeze
atmem incident release INCIDENT_ID                 # undo holds, lift the freeze
```

`incident open` starts from one clue: a record ID, text the memory contains,
or the source it came from. It follows Context Receipts to every session that
was shown the memory, sorts the notes those sessions wrote afterwards, and with
`--contain` holds the poison and its copies under one incident ID. Nothing is
deleted; `release` restores everything.

## Search your past sessions

```bash
atmem init --history yes             # index your agents' session history and connect them
atmem history search "E4211 deploy"  # or let the agent call search_history
```

AtMem asks before reading a host's sessions, never changes them, and removes
secrets before storing anything. Your own apps can add conversations with
`Memory().history.append(...)`. See the [session history guide](docs/session-history.md).

## See what your agents remember

```bash
atmem discover                     # agents, their memory, where it is stored and who shares it
atmem discover --usage --days 30   # what was actually read, written and called
```

Do you know what your AI agents remember, where they store it, who they share
it with, and how often they use it? `atmem discover` answers on one page, free,
local and read-only by default, whichever memory provider you use. It covers
Claude Code, Codex, Gemini CLI, Antigravity, Copilot, Cursor, OpenClaw and
Hermes, names memory providers such as Mem0, Zep, Supermemory and Letta, and
ends with the next steps worth taking. See the [discover guide](docs/discover.md).

## See what each agent was shown

```bash
atmem receipts timeline --since 2h   # every memory served, per agent
atmem trace RECORD_ID                # who saw this memory, and what they wrote next
```

Access rules, agent keys and requests for more access are managed from
[atmem.ai](https://atmem.ai/) or with `atmem governance` and `atmem gateway`.

## Core commands

| Command | Purpose |
|---|---|
| `atmem setup` / `atmem connect` | Give an agent its own key, scopes and MCP configuration |
| `atmem mcp` | Run the memory MCP server |
| `atmem remember` / `atmem recall` / `atmem search` / `atmem forget` | Work with memories directly |
| `atmem history` | Search past agent sessions; set up, exclude and forget |
| `atmem discover` | See what your agents remember, where, who shares it and how often (read-only) |
| `atmem incident` | Contain or release a poisoned memory or session turn |
| `atmem receipts` / `atmem trace` | See what each agent was shown |
| `atmem governance` / `atmem gateway` | Access rules and source connections |
| `atmem status` / `atmem verify` | Check the installation and memory integrity |

Run `atmem --help` for these and `atmem --help-all` for every command.

## Included and optional add-ons

**Included in the default install:** local semantic search (built-in
nomic-embed-text v1.5 on ONNX Runtime), encryption at rest on by default for
your memory store (SQLCipher), post-quantum key protection, and the Postgres,
pgvector and Qdrant storage backends. Nothing extra to install; each loads only
when used.

## Optional add-ons

Everything else is opt-in:

| Add-on | Install |
|---|---|
| Framework adapters (Pydantic AI, LangGraph, OpenAI Agents, CrewAI, Google ADK, smolagents) | `pip install 'atmem[pydantic-ai]'`, `'atmem[langgraph]'`, … |
| AtBot local intelligence companion | `pip install 'atmem[atbot]'`, then `atmem atbot setup` |
| OpenClaw and Hermes host bridges | `atmem openclaw install`, `atmem hermes install` |
| AtFlows telemetry | `pip install 'atmem[atflows]'`, then `atmem init --with-atflows` |
| ChatGPT app connector | `pip install 'atmem[chatgpt]'` |
| Team MCP server | `pip install 'atmem[team-mcp]'` |
| sentence-transformers embedders (alternative to the built-in model) | `pip install 'atmem[semantic]'` |

## Documentation

- [Full guide](docs/guide.md): every command, integration and option
- [Integration guide and MCP tools](docs/integration-guide.md)
- [Session history](docs/session-history.md)
- [See what your agents remember (`atmem discover`)](docs/discover.md)
- [Context Receipts](docs/website/context-receipts.md)
- [Every release and what it brings](docs/releases/README.md)
- [2.9.0 release notes](docs/releases/v2.9.0.md)
- [Switch from Mem0](docs/mem0-compatibility.md)
- Website and docs: [atmem.ai](https://atmem.ai/)

## License

[Apache License 2.0](LICENSE). Created and maintained by
[Javad Taghia](https://github.com/javadtaghia).
