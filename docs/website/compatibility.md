# Compatibility and upgrades

AtMem 2.9.4b1 runs on Python 3.10 to 3.15, on Windows, macOS and Linux. It pairs with OpenClaw
bridge 2.9.4-beta.1. AtBot 0.1.3 and AtFlows 0.1.8 are optional add-ons.

## Check your installation

```bash
atmem --version
atmem provider capabilities --json
atmem openclaw memory status
```

The [integration guide](integrations.md) for your agent or framework lists its settings and versions.

## Upgrade

Back up the AtMem home, memory database and encryption keys. Let active tasks
finish and stop the services you own before changing installed packages.

```bash
python -m pip install --upgrade atmem==2.9.4b1
```

Run your `atmem setup` command again for each agent, then restart the agents. If you use OpenClaw, run `atmem openclaw upgrade` and
check `atmem openclaw memory status`. Check shared-memory scopes and provider connections
after the restart.

## Restore

Keep the pre-upgrade backup. A package downgrade does not undo a data migration.
Restore a compatible backup into a separate environment rather than replacing a
live data store with an older copy. Follow the [upgrade and support guide](../upgrade-and-support.md).

See the [release notes](../releases/v2.9.4b1.md) for this version’s defaults and changes.
