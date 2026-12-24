"""Map final MCP results to ordered source items, without changing the response."""

import json

from .encoding import sha
from .journal import Item

READ = frozenset(
    [
        "memory_search",
        "memory_inspect",
        "memory_recall",
        "memory_recall_decision",
        "memory_recall_block",
        "memory_get_record",
        "memory_get_source",
        "memory_context_pack",
        "memory_persona",
        "memory_list",
        "memory_graph_history",
        "memory_graph_merges",
        "memory_graph_status",
        "memory_audit",
        "search_memory",
        "list_memories",
        "get_profile",
        "rag_search",
        "rag_inspect",
        "guarded_inspect",
        "guarded_execute",
        "context_read",
        "search_history",
        "read_history",
        "check_draft",
        "history_sessions",
        "query_history",
    ]
)
WRITE = frozenset(
    [
        "memory_remember",
        "memory_observe",
        "memory_capture",
        "memory_promote",
        "memory_form_episode",
        "memory_forget",
        "memory_forget_artifact",
        "memory_log_action",
        "add_memory",
        "update_memory",
        "forget_memory",
        "delete_memory",
        "context_write",
        "history_append",
    ]
)
NEITHER = frozenset(
    [
        "receipts_status",
        "trace",
        "governance_workspace",
        "memory_capabilities",
        "memory_stage_user_message",
        "memory_clear_user_message",
        "memory_verify",
        "feedback_capabilities",
        "feedback_outcome",
        "feedback_quality",
        "feedback_report_outcome",
        "feedback_propose_rule",
        "feedback_propose_profile",
        "rag_sources",
        "guarded_tools",
        "context_sources",
        "governance_sources",
        "governance_gateway",
    ]
)


def text_item(record, text, **kwargs):
    return Item(str(record), text.encode("utf-8"), text[:80], **kwargs)


def json_item(row, kind, record=None, source=""):
    data = json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
    identifier = record or (row.get("id") if isinstance(row, dict) else None) or sha(data).hex()
    return Item(str(identifier), data, str(identifier), "application/json", kind, source)


def record_item(row):
    return text_item(row.get("record_id") or row["id"], row["content"])


def source_items(result, source):
    if isinstance(result, dict):
        result = result.get("results", result.get("rows", result.get("memories", result)))
    rows = result if isinstance(result, list) else [result]
    for row in rows:
        if isinstance(row, dict):
            content = row.get("content", row.get("memory", row.get("text")))
            if isinstance(content, str):
                yield text_item(row.get("id") or sha(content.encode()).hex(), content, source=source)
                continue
        yield json_item(row, "source", source=source)


def history_items(tool, result):
    """One item per past-session turn shown (or stored), keyed by its ht_ turn id."""
    if tool == "search_history":
        return [text_item(h["turn_id"], h["snippet"], source=hit["session_pk"], kind="turn")
                for hit in result["results"] for h in (hit, *hit.get("nearby", ()))] + [
                text_item(rule["turn_id"], rule["text"], source=rule["session_pk"], kind="turn")
                for rule in result.get("standing_rules", ())]
    if tool == "read_history":
        session = result.get("session") or {}
        return [text_item(t["turn_id"], t["text"], source=t.get("session_pk") or session["session_pk"], kind="turn")
                for t in result["turns"] if t["text"] and not t["held"]]
    if tool == "check_draft":
        return [text_item(row["turn_id"], row["text"], source=row["session_pk"], kind="turn")
                for row in (*result["left_out"], *result["standing_rules"])]
    if tool == "history_sessions":
        return [json_item(s, "session", s["session_pk"]) for s in result["sessions"]]
    if tool == "query_history":
        items = {}
        for row in result["rows"]:
            for value in row.values():
                if isinstance(value, str) and value.startswith(("ht_", "rec_", "hs_")):
                    kind = "turn" if value.startswith("ht_") else "record" if value.startswith("rec_") else "session"
                    items.setdefault(value, json_item(row, kind, value))
        for turn in getattr(result, "possible", ()):
            items.setdefault(turn, text_item(turn, "read by a query that did not name its entries", kind="turn"))
        return list(items.values())
    if tool == "history_append":
        return [text_item(a["turn_id"], a["content"], source=result["host"] + ":" + result["session_id"], kind="turn")
                for a in result["appended"] if a.get("stored") and a.get("content")]
    return []


def read_items(tool, result, selection):
    if result is None:
        return []
    if tool in {"search_history", "read_history", "check_draft", "history_sessions", "query_history"}:
        return history_items(tool, result)
    if tool in {"memory_list", "memory_recall"}:
        return [record_item(row) for row in result]
    if tool in {"search_memory", "list_memories"}:
        return [text_item(row["id"], row["memory"]) for row in result["results"]]
    if tool == "memory_recall_decision":
        return [record_item(row) for row in result["records"]]
    if tool == "memory_get_record":
        items = [record_item(result["record"])]
        if result.get("source"):
            items.append(json_item(result["source"], "source", result["record"].get("episode_id")))
        return items
    if tool in {"memory_search", "memory_inspect"}:
        return [
            text_item(e["unit_id"], e["text"], source=e["source_range"]["source_id"], kind="passage")
            for e in result["evidence"]
        ]
    if tool == "memory_get_source":
        return [text_item(result["path"], result["text"], kind="source")]
    if tool in {"memory_context_pack", "memory_recall_block", "memory_persona", "get_profile"}:
        return [text_item(rid, text) for rid, text in selection]
    if tool in {"rag_search", "rag_inspect"}:
        hits = result["hits"] if tool == "rag_search" else [result["hit"]]
        return [
            Item(
                json.dumps([h["document_id"], h["chunk_id"]]),
                h["text"].encode(),
                h["title"],
                source=h["source_id"],
                kind="passage",
            )
            for h in hits
        ]
    if tool == "context_read":
        return list(source_items(result["result"], result["source_id"]))
    if tool == "memory_graph_status":
        return [
            json_item(row, "graph")
            for name in sorted(result)
            if isinstance(result[name], list)
            for row in result[name]
        ]
    if tool == "memory_audit":
        return [
            json_item(row, "event", row.get("event_id"))
            for k in ("audit_log", "retrieval_events")
            for row in result[k]
        ]
    if tool in {"guarded_inspect", "guarded_execute"}:
        return list(source_items(result["result"], "guarded")) if "result" in result else []
    return [json_item(row, "graph") for row in (result if isinstance(result, list) else [result])]


def write_items(tool, result, store, subject):
    if tool == "history_append":
        return history_items(tool, result)
    if tool == "context_write":
        returned = result["result"]
        if isinstance(returned, dict) and "result" in returned:
            stored = returned["result"]
            if isinstance(stored, dict) and stored.get("records"):
                return list(source_items(stored["records"], result["source_id"]))
        return [json_item(returned, "acknowledgment", source=result["source_id"])]
    if tool == "memory_promote":
        return [record_item(result)]
    if tool in {"add_memory", "update_memory"}:
        return [text_item(row["id"], row["memory"]) for row in result["results"]]
    if result.get("records"):
        return [record_item(row) for row in result["records"]]
    if result.get("record") and not result.get("duplicate"):
        return [record_item(result["record"])]
    if tool == "memory_form_episode":
        ids = dict.fromkeys(rid for outcome in result.get("outcomes", []) for rid in outcome["record_ids"])
        if ids:
            return [record_item(store.get_record(subject, rid)) for rid in ids]
    receipt = result.get("receipt") or {}
    event = result.get("event_id") or result.get("audit_event_id") or receipt.get("audit_event_id")
    if event:
        return [json_item(store.get_audit_event(subject, event), "event", event)]
    if result.get("episode_id"):
        episode = store.get_episode(subject, result["episode_id"])
        return [json_item(episode, "episode", result["episode_id"])]
    # A refused, duplicate, or empty write produced no new note.
    return []
