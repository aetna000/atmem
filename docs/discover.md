# See what your AI agents remember

Do you know what your AI agents remember, where they store it, who they share
it with, and how often they use it? Run `atmem discover` to find out. It is free,
runs on your computer and changes nothing.

It works whether or not you use AtMem as your memory provider. It looks at the
agents on this computer, their memory files and settings, and any memory
service they are connected to, and prints one page you can act on.

```bash
pip install atmem
atmem discover                      # agents, memory, where it is stored, who shares it
atmem discover --memory             # every memory location, with sizes and dates
atmem discover --usage --days 30    # what was actually used
atmem discover --health             # duplicates, conflicts, held and outdated memories
atmem discover --privacy            # every governance finding
atmem discover --json               # the full report for scripts
atmem discover --html report.html   # one self-contained page to keep or share
```

## What it finds

**Agents.** Claude Code, Codex, Gemini CLI, Antigravity, GitHub Copilot CLI,
VS Code Copilot Chat, Cursor, OpenClaw and Hermes, from their folders, their
settings and their programs on `PATH`.

**Memory per agent.**

- Built-in memory: Claude Code auto memory (`~/.claude/projects/*/memory`),
  Codex memories (`~/.codex/memories`), Gemini CLI saved memories
  (`~/.gemini/GEMINI.md`), Antigravity knowledge items, OpenClaw `MEMORY.md`
  and `memory/` notes, Hermes `memories/`.
- Instruction files the agent loads at the start of a session: `CLAUDE.md`,
  `AGENTS.md`, `GEMINI.md`, `copilot-instructions.md`, `.cursor/rules`,
  Antigravity rules and VS Code `*.instructions.md`, in your home folder and in
  the current project (add more with `--project DIR`).
- Session history: how many sessions, their size, the oldest and the newest.
- MCP servers in each agent's settings. Known memory and context providers are
  named: AtMem, Mem0, OpenMemory, Zep, Graphiti, Supermemory, Letta, cocomem,
  Cognee, Hindsight, basic-memory, the MCP memory server, Redis Agent Memory,
  Byterover, claude-mem, Chroma, Qdrant, LanceDB, Pinecone and Context7. Other
  servers are counted, not named as memory. The list lives in one file,
  `atmem/discover/catalogue.py`.
- Whether each provider's data leaves this computer, as configured: a remote
  URL, a local bridge to a remote URL, or a local program holding a cloud key
  leaves; a local program or a `localhost` address stays.
- Memory plugins: OpenClaw's memory slot and Hermes' memory provider.

**Local stores.** `~/.mem0`, AtMem Home, Chroma, Qdrant and LanceDB folders,
basic-memory and other providers' folders: paths, file counts and sizes only.

**AtMem itself.** Where AtMem Home is, how many memories it holds, whether
recall is lexical or hybrid, which embedding model is active, and whether a
model is configured but not used ("configured but inactive").

## Every finding has a label

| Label | Meaning |
|---|---|
| configured | Set in an agent's settings. The agent may or may not be using it. |
| observed | Seen on this computer: files, sessions, tool calls in sessions, records. |
| verified | Backed by a signed AtMem receipt that checked out. |
| unknown | Could not be told from this computer. |

## Usage: what was actually used

`atmem discover --usage --days 30` counts what agents did and ignores settings:

- **AtMem receipts**: reads and writes per agent, last access, the most read
  memories, memories never read in the window, memories read by more than one
  agent and memories one agent wrote and another read. Receipts are kept on
  this computer for 7 days by default (`ATMEM_RECEIPTS_LOCAL_DAYS`), so the
  window is the shorter of the two.
- **Memory tool calls in sessions**: calls each agent made to a memory server,
  per provider and tool, with the date of the last one. AtMem uses the session
  history index for hosts you switched on, and otherwise reads the agents'
  session files directly, read-only, for the last N days. Only the tool name
  and time are kept; prompts, arguments and results are never stored or shown.

## Health: the condition of the memory

`atmem discover --health` reads memory text to compare records, so it runs
only when you ask. It checks the AtMem store, and Mem0's local
`~/.mem0/history.db` when there is one, and reports counts only:

- exact duplicates and near duplicates (same words, different case or punctuation),
- facts with more than one active value (the same fact key),
- superseded memories and memories past their expiry date,
- memories with no source session or turn,
- embedding coverage of active memories,
- memories held after an incident (quarantined, held from recall, trace holds,
  held history turns),
- recalls that returned nothing.

## Governance

This section is always in the report. `--privacy` prints every finding:

- agents that share an AtMem store and are told apart only by the name they
  report (set `ATMEM_AGENT_ID` in each agent's AtMem server settings),
- agents that use the same key for a provider, so the provider cannot tell them
  apart (keys are compared with a keyed hash that exists for one run; no key or
  fingerprint is ever printed),
- keys with every tool allowed,
- providers that keep memory off this computer, and for which agents,
- which memory has an audit trail: AtMem receipts on or off, and providers with
  no local record,
- agents that reach memory directly when an AtMem gateway is configured,
- local memory folders any agent that runs commands can read, and provider
  keys set in the current terminal (names only),
- instruction files several agents read.

## Attention

The report ends with the items worth acting on first, each with one next step:
`atmem history enable codex`, `atmem history connect codex --apply`,
`atmem semantic setup`, `atmem receipts on`, a key to split or a tool list to
narrow.

## Example

From a made-up home folder with every kind of agent and provider:

```
AtMem discover: what your AI agents remember

Agents 9 · memory providers 17 (5 remote) · stores 5 · sessions 5 (1.5 KB) · attention 6
AtMem: ~/.atmem · 6 memories · retrieval hybrid · embedding model bge-small-en · receipts on

Agent                 Memory                             Retrieval           Governance
Claude Code           AtMem, Mem0, MCP memory server,    AtMem hybrid        receipts on
                      Qdrant                             by 3 providers      reported name only
                      Claude Code auto memory: 2 files   files loaded at     remote: Mem0
                      instructions: 2 files              start               shared key with Codex
                                                                             full-access key
Codex                 AtMem, Mem0                        AtMem hybrid        receipts on
                      Codex memories: 1 file             by Mem0             own identity
                      instructions: 2 files              files loaded at     remote: Mem0
                                                         start               shared key with Claude
                                                                             Code
                                                                             full-access key
Gemini CLI            Zep                                by Zep              remote: Zep
                      Gemini CLI saved memories          files loaded at     no local audit trail
                      (GEMINI.md): 1 file                start
                      instructions: 1 file
…

Attention
  1. Claude Code and Codex use the same key for Mem0, so the provider cannot tell them apart.
     Next: give each agent its own Mem0 key
  2. GitHub Copilot CLI has a Letta key with every tool allowed.
     Next: allow only the Letta tools each agent needs
  …
  6. Codex and GitHub Copilot CLI have 2 past sessions that no agent can search.
     Next: atmem history enable codex copilot

Labels: configured = in settings, not proof of use · observed = seen on disk or in session files ·
  verified = signed AtMem receipt checked · unknown = could not tell
```

## What it never does

- It changes nothing. It writes no file except the HTML page you ask for with
  `--html`, and refuses to overwrite one. It does not create AtMem Home.
- Every database is opened read-only (`mode=ro`); a database with no open log
  is opened `immutable`, so SQLite creates nothing beside it. When another
  program has a database open, SQLite may update its own shared-memory file
  (`-shm`) beside it; the database and its log are never written.
- It uses no network and starts no program or MCP server.
- It never reads login files (`~/.aws/credentials`, `~/.codex/auth.json`,
  `.env` files and others) and never prints a key, token or password. A server
  or folder name that could contain a secret is shown as `name hidden`.
- It never prints memory text, prompts or session content. The report holds
  counts, sizes, dates, names and labels.

The HTML page has no scripts and no remote resources, is readable only by you,
and says what it cannot show.

## Limits

Cloud agents, other computers and memories a provider keeps in its own service
are not visible. Settings cannot show what a key allows or whether a
connection works. MCP servers that Claude Code plugins add, and Cursor's and
VS Code's own memories, are not read. Session reading for `--usage` stops after 1 GB or
three minutes and says so.

## JSON

`--json` prints one `atmem-discover-v1` object: `summary`, `agents` (with
`sessions`, `instructions`, `native_memory`, `memory`, `retrieval`,
`governance`), `connections` (one per MCP server: `provider`, `kind`,
`transport`, `location`, `status`, `label`, `file`), `providers`, `stores`,
`atmem`, `governance`, `attention` (`kind`, `text`, `command`, `label`),
`usage` and `health` (null unless asked for), `labels`, `skipped` and
`limitations`. Paths are relative to your home folder (`~/…`), an environment
root (`$APPDATA/…`) or a numbered project (`project 1/…`).

`atmem scan` is another name for the same command.
