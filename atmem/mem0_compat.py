"""Mem0-compatible API on :class:`atmem.Memory`.

Code written for Mem0 OSS (``from mem0 import Memory``) runs against AtMem by
changing the import::

    from atmem import Memory

    m = Memory()                       # default AtMem Home database
    m.add("I am allergic to peanuts.", user_id="alex")
    m.search("what food should I avoid?", filters={"user_id": "alex"})

The methods and return shapes follow Mem0 OSS 2.x:

========================  ===================================================
``add``                   ``{"results": [{"id", "memory", "event", ...}]}``
``search``                ``{"results": [{"id", "memory", "score", ...}]}``
``get``                   one memory dict, or ``None``
``get_all``               ``{"results": [...]}``
``update``                ``{"message": ..., "id": ...}``
``delete``/``delete_all`` ``{"message": ...}`` plus AtMem deletion receipts
``history``               list of ``ADD``/``UPDATE``/``DELETE`` entries
``reset``                 ``{"message": ...}`` plus receipts
========================  ===================================================

Scoping. ``user_id`` is the AtMem subject (memories without a ``user_id`` use
the subject ``"default"``, like ``atmem mcp``). ``agent_id`` is stored on each
record. ``run_id`` *is* AtMem's ``session_id``: the record's source session.
All three are filterable, and a call naming only ``agent_id`` or ``run_id``
spans every subject, as in Mem0.

AtMem semantics that intentionally differ:

* An update never overwrites. ``update`` supersedes the record with a new
  version; ``get``/``update``/``delete``/``history`` accept any version's id
  and act on the current one, so Mem0 code holding an old id keeps working.
* ``delete``/``delete_all``/``reset`` purge every version (content, source
  episode, graph and vector rows) and return verifiable deletion receipts.
  The hash-linked audit chain itself is kept; it never contains memory text.
* Only user-authored messages become trusted memories. ``assistant`` and
  ``system`` messages are reported in ``skipped``; ``tool`` messages are
  admitted as untrusted content and quarantined until promoted.
* Nothing is dropped silently: every message that did not produce a memory
  is listed in ``skipped`` with a reason.
"""

from __future__ import annotations

import hashlib
from typing import Any, Iterable, Mapping

from atmem.filters import FilterError, normalize_filters, scope_filter, subjects_from_filters

DEFAULT_USER_ID = "default"
DEFAULT_SEARCH_THRESHOLD = 0.1
_DEFAULT: Any = object()  # "caller did not pass threshold"
_ANY_SIGNAL: Any = object()  # lexical mode: drop only zero-relevance rows
_SCOPE_KEYS = ("user_id", "agent_id", "run_id")
_TRUSTED_ROLES = {"user", "human"}
_UNTRUSTED_ROLES = {"tool", "function"}


class Mem0CompatibleAPI:
    """Mixin providing the Mem0 OSS memory API on top of AtMem's engine."""

    # ------------------------------------------------------------------ add
    def add(
        self,
        messages: Any,
        *,
        user_id: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        infer: bool = True,
        expiration_date: Any = None,
        expires_at: Any = None,
        source_type: str | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        """Store messages; returns ``{"results": [...], "skipped": [...]}``.

        ``messages`` is a string, a ``{"role", "content"}`` dict, or a list of
        either. ``infer=True`` extracts facts (deterministic rules, the
        optional LLM extractor, or a verbatim note when no rule applies);
        ``infer=False`` stores each user message verbatim.
        """
        _require_scope(user_id=user_id, agent_id=agent_id, run_id=run_id)
        subject_id = user_id or DEFAULT_USER_ID
        results: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        held: list[dict[str, str]] = []
        notices: list[str] = []
        for index, (role, content) in enumerate(_normalize_messages(messages)):
            if role not in _TRUSTED_ROLES and role not in _UNTRUSTED_ROLES:
                skipped.append(
                    {
                        "message_index": index,
                        "role": role,
                        "reason": f"{role}_message_not_user_evidence",
                    }
                )
                continue
            source = source_type
            if role in _UNTRUSTED_ROLES:
                source = "tool_output"
            outcome = self._remember_for_add(
                subject_id,
                content,
                agent_id=agent_id,
                run_id=run_id,
                metadata=metadata,
                infer=infer,
                expires_at=expires_at,
                expiration_date=expiration_date,
                source_type=source,
                actor=actor,
            )
            if outcome.get("held"):
                held.extend(outcome["held"])
                notices.append(outcome["message"])
            by_id = {str(record["id"]): record for record in outcome["records"]}
            for event in outcome.get("events") or ():
                record = by_id.get(str(event["record_id"]))
                if record is None:
                    continue
                item = _item(record)
                item["event"] = event["event"]
                if event.get("previous_memory") is not None:
                    item["previous_memory"] = event["previous_memory"]
                    item["previous_id"] = event["previous_record_ids"][0]
                results.append(item)
            if not outcome["records"]:
                entry: dict[str, Any] = {
                    "message_index": index,
                    "role": role,
                    "outcome": outcome["outcome"],
                    "reason": outcome["reason"],
                }
                if outcome.get("clarification"):
                    entry["clarification"] = outcome["clarification"]
                    notices.append(outcome["clarification"])
                if outcome.get("duplicate_ids"):
                    entry["existing_ids"] = list(outcome["duplicate_ids"])
                if outcome.get("refused"):
                    entry["refused"] = list(outcome["refused"])
                skipped.append(entry)
        answer: dict[str, Any] = {"results": results, "skipped": skipped}
        if held:
            answer["held"] = held
        if notices:
            answer["message"] = " ".join(notices)
        return answer

    def _remember_for_add(self, subject_id: str, content: str, **options: Any) -> dict[str, Any]:
        """One message through the LLM extractor (when enabled) or the rule path."""
        extractor = getattr(self, "_llm_extractor", None)
        if (
            extractor is not None
            and options.get("infer", True)
            and options.get("source_type") in {None, "user_message"}
        ):
            from atmem.extract.llm import remember_with_llm

            return remember_with_llm(self, extractor, subject_id, content, **options)
        return self.remember(subject_id, content, **options)

    # --------------------------------------------------------------- search
    def search(
        self,
        query: str,
        *,
        user_id: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        filters: dict[str, Any] | None = None,
        top_k: int = 20,
        limit: int | None = None,
        threshold: float | None = _DEFAULT,  # type: ignore[assignment]
        rerank: bool = False,
        include_expired: bool = False,
    ) -> dict[str, Any]:
        """Relevance-ranked memories: ``{"results": [{"id", "memory", "score", ...}]}``.

        ``score`` is AtMem's absolute text relevance in ``[0, 1]`` (embedding
        similarity when a local model is set up, otherwise lexical/paraphrase
        coverage). By default, matches under 0.1 are dropped only when learned
        semantic search is active (the score is then a calibrated similarity);
        with lexical scoring alone only rows with no overlap at all are dropped,
        so no weak but true hit is lost.
        Pass ``threshold=`` to choose a floor yourself, or ``None`` for none.
        With a learned model, results are ordered by that relevance; with
        lexical scoring alone, by AtMem's fused ranking. ``rerank`` is accepted for
        compatibility: AtMem's ranking already fuses every available signal.
        """
        del rerank
        merged = _scoped_filters(filters, user_id=user_id, agent_id=agent_id, run_id=run_id)
        top = max(1, int(limit if limit is not None else top_k))
        relevance: dict[str, float] = {}
        candidates: list[tuple[float, float, dict[str, Any]]] = []
        explicit = threshold is not _DEFAULT
        learned = False
        for subject_id in self._mem0_subjects(merged):
            # The default floor only means something on a calibrated, learned
            # similarity. On lexical coverage alone true hits score low, so a
            # floor would silently drop them; then nothing is dropped.
            active = self._learned_semantic_active(subject_id)
            learned = learned or active
            floor = threshold if explicit else (DEFAULT_SEARCH_THRESHOLD if active else _ANY_SIGNAL)
            rows = self.recall(
                subject_id,
                query,
                # Re-rank a wider recall window by absolute relevance.
                limit=max(top * 4, 50),
                filters=merged,
                include_scores=True,
                include_expired=include_expired,
                _relevance=relevance,
            )
            for row in rows:
                score = float(relevance.get(str(row["id"]), 0.0))
                if floor is _ANY_SIGNAL:
                    if score <= 0.0:  # no lexical, paraphrase or semantic overlap at all
                        continue
                elif floor is not None and score < float(floor):
                    continue
                candidates.append((score, float(row.get("score") or 0.0), row))
        # Measured on LongMemEval (benchmarks/recall_parity): with a learned
        # embedding model the relevance channel (semantic similarity, or
        # paraphrase coverage when higher) ranks best; with lexical scoring
        # alone AtMem's fused ranking does. Each breaks ties with the other.
        if learned:
            candidates.sort(key=lambda entry: (-entry[0], -entry[1], str(entry[2]["id"])))
        else:
            candidates.sort(key=lambda entry: (-entry[1], -entry[0], str(entry[2]["id"])))
        results = []
        for score, _rank_score, row in candidates[:top]:
            item = _item(row)
            item["score"] = round(score, 6)
            results.append(item)
        return {"results": results}

    # ------------------------------------------------------------ get / all
    def get(self, memory_id: str) -> dict[str, Any] | None:
        """The current version of a memory (any version's id works), or None."""
        record = self._current_version(memory_id)
        if record is None:
            return None
        return _item(record)

    def get_all(
        self,
        *,
        user_id: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        filters: dict[str, Any] | None = None,
        top_k: int = 100,
        limit: int | None = None,
        include_expired: bool = False,
    ) -> dict[str, Any]:
        """Active, unexpired memories in scope, newest first."""
        merged = _scoped_filters(filters, user_id=user_id, agent_id=agent_id, run_id=run_id)
        top = max(1, int(limit if limit is not None else top_k))
        rows: list[dict[str, Any]] = []
        for subject_id in self._mem0_subjects(merged):
            excluded = self.store.excluded_record_ids(subject_id)
            rows.extend(
                record
                for record in self.list(
                    subject_id, filters=merged, include_expired=include_expired
                )
                if record["id"] not in excluded
            )
        rows.sort(key=lambda record: (str(record["created_at"]), str(record["id"])), reverse=True)
        return {"results": [_item(record) for record in rows[:top]]}

    # --------------------------------------------------------------- update
    def update(
        self,
        memory_id: str,
        data: str,
        *,
        metadata: dict[str, Any] | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        """Supersede a memory with new text; returns the new version's id."""
        record = self._current_version(memory_id)
        if record is None or record.get("status") != "active":
            raise ValueError(f"memory {memory_id} not found")
        result = self.correct_record(
            record["subject_id"],
            str(record["id"]),
            data,
            reason="mem0-compatible update",
            actor=actor,
            metadata=metadata,
        )
        replacement = result["record"]
        return {
            "message": "Memory updated successfully!",
            "id": replacement["id"],
            "previous_id": record["id"],
            "memory": replacement["content"],
        }

    # --------------------------------------------------------------- delete
    def delete(self, memory_id: str, *, actor: str = "user") -> dict[str, Any]:
        """Purge every version of one memory and return the deletion receipt."""
        record = self.store.find_record(memory_id)
        if record is None or record.get("status") == "tombstoned":
            raise ValueError(f"memory {memory_id} not found")
        versions = [
            str(version["id"])
            for version in self._version_chain(record)
            if version.get("status") != "tombstoned"
        ]
        result = self.forget_records(record["subject_id"], versions, actor=actor)
        return {
            "message": "Memory deleted successfully!",
            "deleted_ids": result["record_ids"],
            "receipt": result["receipt"],
        }

    def delete_all(
        self,
        *,
        user_id: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        filters: dict[str, Any] | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        """Purge every memory in scope (all versions, expired included)."""
        merged = _scoped_filters(filters, user_id=user_id, agent_id=agent_id, run_id=run_id)
        return self._purge_scope(merged, message="Memories deleted successfully!", actor=actor)

    def reset(self, *, actor: str = "user") -> dict[str, Any]:
        """Purge every memory of every subject, with one receipt per subject.

        The audit chain is retained (it holds digests, never memory text), so
        a reset remains provable.
        """
        return self._purge_scope(None, message="Memory store reset successfully!", actor=actor)

    def _purge_scope(
        self, filters: dict[str, Any] | None, *, message: str, actor: str
    ) -> dict[str, Any]:
        receipts: list[dict[str, Any]] = []
        deleted: list[str] = []
        subjects = (
            self._mem0_subjects(filters)
            if filters is not None
            else self.store.record_subject_ids()
        )
        for subject_id in subjects:
            ids = [
                str(record["id"])
                for record in self.store.list_records(
                    subject_id,
                    statuses=("active", "quarantined", "superseded"),
                    filters=filters,
                )
            ]
            if not ids:
                continue
            result = self.forget_records(subject_id, ids, actor=actor)
            deleted.extend(result["record_ids"])
            receipts.append(result["receipt"])
        return {
            "message": message,
            "deleted_count": len(deleted),
            "deleted_ids": deleted,
            "receipts": receipts,
        }

    # -------------------------------------------------------------- history
    def history(self, memory_id: str) -> list[dict[str, Any]]:
        """ADD/UPDATE/DELETE entries for every version, linked to audit events."""
        record = self.store.find_record(memory_id)
        if record is None:
            return []
        subject_id = record["subject_id"]
        versions = self._version_chain(record)
        version_ids = {str(version["id"]) for version in versions}
        audit = [
            event
            for event in self.store.list_audit_events(subject_id)
            if str(event.get("record_id") or "") in version_ids
            or version_ids & set(_purged_ids(event))
        ]
        entries: list[dict[str, Any]] = []
        previous: str | None = None
        for position, version in enumerate(versions):
            version_id = str(version["id"])
            content = version.get("content") or None
            created = _first_event(
                audit,
                version_id,
                (
                    "memory.record_created",
                    "memory.record_quarantined",
                    "memory.record_corrected",
                ),
            )
            entries.append(
                {
                    "id": f"{version_id}:{'add' if position == 0 else 'update'}",
                    "memory_id": version_id,
                    "old_memory": previous,
                    "new_memory": content,
                    "event": "ADD" if position == 0 else "UPDATE",
                    "created_at": version.get("created_at"),
                    "updated_at": version.get("updated_at"),
                    "is_deleted": version.get("status") == "tombstoned",
                    "user_id": subject_id,
                    "agent_id": (version.get("raw") or {}).get("agent_id"),
                    "run_id": version.get("source_session_id"),
                    "audit_event_id": created.get("event_id") if created else None,
                    "audit_event_hash": created.get("event_hash") if created else None,
                }
            )
            if content is not None:
                previous = content
        deletions = [
            event for event in audit
            if event.get("event_type") == "memory.forget"
        ]
        if deletions:
            event = deletions[-1]
            entries.append(
                {
                    "id": f"{event.get('event_id')}:delete",
                    "memory_id": str(versions[-1]["id"]),
                    "old_memory": previous,
                    "new_memory": None,
                    "event": "DELETE",
                    "created_at": event.get("created_at"),
                    "updated_at": None,
                    "is_deleted": True,
                    "user_id": subject_id,
                    "agent_id": None,
                    "run_id": None,
                    "audit_event_id": event.get("event_id"),
                    "audit_event_hash": event.get("event_hash"),
                }
            )
        return entries

    # -------------------------------------------------------------- helpers
    def _learned_semantic_active(self, subject_id: str) -> bool:
        """True when a learned (non-hashing) embedding epoch is active for ``subject_id``."""
        if self.store.path == ":memory:":
            return False
        try:
            from atmem.semantic import SemanticIndex, default_index_path

            index_path = default_index_path(self.store.path)
            if not index_path.exists():
                return False
            index = SemanticIndex(index_path, policy=self.policy)
            try:
                epoch = index.active_epoch(subject_id)
            finally:
                close = getattr(index, "close", None)
                if callable(close):
                    close()
        except Exception:
            return False
        provider = str(((epoch or {}).get("identity") or {}).get("provider") or "")
        return bool(epoch) and provider not in {"hashing", "hashing-diagnostic", "hash", "deterministic-hashing"}

    def _mem0_subjects(self, filters: Mapping[str, Any] | None) -> list[str]:
        named = subjects_from_filters(filters)
        if named is not None:
            return named
        return self.store.record_subject_ids()

    def _current_version(self, memory_id: str) -> dict[str, Any] | None:
        record = self.store.find_record(memory_id)
        seen: set[str] = set()
        while record is not None and record.get("status") == "superseded":
            seen.add(str(record["id"]))
            successor = (record.get("raw") or {}).get("superseded_by_id")
            if not successor or successor in seen:
                break
            record = self.store.get_record(record["subject_id"], str(successor))
        if record is None or record.get("status") == "tombstoned":
            return None
        return record

    def _version_chain(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        """Every version of one memory, oldest first."""
        subject_id = record["subject_id"]
        chain: dict[str, dict[str, Any]] = {str(record["id"]): record}
        frontier = [record]
        while frontier and len(chain) < 1000:
            current = frontier.pop()
            neighbours: list[dict[str, Any]] = []
            raw = current.get("raw") or {}
            for related_id in (current.get("supersedes_id"), raw.get("superseded_by_id")):
                if related_id and str(related_id) not in chain:
                    related = self.store.get_record(subject_id, str(related_id))
                    if related is not None:
                        neighbours.append(related)
            neighbours.extend(self.store.records_superseding(subject_id, str(current["id"])))
            neighbours.extend(self.store.records_superseded_by(subject_id, str(current["id"])))
            for neighbour in neighbours:
                key = str(neighbour["id"])
                if key not in chain:
                    chain[key] = neighbour
                    frontier.append(neighbour)
        return sorted(chain.values(), key=lambda row: (str(row["created_at"]), str(row["id"])))


def _require_scope(**scope: str | None) -> None:
    if not any(scope.get(key) for key in _SCOPE_KEYS):
        raise ValueError("at least one of user_id, agent_id or run_id is required")


def _scoped_filters(
    filters: dict[str, Any] | None,
    *,
    user_id: str | None,
    agent_id: str | None,
    run_id: str | None,
) -> dict[str, Any]:
    merged = normalize_filters(
        scope_filter(filters, user_id=user_id, agent_id=agent_id, run_id=run_id)
    )
    if not merged or not _mentions_scope(merged):
        raise FilterError(
            "at least one of user_id, agent_id or run_id is required "
            "(as an argument or in filters)"
        )
    return merged


def _mentions_scope(filters: Mapping[str, Any]) -> bool:
    for key, value in filters.items():
        if key in _SCOPE_KEYS or key in {"subject_id", "session_id"}:
            return True
        if key in {"AND", "OR"} and isinstance(value, list):
            if key == "AND" and any(_mentions_scope(entry) for entry in value):
                return True
            if key == "OR" and value and all(_mentions_scope(entry) for entry in value):
                return True
    return False


def _normalize_messages(messages: Any) -> list[tuple[str, str]]:
    if isinstance(messages, str):
        return [("user", messages)]
    if isinstance(messages, Mapping):
        messages = [messages]
    if not isinstance(messages, Iterable):
        raise ValueError("messages must be a string, a message dict, or a list of them")
    normalized: list[tuple[str, str]] = []
    for entry in messages:
        if isinstance(entry, str):
            normalized.append(("user", entry))
            continue
        if not isinstance(entry, Mapping):
            raise ValueError("each message must be a string or a {'role', 'content'} dict")
        role = str(entry.get("role") or "user").strip().lower()
        content = entry.get("content")
        if isinstance(content, list):
            # OpenAI-style content parts: keep the text parts only.
            content = " ".join(
                str(part.get("text") or "")
                for part in content
                if isinstance(part, Mapping) and part.get("type") in {None, "text"}
            )
        if not isinstance(content, str):
            raise ValueError("message content must be text")
        normalized.append((role, content))
    return normalized


def _item(record: Mapping[str, Any]) -> dict[str, Any]:
    raw = record.get("raw") or {}
    content = str(record.get("content") or "")
    return {
        "id": record["id"],
        "memory": content,
        "hash": hashlib.md5(content.encode("utf-8"), usedforsecurity=False).hexdigest(),
        "metadata": dict(raw.get("metadata") or {}),
        "user_id": record.get("subject_id"),
        "agent_id": raw.get("agent_id"),
        "run_id": record.get("source_session_id"),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "expires_at": raw.get("expires_at"),
        "status": record.get("status"),
    }


def _purged_ids(event: Mapping[str, Any]) -> list[str]:
    payload = event.get("payload") or {}
    if not isinstance(payload, Mapping):
        return []
    return [str(value) for value in payload.get("purged_record_ids") or ()]


def _first_event(
    events: list[dict[str, Any]], record_id: str, types: tuple[str, ...]
) -> dict[str, Any] | None:
    for event in events:
        if str(event.get("record_id") or "") == record_id and event.get("event_type") in types:
            return event
    return None
