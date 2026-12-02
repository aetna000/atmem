# Implementation plan

1. Source registry and CAS grants in the existing Firebase governance API, separate
   from native memory policy. Fixed workspace/scope/namespace bindings.
2. Python gateway CLI, stdio MCP and authenticated HTTP API, shared connectors.
3. Paid-only managed worker path with Secret Manager, regional routing, bounded
   requests, public-endpoint validation and no pre-paid provisioning.
4. Setup/admin MCP and dashboard source/deployment controls; source credential
   handoff is private and explicit for managed hosting.
5. Deterministic A/B/C end-to-end tests, billing gates, provider protocol tests,
   regression checks and owner-reviewed private website PR. No claims of live
   availability before exact-main deployment and production checks.
