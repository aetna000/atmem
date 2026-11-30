"""Secret-free discovery of context implementations and their capability boundaries."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import Any


def context_capabilities() -> dict[str, Any]:
    """Describe implementations without accessing stores, secrets or provider networks.

    This inventory deliberately makes no claim about configured instances or health.
    A client still needs authenticated configuration and per-operation authorization.
    """
    try:
        package_version = version("atmem")
    except PackageNotFoundError:
        package_version = None
    return {
        "format": "atmem-context-capabilities-v1",
        "package_version": package_version,
        "profile": "local",
        "instance_health": "not_checked",
        "authorization": "Required separately for each operation and scope.",
        "implementations": [
            {
                "id": "atmem",
                "kind": "canonical_memory",
                "operations": ["remember", "recall", "inspect", "forget"],
                "tools": ["memory_remember", "memory_recall", "memory_get_record", "memory_forget"],
                "configuration": "Local memory MCP/SDK identity and scope configuration.",
            },
            {
                "id": "document-rag",
                "kind": "context_source",
                "operations": ["retrieve"],
                "configuration": "Explicit governed RAG registration and source scope.",
            },
            {
                "id": "mem0",
                "kind": "delegated_context",
                "operations": ["retrieve"],
                "modes": ["oss", "platform"],
                "install_extra": "mem0",
                "configuration": "User, agent and workspace search filters; separate delegated trust registration.",
                "limitations": ["Search does not provide external write, correction or deletion operations."],
            },
            {
                "id": "langgraph",
                "kind": "delegated_context",
                "operations": ["retrieve"],
                "install_extra": "langgraph-provider",
                "configuration": "User-supplied graph factory, structured output and delegated trust registration.",
            },
            {
                "id": "pydantic-ai",
                "kind": "delegated_context",
                "operations": ["retrieve"],
                "install_extra": "pydantic-provider",
                "configuration": "User-supplied agent factory, validated output and delegated trust registration.",
            },
            {
                "id": "custom",
                "kind": "delegated_context",
                "operations": ["retrieve"],
                "configuration": "Authenticated requests and signed, bound decisions under the delegated v1 contract.",
            },
        ],
        "storage_backends": [
            {"id": "sqlite", "role": "canonical", "default": True},
            {"id": "postgres", "role": "canonical", "install_extra": "postgres"},
            {"id": "pgvector", "role": "derived_retrieval", "install_extra": "pgvector"},
            {"id": "qdrant", "role": "derived_retrieval", "install_extra": "qdrant"},
        ],
        "boundaries": [
            "Implementation discovery is not instance configuration, availability or access authorization.",
            "Sharing requires explicit scope grants; an agent identifier does not grant shared-memory access.",
            "Derived candidates require canonical record authorization before delivery.",
            "A storage backend is not a connector to arbitrary application database schemas.",
            "Provider authorization, host delivery and independent external outcomes are distinct evidence.",
        ],
        "managed_service": {
            "status": "external_control_plane",
            "enrollment": True,
            "regions": ["us-central1"],
            "billing": False,
            "api_base": "https://atmem.ai/api/governance",
            "data_plane": "user_infrastructure",
        },
    }
