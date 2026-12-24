"""The reviewed list of memory and context providers ``atmem discover`` recognises.

This is the one data file to edit when a provider is added. Matching uses only
what agent settings say (package, executable, Python module, URL host or, as a
last resort, the configured server name), so a match is always *configured*,
never proof of use.

Fields
    name        display name
    kind        "memory" (keeps memories), "context" (serves documents or code
                context) or "vector store"
    packages    npm / PyPI / Docker names run through npx, uvx, pipx, bunx or docker
    executables programs started directly
    modules     ``python -m MODULE``
    hosts       remote hostnames (a suffix match: "mem0.ai" matches "api.mem0.ai")
    hints       lower-case words in the server name or package that identify it
    cloud_env   environment variables that make a local command talk to the
                provider's cloud (its data leaves the machine)
    tools       bare MCP tool names this provider is known to expose
    stores      local folders (relative to the home folder) where it keeps data
"""
from __future__ import annotations

PROVIDERS: tuple[dict, ...] = (
    {"name": "AtMem", "kind": "memory", "executables": ("atmem",), "modules": ("atmem", "atmem.cli"),
     "packages": ("atmem",), "hosts": ("atmem.ai",), "hints": ("atmem",),
     "tools": ("search_memory", "add_memory", "memory_recall", "memory_remember", "memory_recall_block",
               "memory_context_pack", "search_history", "read_history", "check_draft", "history_sessions", "query_history", "list_memories",
               "memory_list", "memory_get_record", "trace", "receipts_status")},
    {"name": "Mem0", "kind": "memory", "packages": ("mem0-mcp", "mem0-mcp-server", "@mem0/mcp-server", "mem0ai"),
     "hosts": ("mem0.ai",), "hints": ("mem0",), "cloud_env": ("MEM0_API_KEY",),
     "tools": ("add_memories", "add_memory", "search_memories", "search_memory", "get_memories", "list_memories",
               "delete_memory", "delete_all_memories"), "stores": (".mem0",)},
    {"name": "OpenMemory", "kind": "memory", "packages": ("openmemory", "@openmemory/install", "openmemory-mcp"),
     "hosts": ("openmemory.dev",), "hints": ("openmemory",), "cloud_env": ("OPENMEMORY_API_KEY",),
     "tools": ("add_memories", "search_memory", "list_memories", "delete_all_memories"), "stores": (".openmemory",)},
    {"name": "Zep", "kind": "memory", "packages": ("zep-mcp-server", "@getzep/mcp", "zep-cloud"),
     "hosts": ("getzep.com",), "hints": ("zep",), "cloud_env": ("ZEP_API_KEY",), "stores": (".zep",)},
    {"name": "Graphiti", "kind": "memory", "packages": ("graphiti-mcp", "graphiti-core", "zepai/knowledge-graph-mcp"),
     "hints": ("graphiti",),
     "tools": ("add_memory", "add_episode", "search_memory_nodes", "search_memory_facts", "search_nodes",
               "search_facts", "get_episodes")},
    {"name": "Supermemory", "kind": "memory", "packages": ("supermemory-mcp", "@supermemory/mcp", "supermemory"),
     "hosts": ("supermemory.ai",), "hints": ("supermemory",), "cloud_env": ("SUPERMEMORY_API_KEY",),
     "tools": ("addToSupermemory", "searchSupermemory", "addMemory", "search")},
    {"name": "Letta", "kind": "memory", "packages": ("letta-mcp-server", "@letta-ai/letta-mcp-server", "letta"),
     "hosts": ("letta.com",), "hints": ("letta", "memgpt"), "cloud_env": ("LETTA_API_KEY",), "stores": (".letta",)},
    {"name": "cocomem", "kind": "memory", "packages": ("cocomem", "cocomem-mcp", "@cocomem/mcp"),
     "hosts": ("cocomem.ai",), "hints": ("cocomem",), "stores": (".cocomem",)},
    {"name": "Cognee", "kind": "memory", "packages": ("cognee-mcp", "cognee"), "modules": ("cognee_mcp",),
     "hosts": ("cognee.ai",), "hints": ("cognee",), "tools": ("cognify", "codify", "search", "prune"),
     "stores": (".cognee", ".cognee_system")},
    {"name": "Hindsight", "kind": "memory", "packages": ("hindsight-mcp", "@vectorize-io/hindsight-mcp"),
     "hosts": ("hindsight.ai", "hindsight.vectorize.io"), "hints": ("hindsight",), "cloud_env": ("HINDSIGHT_API_KEY",),
     "tools": ("retain", "recall", "reflect"), "stores": (".hindsight",)},
    {"name": "basic-memory", "kind": "memory", "packages": ("basic-memory",), "executables": ("basic-memory",),
     "modules": ("basic_memory",), "hints": ("basic-memory", "basic_memory"),
     "tools": ("write_note", "read_note", "search_notes", "build_context", "recent_activity", "edit_note"),
     "stores": (".basic-memory", "basic-memory")},
    {"name": "MCP memory server", "kind": "memory",
     "packages": ("@modelcontextprotocol/server-memory", "mcp/memory", "mcp-memory-service", "mcp-knowledge-graph"),
     "hints": ("server-memory", "memory-service"),
     "tools": ("create_entities", "create_relations", "add_observations", "read_graph", "search_nodes", "open_nodes",
               "store_memory", "retrieve_memory")},
    {"name": "Redis Agent Memory", "kind": "memory", "packages": ("agent-memory-server", "redis-memory-server",
                                                                  "redis/agent-memory-server"),
     "executables": ("agent-memory",), "hints": ("agent-memory", "redis-memory"),
     "tools": ("search_long_term_memory", "create_long_term_memories", "memory_prompt")},
    {"name": "Byterover", "kind": "memory", "packages": ("byterover-mcp", "@byterover/cipher", "byterover-cli"),
     "hosts": ("byterover.dev",), "hints": ("byterover", "cipher"), "stores": (".byterover",)},
    {"name": "claude-mem", "kind": "memory", "packages": ("claude-mem",), "hints": ("claude-mem",),
     "stores": (".claude-mem",)},
    {"name": "Chroma", "kind": "vector store", "packages": ("chroma-mcp", "chromadb"), "hosts": ("trychroma.com",),
     "hints": ("chroma",), "stores": (".chroma", "chroma")},
    {"name": "Qdrant", "kind": "vector store", "packages": ("mcp-server-qdrant", "qdrant/mcp-server-qdrant"),
     "hosts": ("qdrant.io",), "hints": ("qdrant",), "stores": ("qdrant_storage", ".qdrant")},
    {"name": "LanceDB", "kind": "vector store", "packages": ("lancedb-mcp", "mcp-lance-db"), "hints": ("lancedb",),
     "stores": (".lancedb", "lancedb")},
    {"name": "Pinecone", "kind": "vector store", "packages": ("@pinecone-database/mcp",), "hosts": ("pinecone.io",),
     "hints": ("pinecone",)},
    {"name": "Context7", "kind": "context", "packages": ("@upstash/context7-mcp", "context7-mcp"),
     "hosts": ("context7.com",), "hints": ("context7",)},
)

BY_NAME = {provider["name"]: provider for provider in PROVIDERS}

# Hosts' own built-in memory, reported per agent (not MCP servers).
NATIVE_MEMORY = {
    "claude": "Claude Code auto memory",
    "codex": "Codex memories",
    "gemini": "Gemini CLI saved memories (GEMINI.md)",
    "antigravity": "Antigravity knowledge items",
    "openclaw": "OpenClaw memory files",
    "hermes": "Hermes memory files",
}

# OpenClaw memory plugin slot values and Hermes memory providers -> catalogue name.
PLUGIN_PROVIDERS = {
    "memory-atmem": "AtMem", "atmem": "AtMem", "memory-mem0": "Mem0", "mem0": "Mem0", "openmemory": "OpenMemory",
    "memory-lancedb": "LanceDB", "lancedb": "LanceDB", "zep": "Zep", "letta": "Letta", "supermemory": "Supermemory",
    "hindsight": "Hindsight", "cognee": "Cognee", "graphiti": "Graphiti",
}
BUILTIN_PLUGIN = {"memory-core", "builtin", "default", "local", "none", "off", "disabled", ""}

# Environment variable names (never values) that let an agent able to run
# commands reach a memory provider directly, outside any MCP settings.
KEY_VARIABLES = {
    "MEM0_API_KEY": "Mem0", "OPENMEMORY_API_KEY": "OpenMemory", "ZEP_API_KEY": "Zep",
    "SUPERMEMORY_API_KEY": "Supermemory", "LETTA_API_KEY": "Letta", "HINDSIGHT_API_KEY": "Hindsight",
    "COGNEE_API_KEY": "Cognee", "PINECONE_API_KEY": "Pinecone", "QDRANT_API_KEY": "Qdrant",
    "CHROMA_API_KEY": "Chroma", "BYTEROVER_API_KEY": "Byterover",
}
