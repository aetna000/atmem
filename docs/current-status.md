# Current status

This is AtMem 2.9.4b2, a beta, for Python 3.10 to 3.15 on macOS, Linux and Windows. It pairs with OpenClaw bridge 2.9.4-beta.2.
AtBot 0.1.3 (`atmem[atbot]`) and AtFlows 0.1.8 (`atmem[atflows]`) are optional. [Release notes](releases/v2.9.4b2.md)

## In every install

- Semantic search with a built-in model. It runs on your computer and needs no API key.
- Encrypted memory (SQLCipher) and post-quantum key protection.
- The Mem0-compatible Python API, the memory MCP server and the command line.
- Session history, `atmem discover`, incidents, and signed
  [Context Receipts](website/context-receipts.md) for the memory each agent was shown.
- Setup for Claude Code, Claude Cowork, Codex, GitHub Copilot, Cursor, Antigravity and Grok.

## You turn these on

- [Memory on atmem.ai](hosted-memory.md) and [memory on your network](network-memory.md)
- [Database and other sources](source-gateway.md)
- [AtMem Code](atmem-code.md), shared memory for one code project
- [Governed RAG and verified feedback](governed-rag-and-mcp.md)
- [Evidence discovery](evidence-discovery.md) and [measured memory adaptation](measured-memory-adaptation.md)

## Where your data lives

- Memory, evidence, accounts, keys and settings are in one folder, the AtMem Home. It is `~/.atmem` unless you set
  `ATMEM_HOME` or `--home`.
- You can copy that folder, check it with `atmem home verify`, and open the copy on another computer with
  `atmem restore`. The copy opens with its own Administrator account, and the original stays as it was.
- One computer writes to a Home. To use a memory on several computers, choose atmem.ai or your own network, listed above.
- Four local roles control who can read recorded evidence. See [evidence, accounts and access](website/evidence.md).

## What the records show

AtMem records what your agent's program reports: the memory it was shown, the model calls and the tools it used. When a
program does not report a step, AtMem marks the gap. A payment or an email is confirmed by the system that carried it
out; you can attach that system's receipt.

## Measured results

See [benchmarks](benchmarks.md) for recall, task success and poisoning results, and the
[evidence index](implementation-evidence/README.md) for test records.
