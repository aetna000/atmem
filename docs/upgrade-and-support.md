# Upgrade, compatibility and support

Upgrade the local packages and restart connected clients. Cloud access rules do
not change your local package versions or start an automatic upgrade job.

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
scope with test data. Use a separately identified agent for each key.
AtBot compatibility is pinned by the `atbot` extra; bridge pins are explicit.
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
credential/enforcement change; active policy caching is bounded to five minutes; key expiry still applies inside
that cache window.

## Release support

AtMem 2.9.1b10 pairs with the optional AtBot 0.1.3 and the OpenClaw bridge 2.9.1-beta.10. Persisted-data
upgrade checks include 2.3.12 stable and 2.3.11b1. After upgrading OpenClaw, run `atmem openclaw memory status` and `atmem control verify`. On a gateway, use `atmem receipts status` to check issuance. Select a compatible version for
each host/provider and preserve the supported backup path when updating agents.

For installation or commercial support, contact hello@atmem.ai with the AtMem,
companion and host versions, OS, selected integration and a redacted diagnostic.
Keep credentials and private memory out of reports. Commercial maintenance terms
identify their supported versions and dates in the agreement.
