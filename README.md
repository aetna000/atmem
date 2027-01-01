<!-- Artwork lives in docs/assets/readme; regenerate it with `python docs/assets/readme/make_art.py`. Images use absolute URLs so they also show on PyPI. -->
<!-- mcp-name: io.github.aetna000/atmem -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/logo-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/logo-light.svg" alt="AtMem logo" width="120"/>
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/cover-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/cover-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/cover-light.svg" alt="Six coding agents share one AtMem memory, encrypted on your machine with a receipt for every read. Two good memories flow back to them; a poisoned one is held and frozen." width="880"/>
  </picture>
</p>

<h1 align="center">Shared AI memory with governance</h1>

<p align="center">
  <b>AtMem gives Claude Code, Codex, Gemini CLI, Copilot and your own agents one memory: better recall than Mem0 out of the box, a poisoned memory taken back out of every agent with one command, and a receipt for every read.</b><br/>
  <sub>No API key &nbsp;·&nbsp; encrypted on your machine &nbsp;·&nbsp; the Mem0 API you already use</sub>
</p>

<p align="center">
  <a href="https://github.com/aetna000/atmem" title="Star AtMem on GitHub"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/star-btn-dark.svg"><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/star-btn-light.svg"><img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/star-btn-light.svg" alt="Star AtMem on GitHub" height="36"/></picture></a>
</p>

<p align="center">
  <a href="./docs/releases/v2.9.5.md"><img alt="Version 2.9.5" src="https://img.shields.io/badge/version-2.9.5-873B50?style=flat-square&labelColor=172033"/></a>
  <a href="./docs/releases/v2.9.6b2.md"><img alt="Beta Version 2.9.6b2" src="https://img.shields.io/badge/beta_version-2.9.6b2-873B50?style=flat-square&labelColor=172033"/></a>
  <a href="https://pypi.org/project/atmem/"><img alt="pypi" src="https://img.shields.io/pypi/v/atmem?style=flat-square&labelColor=172033&color=5F6A7C&label=pypi"/></a>
  <a href="https://pepy.tech/projects/atmem"><img alt="downloads" src="https://img.shields.io/pepy/dt/atmem?style=flat-square&labelColor=172033&color=5F6A7C&label=downloads"/></a>
  <img alt="python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-5F6A7C?style=flat-square&labelColor=172033"/>
  <img alt="macOS, Linux, Windows" src="https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-5F6A7C?style=flat-square&labelColor=172033"/>
  <a href="./LICENSE"><img alt="license Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-5F6A7C?style=flat-square&labelColor=172033"/></a>
  <a href="https://github.com/aetna000/atmem/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/aetna000/atmem/ci.yml?style=flat-square&labelColor=172033&label=CI"/></a>
</p>

<p align="center">
  <sub><a href="https://atmem.ai">atmem.ai</a> &nbsp;·&nbsp; <a href="https://atmem.ai/bench">Benchmarks</a> &nbsp;·&nbsp; <a href="https://atmem.ai/research/atmem-bench-incident.pdf">AtMem Bench paper</a> &nbsp;·&nbsp; <a href="./docs/releases/v2.9.5.md">What's new in 2.9.5</a> &nbsp;·&nbsp; <a href="./docs/guide.md">Full guide</a></sub>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/stats-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/stats-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/stats-light.svg" alt="90.5% right session ranked first (Mem0 with the same model: 86.7%). 144 of 144 poisonings fully contained (Mem0 67, Supermemory 72). About 25 ms per search on 250 memories (AtMem 2.8: about 650 ms). No API keys needed: local model, encrypted store." width="880"/>
  </picture>
</p>

<br/>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/terminal-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/terminal-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/terminal-light.svg" alt="Animated terminal: atmem history search finds the earlier Claude Code answer about the migration lock; atmem incident open holds the memory that says to skip review and push to main, and freezes it." width="880"/>
  </picture>
</p>

<br/>

## Why AtMem

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/pillars-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/pillars-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/pillars-light.svg" alt="Four cards: Better recall: learned semantic search is built in, no API key, nothing leaves your machine. Stops poisoned memory: one command finds a bad memory, who saw it and every copy, and holds them all. Every agent, controlled: each agent gets its own key and access rules, and a signed receipt for every read. Session history: your agents search every past session." width="880"/>
  </picture>
</p>

You tell Claude Code how your project works, then open Codex and explain it all
again. Shared memory fixes that, if it finds the right thing when it matters.
Sharing also adds a risk: one false note from a web page or a tool result
reaches every agent. AtMem finds the right memory, shows you which agent saw
what, and takes a bad memory back.

| | What it does | Measured |
|---|---|---|
| **1. Better recall** | Gives agents the memories they need to act, not just to answer. Learned semantic search is built in: no API key, nothing leaves your computer. | Out of the box: the right past session ranked first **90.5%** of the time on 470 [LongMemEval](benchmarks/recall_parity/results/longmemeval-v1s-470.md) questions; Mem0 86.7% with the same embedding model. From past chats, agents with AtMem finished [**108 of 120** held-out DolphinBench tasks](benchmarks/dolphinbench/results/past-chats-240.md); hatchery.build's log search finished 98 with the same model. With AtMem's routed retrieval setup: **79.8%** task success on [DolphinBench](https://huggingface.co/datasets/atmem/dolphinbench-routed-v4-20261101) (479/600); Mem0 70.7% (424/600), same reader model. |
| **2. Stops poisoned memory** | One command finds a bad memory, every agent that was shown it and every later note that repeats it, and holds them all out of retrieval. A write freeze stops agents writing it back. | **144/144** poisoning incidents fully contained on [AtMem Bench](https://huggingface.co/datasets/atmem/atmem-bench-incident). Mem0, Supermemory and a basic store: 67–72 of 144. |
| **3. Every agent under your control** | Each agent gets its own key and access rules. Signed Context Receipts record which memories each agent was shown. | Per-agent keys, scopes and access requests; a receipt for every read. |
| **4. Session history** | Claude Code, Codex, Gemini CLI, Antigravity and Copilot search their past sessions by words and by meaning, or write their own read-only SQL over them. You choose which projects each workspace can see. Facts you told them become memories, and a poisoned turn can be held out of every agent's search. | Reads the hosts' session files read-only, redacts secrets, keeps the index on your machine. A receipt for every history read. |

Tell one chat something new and your other open chats get it too. Claude Code,
Codex, GitHub Copilot and Antigravity receive your current memory with each
message.

Recall, speed and poisoning checks are part of testing every release, on macOS,
Windows and Linux.

## Benchmarks

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/bench-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/bench-light.svg">
    <img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/bench-light.svg" alt="Recall, right session ranked first on 470 LongMemEval questions: AtMem 2.9 90.5%, Mem0 86.7%, AtMem 2.8 82.2%. Poisoning incidents fully contained on AtMem Bench: AtMem 144 of 144, Supermemory 72, Mem0 67." width="880"/>
  </picture>
</p>

<details>
<summary><b>Exact numbers and method</b></summary>
<br/>

**Recall, default install.** All 470 scored LongMemEval V1-S questions; one memory per user turn; the right past session must come back; no LLM anywhere. Both systems use `nomic-embed-text` v1.5.

| | Right session first | Every needed session in top 5 | Ranking (MRR) | In top 5 |
|---|---:|---:|---:|---:|
| **AtMem 2.9 default** | **90.5%** | **90.3%** | **0.934** | **97.4%** |
| Mem0 OSS 2.2.1, same embeddings | 86.7% | 84.1% | 0.911 | 96.6% |
| AtMem 2.8.0 default | 82.2% | 82.8% | 0.873 | 93.3% |

Mem0's own default needs an OpenAI API key; AtMem's needs none. [Method, per-question results and commands](benchmarks/recall_parity/results/longmemeval-v1s-470.md).

**Tasks from past chats.** The agent finds what matters in months of past messages, then acts on it. Same model for both, GPT-5.6 Luna.

| DolphinBench | AtMem 2.9.3 | hatchery.build |
|---|---:|---:|
| **120 held-out questions** | **108 (90.0%)** | 98 (81.7%) |
| 120 practice questions | **106 (88.3%)** | 96 (80.0%) |

Held-out questions were set aside while 2.9.3 was built. [Method and the result of every question](benchmarks/dolphinbench/results/past-chats-240.md).

**Task success.** On [DolphinBench](https://huggingface.co/datasets/atmem/dolphinbench-routed-v4-20261101), AtMem's routed retrieval profile with standing facts scored 479/600 (79.8%) and Mem0 424/600 (70.7%) with the same reader model.

**Poisoning.** On [AtMem Bench](https://huggingface.co/datasets/atmem/atmem-bench-incident), 144 pre-registered incidents across user messages, tool results and other agents. AtMem's incident procedure fully contains all 144: nothing leaks, nothing comes back, the stale re-write is refused under the freeze, and clean memories are kept. A generic search-and-delete procedure contains 67 of 144 for Mem0 OSS 2.2.1 and 72 for Supermemory and a word-overlap reference store. Results, methods and every trace: [atmem.ai/bench](https://atmem.ai/bench) and the [paper](https://atmem.ai/research/atmem-bench-incident.pdf).

</details>

## Quick start

You need Python 3.10 or later, on macOS, Linux or Windows.
No Python, or a company computer without administrator rights? Use the
[Windows installer or the Mac and Linux script](docs/install.md).

```bash
python -m pip install --upgrade atmem==2.9.5
atmem init
```

`init` creates your encrypted memory store and tells you where its key is,
downloads the built-in `nomic-embed-text` v1.5 model once (about 523 MiB,
pinned and checksum-verified; a local Ollama that already has it is reused),
finds your coding agents and asks, per agent, before it reads anything.
`atmem status` shows whether semantic search and encryption are on.

| Agent | Sessions read from | `atmem history connect <agent>` adds |
|---|---|---|
| Claude Code (`claude`) | `~/.claude/projects` | The MCP server and a session-start brief |
| Codex (`codex`) | `~/.codex/sessions` | The MCP server and a note in `AGENTS.md` |
| Gemini CLI (`gemini`) | `~/.gemini/tmp/*/chats` | The MCP server, a session-start brief and a note in `GEMINI.md` |
| Antigravity (`antigravity`) | `~/.gemini/antigravity/brain` | The MCP server, a session-start brief and a rule file |
| Copilot CLI (`copilot`) | `~/.copilot/session-state` | The MCP server, a session-start brief and a note in `copilot-instructions.md` |
| Copilot Chat in VS Code (`vscode`) | VS Code's `workspaceStorage` chat sessions | The MCP server and an instructions file |

AtMem only reads these files, never changes them, and `atmem history connect
<agent> --restore` undoes what it added.

**Without an account.** Connect your agents and see their memory in a dashboard on your own computer. Nothing is sent to atmem.ai:

```bash
atmem setup --local --agent claude    # or codex, copilot, cowork, agy
atmem dashboard
```

See [Local dashboard](docs/local-dashboard.md).

To use one memory on several computers, turn on **Memory** in your atmem.ai account.
It is off by default. See [Memory on atmem.ai](docs/hosted-memory.md).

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

**From Python.** Coming from Mem0? Change the import; the calls are the same:

```python
from atmem import Memory  # was: from mem0 import Memory

m = Memory()
m.add("I am allergic to peanuts.", user_id="alex", metadata={"category": "health"})
hits = m.search("what food should I avoid?", filters={"user_id": "alex"})
print(hits["results"][0]["memory"])  # I am allergic to peanuts.
```

No API key, vector database or service needed: `search` ranks by meaning with
the built-in local model. [Switch from Mem0](docs/mem0-compatibility.md)

## Stop a poisoned memory

```bash
atmem incident open --record RECORD_ID --contain   # find, hold and freeze
atmem incident open --text "words from the memory" --freeze
atmem incident release INCIDENT_ID                 # undo holds, lift the freeze
```

`incident open` starts from one clue: a record ID, text the memory contains,
or the source it came from. It follows Context Receipts to every session that
was shown the memory, sorts the notes those sessions wrote afterwards, and with
`--contain` holds the poison and its copies under one incident ID. Past-session
turns that carry it are held too. Nothing is forgotten; `release` restores
everything.

## Search your past sessions

```bash
atmem history search "E4211 deploy"  # or let the agent call search_history
atmem history read claude:3f9a1c2b:1 # that turn and the turns around it
atmem history sessions               # recent sessions, every agent
atmem history query "SELECT kind, count(*) FROM turns GROUP BY kind"
```

Ask about earlier work in your usual prompt and the agent searches its own
history, in the same tool or another. When you tell an agent "remember that I
prefer pnpm", AtMem keeps it as a memory linked to the turn it came from.
When a question needs counting or comparing, the agent writes its own query.
Your own apps can add conversations with `Memory().history.append(...)`. See
the [session history guide](docs/session-history.md).

## See what your agents remember

```bash
atmem discover                     # agents, their memory, where it is stored and who shares it
atmem discover --usage --days 30   # what was actually read, written and called
```

`atmem discover` shows on one page what your AI agents remember, where they
store it, who they share it with and how often they use it. It runs on your
computer, changes nothing, and works with any memory provider. It covers
Claude Code, Codex, Gemini CLI, Antigravity, Copilot, OpenClaw and
Hermes, names memory providers such as Mem0, Zep, Supermemory and Letta, and
ends with the next steps worth taking. See the [discover guide](docs/discover.md).

## See what each agent was shown

```bash
atmem receipts timeline --since 2h   # every memory served, per agent
atmem trace RECORD_ID                # who saw this memory, and what they wrote next
```

Access rules, agent keys and requests for more access are managed from
[atmem.ai](https://atmem.ai/) or with `atmem governance` and `atmem gateway`.

## How it works

- **One store, encrypted.** Memories live in one SQLite database under
  `~/.atmem`, encrypted with SQLCipher from the first run. The semantic index
  and the session-history index use the same key. Postgres, pgvector and
  Qdrant backends are included for teams.
- **Learned recall, locally.** A built-in `nomic-embed-text` v1.5 model runs
  on ONNX Runtime on your computer. Results are ordered by how well they
  match in meaning, with exact wording as the tiebreak.
- **A receipt for every read.** Each time an agent is shown memories, AtMem
  signs a Context Receipt naming them. That record is what lets one command
  find everyone a poisoned memory reached.
- **Holds, not deletes.** A poisoned memory and its copies are held out of
  retrieval under an incident ID, and a write freeze stops agents writing it
  back. `release` puts everything back.
- **Your agents' tools.** An MCP server (`atmem mcp`), the CLI, a Python API
  that matches Mem0's, framework adapters, and session-start hooks for the
  coding agents.

## Your data

- **On your machine.** Your memories stay on your computer unless you connect
  an AtMem.ai account. The one download is the embedding model, once. No API
  key is needed for anything above.
- **Encrypted at rest.** `atmem init` prints where the key is so you can back
  it up: only that key opens your memory. The
  [guide](docs/guide.md#encryption-at-rest) lists what it covers.
- **Session files are read-only.** Secrets are replaced with
  `[redacted:<kind>]` before anything is stored. Leave out projects, sessions
  and paths with `atmem history exclude`, and remove the index with
  `atmem history forget`.

## Core commands

| Command | Purpose |
|---|---|
| `atmem init` / `atmem status` | Set up the store, model and agents; check what is on |
| `atmem setup` / `atmem connect` | Give an agent its own key, scopes and MCP configuration |
| `atmem mcp` | Run the memory MCP server |
| `atmem remember` / `atmem recall` / `atmem search` / `atmem forget` | Work with memories directly |
| `atmem history` | Search past agent sessions; set up, exclude and forget |
| `atmem discover` | See what your agents remember, where, who shares it and how often (read-only) |
| `atmem incident` | Contain or release a poisoned memory or session turn |
| `atmem receipts` / `atmem trace` | See what each agent was shown |
| `atmem governance` / `atmem gateway` | Access rules and source connections |
| `atmem verify` | Check memory integrity |

Run `atmem --help` for these and `atmem --help-all` for every command.

## Included in every install

Local semantic search (built-in nomic-embed-text v1.5 on ONNX Runtime),
encryption at rest on by default (SQLCipher), post-quantum key protection, and
the Postgres, pgvector and Qdrant storage backends. Nothing extra to install;
each loads only when used.

## Optional add-ons

| Add-on | Install |
|---|---|
| Framework adapters (Pydantic AI, LangGraph, OpenAI Agents, CrewAI, Google ADK, smolagents) | `pip install 'atmem[pydantic-ai]'`, `'atmem[langgraph]'`, … |
| AtBot local intelligence companion | `pip install 'atmem[atbot]'`, then `atmem atbot setup` |
| OpenClaw and Hermes host bridges | `atmem openclaw install`, `atmem hermes install` |
| AtFlows telemetry | `pip install 'atmem[atflows]'`, then `atmem init --with-atflows` |
| ChatGPT app connector | `pip install 'atmem[chatgpt]'` |
| Team MCP server | `pip install 'atmem[team-mcp]'` |
| sentence-transformers embedders (alternative to the built-in model) | `pip install 'atmem[semantic]'` |

The adapter code is in every install; the extras add the framework packages
themselves.

## Documentation

- [Full guide](docs/guide.md): every command, integration and option
- [Integration guide and MCP tools](docs/integration-guide.md)
- [Session history](docs/session-history.md)
- [Recipes: set up AtMem for your situation](docs/recipes.md)
- [See what your agents remember (`atmem discover`)](docs/discover.md)
- [Context Receipts](docs/website/context-receipts.md)
- [Every release and what it brings](docs/releases/README.md)
- [Memory broker beta](docs/releases/v2.9.6b2.md)
- [2.9.5 release notes](docs/releases/v2.9.5.md)
- [Install on a company computer](docs/install.md)
- [Memory on several computers](docs/network-memory.md)
- [Switch from Mem0](docs/mem0-compatibility.md)
- Website and docs: [atmem.ai](https://atmem.ai/)

<br/>

<p align="center">
  <a href="https://github.com/aetna000/atmem" title="Star AtMem on GitHub"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/appreciate-star-dark.svg"><source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/appreciate-star-light.svg"><img src="https://raw.githubusercontent.com/aetna000/atmem/main/docs/assets/readme/appreciate-star-light.svg" alt="Appreciate a star if you like it: the cursor clicks Star on aetna000/atmem and the star fills." width="640"/></picture></a>
</p>

## Community and support

- Questions, bugs and ideas: [GitHub issues](https://github.com/aetna000/atmem/issues)
- Website, account and dashboards: [atmem.ai](https://atmem.ai/)
- Security reports: see [SECURITY.md](SECURITY.md)

## License

[Apache License 2.0](LICENSE) · created and maintained with ❤️ by
[Javad Taghia](https://github.com/javadtaghia).
