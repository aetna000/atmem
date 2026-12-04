# Architecture, authority and threat model

## Data and consent flow

```mermaid
sequenceDiagram
  participant U as User in ChatGPT
  participant C as ChatGPT plugin
  participant A as AtMem OAuth/consent
  participant F as Firebase Auth
  participant M as AtMem engine
  participant D as Firestore
  U->>C: Select scope and request a memory action
  C->>A: OAuth authorization-code + PKCE
  A->>F: Authenticate user (no password retained)
  F-->>A: Authenticated Firebase UID
  A-->>C: Scoped, expiring, resource-bound opaque token
  C->>M: Propose exact scoped operation
  M->>D: Persist encrypted pending intent by generation CAS
  M-->>C: Pending intent and approval URL
  U->>A: Sign in, preview exact intent, approve or cancel
  A->>D: Persist identity/intent-bound approval
  C->>M: Commit same action ID and operation
  M->>M: Validate version, apply native lifecycle/audit
  M->>D: Encrypt household and CAS generation
  D-->>M: Durable commit
  M-->>C: Record IDs and durable/native receipts
```

The service hosts OAuth consent and approval pages. Its account API also serves
the atmem.ai dashboard. For Google or X, the site exchanges a Firebase refresh
token and 15-minute state for a two-minute receipt. Returning to the service
consumes the receipt and matches its state to the initiating browser's signed
cookie. The service accepts verified email or a Google/X provider claim from
the project-bound token exchange. A deletion proof requires authentication
within the preceding five minutes and a separate confirmation.
No chat history or model output is captured in the background.

## Storage and encryption

AtMem Memory/SQLiteStore remains the authority for facts, episodes, graph/FTS,
corrections, supersession, exclusions and native audit/deletion receipts. Cloud
persistence is an adapter around a closed, checkpointed household snapshot.
An account's Firebase UID is resolved from authenticated OAuth, mapped to keyed
opaque Firestore IDs, and never accepted from a tool. Personal/project subject
IDs are derived within that account and membership checked before every read.

A request loads the exact generation/chunks inside a Firestore transaction,
opens private temporary SQLCipher storage and runs native AtMem methods. The
closed encrypted database and policy are packed into a versioned household,
AES-256-GCM sealed with purpose-bound AAD, split into <=256 KiB chunks, and
published by generation compare-and-swap. No successful tool write precedes CAS.
A missing chunk, bad authentication tag or unknown format fails closed.
A lost commit reply leaves possibly active chunks intact. Retrying the intent
returns its persisted result instead of duplicating memory. Old chunks are
removed separately after CAS; cleanup failure is reported, not hidden.

This is a bounded first cloud backend, **not native Firestore indexed retrieval**.
Reads that audit also produce a new snapshot. The dashboard reads an existing
generation without publishing a snapshot or initializing an absent household.
A decision binds the preview fingerprint and leaves the commit to the app.
Dashboard forgetting records the dashboard actor in the native deletion audit.
Conflicting reads/writes may need
retry, and Firestore cost grows with snapshot size. There are no production
latency/scale/availability claims. No vector service, remote embedding provider
or LLM call is required; auto-vectors are disabled for this surface. No ephemeral
Cloud Run filesystem, Firestore mirror or provider reranker becomes an authority.

Keys are operator-owned. SQLCipher encrypts DB/WAL; AES-GCM seals Firestore
snapshots/control records. Key derivation separates purposes. TLS protects
approved production transport. This is not E2EE/zero knowledge, FIPS validation
or a new post-quantum/full-fidelity evidence guarantee. No host transcript capture
is supplied by this plugin. Storage admins who also obtain the key can decrypt.
The default local AtMem installation is not silently converted to encryption.

## Permission matrix

| Path | Required authority | Additional gate |
|---|---|---|
| Discovery/health | Public metadata only | Host/origin/body/rate validation |
| list/search/read/activity/receipt | OAuth memory:read | Account-owned exact scope |
| propose save/correction/project | OAuth memory:write + read | Screening, bounds, idempotency |
| preview exact delete | OAuth memory:delete + read | Exact active ID/version |
| approve/cancel | Independently authenticated human browser | Same UID, CSRF, exact preview and expiry |
| commit save/correct/project | OAuth memory:write + read | Same immutable approved operation; current revision |
| commit delete | OAuth memory:delete + read | Same immutable approved operation; current revision |
| Dashboard account API | Project-bound Firebase ID token, exact site origin, per-account quota | Read own scopes, decide exact intent, forget a versioned record or disconnect an owned app |
| Server DB access | Dedicated service IAM | No browser/client Firestore access |
| Reviewer | Dedicated synthetic account | No owner/other-user data |

OAuth uses exact provided clients and callbacks, code+PKCE S256, explicit
resource binding, hashed credential IDs and encrypted control records, short
access TTL, rotating refresh and revocation of the grant family. Renewing keeps a
connection alive for another 60 days. A renewal repeated within 60 seconds, by a
parallel client or after a lost response, returns the same replacement tokens.
Official ChatGPT CIMD is supported with bounded HTTPS metadata fetching; DCR
is not advertised. Provided clients remain supported. SDK compatibility details and package
schema discrepancy are recorded in the feature research. User approval must
not be model-supplied; there is no MCP approve endpoint or approval boolean.

## Threats and controls

| Threat | Control and remaining limit |
|---|---|
| Cross-user/project access | Derived identity, separate households, scope membership and exact-ID checks; IAM/operator trust remains essential |
| Injection/credential capture | Existing untrusted-proposal screening, HTML escaping, untrusted output labels, no automatic execution; host/model behavior still requires real account tests |
| Forged consent | Human Firebase login, signed HttpOnly session, exact preview, CSRF and origin/expiry checks; user must protect account/session |
| Concurrent update/replay | Intent hash/idempotency key, record revision, atomic engine+intent state and generation CAS |
| Stolen database/chunks | SQLCipher + AES-GCM; key custody/recovery is operator responsibility |
| Revoked/expired auth | Grant validation on each request and immediate OAuth revocation; registered accounts revalidate with Firebase on refresh, with <=10 min active-token windows; remembered browsers are re-checked after 10 min of use |
| Offline/unknown write outcome | No success before durability, exact-intent retry and persisted receipt; no fallback into native local memory |
| Quota/abuse | Verified-email registration (or invited policy), email delivery throttles, snapshot/record/scope/pending/body limits and per-peer process rate limiter; upstream Cloud Run/IAM quotas are still needed; these are not spend caps |
| Leftover data | Lazy draft purge, expired-control TTL/maintenance, obsolete-generation cleanup; provider backups/PITR and external ChatGPT copies remain separate |
| Logging disclosure | Application access logs disabled; no deliberate token/password/content logs. Cloud Run provider request logs can contain URLs/operation references (30-day default retention verified); bodies/credentials are not deliberately logged. Raw synthetic traces stay outside the ZIP |

All content is readable with semantic HTML, labelled forms and keyboard controls.
No essential workflow relies on hover, motion or JavaScript in consent pages.
Real local browser tests exercise the sign-in/preview pages, axe accessibility,
keyboard approval and no-JavaScript form access. Deployed-service and actual
ChatGPT accessibility/confirmation testing remain separate release gates.

## Registered Firebase accounts
The source default remains invited; the current cloud configuration uses registered mode. `access_policy=registered` enables
password registration through the account and connection pages. Firebase creates
the account and sends verification. Password sign-in requires a verified email
in registered mode. Federated sign-in also accepts Google and X provider claims. Registration
alone never creates memories or connects ChatGPT. Email delivery is throttled
atomically per normalized address (120 s) using opaque HMAC IDs and per observed
peer (5 account-email submissions/minute). Firebase quotas also apply. Large public
launches need measured abuse controls; these pilot limits are not a CAPTCHA.

Passwords pass to Firebase over TLS, never into AtMem. Firebase refresh credentials
needed to revalidate registered accounts on plugin OAuth refresh are held in the
encrypted control store, not returned to ChatGPT. Disabled/deleted/changed Firebase
accounts cannot refresh plugin access. Existing access tokens last at most ten
minutes. A browser stays signed in for 30 days; its sign-in is checked with Firebase
again when more than ten minutes have passed. Each connection and browser holds the
Firebase credential of its own sign-in, so signing in again cannot revive one that
a password reset ended. If Firebase is unreachable, a renewal fails with a retryable
error and the existing refresh token stays usable.
Revoke the plugin OAuth grant for immediate invalidation of that grant. Account
registration, password reset and verification resend never expose memory content.
The cloud data-flow acknowledgement is required by this registration form; OAuth
scope consent and per-operation approval are independent server-enforced gates.

## Public-release additions
`/account/delete` is browser-only and freshly authenticated. A permanent account
fence and structural receipt precede physical purge and Firebase deletion. Fenced
chunk staging prevents delayed work from recreating even orphan chunks. Old
account tokens are denied even when their pre-migration control documents lack
an account index. New indexed controls support scoped physical cleanup. Legacy
TTL and provider-history retention remain separate, accurately named limits.
Official ChatGPT CIMD fetches are restricted to chatgpt.com/oauth client documents,
reject redirects and oversized/nonconforming metadata, and cache at most 128
clients for five minutes. Exact redirect URIs come from the trusted document;
no wildcard callbacks or caller-controlled fetch destinations. Discovery reports
public-client method none and issuer-bound response support. This removes manual
per-connection registration when the host selects CIMD; actual host testing is
still required.
