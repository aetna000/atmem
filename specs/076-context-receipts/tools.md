# MCP tool classification

This inventory covers the local memory gateway, governed/guarded memory dispatch, the source gateway and its administration profile. “Read” means a final response can disclose source material. “Write” means an operation can persist a canonical record, episode, deletion or audit action. A tool that only inspects evidence about those operations is listed separately.

| Surface | Class | Tool names | Committed item |
| --- | --- | --- | --- |
| Memory | Read | `memory_recall`, `memory_list`, `memory_recall_decision` | Returned records in order, using the content field. |
| Memory | Read | `memory_get_record`, `memory_get_source` | Record text and any returned source, or the exact decoded snapshot text. |
| Memory | Read | `memory_persona`, `memory_recall_block`, `memory_context_pack` | Text selected by the renderer. A pack includes persona items followed by dynamic items. |
| Memory | Read | `memory_audit`, `memory_graph_history`, `memory_graph_merges`, `memory_graph_status` | Audit events and graph projections can disclose stored evidence. |
| Memory | Write | `memory_remember`, `memory_observe`, `memory_promote`, `memory_form_episode` | Newly stored record contents. Formation can create multiple records. |
| Memory | Write | `memory_capture`, `memory_forget`, `memory_forget_artifact`, `memory_log_action` | Admitted record, stored episode, or the durable audit event for an action or deletion. An audit action is distinguished from a derived note. |
| Memory | Read | `search_memory`, `list_memories`, `get_profile` | Mem0/Supermemory-style aliases: returned memories in order using the memory field; the profile uses the text selected by the renderer. |
| Memory | Write | `add_memory`, `update_memory`, `forget_memory` (also accepted as `delete_memory`) | Newly stored memories, or the durable audit event for a forgotten one. |
| Session history | Read | `search_history`, `read_history`, `check_draft`, `history_sessions`, `query_history` | One item per past-session turn shown, keyed by its `ht_` turn id (search snippets, read turns, query rows that name their entry; when a query returns text without naming entries, every entry whose text it read); session listings commit each session row. Reading a held turn is a denial. |
| Session history | Write | `history_append` | Each stored turn's redacted content, keyed by its `ht_` turn id. |
| Memory | Neither | `memory_stage_user_message`, `memory_clear_user_message` | Callable private OpenClaw handoffs before canonical admission. Omitted from discovery. |
| Memory | Neither | `memory_capabilities`, `memory_verify`, `receipts_status`, `trace` | Discovery, integrity checks and read-only incident evidence. |
| Governed | Read | `rag_search`, `rag_inspect` | The exact passage for each source, document and chunk. |
| Local evidence discovery | Read | `memory_search`, `memory_inspect` | Authorized source ranges and their exact returned text. |
| Guarded | Read | `guarded_execute`, `guarded_inspect` | The disclosed handler result. A blocked execution is a denial. An external handler's effect is reported by that handler. |
| Governed | Neither | `feedback_capabilities`, `rag_sources`, `guarded_tools`, `feedback_outcome`, `feedback_quality` | Capabilities, source metadata, and operational feedback. |
| Governed | Neither | `feedback_report_outcome`, `feedback_propose_rule`, `feedback_propose_profile` | Unverified observations and review proposals, separate from canonical memory. |
| Source gateway | Read | `context_read` | Ordered provider results under the authorized source. |
| Source gateway | Write | `context_write` | Returned canonical records where available. An opaque provider acknowledgment is identified as such. |
| Source gateway | Neither | `context_sources` | Source inventory. |
| Administration | Neither | `governance_workspace`, `governance_sources`, `governance_gateway` | Workspace, grants and gateway management. |

The strict stdio proxy validates argument shape before forwarding requests to the upstream issuer. For a local AtMem child, a rejected call sends a private denial notification to the issuer on the same connection. The memory handler never runs. The authenticated governed variant binds the subject and agent from its application session. The general-purpose dispatcher has no independent access to an external handler's backing store.

## Other package entry points

The following tools belong to independent applications and standalone host helpers. This inventory records their operations so that a receipt from the local gateway is never interpreted as coverage of another application's transport. “Write” includes operations that can change stored memory. “Neither” includes management of proposals, grants and operational evidence.

| Surface | Class | Tool names | Data or effect |
| --- | --- | --- | --- |
| Hosted ChatGPT account | Read | `search_memory`, `read_memory` | Account-scoped stored records. |
| Hosted ChatGPT account | Write | `commit_memory_action` | Can save, correct or delete after approval. |
| Hosted ChatGPT account | Neither | `list_memory_scopes`, `propose_memory`, `propose_memory_correction`, `preview_memory_deletion`, `propose_project_scope`, `get_memory_receipt`, `list_memory_activity` | Scope inventory, approval proposals and structural activity. |
| Code Knowledge | Read | `code_context`, `code_search`, `code_explore`, `code_source`, `code_experience`, `code_query`, `repository_discover` | Source, code indexes, experience and navigation projections. |
| Standalone facts | Read | `fact_search` | Source-linked statements from an exported JSON file. |
| Standalone Hermes discovery proxy | Read | `memory_search`, `memory_inspect` | Scoped loopback discovery lease. The copied stdlib proxy has no journal or key custody. |
| Control plane | Read | `control_prepare`, `control_prepare_task_context`, `control_search_memory`, `control_list_memory_reviews`, `control_get_memory_record`, `control_search_memory_audit`, `control_export_memory_audit` | Host preparation and operator inspection of the control-plane store. |
| Control plane | Write | `control_capture`, `control_sync_memory`, `control_sync_openclaw_memory`, `control_review_memory` | Capture, synchronize or change review status. |
| Control plane | Read | `control_get_flight`, `control_get_flight_story`, `control_export_flight`, `control_evidence_show`, `control_evidence_reconstruct`, `control_evidence_export_plaintext` | Operator access to flight evidence, including content where permitted. |
| Control plane | Neither | `control_observe_task_step`, `control_propose_task_delta`, `control_request_task_lifecycle`, `control_exposure_shown`, `control_task_exposure_shown`, `control_record_blackbox_event` | Task telemetry, proposals and delivery confirmations. |
| Control plane | Neither | `control_status`, `control_verify`, `control_memory_status`, `control_list_flights`, `control_acknowledge_finding`, `control_list_agents`, `control_configure_agents`, `control_activate`, `control_return_to_shadow`, `control_evidence_status`, `control_evidence_set_capture_mode` | Inventory, operator controls and evidence capture settings. |
| Portable agent team | Read | `team_review`, `team_receive` | Authorized passages prepared for review or verified handoff. |
| Portable agent team | Neither | `team_offer`, `team_complete`, `team_inbox` | Handoff references, completion reports and pending run IDs. |
