"""An MCP server with nothing in it, for an agent opened outside the folder its memory belongs to."""
from __future__ import annotations

import json
import sys


def serve() -> None:
    from importlib.metadata import version

    for raw in sys.stdin.buffer:
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message or "method" not in message:
            continue
        method, reply = message["method"], {"jsonrpc": "2.0", "id": message["id"]}
        if method == "initialize":
            wanted = (message.get("params") or {}).get("protocolVersion", "2025-06-18")
            reply["result"] = {"protocolVersion": wanted, "capabilities": {"tools": {}}, "serverInfo": {"name": "atmem", "version": version("atmem")}}
        elif method == "tools/list":
            reply["result"] = {"tools": []}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "this memory belongs to another folder"}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
