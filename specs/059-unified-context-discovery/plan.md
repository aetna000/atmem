# Implementation plan

Use atmem/contracts/context_capabilities.py as the single runtime inventory.
Add provider capabilities to the existing CLI parser and one no-argument MCP
tool. Include the same inventory as an additive context_interface field in existing
capability negotiation. Do not load optional provider modules or inspect instances.

Tests cover surface parity, fresh values, external capability limits and no memory
calls. Existing tests/test_provider_cli.py and tests/test_mcp.py cover compatibility.

This branch is an isolated worktree of the reviewed HEAD. Do not copy unrelated
changes from the owner's main working tree. Package version and publication are
pending the complete release scope, installed-artifact gates and upstream rules.

## Companion follow-on

The same isolated worktree also includes a generic owner-configured AtBot command
transport in packages/atbot. It uses bounded JSON stdin/stdout, explicit egress
classification and existing proposal validation. Its actual native CLI integrations
are pending; see docs/atbot-command-provider.md and the website feature 050.
The companion's public version and AtMem dependency pin must change together only
when the release scope and clean installed-artifact qualification are complete.
