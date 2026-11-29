# Agent-first governance and user-owned execution

Status: implemented source candidate; production service and releases are separate.
Private program mapping: 022–025, 042–054, 060–066 and 069.

An owner connects separately identified agents to explicitly shared native memory,
controls their access through a lightweight service, and lets authorized agents
administer the workspace through CLI/MCP. Agents, models and AtBot remain on user
infrastructure. No running agent worker or model purchase follows from signup.

## Requirements and acceptance

- R1: Enrollment reads a key from a hidden prompt/stdin, verifies its bound
  identity and policy, and saves only an owner-readable local connection.
- R2: Activation is explicit. New native-MCP servers apply shared/blocked scopes,
  provider access and read-byte limits before returning context. Refresh failure
  withholds access. Discovery does not open private stores or require a model.
- R3: Native recall/episode scopes and supported mutation audit actors use the
  authenticated agent/workspace binding, not prompt-supplied identity. Verification
  cannot expand a shared scope to all tenants or arbitrary checkpoint files.
- R4: Workspace CLI/MCP supports policy inspection/CAS updates and key lifecycle.
  Ordinary keys cannot administer. Delegation cannot expand scopes, permissions,
  workspace or expiry, and never grants account/payment authority.
- R5: Creating a delegated key saves its secret privately before network mutation;
  retry reuses that registration. No raw key enters normal JSON output or logs.
- R6: AtBot may invoke an explicitly configured user command using bounded JSON
  transport, output and timeout. No shell interpolation; remote egress remains
  explicit. Proposals cannot authorize canonical memory mutations themselves.
- R7: Core installation excludes AtFlows. Existing optional use requires its extra
  and explicit startup flag. Never stop an unrelated user process.
- R8: Version/pin changes include release notes, metadata, clean installed-artifact
  checks and compatibility guidance. Do not claim production, support terms,
  hosted memory or untested host-wide enforcement from source metadata.

Success: the installed wheel performs enrollment, activation, native shared
remember/recall, private-scope denial and delegated administration against the
actual service handler over trusted TLS; concurrent backend tests prevent leaked
scope, extra credit and overspend. Local/SDK profiles outside the optional guard
retain their documented local authority instead of being silently reconfigured.

Failure cases: revoked key, expired trial, exhausted credit, missing provider,
policy conflict, wrong workspace, oversized context, malformed/expired local
credentials, unavailable service, uncertain key registration, command timeout,
unexpected output and unsupported protocol. Fail closed and preserve recovery.

Signed delegated-context qualification: the activated policy also checks exact
agent/workspace/user-scope/provider bindings, requires explicit provider-query
consent, and caps signed context before acceptance. Managed provider failure
does not fall back outside the governed entry point. A real signed fixture
passes canonical acceptance without storing query/context bodies. The combined
governance/MCP/delegated/provider regression set passed 133 cases.
