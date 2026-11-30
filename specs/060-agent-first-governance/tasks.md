# Tasks and evidence

- [x] [T001] Preserve the original checkout and rebase isolated source onto released main.
- [x] [T002] Implement R1/R2 enrollment, activation, private credentials and native guard.
- [x] [T003] Implement R3 bound identity, scope-safe verification and read-byte controls.
- [x] [T004] Implement R4/R5 shared workspace administration and recoverable key registration.
- [x] [T005] Implement R6 bounded user-command AtBot provider and explicit egress.
- [x] [T006] Implement R7 optional AtFlows packaging/startup and compatible opt-in tests.
- [x] [T007] Align source candidate versions and add release/setup/upgrade guidance.
- [x] [T008] Exercise private-path, scope, key retry, actor, CLI/MCP and companion regressions.
- [x] [T009] Build clean wheels, install with resolved dependencies, verify metadata and native installed smoke.
- [x] [T010] Exercise the installed CLI/MCP against the actual governance handler using local verified TLS and isolated Firebase emulators.
- [ ] [T011] Finish paired PR/CI qualification and record exact reviewed commits/artifact hashes.
- [ ] [T012] Publish companion, runtime, bridge and immutable website source refresh in required order; verify each registry/deployment separately.
- [ ] [T013] Qualify live human OAuth and paid service activation, account lifecycle, operational cost enforcement and any additional governed host/provider profile before promoting them.

Observed checks: native/companion/memory/audit/media set 110 passed; provider and
delegation regression set 117 passed; package/core install excludes AtFlows;
Twine validates both wheels and sdists. Private backend Node 22 suite: 18 passed.
Installed TLS journey passes enrollment, activation, CLI/MCP administration,
native memory sharing and private denial. These checks do not establish a live
production service, other operating-system coverage or external provider mutation.

Signed delegated-context qualification: the activated policy also checks exact
agent/workspace/user-scope/provider bindings, requires explicit provider-query
consent, and caps signed context before acceptance. Managed provider failure
does not fall back outside the governed entry point. A real signed fixture
passes canonical acceptance without storing query/context bodies. The combined
governance/MCP/delegated/provider regression set passed 133 cases.
