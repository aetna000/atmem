# Compatibility and upgrades

Use one matching AtMem, companion and host-bridge release. The package installs
its pinned AtBot companion automatically. AtFlows is an optional integration.

## Check your installation

```bash
atmem --version
atmem provider capabilities --json
atmem openclaw memory status
```

Choose the integration guide for your agent or framework. It lists that
integration’s configuration and supported versions. The core Python package
supports Python 3.10–3.13 on Windows, macOS and Linux.

## Upgrade

Back up the AtMem home, memory database and encryption keys. Let active tasks
finish and stop the services you own before changing installed packages.

```bash
python -m pip install --upgrade atmem==2.9.1b11
```

Restart connected clients. If you use OpenClaw, run `atmem openclaw upgrade` and
check `atmem openclaw memory status`. Check shared-memory scopes and provider connections
after the restart.

## Restore

Keep the pre-upgrade backup. A package downgrade does not undo a data migration.
Restore a compatible backup into a separate environment rather than replacing a
live data store with an older copy. Follow the [upgrade and support guide](../upgrade-and-support.md).

See the [release notes](../releases/v2.9.1b11.md) for this version’s defaults and changes.
