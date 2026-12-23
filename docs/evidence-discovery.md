# Evidence discovery

Evidence discovery lets an agent look up missing details when the first set of
memories is not enough. Two read-only tools return original source passages from the
agent's own scope, together with where each passage came from. The agent interprets
the evidence and chooses its actions. AtMem controls access and memory state.

This is an **opt-in SDK/host integration**. Ordinary `remember`/`recall`, Code hooks,
OpenClaw setup and the default retrieval profile work the same with or without it.
See the [stable release note](releases/v2.9.1.md) for upgrade and compatibility.

## 1. Install in a separate environment

AtMem supports Python 3.10 to 3.15. On macOS/Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade "atmem[encrypted]==2.9.1"
atmem --version
```

On Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade "atmem[encrypted]==2.9.1"
atmem --version
```

The default install (`atmem==2.9.1`) already includes SQLCipher. The `encrypted` extra
is kept so that older commands still work. On Python 3.15, leave the extra out: it
pins an SQLCipher version that has no Python 3.15 build.

Installing the package does not install Torch or AtBot, download a model, enable remote
calls or add memory to an agent's context. Platforms without an SQLCipher wheel need a
compiler and the SQLCipher development files.

## 2. Run a model-free example

Download [the example](../examples/evidence_discovery.py) from the release source tree. Run it from any directory with the release environment active:

```sh
python evidence_discovery.py --database ./discovery-demo.db --text "Our deployment channel is #engineering." --query "deployment channel"
```

Choose a **new** database path on every run. The example creates an encrypted household
with its key files next to it, imports only the text you supply as the local owner,
freezes that source generation and searches it. Keep the database and its key files out
of version control. The example does not capture an agent conversation.

The response identifies `format: atmem-evidence-discovery-v1`, includes the original
`evidence[].text` and `source_range`, and declares `sufficiency: not_assessed`. AtMem
returns the passage as evidence. It does not check whether the passage answers the
question, and a passage never gives the agent permission to act.

Add `--mcp` to the same command to serve only `memory_search` and `memory_inspect` as
MCP tools over standard input and output. Initialize the server, list its tools, then
search or inspect a returned unit ID. The session belongs to the example process.
Restarting it does not restore or extend the earlier session's budget.

## 3. Integrate an existing authorized host

Use `Memory.open_evidence_discovery(request, authorize=..., budget=...)` with a typed
`ContextRequestV3` and `NavigationBudget`. Keep the `Memory` instance open for the
session. Your application supplies the authenticated scope and checks it again on use.
Never let a model choose tenants, authorization callbacks or provider factories. Wrap
the session in `EvidenceDiscoveryMCP` when the host uses MCP.

For Hermes, only an administrator can call `HermesService.open_discovery(...)`. The
binding must already be active, influencing and configured for `context-v3`. Setup does
not convert an existing binding for you. The call creates a lease of at most 15 minutes
with saved limits shared across its use: eight operations, 96,000 response bytes in
total and 16,000 bytes per response. The authenticated agent calls
`POST /v1/hermes/discovery-search` with
`{"lease_id":"<host-issued lease>","query":"<focused query>"}` or
`POST /v1/hermes/discovery-inspect` with
`{"lease_id":"<host-issued lease>","unit_id":"<returned evidence ID>"}`.

To offer these operations as MCP tools, the host can provide the connection file and
scoped credential for `python -m atmem.adapters.hermes.discovery_stdio CONNECTION_FILE`.
`HermesRPCClient` does not have named discovery methods. The agent cannot create or
reset its own lease. Access ends when the binding is disabled or revoked, or when the
source generation changes.

These are Python interfaces for trusted host code. There is no dashboard switch, and
coding CLIs do not use the tools until a host connects them.
See the [wire/authority contract](contracts/evidence-discovery-v1.md).

## Optional meaning-based nominations and source interpretation

To use the native vector backend, which you must configure yourself, add:

```sh
python -m pip install "atmem[encrypted,context-retrieval]==2.9.1"
```

On Python 3.15, use `atmem[context-retrieval]==2.9.1`.

`context-retrieval` pins `sqlite-vec==0.1.9`, which is a vector search extension and
not an embedding model. The connection must support SQLite extension loading. Some
macOS Python builds leave that out, so use the encrypted SQLCipher backend shown here
or a Python build with extensions enabled. If the runtime does not support it, you get
a capability error and AtMem does not switch to another backend.

`SemanticIndex` keeps a size-limited LSH index inside the encrypted memory database.
`SQLiteExactSemanticIndex` is an exact backend that you select separately, with a limit
of 100,000 vectors. Build `SemanticIndex` only while a generation is being built, before
it is verified and frozen, using authorized IDs and pinned embeddings.

`SourcePartSemanticIndex` and `SourceCoherentHybridFactory` use a separate encrypted
cache of at most **10,000 vectors**, which you can rebuild. Its builder requires a local
`OllamaEmbedder(..., truncate=False)` with a verified model digest. Provide your own
authorized source manifest and cache directory, build the cache before querying, and
pass the factory to the host. AtMem does not pull the model, build embeddings on the
first query or fall back to a paid service.

The cache is registered with the memory household. When you remove a source or
generation, reset a subject or forget related memories, AtMem also removes the cached
rows registered for them. If a cache is missing or cannot be checked, AtMem stops the
verified deletion and does not report success. A cache cannot serve source generations
that were retired or changed.

Research caches made before this registry existed are adopted when you reopen them.
AtMem cannot find old research directories it does not know about. List or discard those
caches before you rely on deletion receipts.

AtBot's `assess_memory_state` / source-state endpoint can label the exact quotations
you supply as current, historical, future or conditional. Remote providers need your
configuration and permission for data to leave your computer. AtBot can be wrong, so its
labels are proposals. They cannot change memory or become accepted fact on their own.
Initial annotations/dossiers, source bundles and date frames are separate options that
the host selects. They are off by default.

## Compatibility and recovery

- The default profile and Code capture/injection stay the same. Disable the optional
  integration to return to the standard retrieval path.
- Before an upgrade, stop all writes and keep a verified copy of your existing
  Home/database. Test on the copy first. Do not downgrade a live, modified Home in place.
- To go back to an earlier version, restore the copy you made before the upgrade. Keep evidence and keys
  together. You can discard optional caches.
- An invalid schema, revoked scope, stale generation, used-up budget or unavailable
  provider produces an error or a reported reduction in service. None of them widens
  access.
