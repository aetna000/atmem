# Entity and relationship memory

AtMem builds a graph of the people, things and relationships in your memories and
uses it to find related records. The graph can be rebuilt from the memories at any
time. Every entity, alias and relation has a scope and cites an eligible stored
record. When AtMem follows a path it authorizes each edge, detects repeated edges
and applies the configured hop, candidate and UTF-8 byte limits.

An alias resolves only when exactly one active entity matches. Several matches
produce `review_required`, and a person decides. Merge, split, rename, delete and
supersede operations need a preview tied to a digest, an actor and a reason. Each
leaves a permanent receipt with its lineage and marks the graph for repair.
Rollback restores the earlier rows.

A path shows that its records and edges were eligible when AtMem evaluated them. A
relationship is only as true as its recorded evidence. Forgetting that evidence
removes the path from active use. You can compare two rebuilds by graph digest.
