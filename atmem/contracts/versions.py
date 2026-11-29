"""Protocol capability negotiation."""

from __future__ import annotations

from typing import Any


PROTOCOL_VERSION = "1"

FRAMEWORK_ADAPTERS = {
    "pydantic-ai": {"integration": "native-hooks", "exact_injection": True, "tool_lifecycle": True},
    "langgraph": {"integration": "native-middleware", "exact_injection": True, "tool_lifecycle": True},
    "openai-agents": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "microsoft-agent-framework": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "google-adk": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "smolagents": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "crewai": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "generic": {"integration": "callbacks", "exact_injection": True, "tool_lifecycle": True},
    "mcp": {"integration": "tool-only", "exact_injection": False, "tool_lifecycle": False},
}


def capabilities() -> dict[str, Any]:
    # Derived, not asserted. AtMem cannot stop a host action, so enforcement is
    # reported only while an adapter has registered a real, evidence-backed
    # blocking boundary. Editing a constant cannot turn this on.
    from atmem.task_state.enforcement import (
        agent_delta_tool_adapters,
        enforcing_adapters,
        guard_enforcement_available,
        host_proposal_adapters,
        session_binding_adapters,
    )

    from atmem.contracts.context_capabilities import context_capabilities

    enforcement = guard_enforcement_available()
    return {
        "format": "atmem-capabilities-v1",
        "protocol_versions": [PROTOCOL_VERSION],
        "context_interface": context_capabilities(),
        "features": {
            "source_capture": True,
            "proposal_admission": True,
            "governed_recall": True,
            "stable_context": True,
            "exposure_receipts": True,
            "default_local_vectors": True,
            "external_reranking": False,
            "external_cleanup_acknowledgement": False,
            # Governed Task State (Spec 007). This response is the single
            # authority for what the runtime can actually do: schemas, adapter
            # replies, docs, and tests mirror it and never contradict it.
            "governed_task_state": True,
            # Delivery requires an adapter that can prove exact model-boundary
            # placement and confirm exposure. The generic contract can.
            "governed_task_state_delivery": True,
            # AtMem sees repeated equivalent actions and unmet gates.
            "governed_task_guard_detection": True,
            # It cannot stop a host action. Only an adapter that registers a
            # real blocking boundary flips this, and none does today.
            "governed_task_guard_enforcement": enforcement,
            # Amendment A. These say the runtime implements the capability;
            # whether a given host has it is per-adapter data below, because
            # one adapter may supply a reset signal or register the delta tool
            # while another does not, and one flag cannot describe both.
            "governed_task_session_binding": bool(session_binding_adapters()),
            "governed_task_host_proposal": bool(host_proposal_adapters()),
            "governed_task_agent_delta_tool": bool(agent_delta_tool_adapters()),
            # M0 investigation preview. Core reads are deterministic and do
            # not require memory injection, task activation, or AtBot.
            "durable_execution_evidence": True,
            "deterministic_incident_findings": True,
            "encrypted_full_fidelity_evidence": True,
            "evidence_privilege_hierarchy": True,
            "evidence_collector_plaintext_export": True,
            "evidence_plaintext_streaming_cli": True,
            "evidence_plaintext_streaming_http": False,
            "evidence_plaintext_streaming_mcp": False,
        },
        "default_vector_provider": "hashing-local-v1",
        "context_serializer": "atmem-context-utf8-v1",
        "task_context_serializer": "atmem-task-context-utf8-v1",
        "governed_task_profiles": ["general-v1"],
        "governed_task_enforcing_adapters": list(enforcing_adapters()),
        # Adapter-keyed, following the enforcing-adapters pattern above. An
        # adapter response derives its own availability from these rather than
        # from the global flags.
        "governed_task_session_binding_adapters": list(session_binding_adapters()),
        "governed_task_host_proposal_adapters": list(host_proposal_adapters()),
        "governed_task_agent_delta_tool_adapters": list(agent_delta_tool_adapters()),
        "framework_adapters": FRAMEWORK_ADAPTERS,
        "execution_evidence_adapters": {
            "openclaw": {
                "profile": "m0-investigation-v1",
                "durable_spool": True,
                "producer_sequence": True,
                "explicit_parent_retry_links": True,
                "default_enabled": False,
                "data_capture_default": "full",
                "protected_storage": "AES-256-GCM",
            },
            "mcp": {
                "profile": "tool-only-fixture",
                "durable_spool": False,
                "producer_sequence": False,
                "explicit_parent_retry_links": False,
                "default_enabled": False,
                "data_capture_default": "off",
                "protected_storage": "none",
            },
        },
    }
