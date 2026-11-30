# Unified context capability discovery

Created 2026-11-29. Implementation candidate, unreleased.

The owner is building AtMem.ai around agent-first memory and one context interface.
This increment implements discovery for the private website's features 022, 033
and 052. It does not implement hosted provisioning or a universal mutation API.

## User Scenarios & Testing

### US1 — Discover context integrations (P1)

An agent uses CLI, MCP or the Python contract to identify implementations,
operations, optional storage backends and configuration boundaries.

Given a normal installed environment, when it calls discovery, then all three
surfaces return the same secret-free inventory, including Mem0 search-only limits.

### US2 — Avoid false availability and access assumptions (P1)

Given an unconfigured provider or private store, when discovery is called, then
no provider network or memory operation occurs and health remains explicitly unchecked.
Given extra MCP arguments, when the tool is called, then it rejects them rather
than treating discovery as a privileged operation.

## Requirements

- FR-001 Expose one shared Python inventory through CLI provider capabilities and MCP memory_capabilities.
- FR-002 Include native memory, document RAG, delegated adapters and optional canonical/derived backends with operation limits.
- FR-003 Read no configured instances, secrets or memory records and contact no external providers.
- FR-004 Distinguish implementation presence, health, authorization, sharing and planned managed-service availability.
- FR-005 Preserve existing capability negotiation and tool behavior through additive fields/tools.

## Success Criteria

All normal-entry-point CLI, SDK and MCP parity scenarios pass. Existing provider
CLI and memory MCP regression tests pass. Discovery returns fresh independent
values and no unauthorized operation is implied by returned metadata.
