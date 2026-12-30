import argparse
import json
import os
import subprocess
import sys

import pytest

from atmem.broker.cli import register, run


def test_cli_mcp_handoff_and_revocation(tmp_path):
    parser = argparse.ArgumentParser()
    register(parser.add_subparsers())
    base = ["broker", "--db", str(tmp_path / "shared.db")]
    writer, reader = [str(tmp_path / f"{n}.key") for n in ("writer", "reader")]

    def owner(*args):
        run(parser.parse_args(base + list(args)))

    owner("create", "team")
    owner("enrol", "team", "reader", "--rights", "read", "--key-file", reader)
    owner("enrol", "team", "writer", "--rights", "write", "--key-file", writer)
    if os.name == "posix":
        assert os.stat(reader).st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        owner("enrol", "team", "another", "--rights", "read", "--key-file", writer)

    cmd = [sys.executable, "-m", "atmem", *base]
    sent = subprocess.run([*cmd, "call", "--key-file", writer, "share", "--stdin"],
                          input='{"body":"handoff","agents":["reader"]}', capture_output=True,
                          check=True, text=True, timeout=30)
    receipt = json.loads(sent.stdout)
    with subprocess.Popen([*cmd, "mcp", "--key-file", reader], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        def request(method, **params):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())["result"]

        try:
            assert request("initialize")["serverInfo"]["name"] == "atmem-broker"
            tools = {t["name"] for t in request("tools/list")["tools"]}
            assert "broker_pull" in tools and "broker_enrol" not in tools
            assert request("tools/call", name="broker_pull", arguments={"by": "writer"})["isError"]
            assert request("tools/call", name="broker__me")["isError"]
            message = json.loads(request("tools/call", name="broker_pull")["content"][0]["text"])
            assert (message["receipt"], message["author"], message["body"]) == (receipt, "writer", "handoff")
            request("tools/call", name="broker_confirm", arguments={"receipt": receipt})
            owner("revoke", "team", "reader")
            assert request("tools/call", name="broker_open", arguments={"receipt": receipt})["isError"]
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
