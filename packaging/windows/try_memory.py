"""Save and find a memory through the server that an agent's settings file names."""
import json
import os
import subprocess
import sys

entry = json.load(open(sys.argv[1], encoding="utf-8"))["servers"]["atmem"]


def call(tool, **arguments):
    start = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "try", "version": "1"}}
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": start},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}]
    done = subprocess.run([entry["command"], *entry["args"]], input="".join(json.dumps(line) + "\n" for line in lines), text=True,
                          encoding="utf-8", capture_output=True, timeout=180, env={**os.environ, **entry["env"]})
    try:
        return json.loads(done.stdout.splitlines()[-1])["result"]["content"][0]["text"]
    except (ValueError, KeyError, IndexError):
        raise SystemExit("no answer: " + done.stdout[-500:] + done.stderr[-1500:])


call("add_memory", content="The office alarm code is changed every March")
found = call("search_memory", query="office alarm code")
if "every March" not in found:
    raise SystemExit("not found: " + found)
import onnxruntime  # noqa: E402  Loads only when the C++ runtime is beside python.exe.

print("remembered; semantic search runtime", onnxruntime.__version__)
