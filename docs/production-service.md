# Production service profile

The `atmem.server` package provides components for a service that you run. Your
application owns its HTTP listener and TLS setup. Validate `ProductionConfig`
before opening a public listener. A public listener needs TLS and an external
secret reference; memory storage needs an encryption-key reference.

Give each key the least tenant and scope access it needs. When you rotate a key,
let the old and new keys overlap for a limited time, then revoke the old one after
clients have moved. Run jobs through the tenant-bound idempotent queue and inspect
dead letters using an operator role.

Take encrypted backups with `encrypted_backup`, keep the receipt,
and regularly restore into an isolated store using `verified_restore`. Compare
record, lifecycle, deletion and audit generations before promotion. Roll back
by stopping workers, routing traffic to the last verified store, revoking new
credentials, and retaining both administrative audit chains.
