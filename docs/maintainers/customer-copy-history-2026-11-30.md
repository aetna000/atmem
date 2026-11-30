# Maintainer notes relocated from customer release pages

The versioned product changes and compatibility facts remain in their release notes.


## docs/releases/v2.3.10.md

## Website publication

Public documentation is updated with the release. The private AtMem.ai
source-pin refresh requires a separate owner-reviewed PR; only owner-merged
private main may subsequently be deployed to Firebase. Package availability,
website merge and live deployment are separate publication states.


## docs/releases/v2.3.14.md

 Website publication is a separate owner-reviewed step.


## docs/releases/v2.3.15.md

## Website publication

Package publication, the private AtMem.ai source-pin PR, owner merge and live
deployment are separate states. The owner alone merges the private site PR; only
the checksum-verified artifact from validated private `main` may be deployed.


## docs/releases/v2.3.15.md

The separate dirty Spec051/pgvector work is excluded.

## RAG/feedback engineering status

The implemented Spec 050 document/MCP surfaces are explicit opt-ins in stable
AtMem `2.3.15`. Production qualification remains incomplete. The broader
qualification/host-enforcement roadmap remains incomplete. Existing memory recall, MCP server and DolphinBench routing stay intact.
The document service is opt-in. It is not a bundled law corpus or a legal-advice
system and does not claim current-law completeness.




## Feedback development status relocated from the introduction

Spec: `specs/050-verified-memory-feedback/spec.md`.
The implemented surfaces ship as explicit opt-ins in stable `2.3.15`.
They do not establish production-qualified learning or universal enforcement. Importing `atmem.feedback` enables nothing. Existing recall, stores,
adapters and native authority remain the defaults. The opt-in evidence format
upgrade and new explicit authority boundaries are documented below.

## Current development surfaces

Host-neutral local stdio MCP and CLI, scoped document retrieval, retained context
and per-action outcomes, independent readback, exact metric denominators,
source-grounded review, bounded profiles and typed rules are implemented. The
local dashboard supports authenticated inspection, review, shadow, qualification
selection, rollback and recipient-encrypted export controls. Owner SDKs provide
registered-copy deletion and restore quarantine. Stable package publication covers the implemented guarded surfaces; production
policy qualification and complete installed-host conformance remain outside acceptance.

See [governed RAG and MCP](../governed-rag-and-mcp.md) for executable setup, exact
tools, privacy, format-4 downgrade restrictions and remaining limitations. Readback
of correct state alone never certifies an action; operation-bound evidence is
required. Registered independent checkers now support bounded operational failure
classifications with retained original proofs, exact source/effect linkage and
append-only disputes/human resolution. A diagnosis proposal or trace alone cannot
certify a source absence or a retrieval failure. No internal mental causality or
policy qualification is claimed by these classifications. The offline qualifier
always returns inconclusive. No production
activation, learning or DolphinBench improvement is established by synthetic
tests. The live Hermes installation is unchanged. The new opt-in Hermes service
bridge has been tested against the separate pinned candidate; it is not installed
on the owner's runtime or production-qualified.


