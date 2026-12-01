# Governed source gateway

AtMem is the connection point for agents, existing RAG, databases and memory
providers. AtMem.ai keeps identity, subscription, source metadata, per-agent
read/write grants and access receipts. Source content stays at its source.

An operator registers each source once. Each caller uses its own AtMem key.
Authentication and source/scope authorization precede any provider call. Source
credentials are never returned to agents. Read and write grants are independent.
No arbitrary SQL, endpoint, namespace or provider credential is agent-controlled.

Self-hosting uses operator-owned configuration. Paid users may explicitly enable
managed regional hosting. Free/trial users must not provision or invoke managed
workers. Managed hosting uses request-driven workers, not per-customer VMs;
source credentials are stored in Secret Manager only after paid authorization.
Hosted data transits AtMem infrastructure by explicit consent. No hosted memory
database, background model execution or paid test infrastructure is introduced.

Acceptance: A reads RAG only; B reads RAG/database; C reads all and writes memory.
Denied calls never contact providers. Revocation, subscription expiry, unavailable
policy, oversized results, unsafe endpoints and cross-workspace access fail
closed. Administrative credentials cannot retrieve source content.
