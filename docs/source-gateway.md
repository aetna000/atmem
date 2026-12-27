# Connect Mem0, a database or another source to your agents

Your agents already share AtMem memory without any of this. Connect a source only when they should also
search something you already have: Mem0, Supermemory, a database or documents.

The **gateway** lets an agent look things up in that source without giving it the password. It
checks on atmem.ai whether the agent is allowed, runs the search, and returns the result.

It comes with AtMem. There is nothing else to install.

## Quick start

1. On [atmem.ai](https://atmem.ai/account/), connect your agent if you have not yet. Under
   **Connected sources**, choose **Connect a source**, say what it is, and tick the agents that may use it.
   AtMem shows the commands for step 2.
2. On the computer with your agent, run the two lines. The first installs or updates AtMem. The second looks like this:

   ```bash
   atmem gateway setup --source database --agent claude
   ```

   It asks for the address and key, and tries them. For a database, you choose which tables the agent may read. It then
   adds the source to the agent's settings and sends one test request. If the key, address or ID is wrong, it says so and
   changes nothing. For an agent AtMem does not know, it prints the server to add to that agent's MCP settings.

   The source is there wherever the agent uses this workspace: everywhere, or only in one project or folder.

   For a second agent on the same computer, run it again with that agent's name. It uses the connection that is
   already there. Add `--reconnect` to enter it anew, for example after changing a key.
3. Restart the agent and ask it something from your database.

### Mem0

| You use | Choose | Have ready |
|---|---|---|
| An account on app.mem0.ai | Mem0 cloud | Your API key, and the User ID whose memories you want |
| Your own Mem0 server | Mem0 on this computer | Its address, usually `http://localhost:8888`, its API key if you set one, and the User ID |
| Mem0 as a Python library | Nothing yet | [Start Mem0's server](https://docs.mem0.ai/open-source/features/rest-api) first, then use the row above |

A Mem0 server on another computer needs an `https://` address. Without questions, for a script:

```bash
echo "$MEM0_KEY" | atmem gateway setup --source mem0 --agent claude --type mem0-local --url http://localhost:8888 --namespace USER_ID --secret-stdin
```

### Example: PostgreSQL

A PostgreSQL database called `shop` on the computer `192.168.0.50`, read by the user `reader`. The source's
ID on atmem.ai is `database`, and the agent is `claude`:

```text
$ atmem gateway setup --source database --agent claude
What is this source?
  1. SQLite database file
  2. PostgreSQL database
  3. Web API that answers AtMem's requests
  4. Mem0 cloud (app.mem0.ai)
  5. Mem0 on this computer or your own server
  6. Supermemory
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

`--source` is the ID under **Connected sources** on atmem.ai, not the name of your database. `--agent` is the name under
**Agents and keys**. If the password contains characters such as `@`, `/` or `:`, write them in URL form, for example
`%40` for `@`.

You do not write any configuration files, and there is no server to start. The gateway runs inside the
agent's own connection to AtMem.

| Source | What it asks for |
|---|---|
| SQLite | The path of the file |
| PostgreSQL | An address like `postgresql://user:password@host:5432/database` |
| Mem0, Supermemory | Your API key, and the User ID or container tag. For your own Mem0 server, also its address |
| A web API | Its address. It must answer [this request format](#source-connector-contract) |

For MySQL, SQL Server and other databases, put a small web API in front of the database.

The agent sends words, not SQL, and can only search the tables you chose. Databases are read-only.
Columns that look like passwords, tokens or keys are kept from the agent, and the command lists them.
For PostgreSQL, connect with a database user that can only read those tables. That is the safest choice.

## Put the gateway on another server

Do this when only one server can reach the database, or when agents run on several computers. The rest of
AtMem, and your agents, can be anywhere that can reach that server.

On the server:

```bash
python -m pip install --upgrade atmem==2.9.5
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
| `claude may not use a source called …` | Check the ID under **Connected sources**, and set the agent to **Read** in the access table on **Home** |
| `it refused the key` | Copy the key again. For Mem0 on your own server, use that server's key, not the one from app.mem0.ai |
| `it could not be reached` | Check the address, and that the server is running |
| `found nothing for …` | Normal for a new ID. Otherwise check the User ID or container tag |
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

The managed region sets where requests are processed and where credentials are stored. Your workspace's
governance metadata stays in us-central1, and your provider's data stays in the region your provider uses. Free and
trial accounts cannot turn on or use managed hosting. A managed gateway can only reach a source that is reachable
over the internet. For a private database, host the gateway yourself or put a secured adapter in front of the
database. Managed hosting does not create a VM or model worker for each customer.

Do not run a coding agent you do not trust under the same OS account or in the same container as the gateway. A
process that can read the source credentials or the database itself can bypass the gateway's checks. Give the
gateway its own service account and network boundary.

## 1. Enroll agents and register access

The owner signs in, subscribes if needed and creates a setup key. The trusted setup agent runs `atmem setup` and
keeps the management credential file it returns. It then creates a separate scoped key for each ordinary agent:

```sh
atmem workspace create-key --credential-file /private/management.json \
  --workspace WORKSPACE_ID --agent A --scope project:shared \
  --activate-memory --out /private/agent-a.json
```

Repeat for B and C, using separate files and identities. The project policy must
allow those agents and `project:shared`. Do not give ordinary agents management
permissions. Only the owner or an account setup key can change who may use a source. A memory
agent with policy-write permission cannot.

Describe the source in a JSON file, without any provider secret:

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

Register the database with `kind: database` and read grants for B and C only. Register
memory with `kind: memory`, `operations: [read, write]`, and grants for C only.
Read and write are granted separately. An update must include the current revision, so two people editing at once
cannot overwrite each other's access changes. `gateway list` shows the current revisions. Setup agents can also use
the administration MCP tools `governance_sources` and `governance_gateway`. These tools never accept provider
credentials.

## 2a. Self-host AtMem

`atmem gateway setup` does these steps for you. To do them yourself, for example in a deployment script:

```sh
atmem gateway init --workspace WORKSPACE_ID --config /private/gateway.json
atmem gateway connect --config /private/gateway.json \
  --source company-rag --connection-file /private/rag-connection.json
atmem gateway serve --config /private/gateway.json
```

A connection is a JSON file that only you can read, for example:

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

By default the gateway listens on this computer only. It serves `/query` and `/mcp`, and each caller sends its own
scoped AtMem key as a bearer token. For other computers use an HTTPS proxy you trust, or supply `--tls-cert`
and `--tls-key` with `--host 0.0.0.0`. AtMem refuses to listen for other computers without TLS.

## 2b. Activate managed AtMem

You need an active paid subscription, and you turn managed hosting on yourself:

```sh
atmem gateway managed-enable --credential-file /private/management.json \
  --workspace WORKSPACE_ID --region australia-southeast1
atmem gateway managed-connect --credential-file /private/management.json \
  --workspace WORKSPACE_ID --region australia-southeast1 \
  --source company-rag --connection-file /private/rag-connection.json --consent
```

Managed connections support `http`, `mem0`, `supermemory` and `atmem-remote`.
With `--consent`, the CLI reads the provider credential file and uploads the connection over HTTPS. In the browser,
you supply private JSON that contains `api_key` itself instead of a path to a local file. Credentials are stored in
Secret Manager and never returned in source lists or MCP configuration.
Supported regions: us-central1, europe-west1, australia-southeast1.

The returned endpoint is
`https://atmem.ai/api/context/REGION/WORKSPACE_ID`; remote MCP uses `/mcp`.
If the subscription has expired or billing is on hold, requests are refused before AtMem reads a secret or contacts
the provider. Requests count towards your plan's request allowance, with no overage billing. Your providers charge
your own accounts for their services and models.

## 3. Connect each agent through MCP or CLI

```sh
atmem gateway mcp-config --endpoint https://your-gateway.example \
  --credential-file /private/agent-a.json --host-config /private/host-mcp.json
```

The generated `atmem-context` entry contains no secret, and your other MCP servers stay in place. If your host does
not use JSON `mcpServers`, add the returned entry with the host's own configuration tools. Reload MCP if the host
requires it.

Tools: `context_sources`, `context_read(source_id, query)`,
`context_write(source_id, text)`. The source connection fixes the URL, SQL and namespace, so an agent cannot choose
them. After a write, the provider returns a receipt, and the text may not be searchable immediately. Have your agent
report a pending or refused status instead of saying the text was saved. A save to an AtMem memory is kept
under the agent's name, with the same rules as a save through AtMem itself: orders are refused, and a memory that
repeats a contained one is held.

```sh
atmem gateway sources --endpoint https://your-gateway.example --credential-file /private/agent-a.json
atmem gateway read --endpoint https://your-gateway.example --credential-file /private/agent-a.json --source company-rag --text "Project decisions"
atmem gateway heartbeat --credential-file /private/agent-a.json --status ok
```

A heartbeat is a report the agent sends when you run this command. AtMem does not schedule it or run a paid monitor
in the background. The dashboard shows an agent as not reporting when its last heartbeat is more than two minutes
old.

## Source connector contract

- `http`: POST the configured endpoint with
  `{format: atmem-source-request-v1, operation: read, namespace, query}` or
  `{format: atmem-source-request-v1, operation: write, namespace, text}`.
  It must return a JSON object of at most 256 KiB. Use it for an existing RAG service or a database
  adapter with approved queries or views. The endpoint has to accept this request format.
- `sqlite` or `postgres` with `tables`: what `atmem gateway setup` writes. A map of table names to the
  columns an agent may see. PostgreSQL reads its address from `credential_file`.
- `sqlite`: self-hosted, a read-only database path and a `SELECT` query that you write. The agent supplies only the
  `:query` value. Other SQL, PRAGMA, attached databases and extension functions are blocked. A query
  that returns more than 100 rows is refused.
- `mem0`: a fixed shared `user_id` with the Mem0 Platform v3 search and add endpoints. Text is added as it is,
  and authentication uses `Token`. For open-source Mem0 or a custom service, use an `http` adapter.
- `supermemory`: a fixed container tag, v4 search and memory creation, bearer auth.
- `atmem`: self-hosted, an existing AtMem memory database and a fixed subject. AtMem's own rules decide
  what happens to text written by agents.
- `atmem-remote`: another AtMem gateway's base URL plus a fixed source ID as
  `namespace` and its own scoped credential. Both gateways enforce their grants.

Test a Mem0 or Supermemory connection with your own account before you rely on it. These providers can change their
APIs and rate limits at any time.

## Activity, failure and cleanup

AtMem.ai records the agent, source, operation, time and outcome. It does not record the query text or the returned
data. AtMem.ai sees the authorization of every request and the outcome of managed requests. For a self-hosted
gateway, the gateway reports the outcome, and the activity log marks it as gateway-reported. Each report refers to
the authorization that came before it and cannot be relabelled as a managed request. An authorized request with no
reported result is shown as incomplete.

Every request is authorized again. If atmem.ai cannot be reached, access is refused, and the gateway never goes
straight to the source instead. If the network or provider fails during a write, AtMem does not retry it
automatically, so check whether the write arrived. A result larger than the policy's byte limit is refused. Use a
narrower query.

```sh
atmem gateway managed-disable --credential-file /private/management.json --workspace WORKSPACE_ID --region australia-southeast1
atmem gateway managed-disconnect --credential-file /private/management.json --workspace WORKSPACE_ID --region australia-southeast1 --source company-rag
atmem gateway remove --credential-file /private/management.json --workspace WORKSPACE_ID --source company-rag
```

`managed-disable` blocks requests. `managed-disconnect` destroys the stored secret versions, and you can still run it
after your subscription expires. Remove each hosted connection before you delete your account. To change region,
disable and remove the old connections first. AtMem does not copy credentials to another region.
