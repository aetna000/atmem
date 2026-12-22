# One source gateway for your agents

AtMem.ai is the control panel. AtMem is the gateway between agents and existing
RAG, databases and memory services. Connect sources once; issue each agent its
own AtMem key and explicitly grant source read/write operations.

The source gateway requires AtMem 2.4.0 or later. Install or upgrade it with
`python -m pip install --upgrade atmem==2.9.1b4`. AtMem.ai maintains the source registry,
agent identities and access rules. Registering a source defines its metadata and
grants; connect it and test a permitted read to verify the connection.

Supported `context_read` and `context_write` calls with a workspace binding can issue Context Receipts. Use the owner CLI to inspect them. The source MCP catalog contains `context_sources`, `context_read` and `context_write`. [Context Receipts and Trace](website/context-receipts.md)

## Where things run

| | Self-hosted (Free or paid) | Managed (active paid subscription) |
|---|---|---|
| AtMem gateway | Your infrastructure | Request-driven AtMem.ai workers |
| Provider credentials | Private files on your gateway | Secret Manager, selected region |
| Queries and results | Your gateway and source providers | Transit the selected managed worker |
| Source data | Existing source service | Existing source service |
| Access rules and activity | AtMem.ai | AtMem.ai |

A managed region selects processing and credential replication, not a migration
of existing governance metadata (us-central1) or the provider's own data region.
Free and trial accounts cannot enable or invoke managed hosting. Payment does
not expose a private database to the internet: use self-hosting or an explicitly
secured, reachable source adapter. No per-customer VM or model worker is created.
Do not put an untrusted coding agent in the gateway's OS account/container: a
process able to read source credentials or the underlying DB can bypass gateway
controls. Use a separate gateway service identity and network boundary.

## 1. Enroll agents and register access

The owner signs in, subscribes if needed and creates a setup key. The trusted
setup agent runs `atmem setup` and retains its returned management credential
file. It creates separate scoped keys for ordinary agents with:

```sh
atmem workspace create-key --credential-file /private/management.json \
  --workspace WORKSPACE_ID --agent A --scope project:shared \
  --activate-memory --out /private/agent-a.json
```

Repeat for B and C, using separate files and identities. The project policy must
permit those agents and `project:shared`. Do not grant ordinary agents management
permissions. Source-grant administration requires the owner or an account setup
key, not a memory agent with policy-write permission.

Register source metadata (no provider secret) using a JSON file:

```json
{
  "id": "company-rag", "name": "Company RAG", "kind": "rag",
  "scope": "project:shared", "operations": ["read"],
  "grants": {"A": ["read"], "B": ["read"], "C": ["read"]},
  "expectedRevision": 0
}
```

```sh
atmem gateway register --credential-file /private/management.json \
  --workspace WORKSPACE_ID --file rag-source.json
```

Register the database with `kind: database`, read grants for B/C only. Register
memory with `kind: memory`, `operations: [read, write]`, and grants for C only.
Writes are separate from reads. Updates require the current revision, preventing
concurrent edits from silently replacing access. Use `gateway list` to inspect
current revisions. Setup agents can also use the administration MCP tools
`governance_sources` and `governance_gateway`; provider credentials are never
accepted in those tool arguments.

## 2a. Self-host AtMem

```sh
atmem gateway init --workspace WORKSPACE_ID --config /private/gateway.json
atmem gateway connect --config /private/gateway.json \
  --source company-rag --connection-file /private/rag-connection.json
atmem gateway serve --config /private/gateway.json
```

A connection is an owner-only JSON file, for example:

```json
{
  "connector": "http", "namespace": "company-knowledge",
  "endpoint": "https://your-rag.example/context",
  "credential_file": "/private/rag-key.json"
}
```

`rag-key.json` contains `{"api_key":"YOUR_PROVIDER_KEY"}`; create it privately,
not in command arguments, chat, source control or terminal history. On Unix,
use mode 0600; use equivalent owner-only ACLs on Windows.

The loopback gateway serves `/query` and `/mcp`, using the caller's scoped AtMem
bearer key. For other computers use a trusted HTTPS proxy or supply `--tls-cert`
and `--tls-key` with `--host 0.0.0.0`. Remote plaintext listeners are rejected.

## 2b. Activate managed AtMem

An active paid subscription and explicit activation are required:

```sh
atmem gateway managed-enable --credential-file /private/management.json \
  --workspace WORKSPACE_ID --region australia-southeast1
atmem gateway managed-connect --credential-file /private/management.json \
  --workspace WORKSPACE_ID --region australia-southeast1 \
  --source company-rag --connection-file /private/rag-connection.json --consent
```

Managed connections support `http`, `mem0`, `supermemory` and `atmem-remote`.
The CLI privately reads a referenced provider credential file and uploads the
connection over HTTPS after `--consent`. The browser equivalent accepts a private
JSON with `api_key` directly instead of a local file reference. Credentials are
stored in Secret Manager, never returned in source lists or MCP configuration.
Supported regions: us-central1, europe-west1, australia-southeast1.

The returned endpoint is
`https://atmem.ai/api/context/REGION/WORKSPACE_ID`; remote MCP uses `/mcp`.
The endpoint rejects expired subscriptions and billing holds before provider or
secret access. It uses existing plan request allowances without overage billing.
Provider/model charges remain on the customer's provider accounts.

## 3. Connect each agent through MCP or CLI

```sh
atmem gateway mcp-config --endpoint https://your-gateway.example \
  --credential-file /private/agent-a.json --host-config /private/host-mcp.json
```

The generated `atmem-context` entry has no raw secret and preserves unrelated
MCP servers. Hosts without JSON `mcpServers` use their own configuration tooling
with the returned entry. Reload MCP if the host requires it.

Tools: `context_sources`, `context_read(source_id, query)`,
`context_write(source_id, text)`. Agents cannot select URLs, SQL or namespaces.
The selected source connection fixes those values. Provider write responses are
receipts, not a promise of immediate searchability; surface pending/refused
statuses instead of claiming persistence. Native AtMem admission remains intact:
agent-generated notes are recorded for review, not elevated to trusted facts.

```sh
atmem gateway sources --endpoint https://your-gateway.example --credential-file /private/agent-a.json
atmem gateway read --endpoint https://your-gateway.example --credential-file /private/agent-a.json --source company-rag --text "Project decisions"
atmem gateway heartbeat --credential-file /private/agent-a.json --status ok
```

Heartbeat is an explicit agent report. It is not a scheduler or proof that the
agent is running continuously. The dashboard labels reports older than two
minutes as not reporting. No continuous paid health monitor is started.

## Source connector contract

- `http`: POST the configured endpoint with
  `{format: atmem-source-request-v1, operation: read, namespace, query}` or
  `{format: atmem-source-request-v1, operation: write, namespace, text}`.
  It returns a bounded JSON object. This supports an existing RAG or a database
  adapter exposing approved queries/views. Arbitrary endpoints are not assumed
  to implement this contract.
- `sqlite`: self-hosted, read-only database path and an operator-owned `SELECT`
  query. Only a bound `:query` input is available. No arbitrary SQL, PRAGMA,
  attached databases or extension functions. Responses are limited to 100 rows.
- `mem0`: fixed shared `user_id`, current Mem0 Platform v3 search and direct-import
  add endpoints. Uses `Token` authentication. OSS/custom services use an explicit
  HTTP adapter rather than being mistaken for the Platform API.
- `supermemory`: fixed container tag, v4 search and memory creation, bearer auth.
- `atmem`: self-hosted existing AtMem memory database and fixed subject. Existing
  admission rules remain authoritative for agent-generated writes.
- `atmem-remote`: another AtMem gateway's base URL plus a fixed source ID as
  `namespace` and its own scoped credential. Both gateways enforce their grants.

Mem0/Supermemory protocol mappings are contract-tested; a real provider account
must be qualified before claiming live acceptance for that account. Providers
can change APIs or their own rate limits independently.

## Activity, failure and cleanup

AtMem.ai records agent, source, operation, timestamp and outcome, not query text
or returned knowledge. Cloud authorization and managed execution are observed
by AtMem.ai. Self-hosted outcomes are explicitly gateway-reported. They reference
a prior authorization receipt; callers cannot relabel them as managed execution.
An authorized request without a completion remains an incomplete outcome.

Cloud failures withhold access; no direct-source fallback broadens permissions.
Every data request rechecks authorization. Writes are not automatically retried
following an uncertain provider/network result. Narrow oversized queries rather
than returning context beyond the policy's byte budget.

```sh
atmem gateway managed-disable --credential-file /private/management.json --workspace WORKSPACE_ID --region australia-southeast1
atmem gateway managed-disconnect --credential-file /private/management.json --workspace WORKSPACE_ID --region australia-southeast1 --source company-rag
atmem gateway remove --credential-file /private/management.json --workspace WORKSPACE_ID --source company-rag
```

Disable blocks requests; disconnect destroys stored secret versions. Disconnect
remains available after subscription expiry. Remove each hosted connection before
account deletion. Changing region requires disabling and removing old connections
first; credentials are not silently replicated into another selected region.
