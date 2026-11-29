# Upgrade, compatibility and support

This describes the 2.3.17 source candidate. Package publication and managed-service
activation are separate. No cloud worker or automatic upgrade job is required.

## Preserve a recoverable installation

Record exact AtMem/AtBot and host bridge versions. Stop all writers to a shared
memory database before an upgrade that changes its format; coordinate all agents
using that store. Inspect the selected home and make a verified portable snapshot:

```sh
atmem home status --json
atmem home verify --json
atmem home snapshot /private/backups/atmem-before-upgrade --json
```

Use your configured Home and a new private snapshot destination. Existing Home
snapshot/migration checks refuse unsafe active or incompatible state; resolve
those checks rather than copying a live database and assuming it is consistent.
Keep encryption keys through their supported recovery path. Never publish a
snapshot or place credentials in agent prompts or repository artifacts.

After a release is published and qualified for your selected host, install its
exact version in the intended environment, run `python -m pip check`, restart
local MCP/companion processes and verify remember/recall and a denied private
scope with synthetic data. Use an independently identified agent for each key.
AtBot compatibility is pinned by the AtMem distribution; bridge pins are explicit.
No unattended upgrade is enabled by login or signup.

Rollback requires both a compatible package version and a compatible data
generation. Installing an older package is not a reverse migration. Preserve the
original generation until validation succeeds. Existing `atmem home migrate`
supports prepared/committed generations and explicit rollback of an uncommitted
destination; follow its own contract for the selected source format.

## Governance interface compatibility

The optional cloud connection and response/policy formats are versioned v1.
Unsupported formats fail closed. A service may add optional fields without
changing existing meanings; incompatible semantics need a new version and a
documented migration. A read-byte budget or scope denial cannot become permission
because another host or package version omits a field. Restart hosts after a
credential/enforcement change; active policy caching is bounded to 30 seconds.

## Long-term support plan

The proposed LTS model is an explicitly labelled release line with a published
start/end date, a target 24-month security/critical-correctness maintenance window,
and at least six months' retirement notice. Backports must preserve compatible
data and API contracts. A major migration needs tested backup, validation,
rollback and mixed-agent upgrade instructions before promotion.

This proposal does not designate the current candidate as an LTS release or
promise staffed support, a response-time SLA or support for every upstream model
and host version. Adoption and capacity are owner decisions before an LTS label
is published. Supported host/provider combinations are those qualified for the
named release; an open-ended dependency range is not evidence of compatibility.
