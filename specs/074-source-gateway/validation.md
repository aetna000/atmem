# Validation and publication state

Implementation is in source branches, not a published runtime or deployed website.
Public package version is now 2.3.19; do not distribute this local development
wheel under the already-published version or move its tag. A coordinated version
bump/release and owner-merged private website main are required for production.

Local qualification:
- 72 focused Python tests: gateway API/MCP, A/B/C source matrix, denied calls,
  cloud failure, private credentials, read-only SQL, fixed provider namespaces,
  remote AtMem protocol, native memory admission, receipt-reporting failure,
  real loopback HTTP provider, setup progress/quiet/JSON, workspace reuse and
  secret-free host configuration, plus existing governance/setup/CLI regressions.
- Python wheel build and documentation inventory check (82 pages).
- Private backend tests use real Firebase Auth/Firestore emulators. Provider and
  Secret Manager services are injected: no production paid account or Secret
  Manager IAM is claimed qualified by those tests.
- Private website build/gates/docs/browser checks are recorded in its paired PR.

The user's AtMem 2.3.18 Acceptance AWS report is separate evidence: native governed
memory passed on the second run, including persistence after MCP restart, denied
scope and admin read. The first run failed save and admin read without a captured
error. Its cause remains unresolved. Stderr phase/progress updates improve future
diagnosis; they are not evidence that the first-run failure or 85-second latency
has been fixed. No existing memory, billing or production credentials were used
by this feature's local tests.

## Explicit customer-diagram contract

The paired control-plane acceptance suite runs the installed candidate CLI and
real stdio MCP processes against the real HTTP handler and Auth/Firestore emulators.
Twenty macOS checks passed with a real SQLite FTS RAG, read-only database adapter
and durable memory service: one-key setup, native/admin MCP, A/B/C identities,
source discovery and access matrix, zero provider calls on denial, central grant
and revoke, cross-agent shared memory, process/provider restart, denied injection,
fail-closed outage, key revocation and attributed activity without content/secrets.
The first full macOS journey passed; no production services or provider accounts
were used. Generic HTTP adapters are qualified, not every commercial provider.

The installed published 2.3.19 baseline fails the gateway-command requirement.
This is an explicit publication blocker for the complete diagram, not a passing
production qualification. Windows/Linux contract runs are recorded separately.

The journey exposed two gaps now corrected: self-hosted serving accepts an
operator-selected governance API base, and HTTP 401/403 survive the remote-client
boundary as sanitized access denials instead of generic context failures.
