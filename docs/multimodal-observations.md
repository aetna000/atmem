# Governed multimodal observations

AtMem can remember what is in images, audio, video, files and tool artifacts. It
stores a reference to the original and the observations made from it, each with a
scope. With full evidence capture, AtMem also copies the available original bytes
into its protected evidence and artifact vault, so recovery does not depend on the
host's copy. The host reference records where the original came from. With capture
set to metadata only or off, AtMem keeps no original bytes and cannot reconstruct
them.

A caption is an observation and does not replace the image, audio or video it
describes. A thumbnail or transcode must name its source and the digest of the
copied bytes.

Supported locators are `host`, `openclaw`, `file` and `tool` references without
secrets, resolved through a size-limited host callback. Credentials, query
parameters and fragments are rejected. The host is responsible for access control,
stable exact-byte digests, malware checks, and the retention and deletion of the
originals it holds.

Processors receive only authorized bytes, up to a size limit. Hosted processing
sends data off your computer and needs your egress approval. Receipts record
whether processing was local or hosted, redaction, model, provider, revision,
prompt and configuration digest, and the evidence region. Observations are model
inferences, stored with their confidence and source. They can be wrong.

AtMem checks consent and scope again before storage, indexing, retrieval and
delivery. When consent is revoked, AtMem marks the observations and indexes it
controls as removed, and ignores processor output that arrives late. Receipts list
AtMem's copies separately from host originals and from backup copies, which follow
your backup-retention policy.
