# Optional delegated context authority

Native AtMem retrieval remains the default. Use delegated mode when another
local provider must choose the context for selected users, agents and
workspaces. AtMem verifies the provider's signed decision, passes that exact
context to the host once, and records authorization and delivery as separate
evidence.

Delegation changes who selects context for a matching turn. The provider keeps
its own memory: AtMem does not import its database or read its internals.
The provider is not bundled with AtMem; you run a compatible provider
separately on the same computer.

## Choose the authority mode

| Mode | Context decision | Delivery and evidence | Failure default |
| --- | --- | --- | --- |
| Native AtMem | AtMem searches governed lexical, graph, and vector memory, then prepares context | Host adapter plus AtMem flight evidence | Safe local ranking or no context |
| Delegated provider | The registered provider signs one exact `inject` or `withhold` decision | AtMem verifies the contract; the host adapter delivers it and records what reached model input | No context |
| Delegated with explicit native fallback | Provider normally decides; AtMem may prepare a new native result only after provider failure | The fallback is labeled `atmem_fallback`, never provider-authorized | Native AtMem context |

Use native mode unless another product must choose the context. AtBot, semantic
retrieval, OpenClaw, Pydantic AI and LangGraph all work without delegated mode.

## Requirements

- AtMem and the relevant host adapter must already be installed and verified.
- Context injection requires AtMem control mode to be active; shadow mode never
  injects context.
- The provider must implement the v1 request and result contracts and hold
  the private half of an Ed25519 signing key.
- AtMem needs the base64 public key, a request key ID, the path of a private
  request-secret file, and a numeric loopback HTTP endpoint such as `127.0.0.1`.
  Remote endpoints and wildcard scopes are rejected.
- The host must supply an authenticated `user_id`. Prompt text, a memory subject,
  or an agent-generated claim is never accepted as user identity.

## Set up a delegated provider

Obtain the provider version, instance ID, key ID, base64 Ed25519
public key, request-credential references, and loopback endpoint. Keep the
provider's request secret in its private mode-0600 file; never paste its bytes.
Find the governed workspace ID with `atmem control agents --json`, then
register exact scopes:

```bash
atmem delegated register \
  --provider-id context-provider \
  --provider-version 1.0 \
  --instance-id local \
  --key-id primary \
  --public-key-file ./provider.pub \
  --request-key-id REQUEST_KEY_ID --request-secret-file /absolute/private/request.key \
  --endpoint http://127.0.0.1:8788/v1/delegated-context \
  --workspace ws_123 \
  --agent main \
  --user local-owner
```

Registration leaves delegation off. Check it, then enable it:

```bash
atmem delegated status
atmem delegated self-test
atmem delegated enable context-provider:local
atmem delegated doctor
```

`self-test` checks signatures and configuration on this computer, then runs
`doctor`. `doctor` checks the configured scope and the provider's authenticated
health. Its state is one of:

- `unconfigured`: no trust registration exists;
- `registered_disabled`: trust exists, but native AtMem still chooses the context;
- `migration_required`: configure request credentials before enabling or making delegated calls;
- `ready`: an enabled provider passed authenticated health for its registered identity;
- `degraded`: delegation is enabled, but the provider cannot be reached.

The dashboard has the same state and actions under **Settings → Context
authority**. The dashboard and CLI change the same private configuration file.

For OpenClaw, map the opaque authenticated user in the bridge configuration:

```json
{
  "delegatedContext": {
    "userId": "local-owner",
    "requireOwner": true
  }
}
```

This mapping does not enable delegation. You turn it on and off
only through the AtMem registration. If OpenClaw cannot confirm the sender is the owner, AtMem
withholds delegated context.

### Isolated local CLI identity

`requireOwner: false` does not grant a user identity by itself. If your
configuration relies on it alone, restore the default owner gate or add the
dedicated local mapping below. Native-only installations need no change.

For a dedicated single-operator CLI process, with shared channels disabled and
no untrusted users able to submit turns, you can configure:

```json
{
  "agentWorkspaces": { "main": "/absolute/isolated-workspace" },
  "delegatedContext": {
    "userId": "local-owner",
    "requireOwner": false,
    "localOperator": {
      "isolated": true,
      "stateDir": "/absolute/private-openclaw-state",
      "agentId": "main",
      "workspaceDir": "/absolute/isolated-workspace",
      "sessionKey": "EXACT_HOST_SESSION_KEY",
      "sessionId": "EXACT_HOST_SESSION_GENERATION"
    }
  }
}
```

Use actual host identifiers, not model text. Agent, absolute workspace, session
key/generation and run ID must match, with no channel/account/chat/sender metadata.
A turn the host marks as non-owner is always refused. After a session reset,
update the mapping with the new session values.

When `messageProvider: "cli"` is absent, set `OPENCLAW_STATE_DIR` to the configured
`stateDir`: an absolute, non-symlink directory owned by the current OS user with
mode 0700. Run `openclaw agent --local` with no delivery/channel/recipient flags;
the effective host configuration must have no configured channels. The mapping
trusts this computer's OS user and cannot protect against a hostile process
running as that same user. Never configure it on a shared gateway.
If the scope is missing or the process origin cannot be verified, AtMem withholds
context. You need both `requireOwner: false` and the complete mapping; otherwise
the default owner gate applies.

Running without `messageProvider` metadata requires POSIX ownership and
permissions, so it is unavailable on Windows, where POSIX permission bits do not
represent ACL isolation. Windows integrations must supply authenticated owner
metadata or a supported host-origin binding. Without either, AtMem withholds
delegated context.

Logs distinguish identity failures from provider authentication failures.
Mem0 with Claude CLI has been tested on OpenClaw 2026.9.2 and 2026.9.3; see the
[compatibility matrix](context-provider-adapters.md#delegated-mode-with-openclaw).

After changing the OpenClaw bridge configuration, verify the complete path:

```bash
atmem openclaw upgrade
atmem control verify
atmem delegated doctor
```

The `delegatedContext` block only maps the authenticated host identity. The host
configuration needs no separate delegation enable flag.

## Complete request and return path

```text
User query
  → host adapter sends query + run/turn/session/agent/user/workspace binding
  → AtMem matches an explicitly enabled trust registration
  → AtMem sends the request to the loopback provider
  → provider returns a signed inject or withhold result
  → AtMem validates identity, scope, time, bytes, receipt and replay state
  → AtMem reserves the turn and suppresses native context preparation
  → host adapter inserts one exact context segment, or inserts nothing
  → host model receives its input
  → adapter confirms the exact delivered segment at the model-input boundary
  → AtMem records provider authorization separately from delivery
  → answer returns to the user
```

AtMem never performs native retrieval after an accepted delegated `inject` or
`withhold` decision. The provider cannot authorize a different turn by changing
an ID, reuse a nonce, introduce its own public key, or cause both native and
delegated memory context to be injected.

## Turn behavior

For a matching scope:

1. AtMem sends the query and authenticated turn binding to the loopback provider.
2. AtMem validates the contract, time window, scope, hashes, replay state,
   and Ed25519 signature.
3. An `inject` result becomes the only memory-context contribution for the turn.
4. A `withhold` result contributes nothing.
5. AtMem confirms the exact segment at model input and records delivery evidence.

AtMem never persists the delegated query or context bytes. It keeps
identifiers, digests, provider attribution, receipt correlation, the decision,
and delivery state. If the provider fails, no context is injected. Native
fallback happens only when `--native-fallback` was set during registration, and
the result is labeled as AtMem-authorized fallback.

## Inspect what happened

Open the dashboard **Evidence** view to read what happened in a flight, or use
the CLI for output that scripts can check:

```bash
atmem blackbox runs
atmem blackbox verify RUN_ID
atmem delegated status --json
```

For a delegated injection, evidence distinguishes:

1. the provider authorized exact bytes for the bound turn;
2. AtMem accepted the signed result and requested delivery;
3. the OpenClaw adapter observed exactly one matching segment at `llm_input`;
4. the model produced output afterward.

Authorization alone is not delivery proof. To know whether the model
followed the context or a real-world action succeeded, check the outcome itself.

## Failure behavior

| Symptom | Meaning | Safe action |
| --- | --- | --- |
| `unconfigured` | No provider trust exists | Keep native mode, or register the provider |
| `registered_disabled` | Registration exists but delegation is off | Review scopes and fingerprint, then enable it |
| `degraded` | Enabled loopback service is unreachable | Start the provider and rerun `atmem delegated doctor` |
| Missing authenticated user | Host could not establish the registered principal | Correct the host identity mapping; do not derive it from prompt text |
| Signature, digest, expiry, binding, or replay rejection | The result did not match the trust contract | Inspect provider logs and issue a fresh, correctly bound result |
| No memory context | The provider withheld context, or delegation failed and nothing was injected | Inspect the flight evidence; enable native fallback only if you want AtMem to answer when the provider fails |

Do not work around a failure by widening user, agent, or workspace scopes. A
provider response cannot register itself or replace its trusted key.

## Disable, remove, or rotate trust

Disable or remove the integration safely:

```bash
atmem delegated disable context-provider:local
atmem delegated remove context-provider:local --yes
```

Disabling affects later turns immediately and leaves historical evidence
unchanged. Removal is allowed only after disabling. To rotate the public key,
disable the registration, replace it with the new key and key ID, inspect the
new fingerprint, run the checks, and enable it again:

```bash
atmem delegated disable context-provider:local
atmem delegated register --replace \
  --provider-id context-provider --provider-version 1.0 --instance-id local \
  --key-id rotated-2026-09 --public-key-file ./provider-rotated.pub \
  --request-key-id REQUEST_KEY_ID --request-secret-file /absolute/private/request.key \
  --endpoint http://127.0.0.1:8788/v1/delegated-context \
  --workspace ws_123 --agent main --user local-owner
atmem delegated status
atmem delegated enable context-provider:local
atmem delegated doctor
```

## Provider implementers

Implement the [request schema](contracts/delegated-context-request-v1.schema.json)
and the [signed result contract](contracts/delegated-context-provider-v1.md).
Implement the [authenticated HTTP profile](contracts/delegated-request-auth-v1.md)
for context and health, and authenticate each request before touching provider
memory or a model. AtMem requires this profile. It also covers request-secret
rotation and migration of registrations that have no request credentials yet.
The contract directory includes signed inject and withhold examples and all
conformance vectors: positive, negative and stateful. Answer before the request
deadline and return the exact binding unchanged.

The complete wire format, and what each record shows, are in the
[v1 contract](contracts/delegated-context-provider-v1.md).

## Built-in optional provider adapters

AtMem includes a shared provider runtime and separate optional Mem0, LangGraph
and Pydantic AI adapters. They use this same v1 contract, and AtMem verifies them
like any other provider. Start with the
[context-provider adapter guide](context-provider-adapters.md), or inspect all
commands locally:

```bash
atmem provider --help
atmem provider init --help
```
