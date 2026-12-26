# Upgrade, compatibility and support

```bash
python -m pip install --upgrade atmem==2.9.4b2
```

Then run your `atmem setup` command again for each agent and restart the agents. AtMem never upgrades itself: signing
in to atmem.ai leaves the version on your computer as it is.

## Preserve a recoverable installation

Record exact AtMem/AtBot and host bridge versions. Stop all writers to a shared
memory database before an upgrade that changes its format; coordinate all agents
using that store. Inspect the selected home and make a verified portable snapshot:

```sh
atmem home status --json
atmem home verify --json
atmem home snapshot /private/backups/atmem-before-upgrade --json
```

Use your own Home and a new private folder for the snapshot. The snapshot stops with an error when an agent is still
writing: close it and try again, instead of copying a database in use. The snapshot contains your encryption keys, so
keep it private.

After the upgrade, run `python -m pip check`, restart your agents, and try saving and finding a test memory.

To go back to an older version you need the snapshot too. Installing an older package does not convert the data back,
so keep the snapshot until you are happy with the new version. `atmem home migrate` can also be rolled back until you
commit it.

## Governance interface compatibility

The connection to atmem.ai uses versioned formats, now v1. AtMem refuses a format it does not know. New optional
fields keep their old meaning, and a change in meaning gets a new version with migration steps. Restart your agents
after changing a key or an access rule. Agents keep a rule for up to five minutes, and a key's end date applies at once.

## Release support

AtMem 2.9.4b2 pairs with the optional AtBot 0.1.3 and the OpenClaw bridge 2.9.4-beta.2. Every stable release is
tested by upgrading real data from earlier versions, from 2.1.0 to 2.9.0. After upgrading OpenClaw, run `atmem openclaw memory status` and `atmem control verify`. On a gateway, use `atmem receipts status` to check issuance. 
For installation or commercial support, contact hello@atmem.ai with the AtMem,
companion and host versions, OS, selected integration and a redacted diagnostic.
Keep credentials and private memory out of reports. Commercial maintenance terms
identify their supported versions and dates in the agreement.
