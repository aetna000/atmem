# Context-provider adapters

AtMem normally retrieves the context itself. With a context-provider adapter,
Mem0, a LangGraph graph or a Pydantic AI agent chooses the context. AtMem then
verifies that choice, delivers the exact result once and records the agent
flight.

Installing or starting an adapter does not enable it. Set it up in this order:

1. install one optional extra;
2. initialize and start its private loopback service;
3. register its public key, request-credential references and exact user, agent, and workspace scopes;
4. inspect status and doctor output;
5. enable that registration.

Disable the registration to go back to native AtMem retrieval immediately.

## Windows file privacy

Provider setup protects signing keys, HMAC credentials and configuration using
owner-only Windows ACLs. On macOS and Linux it checks the file's owner and mode.
AtMem refuses to read files that other accounts can access, reparse points, and
files whose ACLs it cannot verify. On Windows, the current account, SYSTEM and
local Administrators are trusted, so an administrator of the machine can still
read these files. If an existing file is unsafe, AtMem does not repair it for
you: fix its permissions or initialize a new provider instance. On filesystems
without ACL support, access is refused. AtMem uses the documented
[Windows security descriptor API](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getnamedsecurityinfow).

## Mem0

Use Mem0 OSS locally:

```bash
python -m pip install 'atmem[mem0]==2.9.4b2'
atmem provider init mem0-local --kind mem0 --mode oss --port 8788
atmem provider start mem0-local
atmem provider doctor mem0-local
```

The Mem0 extra installs the Python SDK `mem0ai>=2.0.20,<3`. AtMem calls both OSS
and Platform search with `filters={"user_id", "agent_id", "app_id"}` and a
`top_k` limit. Accepted results keep Mem0's ranked order in the signed context
proposal.

For Mem0 Platform, export the credential only in the provider process
environment and select platform mode:

```bash
export MEM0_API_KEY='...'
atmem provider init mem0-cloud --kind mem0 --mode platform --egress hosted --port 8788
```

Every search carries all three authenticated IDs in one call: `user_id`,
`agent_id`, and `app_id` (the AtMem workspace). The adapter never retries without
them, and it discards any result whose scope does not match.

If your application already constructs a configured Mem0 client, expose a
zero-argument Python factory and pass `--factory package.module:build_client`.

## LangGraph

```bash
python -m pip install 'atmem[langgraph-provider]==2.9.4b2'
atmem provider init graph-context --kind langgraph \
  --factory myapp.memory_graph:build_graph --port 8789
atmem provider start graph-context
```

The factory returns a compiled graph or compatible callable. It receives a
fresh `delegated_request` dictionary and a fresh config whose `thread_id` is
bound to the authenticated session and turn. Its final output must have exactly
this shape:

```python
{
    "context_decision": {
        "decision": "inject",
        "items": [{"text": "User likes burgers.", "source_ref": "memory:42"}],
        "source_refs": ["memory:42"],
    }
}
```

Sync and async graphs are supported. An interrupt or malformed result
produces no signed authorization, so no context is injected.

## Pydantic AI

```bash
python -m pip install 'atmem[pydantic-provider]==2.9.4b2'
atmem provider init ai-context --kind pydantic-ai \
  --factory myapp.memory_agent:build_agent --egress local --port 8790
atmem provider start ai-context
```

The factory returns a configured Pydantic AI agent. Use
`atmem.provider_adapters.pydantic_ai.proposal_output_model()` as its
`output_type`, or return a compatible validated output model. AtMem reads only
`AgentRunResult.output`; free-form model text is not accepted.
Mark hosted models with `--egress hosted` so status and receipts show that data
leaves your computer.

## Register and enable exact trust

`atmem provider init` prints a complete registration command with three
placeholders. Replace them using authenticated IDs from your host integration:

```bash
atmem delegated register \
  --provider-id mem0-context-provider --provider-version 1.0 \
  --instance-id mem0-local --key-id primary \
  --public-key-file ~/.atmem/providers/mem0-local/public.key \
  --endpoint http://127.0.0.1:8788/v1/delegated-context \
  --request-key-id REQUEST_KEY_ID --request-secret-file /absolute/private/request.key \
  --workspace WORKSPACE_ID --agent AGENT_ID --user USER_ID
atmem delegated status
atmem delegated enable mem0-context-provider:mem0-local
atmem delegated doctor
```

Provider failure withholds context by default. Native fallback happens only if
you add `--native-fallback` at registration. AtMem still verifies
binding, signature, expiry, replay state, receipt digest, and exact context
bytes, and the host still has to confirm what reached model input.

## Stop and roll back

```bash
atmem delegated disable mem0-context-provider:mem0-local
atmem provider stop mem0-local
atmem provider status mem0-local
atmem provider remove mem0-local --yes
```

Removal deletes the provider's local key and configuration. It does not delete
the external provider's database and does not erase AtMem's historical flight
evidence.

On Windows, AtMem checks that a process belongs to the provider before stopping
it. If Windows answers slowly, the check waits up to 5 seconds, then retries for up
to 10 seconds. AtMem never stops a process whose owner it cannot confirm. If the
process has not exited yet, `stop` returns `stop_pending: true` and keeps its PID
and recovery state. Run `status` again and remove the instance only once `running`
is false.

## Authenticated HTTP and migration

AtMem requires the [HMAC request profile](contracts/delegated-request-auth-v1.md)
for every context and health request. `atmem provider init` generates a request
secret for each instance, separate from its Ed25519 keys, and prints the request
key ID and secret-file path in the registration command. Use those values instead
of the placeholders above.

Unsigned context and health requests are rejected before provider access.
Doctor checks authenticated health. Replaying an identical HTTP request is
rejected, even after a restart.

If a managed instance has no request secret, stop it, run `atmem provider auth-init INSTANCE`,
and start it again. Attach the returned credential references with
`atmem delegated set-request-auth PROVIDER:INSTANCE --request-key-id KEY_ID
--request-secret-file /absolute/private/request.key`, check doctor, then
enable the registration. An enabled registration without credentials stays
blocked until you migrate or disable it. Provider `auth-rotate` and `auth-revoke`
let the old and new secrets overlap for a limited time without a restart; see the
profile for exact commands.

Custom providers, such as the one in our context-provider user study, must use
the same HTTP profile and generate their own request secret for each
installation. AtMem's managed-provider commands do not configure an external
service. Use the public demo keys only for tests.

## Delegated mode with OpenClaw

We tested delegated mode with OpenClaw 2026.9.2 and 2026.9.3, the Claude CLI, Mem0, Qdrant and Ollama:

| What was tested | Result |
| --- | --- |
| Signed requests and receipts | The context in the receipt matches what the agent got, delivered once |
| Provider withholds context | Nothing is delivered |
| Request without an owner, or from another user or workspace | Refused before the provider is called |
| Read and exec tools | Recorded as complete, or as `completed_with_tool_errors` when a tool failed |
| Tool result missing | Recorded as `incomplete_evidence` |

Shared channels were not part of these tests. Test other OpenClaw versions, channels and backends in your own setup.

When the CLI does not send typed completion hooks, the bridge reads final tool results from the host's tool events and
matches them to requests. Model text never counts as a tool result.

See [identity configuration](delegated-context-provider.md#isolated-local-cli-identity), the
[Mem0 test record](implementation-evidence/003/20260909T052000Z-740c5c89d63c-mem0-latest-hosts.md)
and the [user study report](implementation-evidence/003/20260910-context-provider-user-study-2.2.6.md).
