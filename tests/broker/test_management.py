import json
from types import SimpleNamespace

import pytest

from atmem.broker import Broker, Refused
from atmem.broker.management import sync


def test_sync_requires_opt_in_and_exact_state(tmp_path):
    calls = []
    def exchange(path, method, body):
        calls.append(body)
        return {"pending": server.pending}
    server = SimpleNamespace(request=exchange, pending=None)
    b = Broker(tmp_path / "lab.db")
    b.create_workspace("lab")
    writer = b.session(b.enrol("lab", "writer"))
    key = b.enrol("lab", "viewer", group="team")
    viewer = b.session(key)
    receipt = writer.share("private-body", group="team")
    assert viewer.pull().receipt == receipt
    def refresh(allow=True):
        return sync(b, "lab", server, "a" * 32, allow_changes=allow)
    refresh()
    metadata = json.dumps(calls)
    assert "private-body" not in metadata and key not in metadata and "key_sha256" not in metadata
    version = calls[-1]["snapshot"]["version"]
    server.pending = dict(id="1"*32, version=version, action="update", agent="viewer", group="team",
                          blocks=["team"], rights=["read"])
    assert refresh(False)["pending"]
    assert viewer.open(receipt)
    assert refresh()["result"] == "applied"
    assert viewer.open(receipt) is None
    with pytest.raises(Refused):
        viewer.share("test", agents=["writer"])
    assert refresh()["pending"]
    server.pending = {**server.pending, "id": "2"*32, "blocks": []}
    assert refresh()["result"] == "stale"
    assert viewer.open(receipt) is None
    with pytest.raises(Refused):
        sync(b, "lab", server, "b"*32)
    b.close()


def test_owner_recovers_only_current_failed_deliveries(tmp_path):
    now = [0]
    b = Broker(tmp_path / "retry.db", clock=lambda: now[0], tries=1, retry_after=5)
    b.create_workspace("lab")
    writer = b.session(b.enrol("lab", "writer"))
    viewer = b.session(b.enrol("lab", "viewer"))
    receipt = writer.share("private", agents=["viewer"])
    viewer.pull()
    def request(path, method, body):
        command = {"version": body["snapshot"]["version"], "id": "3"*32,
                   "action": "recover", "receipt": receipt, "agent": "viewer"}
        return {"pending": command}
    now[0] = 6
    assert sync(b, "lab", SimpleNamespace(request=request), "a"*32, allow_changes=True)["result"] == "applied"
    assert viewer.pull().receipt == receipt
    b.close()
