# Declaration-only upstream probes

These snapshots record published declaration shapes for explicit review. They do
not add versions to the native authorization/compatibility allowlist, prove
runtime identity population or qualify an installed host. Missing optional
identity/owner signals must still fail closed.

## OpenClaw 2026.11.2 review — 2026-11-09

Source: the actual published npm archive in [CI run 42613494184](https://github.com/aetna000/atmem/actions/runs/42613494184),
failed latest-context job, artifact `openclaw-declaration-review-2026.11.2`.
The archive SHA-512 matches the independently read registry integrity:

`sha512-SgBml4WLp8V1DdAYkrTPLzVdA/iYo3iuHCtm4788GjaG83QZdd1VeOTlue0HBJGdn3SbFE06b6uPs+AM5ShMgg==`

Compared with 2026.11.1, hook/context bindings, field names and optionality are
identical. No governed task identity appears; sessionId/sessionKey and the owner
signal remain declared, with their recorded optionality. This is declaration
coverage only. The native version allowlist is unchanged.

Snapshot SHA-256: `d998383457b848dd8112e672357e6ea464529ee0cdb0561327205e61304a0c3e`.
The failure-only CI diagnostic never changes a gate result or commits its output;
this snapshot was added only after reviewing the recorded shape and provenance.

## OpenClaw 2026.11.5 review — 2026-11-18

Published archive independently fetched and matched to registry metadata and
[CI run 44117243652](https://github.com/aetna000/atmem/actions/runs/44117243652),
artifact `openclaw-declaration-review-2026.11.5`:

`sha512-mqPlsGLOe8NS85BfP1vWW9YVwFXchsV75QTkEbyR4csylORxts+fmfZp9+qbD7aPbXQIctyjRk+CPL91fDvxBA==`

The first diagnostic omitted the tool context because a narrowly recognized
versioned alias acquired a v2-only optional `runtimeContext.models` field. Source
review confirmed that the default remains version1 and resolves to the same base;
`senderIsOwner`, session identity and their optionality remain declared. The parser
now recognizes exactly the additional reviewed branch. Negative tests still refuse
a changed default, unknown base or unreviewed branch. This is a declaration-reader
correction; it adds no runtime capability or permission.

Compared with 2026.11.2, the agent context drops optional
`heartbeatEventQueueSessionKey`, the tool-hook context adds optional`trigger`,
and the default tool context adds optional`approvalReviewerDeviceIds`,
`assertCompleteResult`, `inputProvenance`, `modelExecution`, `runId` and `sandbox`.
The bridge does not consume the removed field or treat these additions as authority.
Hook/context bindings are unchanged; no governed task identity appears. Missing
identity and owner signals still fail closed. Native compatibility remains unchanged.

Corrected locally extracted snapshot SHA256:
`ac26229d5c7bfa76825eaddc54de9204eead368d972c75bb3b19b1b5cb015c37`.
The earlier CI diagnostic's SHA256 was
`12bb958fec110a32ae047b791735affe1404c60d0d9787500e27b7a830cb48ad`;
it is retained as failure evidence, not silently relabelled a valid extraction.

## OpenClaw 2026.11.6 review — 2026-11-21

The archive from [CI run 44897475361](https://github.com/aetna000/atmem/actions/runs/44897475361)
and the independently fetched npm archive match the registry integrity
`sha512-4MGjAMv8QlVrul3ZbCu8KjM7GhXfLdLzf0IrsO5QZ8LC3oYkduqs2rZiZpPDmTRpT6kXYke/OVaWrB+YmhBHLw==`.
The hook declarations and optionality are identical to the 2026.11.5 probe.
The independent declaration check passed. The native allowlist stays unchanged.

Snapshot SHA-256 is
`edd6af53c95208c971cc89bfa6277911dc7946e1b593b3d8037fece6e9eb0d8d`.

## OpenClaw 2026.11.10 review — 2026-11-27

The npm archive matched the registry and the diagnostic from
[CI run 45919458098](https://github.com/aetna000/atmem/actions/runs/45919458098).
Archive integrity is
`sha512-/FKDjxY1ZdUSXHx1a9b4EUpPRZywM3uv4181g22XImJfp/5+h+fFUZ7B7HthNrdYzq//05zH0Yf7mefzIlWFaQ==`.
The independently extracted snapshot matches the CI snapshot at SHA-256
`890461c122dcff538760b14b354bb6638b6a9951f5acc3ea2b662eb8e38c4352`.

Compared with 2026.11.6, the agent context adds optional `completedTurn`
and `toolNames` fields. The tool context adds optional `backgroundRun`.
Hook bindings and the optional session and owner fields are unchanged.
The declaration gate passed locally. Native authorization is unchanged.

## OpenClaw 2026.11.11 declaration review

The locally fetched npm archive matched [CI run 46141632301](https://github.com/aetna000/atmem/actions/runs/46141632301) at `sha512-WtdcNM9j4J65Uv/+0qoy44ydBLno1M2BN5S93kOZ1YYHGBJG9VsHT2TPmx1K1HnzjBbfMfEzL5RjTlRXN3TqTA==`. Both probes produced the same snapshot, SHA-256 `93cf9113ab55bcab70b5a9b9c4427d976a382fc81f91929570186c46333b2963`. The hook bindings, fields and optionality match 2026.11.10. The version field is the only difference. The compatibility test passed with the existing native permission allowlist.

## OpenClaw 2026.11.12 declaration review — 2026-11-30

The independently fetched npm archive matches the registry/diagnostic from
[CI run 46268508586](https://github.com/aetna000/atmem/actions/runs/46268508586) at
`sha512-YI/DYLQ3t59tMQoWcePggR0X56QUu7odOQf1wj4uNUURjPqdMuUktnxr+E/JKD3zM9NVlgOZwXNubyzGqv+3Hg==`.
Only package metadata and 446 declaration files were extracted; no upstream
application code or lifecycle script was executed. The independent declaration
probe matches the CI snapshot, SHA-256 `a6a6cfba944b8322b6744c0896f05086627792a3f729c1d107ef255ba7481cdf`.
Compared with 2026.11.11, the version is the only change: hook bindings, fields
and optionality are identical. The declaration-only compatibility test passes.
Native permission/version allowlists are unchanged.

## OpenClaw 2026.11.13 review — 2026-12-02

Source: [CI run 46651667814](https://github.com/aetna000/atmem/actions/runs/46651667814),
artifact `openclaw-declaration-review-2026.11.13`. Its archive provenance matches
the independently read official npm registry integrity:

`sha512-OILKeVkIL4DREGf+s2abDV3Mv9oz3HdBrqXyAq+X66//3R3mFsl3KVQGIi29yYyc/RJppwj3mLB4Y1Q2dEuJEA==`

The complete captured hook/context bindings, property names, field types and
optionality are identical to the reviewed 2026.11.12 probe; only the version
changed. No task identity or new authority is introduced. This is a declaration
probe only, not installed-runtime qualification or an expansion of native
authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `70b702f84bca61bc57a77d5b31dfef319f1d8554dc2c1279b2affedd4f43d3ea`.

## OpenClaw 2026.12.2 review — 2026-12-04

Source: [CI run 47296504113](https://github.com/aetna000/atmem/actions/runs/47296504113),
artifact `openclaw-declaration-review-2026.12.2`. Its archive provenance matches
the official npm registry integrity and an independently downloaded archive:

`sha512-+XmyPxA8GjIZvSwkkYpTdhmAtUjY0Ho1eTNcj5aAO9ZF37HTmLUGwaz3hmWY4pjaxVwNwkjtdUMHq/ztbjuajw==`

Compared with the reviewed 2026.11.13 probe, hook bindings are identical and no
field was removed or changed optionality. Three optional fields were added:

- `execRequestOwners` (agent and tool contexts): the turns that started commands
  this run continues. Upstream documents it as ancestry metadata that grants no
  authority or approvals.
- `requesterDeviceId` (agent context): the paired device that sent the turn.
- `turnTainted` (agent context): whether a tool result carried network content.
  Upstream documents it as informational; `false` does not mean trusted.

None is a governed task identity, and the adapter reads none of them. This is a
declaration probe only, not installed-runtime qualification or an expansion of
native authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `b0a361b26db7c4b3d26ffd6e791702b7408887b1f3b42abe2f4611a7449820a1`.

## OpenClaw 2026.12.4 review — 2026-12-08

Source: the published npm archive `openclaw@2026.12.4` (released 2026-12-07),
which made the `latest` matrix job fail on main and every open PR. The locally
packed archive's SHA-512 matches the official npm registry integrity:

`sha512-kiLslVY0s4TYONEdWJUfab2sIbHmOQA3QaQNRrQT+lT0EfAXD+SoiZ4w+G6GOInBFd4/VEeQaKAkqmiYypyI7A==`

Compared with the reviewed 2026.12.2 probe, the recorded shape is identical
apart from the version: same hook bindings, field names and optionality, no
added or removed fields. No governed task identity appears. This is a
declaration probe only, not installed-runtime qualification or an expansion of
native authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `4c31336b507a9cfa772311c4acec96e619bad23aeedab7905ca5079cced403b1`.

## OpenClaw 2026.12.5 review — 2026-12-08

Source: the published npm archive `openclaw@2026.12.5` (released 2026-12-08).
The locally packed archive's SHA-512 matches the official npm registry integrity:

`sha512-r6rvwp671JYaM61j1x00OnFmsrEVTCJHnMKD73QP6ysyTKAQ/o5wpY3gqyqlUxtgYtv0pbbTE7CwIwjzTQGZXw==`

Compared with the reviewed 2026.12.4 probe, the recorded shape is identical
apart from the version. No governed task identity appears. Declaration probe
only; native authorization is unchanged and missing identity/owner values must
still fail closed.

Snapshot SHA-256: `7ed6a6aedadfb977a37712de733fba6945547b8ba723f6f478cc638d7e3c40b3`.

## OpenClaw 2026.12.12 review — 2026-12-16

Source: the published npm archive `openclaw@2026.12.12`, which made the `latest`
matrix job fail on every open PR (first seen on PR #62). The locally packed
archive's SHA-512 matches the official npm registry integrity:

`sha512-fpkRbk1bUZhC4sZEOLn6um01Jvrp7rylwTLWS2FPFmOY6cV+R/uwB1r0AmwCgSS7sVGDoNJebOZheTJXJG4Qfg==`

Only `package.json` and 450 declaration files were extracted; no upstream
application code or lifecycle script was executed. Compared with the reviewed
2026.12.5 probe, hook bindings are identical and no field was removed or changed
optionality. Three optional fields were added:

- `requesterProfile` (tool context `OpenClawPluginToolContext`).
- `reportProgress` (agent context `PluginHookAgentContext`).
- `workspaceMemoryPath` (agent context `PluginHookAgentContext`).

None is a governed task identity or an owner signal, and the bridge reads none
of them. The declaration-only compatibility test passes. This is a declaration
probe only, not installed-runtime qualification or an expansion of native
authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `51e2cfa02459b6e4106751859ede0dc03559eb98b6042d0580722de026706dd0`.

## OpenClaw 2026.12.13 review — 2026-12-16

Source: the published npm archive `openclaw@2026.12.13`, which made the `latest`
matrix job fail on open PRs (first seen on PR #61). The locally packed
archive's SHA-512 matches the official npm registry integrity:

`sha512-VZ68nIhFMUZyaABdaCT4Th8ptJwcQEyoHiirrOnWn/wELty20HLeHTm/yQGm2wZJlxn+fzViNia4yfriLkSkaA==`

Only `package.json` and the declaration files were extracted; no upstream
application code or lifecycle script was executed. Compared with the reviewed
2026.12.12 probe, hook bindings are identical and no field was removed or changed
optionality. One optional field was added:

- `readOnly` (agent context `PluginHookAgentContext`).

It is not a governed task identity or an owner signal, and the bridge does not
read it. The declaration-only compatibility test passes. This is a declaration
probe only, not installed-runtime qualification or an expansion of native
authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `d138118b26cdbce5f5545b62870bfd92a70b52fa80c995190e31781fa7f2952e`.

## OpenClaw 2026.12.14 review — 2026-12-17

Source: the published npm archive `openclaw@2026.12.14`, which made the `latest`
matrix job fail on PR #67. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-C4SOuomOGKb6cZmnQs0a2Vy1mrRu3+EUlpY5tHgnJUcMfwfb89RmeuZsVfAwGp/IgqO3K79tzcCYKQdFhbSbKQ==`

Only `package.json` and the declaration files were extracted; no upstream
application code or lifecycle script was executed. Compared with the reviewed
2026.12.13 probe, the recorded shape is identical apart from the version: hook
bindings, fields and optionality are unchanged. The declaration-only
compatibility test passes. This is a declaration probe only, not
installed-runtime qualification or an expansion of native authorization.
Missing identity/owner values must still fail closed.

Snapshot SHA-256: `c508845d4c119f1c0433df8dfcbe4f93d72cb29dc629c38c3cab6ca34bd180bd`.

## OpenClaw 2026.12.15 review — 2026-12-18

Source: the published npm archive `openclaw@2026.12.15`, which made the `latest`
matrix job fail on PR #70. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-8e/vK3xsGpHcLPp8Z8uU9LnukZPRVeAIt1qoe981jOQTRpbB/jp3/qm+9I6w6aqA8J5XcmuM3aidCrpjBPxAEA==`

Only `package.json` and the declaration files were kept; no upstream
application code or lifecycle script was executed. Two changes from the
reviewed 2026.12.14 probe:

- The v2 branch of `OpenClawPluginToolContext` no longer carries the doc
  comment above `runtimeContext?`. Fields, types and optionality are
  unchanged. The reviewed-branch reader now accepts the branch with or without
  that comment; a changed default, base, field type or optionality is still
  refused (new negative tests in `test/hook-context-parser.mjs`).
- `OpenClawPluginToolContext` gains one optional field,
  `resolveUserMessageExcerpt`. It is not a governed task identity or an owner
  signal, and the bridge does not read it.

Session identity and `senderIsOwner` remain declared with the same optionality.
The declaration-only compatibility test passes. This is a declaration probe
only, not installed-runtime qualification or an expansion of native
authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `cbbdc816de8835ac6f082dadfe24c8f4d0ab6b57a37db3ba21f2db7220041925`.

## OpenClaw 2026.12.16 review — 2026-12-21

Source: the published npm archive `openclaw@2026.12.16`, which made the `latest`
matrix job fail on PR #74. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-mhLE3PUWgGa3Uemsh3ZMEGFV382XaVJAp+ithRkh4kGlp7Rc8fkNzsQ3JOP7PquJGr8n/bcGkNoicWlB/mnQXw==`

Only `package.json` and the declaration files were extracted; no upstream
application code or lifecycle script was executed. Compared with the reviewed
2026.12.15 probe, the recorded shape is identical apart from the version: hook
bindings, fields and optionality are unchanged. The declaration-only
compatibility test passes. This is a declaration probe only, not
installed-runtime qualification or an expansion of native authorization.
Missing identity/owner values must still fail closed.

Snapshot SHA-256: `c902d9621f7aba4969344debb96f8a51d8c57eb352182464ee9f5af5724e9b72`.

## OpenClaw 2026.12.18 review — 2026-12-23

Source: the published npm archive `openclaw@2026.12.18`, which made the `latest`
matrix job fail on PR #75. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-owbcqPP3Elnyk5Uj/aMMAKTKTv/LTa/18nzYGK5/JkrGpfICEGf4s/nQ2rUNOLBR1TnZj4I3izrLtJ63A4gOeA==`

No upstream application code or lifecycle script was executed. Compared with the
reviewed 2026.12.16 probe, the recorded shape is identical apart from the
version: hook bindings, fields and optionality are unchanged. The declaration-only
compatibility test passes. This is a declaration probe only, not
installed-runtime qualification or an expansion of native authorization.
Missing identity/owner values must still fail closed.

Snapshot SHA-256: `a367e08ec7d669c23fe5dfa92e85b94218dc171c1427f7c09546d40d3b169247`.

## OpenClaw 2026.12.19 review — 2026-12-24

Source: the published npm archive `openclaw@2026.12.19`, which made the `latest`
matrix job fail on PR #78. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-YzSnxv4wzOxoQ9VNMrM0BFWfgo++LQ/cmsj/sSm7DfqR7SzuqdAQdGfH5lF7qz4E0EebW77GNbD9UBWsApko7g==`

Only `package.json` and the declaration files were extracted; no upstream
application code or lifecycle script was executed. Compared with the reviewed
2026.12.18 probe, hook bindings are identical and no field was removed or changed
optionality. One optional field was added: `sandboxWorkspaceWritable`. It is not
a governed task identity or an owner signal, and the bridge does not read it. The
declaration-only compatibility test passes. This is a declaration probe only, not
installed-runtime qualification or an expansion of native authorization.
Missing identity/owner values must still fail closed.

Snapshot SHA-256: `07110d0d0097b411a9f245faed39154828f72828c479b7cca9891f57c2e92730`.

## OpenClaw 2026.12.20 review — 2026-12-25

Source: the published npm archive `openclaw@2026.12.20`, which made the `latest`
matrix job fail on PR #80. The locally packed archive's SHA-512 matches the
official npm registry integrity:

`sha512-L0Go1zZ8hd5skk9X3yxk0kkjv+tPNn1CJAj/T4Cguuii4i6qQ74xiV7WjvNOqgvo+9svAlIhQJii5lPdiiSJ7A==`

No upstream application code or lifecycle script was executed. Compared with the
reviewed 2026.12.19 probe, the recorded shape is identical apart from the
version. The declaration-only compatibility test passes. This is a declaration
probe only, not installed-runtime qualification or an expansion of native
authorization. Missing identity/owner values must still fail closed.

Snapshot SHA-256: `8abdee3fb07fa937981626785c9823e3b048c2fb30511af945486bb7b42a0429`.

## OpenClaw 2026.12.24 review — 2026-12-30

The published npm archive for PR #84 matches the registry integrity
`sha512-r62l9CjyWD5FtWPjf3F7dEggcnikQ+4PAXYrzLgRmR3w6OGNOgQmvofEKKjjTojtfeMtv6Md8iJosWuMQ5A3Bg==`.

The recorded hook bindings, identity fields and owner optionality match
2026.12.21. Only the version changed. The declaration check passed locally.
Native authorization remains unchanged and missing owner signals still deny
access. This check does not exercise an installed host.

Snapshot SHA-256 `0d8db1886c778d693720d1b04b8435e5fedd6309759dd568c1dc8ced3b09da86`.

## OpenClaw 2026.12.26

Reviewed the declarations from the npm package with integrity `sha512-acO8vjAYGZmsyO2j4Y2nPfFZXH28qqJBVCTF6EsHTfBvVXasnVIpUAYxis35Ox9/DqdUxxCUbP/OwjrcwUZrqA==`. The version field is the only difference from the 2026.12.24 fixture. The compatibility check passed with optional identity and owner fields. This fixture covers declarations only.

Snapshot SHA-256 `cbda94c965f2a42f4153cc02552284f3eca5fe9242f8a6f3aa7c476af3fc97b6`.
