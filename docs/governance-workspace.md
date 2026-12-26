# Connect agents to your atmem.ai workspace

Connect AtMem on your computer to the access rules in your atmem.ai workspace. Each agent uses its own key.

With a self-hosted gateway, your memories stay in your own store. The connection brings your access rules down
and records which agent made each API call. Connected gateways also upload signed Context Receipts. A managed
source gateway processes source requests and results in the region you select. See [Source gateway](source-gateway.md).

## Let your agent do the setup

You sign in, choose a plan and create a setup key. Your coding agent does the rest from the command line, the
API or MCP, with no more web forms. You can also manage workspaces, policy and keys in the dashboard.

```sh
python -m pip install --upgrade atmem==2.9.4b1
atmem setup --token-stdin --agent coder --json
```

Supply the key through private stdin, `ATMEM_API_KEY` or a protected credential file. Leave out
`--token-stdin` to type it at a private prompt.

- `--home` selects a private folder.
- `--scope` defaults to `project:shared`.
- `--host-config` adds AtMem to a JSON MCP configuration and leaves your other servers in place. For other
  formats, add the returned entries with the host's own configuration tools.

The setup key can manage your workspace and cannot read or write memories. Its permissions are
`workspaces:manage`, `policy:write` and `keys:manage`. Only the signed-in owner can create one. It cannot change
billing, delete the account or create more setup keys.

The CLI uses it to create a separate key for the project, activates that key and checks that the MCP processes
start. With an account setup key, the setup agent you trust receives project-level `policy:write` and
`keys:manage` permissions. Give your ordinary memory agents separate keys with narrower permissions. Keys never
appear in the generated MCP configuration.

Each agent gets its own Home and identity. Agents in the same workspace use the same database under that private
folder by default. Agents on separate machines need the same service or provider, hosted by you. Using the same
scope name on two machines does not synchronize their databases.

The generated `atmem-admin` MCP entry handles management only. Memory uses the separate `atmem` entry. If the
network fails during setup, run it again with the same key and options. Your local registrations are kept. When
setup succeeds, AtMem has checked the enrollment and started the MCP servers. Reload your agent's configuration so
that it uses them.

## Manage from CLI or MCP

```sh
atmem workspace entitlements --credential-file /private/management/connection.json --json
atmem workspace workspaces --credential-file /private/management/connection.json --json
atmem workspace create-workspace --name "Project B" --request-id project-b-v1 --credential-file /private/management/connection.json --json
atmem workspace policy --workspace WORKSPACE_ID --credential-file /private/management/connection.json --json
```

Use the management credential path that setup returned. `set-primary` selects the active workspace. Free and
Starter allow one workspace, Team three, and Pro ten. An ordinary project key stays within its own workspace and
the permissions it was given. The administration MCP tool offers the same operations and cannot switch to a
different local credential file.

`GET /v1/entitlements` reports your limits and when they reset. It does not include Stripe financial references.
Account setup has its own administrative allowance. Cloud calls from project agents count towards your plan's agent
request allowance. Local memory and provider calls do not.

## Trace shared project memory

Give each agent its own identity and Home. On the owner machine, set `ATMEM_HOME` to the agent Home returned by setup and `ATMEM_DB` to the project store. Run `atmem receipts status --subject project:shared`. To include what other gateways in this workspace uploaded, run `atmem trace RECORD_ID --subject project:shared --cloud`. Trace matches keyed fingerprints across gateways. [Team setup and key handling](website/context-receipts.md#teams-on-several-machines)

## Connect an agent

Create a scoped key in your workspace, then run:

```sh
atmem connect --scope project:shared --out atmem.mcp.json
```

Enter the key at the private prompt. AtMem checks the identity and scope, saves the key privately, turns on the
access guard and writes an MCP configuration with no secret in it. Add its `mcpServers` entry to your agent's MCP
configuration.

For two agents that share one memory store, give them different keys and Homes, and the same database path and
permitted scope:

```sh
atmem connect --home /private/agent-a --db /private/project/memory.db --scope project:shared --out agent-a.mcp.json
atmem connect --home /private/agent-b --db /private/project/memory.db --scope project:shared --out agent-b.mcp.json
```

For automation use `--token-stdin`, or `--credential-file` with a private key
registration produced by `atmem workspace create-key`. Keys never appear in the
output or generated MCP configuration. If the scope is rejected, access is not activated.

## Enroll and activate

Sign in with Google or X in the governance dashboard. Create a workspace, policy,
agent identity and scoped key. Then enter the key at a hidden prompt:

```sh
atmem login
atmem governance status --json
atmem governance sync --json
atmem governance activate --json
```

If a secret manager supplies the key, `atmem login --token-stdin` reads it from stdin. Never pass a key as a
command argument. `--api-base` selects another HTTPS deployment that you trust. AtMem saves the credentials to a
local file that only you can read, and checks the policy before it saves the activation. Restart the memory MCP
server after activation.

```sh
atmem mcp --db /your/shared/memory.db --subject project:shared
```

Each agent that needs its own identity needs its own OS configuration directory and key. Agents can share one
database and a project scope you have granted to them. If two agents share a key, you cannot tell them apart in the
records.

The MCP guard keeps a copy of the policy for at most five minutes while tools are in use. If the key has expired or
been revoked, or the policy cannot be refreshed, memory access is refused. A read larger than the policy's byte
limit is withheld. The guard covers the memory MCP server; code that calls the Python SDK directly and other MCP
profiles are not checked by it. Anyone who controls the software on the computer can change its local settings.

## Govern signed delegated context

The same connection also covers `DelegatedContextService.prepare`, the signed context path used by Mem0,
LangGraph, Pydantic AI and custom providers. Keep their local registration and activation in place. The cloud
policy is checked in addition to signatures and local trust.

In the delegated binding, use the exact agent and workspace IDs you enrolled, and grant its `user_id` as a shared
scope. Add the registration's exact `provider_id` to `providerKinds`, and allow delegated queries with
`remoteContextAllowed: true`. You need this consent even for an adapter on your own computer, because it can call a
remote database or model. You control the adapter's own network access.

Before a query reaches the provider, AtMem checks the binding, scope, provider and current policy, and lowers the
provider's byte limit to the policy maximum. The response must then pass signature, binding and digest checks
before AtMem accepts or delivers it. If a governed request fails, AtMem withholds the context and does not switch to
its own memory. Local configurations that are not enrolled keep the fallback setting you chose. Restart the host
process after you activate or deactivate.

## Delegate administration to agents

You can grant `policy:write`, `keys:manage` or both to a key you create. Ordinary keys cannot manage other agents.
Administrative keys cannot manage billing or sign-in accounts, reach other workspaces, widen their own scopes or
create a key that expires later than they do. Policy updates require the current `expectedRevision`.

Administrative permissions are separate from the list of agents allowed to use memory. To remove them, revoke the
key. Revoking a key also disables the keys created from it. Keys can be delegated at most four levels deep.

```sh
atmem workspace policy --json
atmem workspace policy --file reviewed-policy.json --json
atmem workspace keys --json
atmem workspace create-key --agent reviewer --scope project:shared --activate-memory --out /private/reviewer-connection.json
atmem workspace revoke-key --key-id KEY_ID --json
```

`create-key` saves the new secret to a file only you can read before it registers the key. If the network fails,
run the command again with the same output path. It retries the same registration and does not create another
secret. The JSON result contains the path and other details, never the secret. Before the new agent can receive
memory, it must use that credential in its own configuration and the policy must allow it.

`--activate-memory` lets the new agent use memory in the workspace's existing scopes. A delegated agent needs
`policy:write` as well as `keys:manage` to use this option. It cannot widen existing scope or provider grants.
For teams on several machines, use a shared store that you host or a configured provider.

The same operations are available through the `governance_workspace` MCP tool
with `operation`, `agent`, `scopes`, `permissions`, `expires_days`, `activate_memory`, `out`
and `key_id`. MCP callers can pass a structured `policy` object, including its `expectedRevision`, instead of a
local file. The key's permissions apply here too. `memory_capabilities` lists the available memory features and
returns no secrets.

## Cost and recovery

Plan allowances count agent requests to the cloud API. Local remember and recall calls are not counted, and caching
reduces the number of cloud requests. After the three-day trial ends you continue on Free. Paid plans give you more
requests, workspaces and activity history. You pay for your own models and providers. Requests beyond your
allowance and credit are refused. Administrative limits can temporarily block cloud operations. Check your
governance account to review or restore access.

`atmem governance deactivate` turns off the guard on this computer and works without a valid remote key. Restart MCP
afterwards. `atmem logout` removes the local credential but does not revoke it remotely. Revoke it in the dashboard
or with a separate key that has administration permission. Revoking a key does not erase data that was already
returned or copies held by third parties.

## Upgrade and rollback

Connection and policy formats are versioned (`...-v1`). AtMem refuses access if it finds a format it does not
support. Before you upgrade, back up your local databases and configuration. Stop every MCP server that writes to a
shared database during a change that needs a database migration. Pin exact package versions and keep the last
compatible backup. Never open a migrated database with an older package unless that migration's instructions allow
it. Connecting to a workspace and listing context sources need no database migration.

You decide when to upgrade. Choose and pin a release that works with your host and providers. Published support
terms are separate from package compatibility.
