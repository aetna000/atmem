from __future__ import annotations

import json
import sys
from unittest.mock import Mock

from atmem.contracts.context_capabilities import context_capabilities
from atmem.mcp import MCPServer


def test_discovery_preserves_provider_boundaries_and_returns_fresh_values():
    manifest = context_capabilities()
    providers = {p["id"]: p for p in manifest["implementations"]}
    assert providers["mem0"]["operations"] == ["retrieve"]
    assert manifest["instance_health"] == "not_checked"
    assert manifest["managed_service"]["regions"] == ["us-central1"]
    assert manifest["managed_service"]["enrollment"] is True
    assert {p["id"] for p in manifest["storage_backends"]} == {"sqlite", "postgres", "pgvector", "qdrant"}
    manifest["implementations"].clear()
    assert context_capabilities()["implementations"]


def test_cli_and_mcp_share_sdk_discovery_without_touching_memory(monkeypatch, capsys):
    from atmem import cli

    monkeypatch.setattr(sys, "argv", ["atmem", "provider", "capabilities", "--json"])
    cli.main()
    assert json.loads(capsys.readouterr().out) == context_capabilities()
    memory = Mock()
    server = MCPServer(memory)
    tools = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert "memory_capabilities" in {tool["name"] for tool in tools["result"]["tools"]}
    result = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                            "params": {"name": "memory_capabilities", "arguments": {}}})
    assert result["result"]["isError"] is False
    assert json.loads(result["result"]["content"][0]["text"]) == context_capabilities()
    assert memory.mock_calls == []


def test_discovery_rejects_arguments_instead_of_acting_as_an_operation():
    result = MCPServer(Mock()).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "memory_capabilities", "arguments": {"subject_id": "other"}}})
    assert result["result"]["isError"] is True


def test_capability_contract_rejects_false_managed_service_and_invalid_provider():
    import pytest
    from jsonschema_mini import SchemaError, load, validate
    from atmem.contracts import capabilities

    response = capabilities()
    validate(response, load("capabilities.json"))
    response["context_interface"]["managed_service"]["enrollment"] = False
    with pytest.raises(SchemaError):
        validate(response, load("capabilities.json"))
    response = capabilities()
    del response["context_interface"]["implementations"][0]["operations"]
    with pytest.raises(SchemaError):
        validate(response, load("capabilities.json"))
