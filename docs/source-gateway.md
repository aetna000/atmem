# Connect a database or other source to your agents

The **gateway** lets an agent look things up in your database without giving it the password. It
checks on atmem.ai whether the agent is allowed, runs the search, and returns the result.

It comes with AtMem. There is nothing else to install.

## Quick start

1. On [atmem.ai](https://atmem.ai/account/), connect your agent if you have not yet. Under **Sources**, add your
   database and note its ID, for example `database`. In the access table on **Home**, set your agent
   to **Can read** and save.
2. On the computer with your agent, run:

   ```bash
   python -m pip install --upgrade atmem==2.9.1b12
   atmem gateway setup --source database --agent claude
   ```

   Use `codex` or `cursor` for those agents. It asks what the source is, tests it, and lets you choose
   which tables the agent may read. It then adds the source to the agent's settings.
3. Restart the agent and ask it something from your database.

### Example

A PostgreSQL database called `shop` on the computer `192.168.0.50`, read by the user `reader`. The source's
ID on atmem.ai is `database`, and the agent is `claude`:

```text
$ atmem gateway setup --source database --agent claude
What is this source?
  1. SQLite database file
  2. PostgreSQL database
  3. Web API that answers AtMem's requests
  4. Mem0
  5. Supermemory
Type a number, or several separated by commas: 2
Database address, like postgresql://user:password@host:5432/database (hidden as you type):
Connected. 2 tables found.
Which tables may the agent read?
  1. public.customers
  2. public.orders
Type a number, or several separated by commas: 2
```

The address to type there is `postgresql://reader:PASSWORD@192.168.0.50:5432/shop`. Its parts are:

| Part | Meaning |
|---|---|
| `reader` and `PASSWORD` | The database user and its password |
| `192.168.0.50` | The computer the database runs on. Use `localhost` if it is this one |
| `5432` | The port. PostgreSQL normally uses 5432 |
| `shop` | The name of the database |

`--source` is the ID under **Sources** on atmem.ai, not the name of your database. `--agent` is the name under
**Agents and keys**. If the password contains characters such as `@`, `/` or `:`, write them in URL form, for example
`%40` for `@`.

You do not write any configuration files, and there is no server to start. The gateway runs inside the
agent's own connection to AtMem.

| Source | What it asks for |
|---|---|
| SQLite | The path of the file |
| PostgreSQL | An address like `postgresql://user:password@host:5432/database` |
| Mem0, Supermemory | Your API key, and the user ID or container tag |
| A web API | Its address. It must answer [this request format](#source-connector-contract) |

MySQL, SQL Server and other databases are not supported directly yet. Put a small web API in front of them.

The agent sends words, not SQL, and can only search the tables you chose. Databases are read-only.
Columns that look like passwords, tokens or keys are kept from the agent, and the command lists them.
For PostgreSQL, a user that can only read those tables is still the safest choice.

## Put the gateway on another server

Do this when only one server can reach the database, or when agents run on several computers. The rest of
AtMem, and your agents, can be anywhere that can reach that server.

On the server:

```bash
python -m pip install --upgrade atmem==2.9.1b12
atmem gateway setup --server --workspace WORKSPACE_ID --source database
atmem gateway serve --config ~/.atmem/gateway/WORKSPACE_ID.json
```

The workspace ID is in **Settings** on atmem.ai. Keep `serve` running, for example as a system service.
It listens on port 8766 of that computer only. Agents on other computers need HTTPS: put a proxy such as Caddy
or nginx in front of it, or add `--host 0.0.0.0 --tls-cert FILE --tls-key FILE`.

On each computer with an agent:

```bash
atmem gateway setup --source database --agent claude --endpoint https://YOUR-SERVER
```

The database password stays on the server. Remove an agent's access at any time in the access table on
atmem.ai; it applies to the next request.

## If something does not work

| It says | Do this |
|---|---|
| `claude is not connected to atmem.ai on this computer` | On atmem.ai choose **Connect an agent** and run the command it shows |
| `claude may not use a source called …` | Check the ID under **Sources**, and set the agent to **Can read** on **Home** |
| `the database could not be reached` | Check the host, the port, and any firewall |
| The agent does not see the source | Restart the agent |

The rest of this page is the reference for managed hosting, automation and custom setups.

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

`atmem gateway setup` does these steps for you. To do them yourself, for example in a deployment script:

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
- `sqlite` or `postgres` with `tables`: what `atmem gateway setup` writes. A map of table names to the
  columns an agent may see. PostgreSQL reads its address from `credential_file`.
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
