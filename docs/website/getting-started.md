# Your first memory

## Prerequisites
Use Python 3.10 to 3.15 in a virtual environment. This example uses sample data and
needs no model and no network.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install atmem==2.9.4b2
```

No Python, or a company computer without administrator rights? Use the [Windows installer or the Mac and Linux script](../install.md).

On Windows, activate with `.venv\Scripts\activate` instead.

## Store and retrieve
Run this Python example. Its temporary database disappears when the block finishes.

```python
from tempfile import TemporaryDirectory
from pathlib import Path
from atmem import Memory

with TemporaryDirectory() as directory:
    memory = Memory(Path(directory) / "demo.db", auto_vectors=False)
    try:
        memory.remember("demo-user", "My preferred editor is Vim.", session_id="demo")
        records = memory.recall("demo-user", "preferred editor", limit=5)
        assert any("Vim" in record["content"] for record in records)
        assert memory.recall("other-user", "preferred editor") == []
        print("Memory found; another subject cannot retrieve it.")
    finally:
        memory.close()
```

Expected output: `Memory found; another subject cannot retrieve it.`
`auto_vectors=False` keeps this example small. Leave it out in your own code to search
by meaning.

## Open the dashboard
To keep your memory, set up AtMem on this computer:

```bash
atmem init
atmem dashboard
```

Keep the Administrator temporary password printed by initialization, sign in and
change it. The dashboard runs on your computer. See [accounts and evidence](evidence.md).

## Connect your agent
One command connects a coding agent:

```bash
atmem setup --local --agent claude    # or codex, cursor, copilot, cowork, agy, grok
```

Restart the agent afterwards. For OpenClaw, frameworks and your own programs, choose
[an integration](integrations.md).

For a team, the owner issues a setup key in the governance workspace. The trusted setup agent runs `atmem setup` and enters the key at the private prompt. [Governance workspace setup](../governance-workspace.md)

## See what a gateway showed your agent

Configure your host to launch `atmem mcp --db /absolute/project/memory.db --subject default`, substituting a writable project path. Ask the agent to save a sample fact with `memory_remember`, then retrieve it with `memory_recall`. In a shell using the same AtMem Home, inspect that read:

```sh
atmem receipts timeline --db /absolute/project/memory.db --subject default --since 2h
```

Use the database path and subject from your MCP configuration. Each row identifies the agent, tool and receipt ID. The Python example above uses the embedded API and creates no gateway receipts. [Three-agent walkthrough](context-receipts.md)

## If it fails
An import error usually means the active Python environment differs from the one
where you installed AtMem. Check `python -m pip show atmem`.
If a search finds nothing, check that you used the same database and subject, and see
[retrieval quality](../retrieval-quality.md).
