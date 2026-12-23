# Evidence, accounts and access

## Four local roles
| Role | Allowed evidence access |
| --- | --- |
| Viewer | Content-free metadata, hashes, integrity and coverage |
| Investigator | Decrypt, view and play retained evidence inside AtMem |
| Evidence Collector | Investigator access plus confirmed plaintext export and evidence settings |
| Administrator | Ultimate local evidence access and user administration |

Agents and API keys do not get these roles.

## First sign-in
Run `atmem init`, keep the printed temporary Administrator password and open
`atmem dashboard`. Sign in and change the temporary password.
Administrators create users and assign roles. For local recovery, inspect
`atmem users --help`; do not expose recovery facilities as a public service.

## Capture settings
With the recorder set up, AtMem records complete runs by default, encrypted. Turn Data off to
keep only encrypted metadata; those runs cannot be replayed. Turn Recorder off to record
nothing new.

When a delegated provider does not allow its content to be kept, AtMem does not keep it. See
[delegated context](../delegated-context-provider.md).

## Encryption boundaries
Control stores, original media and exact text are encrypted on disk. Plaintext files from old
versions or other programs stay as they are until you migrate or remove them.

## Context Receipt privacy

Supported gateway operations produce signed Context Receipts by default, independently of Black Box capture settings. On a connected governance workspace, receipt uploads contain keyed fingerprints, agent and session identifiers, tool names, timestamps and log checkpoints. The receipt upload omits memory text, local title previews and private keys. Protect the journal and keys with your backups. `ATMEM_RECEIPTS=off` in the gateway environment stops new issuance. [Privacy and offline verification](context-receipts.md#privacy-and-verification)

## Evidence is not an external receipt
AtMem records that a tool reported success. The payment or delivery itself is confirmed by the
system that carried it out. See [Black Box](../agent-blackbox.md)
and [backup/recovery](../data-storage-and-backup.md).
