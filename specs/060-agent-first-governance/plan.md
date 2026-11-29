# Implementation plan

Baseline: released AtMem 2.3.16 main `24f30db`. Original dirty checkout is separate;
work uses branch `feat/unified-context-discovery` in an isolated worktree.

- `atmem/governance/client.py`: HTTPS/no redirects, bounded envelope, private
  atomic credential file and explicit service/payment/limit errors.
- `guard.py`: opt-in native-MCP guard, at most 30-second cache while active,
  bound identity/scopes/provider and context-byte budget.
- `workspace.py`, `cli.py`, `mcp/server.py`: one administration implementation
  exposed through terminal and MCP. Server-authorized delegation and revision CAS.
- `packages/atbot/.../command.py`: trusted argv command transport, no shell,
  polling output cap, timeout/process cleanup and generic secret-free diagnostics.
- Packaging: AtMem 2.3.17, companion 0.1.2, bridge 2.3.17; optional AtFlows 0.1.8
  extra, no default launcher. Preserve existing explicit companion workflows.
- Private counterpart: Firebase Auth/Firestore/function and dashboard in
  `atmemai-platform`; USD ledger, signed payment webhooks and lifecycle tests.

Use existing memory authority, private-path protection, protocol inventory and
backup/migration machinery. No duplicated memory database or cloud model worker.
Public release follows AGENTS.md, companion-first publication and owner-reviewed
private main. Provider/host coverage must remain explicit at every promotion.

Signed delegated-context qualification: the activated policy also checks exact
agent/workspace/user-scope/provider bindings, requires explicit provider-query
consent, and caps signed context before acceptance. Managed provider failure
does not fall back outside the governed entry point. A real signed fixture
passes canonical acceptance without storing query/context bodies. The combined
governance/MCP/delegated/provider regression set passed 133 cases.
