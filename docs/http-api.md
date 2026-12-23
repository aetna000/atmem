# HTTP API and clients

## Your memories, from any program on this computer

Run `atmem api`. It prints the address and the file that holds the token. It needs
no local account or migration, and covers every workspace on this computer.

```bash
TOKEN=$(cat ~/.atmem/config/local-api.token)
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8769/v1/export
```

| Request | What it does |
| --- | --- |
| GET `/v1/workspaces` | Workspaces with memory on this computer |
| GET `/v1/memories?query=…&limit=…&workspace=…` | List, or search with `query` |
| POST `/v1/memories` with `{"content": "…", "workspace": "…"}` | Save a memory |
| GET `/v1/memories/{id}` | Read one |
| PATCH `/v1/memories/{id}` with `{"content": "…"}` | Correct one; returns the new version's ID |
| POST `/v1/memories/{id}/forget` | Forget one; returns a receipt |
| GET `/v1/export?workspace=…` | Every current memory as JSON |

`workspace` can be left out when there is only one. A blocked memory cannot be
corrected until its block is undone. The API answers programs on this computer
only, refuses web pages, and is not reported to Activity on atmem.ai.
The same actions are `atmem edit`, `atmem forget`, `atmem show` and `atmem export`.

The rest of this page describes the API of `atmem dashboard`.

## Retrieval context with evidence

POST `/v1/retrieval/context` retrieves memory for the credential's exact subject,
agent and workspace. The request accepts `query` and an optional
`max_context_bytes` from 256 through 65,536. It returns the selected record IDs and
details of the evidence behind them. It returns context only when the evidence is
sufficient and the AtMem provider is active. In shadow mode it records preparation
evidence without content, and returns `inject: false` and no model context. The
endpoint cannot widen scope, bring back forgotten memory or activate the provider.

POST `/v1/retrieval/form` accepts an `atmem-episode-ingest-v1` body from any host.
The body cannot set its own scope: AtMem takes subject, agent and workspace from the
authenticated principal. It verifies the digest of every part, keeps the links to
source and evidence, and returns the formation receipt with the admission outcomes.
Typed units are not delivered to a model until the protected-storage gate passes
and you activate the profile.

## Continuity extension

Continuity uses the authenticated `/v1` server and evidence roles. Scope comes from
the credential, never from a tenant or workspace field sent by the client. Use the
shipped `atmem.continuity.client.ContinuityClient`. The
[continuity guide](continuity.md) covers credentials and runnable examples.

| Method and route | Purpose |
| --- | --- |
| GET `/v1/continuity` | List workflows visible to the caller |
| POST `/v1/continuity` | Create a workflow; fields are `workflow_key`, `operations`, optional `activate` (false by default) |
| GET `/v1/continuity/{workflow_id}` | Inspect state, attempts and receipts |
| POST `/v1/continuity/{workflow_id}/configure` | Operator enables or pauses work |
| POST `/v1/continuity/{workflow_id}/begin` | Ask whether an attempt may run; the answer can be no |
| POST `/v1/continuity/{workflow_id}/outcome` | Submit a receipt bound to name, lease token, run and attempt |
| POST `/v1/continuity/{workflow_id}/renew` | Renew the authenticated attempt within the limits of its lease policy |
| POST `/v1/continuity/{workflow_id}/abandon` | Record that an operator abandoned the work, with a reason; this does not cancel anything in outside systems |

Each route also checks the workflow and the host or coordinator credential. An
ordinary memory credential does not give operator authority. Creating a workflow
requires full capture and moves the evidence vault to schema 3, so make a backup
first. AtFlows observation is a separate API. The OpenAPI document below covers the
baseline contract. The continuity routes are documented by this table and the
shipped client.

## Baseline contract

The dashboard server offers the `/v1` API on loopback. Obtain the local session credential from `/api/session`, then send it
as `Authorization: Bearer …`. Agent and administrator principals receive
different operation sets; an agent cannot access audit, configuration,
migration, or destructive operations.

The baseline machine-readable contract is
[`docs/contracts/atmem-api-v1.openapi.yaml`](contracts/atmem-api-v1.openapi.yaml).
Python applications can use `atmem.client.AtMemClient`; TypeScript applications
use `@atmem/client`. Both report timeouts, structured errors, and review,
authority and deletion results.

Creating a memory requires an idempotency key, so that you can retry safely. Reusing
the key with different bytes is a conflict. List cursors are opaque and tied to one
scope. A cursor from another principal is invalid, and the error does not reveal
whether that scope exists.

This server is for one user on one computer. It is not safe to bind it to a
non-loopback address. To serve several tenants, your application must configure its own listener and integrate the [production service components](production-service.md).

## Authentication and exact scope

`GET /api/session` returns a local `csrf_token`; the compatibility `/v1` API
accepts this token as a bearer credential. It does not grant an evidence role.
Local dashboard accounts instead use their authenticated session; session-backed
POST operations also require that session's `X-CSRF-Token`. A temporary-password
account must change its password first. Never embed credentials in a public page.

For compatibility bearer calls, `X-AtMem-Subject`, `X-AtMem-Agent` and
`X-AtMem-Workspace` select scope. These headers do not authenticate tenants, so do
not expose this server beyond loopback. Exact evidence operations require an
authenticated evidence principal. Sending `X-AtMem-Role: admin` does not grant
plaintext evidence access.

## Governed continuity

See [continuity setup](continuity.md). These routes require an evidence-role
credential or authorized dashboard session, not the compatibility session token.

| Route | Purpose |
| --- | --- |
| `GET /v1/continuity` | Authorized workflow summaries |
| `GET /v1/continuity/{id}` | Progress, receipts and history within your scope |
| `POST /v1/continuity` | Create operation definitions, which cannot be changed later; disabled by default |
| `POST /v1/continuity/{id}/configure` | Operator enables or pauses new attempts |
| `POST /v1/continuity/{id}/begin` | Controller decides execute, query, completed or blocked |
| `POST /v1/continuity/{id}/outcome` | Submit a receipt bound to lease, run and attempt |
| `POST /v1/continuity/{id}/renew` | Renew a live lease, within limits |
| `POST /v1/continuity/{id}/abandon` | Stop work with an operator reason; the work is not marked successful |

The shipped `ContinuityClient` handles the request format. `continuity_host`
credentials are bound to one workflow. `continuity_coordinator` credentials are
bound to one workspace and may create and activate their own dynamic workflows in
one step. They cannot unpause existing work or give themselves broader access. If
AtMem cannot confirm authority, the work is not dispatched. These endpoints do not
execute tools.

## Read health

With a local credential held in your shell, replacing the port with your server's:

```bash
curl --fail http://127.0.0.1:8765/v1/health \
  -H "Authorization: Bearer $ATMEM_TOKEN"
```

Example response; request IDs and mode depend on your installation:

```json
{"format":"atmem-api-health-v1","status":"healthy","mode":"shadow","limitations":[],"request_id":"example-only"}
```

## Create memory

```http
POST /v1/memories
Authorization: Bearer <local-credential>
Content-Type: application/json
X-AtMem-Subject: demo-user

{"message":"My preferred editor is Vim.","idempotency_key":"demo-editor-1","session_id":"demo"}
```

Required body fields are non-empty `message` and `idempotency_key`; `session_id`
is optional. This saves a real memory, so use test data when experimenting. Reuse the
key only for the exact same operation and payload. After a conflict or an unknown
outcome, check what was stored before you send a new key.

## Retrieve memory

`GET /v1/memories` accepts `query`, `limit` (1–100), and an opaque
`cursor`. Its `atmem-cursor-page-v1` result contains `items`, `next_cursor`,
`count`, `total` and `request_id`.

`POST /v1/query` accepts `{"query":"preferred editor"}` and returns an
`atmem-api-query-result-v1` envelope with `result` and `request_id`. The result shows
what AtMem retrieved. It does not show whether a model received it.

## Operation inventory

Paths below are complete, including `/v1`. This table lists the routes of the loopback server; the linked OpenAPI file covers a smaller subset. Check
`/v1/capabilities` before use. The service enforces session and evidence permissions.

| Method | Path | Inputs / purpose |
| --- | --- | --- |
| GET | `/v1/health` | Authenticated service health |
| GET | `/v1/capabilities` | Available and allowed operations |
| GET, POST | `/v1/memories` | Scoped list / idempotent memory creation |
| POST | `/v1/query` | Body: `query` |
| GET | `/v1/reviews` | Scope-safe review status |
| GET | `/v1/audit` | Administrator; query `limit`, `cursor` |
| GET | `/v1/configuration` | Administrator configuration |
| GET | `/v1/features/{feature}` | Runtime feature capability |
| GET | `/v1/lifecycle` | Query: `record_id`, optional `evaluated_at` |
| POST | `/v1/lifecycle` | `record_id`, `to_state`, `base_generation`, `reason`; optional `evidence` |
| POST | `/v1/interchange/plan` | Scoped dry run: `workspace_id`, `agent_id`, `records` |
| POST | `/v1/media/revoke` | `artifact_id`; revokes controlled media derivatives |
| GET | `/v1/executions` | Execution summaries; optional `limit` |
| GET | `/v1/executions/{execution_id}` | One execution |
| GET | `/v1/evidence/status` | Evidence protection status |
| GET | `/v1/evidence/runs/{run_id}` | Role-filtered run evidence |
| GET | `/v1/evidence/search` | Query: `query`; evidence-role checks apply |
| POST | `/v1/evidence/reconstruct` | `run_id`; rebuilds the run from evidence without repeating any external action |
| POST | `/v1/evidence/replay-manifest` | `run_id`; describes a replay without running tools |
| POST | `/v1/evidence/export/plaintext` | `run_id`, exact `confirmation`; Collector/Admin only |
| POST | `/v1/evidence/delete` | `run_id`, exact `confirmation`; destructive |
| POST | `/v1/evidence/settings/rotate` | Exact `confirmation`; key rotation |
| POST | `/v1/evidence/settings/lock` | Exact `confirmation`; lock evidence |
| POST | `/v1/evidence/settings/unlock` | Exact `confirmation`; unlock evidence |
| POST | `/v1/evidence/settings/capture-mode` | `capture_mode`; privileged setting |
| POST | `/v1/evidence/grants` | `principal_id`, `role`; optional `workspace_id`, `run_id` |
| POST | `/v1/evidence/revoke` | `principal_id`; revoke a grant |

For destructive or export operations, use the dashboard's evidence actions, which
supply the exact confirmation text. Plaintext export returns a base64
payload; decoding it creates a copy no longer protected by AtMem encryption.

## Error interpretation

Errors use `atmem-api-error-v1` with `error.code`, `error.message` and `request_id`.
401 means missing or invalid authentication, 403 means insufficient permission or a
failed CSRF check, 404 means an unknown resource, and 409 can mean that the data
changed or a precondition failed. Keep the request ID for diagnosis. Do not put
credentials or private session content in bug reports.
