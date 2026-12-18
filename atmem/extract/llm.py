"""Optional LLM fact extraction over an OpenAI-compatible endpoint (stdlib HTTP).

Off by default. It is used only when the caller opts in explicitly with
``Memory(..., extractor="llm")`` or ``ATMEM_EXTRACTOR=llm``, and an endpoint is
configured:

* ``OPENAI_API_KEY`` (or ``ATMEM_LLM_API_KEY``) -- required for a remote
  endpoint; optional for a loopback one such as a local Ollama,
* ``OPENAI_BASE_URL`` (or ``ATMEM_LLM_BASE_URL``), default
  ``https://api.openai.com/v1``,
* ``ATMEM_LLM_MODEL``, default ``gpt-4o-mini``.

The model only *proposes* facts. Every proposed fact goes through the same
gate as AtBot output (:func:`atmem.extract.validation.propose_from_atbot`):
content screening, grounding in the source message, and review routing for
sensitive claims. Accepted facts are then admitted by ``Memory.remember`` --
which screens again, deduplicates, supersedes by fact slot and audits. A
message that fails screening, or comes from untrusted content, is never sent
to the model.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any
from urllib.parse import urlparse
import urllib.error
import urllib.request

from atmem.core.canonical import sha256_hex

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_MAX_FACTS = 20

SYSTEM_PROMPT = """You extract durable personal memories from one user message.
Return JSON: {"facts": [{"fact": str, "fact_key": str|null, "confidence": number}]}.
Rules:
- Each fact is one short third-person sentence starting with "User" (e.g. "User is allergic to peanuts.").
- Use only information stated in the message. Do not infer, guess or add advice.
- fact_key is a short lowercase slot name for single-valued attributes
  (e.g. "favourite editor", "home city"), or null for facts that can accumulate.
- Skip questions, greetings, instructions to the assistant and anything secret
  (passwords, keys, tokens, card numbers).
- confidence is between 0 and 1.
Return {"facts": []} when nothing is worth remembering."""


class LLMExtractionError(RuntimeError):
    """The configured endpoint failed or returned an unusable answer."""


@dataclass(frozen=True)
class LLMExtractor:
    base_url: str
    model: str
    api_key: str | None = None
    timeout: float = 30.0

    @classmethod
    def from_environment(cls) -> "LLMExtractor":
        base_url = (
            os.environ.get("ATMEM_LLM_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or DEFAULT_BASE_URL
        ).rstrip("/")
        api_key = os.environ.get("ATMEM_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("the LLM extractor base URL must be an http(s) URL")
        if parsed.scheme == "http" and parsed.hostname not in _LOOPBACK:
            raise ValueError("a remote LLM extractor endpoint must use https")
        if not api_key and parsed.hostname not in _LOOPBACK:
            raise ValueError(
                "extractor='llm' needs OPENAI_API_KEY (or ATMEM_LLM_API_KEY) for a "
                "remote endpoint; set OPENAI_BASE_URL to a local endpoint otherwise"
            )
        return cls(
            base_url=base_url,
            model=os.environ.get("ATMEM_LLM_MODEL") or DEFAULT_MODEL,
            api_key=api_key or None,
        )

    def identity(self) -> dict[str, str]:
        """Secret-free description recorded with every interpreted memory."""
        return {"provider": "openai-compatible", "model": self.model, "endpoint": self.base_url}

    def extract(self, message: str) -> list[dict[str, Any]]:
        body = json.dumps(
            {
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": message},
                ],
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise LLMExtractionError(f"LLM extraction request failed: {exc}") from exc
        try:
            content = payload["choices"][0]["message"]["content"]
            parsed = json.loads(content) if isinstance(content, str) else content
            facts = parsed["facts"] if isinstance(parsed, dict) else parsed
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMExtractionError("LLM extraction returned malformed JSON") from exc
        if not isinstance(facts, list):
            raise LLMExtractionError("LLM extraction did not return a list of facts")
        return [row for row in facts[:_MAX_FACTS] if isinstance(row, dict)]


def remember_with_llm(
    memory: Any,
    extractor: Any,
    subject_id: str,
    message: str,
    **options: Any,
) -> dict[str, Any]:
    """Extract with the model, validate every claim, then admit through remember()."""
    from atmem.contracts import AuthorityScope
    from atmem.core.policy import classify_source
    from atmem.extract.context import build_resolution_context
    from atmem.extract.models import ProposalAction
    from atmem.extract.validation import propose_from_atbot, screen_content

    source = options.get("source_type") or classify_source(message)
    screening = screen_content(message, trusted=source == "user_message")
    if source != "user_message" or not screening.admissible:
        # Untrusted or secret-bearing text never leaves the machine; the rule
        # path refuses or quarantines it with full audit.
        return memory.remember(subject_id, message, **options)
    try:
        facts = extractor.extract(message)
    except LLMExtractionError as exc:
        result = memory.remember(subject_id, message, **options)
        result["llm"] = {"status": "unavailable", "error": str(exc)[:300]}
        return result

    scope = AuthorityScope(
        subject_id,
        str(options.get("agent_id") or "atmem-llm-extractor"),
        "default",
    )
    context = build_resolution_context(memory.store, subject_id, scope=scope)
    source_id = f"llm-{sha256_hex(message)[:32]}"
    accepted: list[tuple[str, str | None]] = []
    rejected: list[dict[str, Any]] = []
    for row in facts:
        # Grounding compares fact tokens with the message; a sentence-final
        # period on the model's fact would otherwise hide its last word.
        candidate = dict(row)
        if isinstance(candidate.get("fact"), str):
            candidate["fact"] = candidate["fact"].strip().rstrip(".!")
        [proposal, *_] = propose_from_atbot(
            [candidate], message, scope=scope, source_id=source_id, context=context
        )
        if proposal.action in {ProposalAction.REJECT, ProposalAction.NOOP} or not proposal.fact:
            rejected.append({"reason_codes": list(proposal.reason_codes)})
            continue
        if proposal.review_required:
            rejected.append(
                {"reason_codes": [*proposal.reason_codes, "requires_review"]}
            )
            continue
        key = row.get("fact_key")
        accepted.append((proposal.fact, str(key) if isinstance(key, str) and key.strip() else None))

    if not accepted:
        result = memory.remember(subject_id, message, **options)
    else:
        result = memory.remember(
            subject_id,
            message,
            raw={
                "interpreter": _interpreter_label(extractor),
                "interpretation_assurance": "model_interpreted",
                "source_binding": "caller_supplied",
            },
            _interpreted_facts=accepted,
            **options,
        )
    result["llm"] = {
        "status": "ok",
        "proposed": len(facts),
        "accepted": len(accepted),
        "rejected": rejected,
    }
    return result


def _interpreter_label(extractor: Any) -> str:
    identity = extractor.identity() if hasattr(extractor, "identity") else {}
    return f"llm:{identity.get('model') or 'unknown'}"
