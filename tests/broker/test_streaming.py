import os

import pytest

from atmem import _engine
from atmem.broker import Broker, PostgresBroker, Refused


def test_default_and_persisted_mode(tmp_path):
    assert _engine.mode(tmp_path, None) == "classic"
    assert not list(tmp_path.iterdir())
    for mode in ("streaming", "distributed", "classic"):
        assert _engine.mode(tmp_path, mode) == _engine.mode(tmp_path, None) == mode
    with pytest.raises(ValueError):
        _engine.mode(tmp_path, "other")


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_replay_live_permissions_and_independent_readers(tmp_path, backend):
    if backend == "postgres":
        dsn = os.environ.get("ATMEM_TEST_BROKER_DSN")
        if not dsn:
            pytest.skip("set ATMEM_TEST_BROKER_DSN to a disposable PostgreSQL database")
        factory = lambda: PostgresBroker(dsn)
    else:
        factory = lambda: Broker(tmp_path / "existing-broker.db")
    from uuid import uuid4
    workspace = uuid4().hex
    writer, observer = factory(), factory()
    try:
        writer.create_workspace(workspace)
        w = writer.session(writer.enrol(workspace, "writer"))
        key = writer.enrol(workspace, "reader")
        reader = observer.session(key)
        replay = _engine.Subscription(reader)
        assert replay.poll() == []
        w.share("private", agents=["writer"])
        receipt = w.share("public", agents=["reader"])
        assert replay.poll() == [{"seq": 2, "receipt": receipt}]
        assert reader.pull().receipt == receipt
        reader.confirm(receipt)
        again = _engine.Subscription(reader, replay.cursor)
        assert again.poll() == []
        withdrawn = w.share("removed", agents=["reader"])
        w.withdraw(withdrawn)
        latest = w.share("available", agents=["reader"])
        assert again.poll() == [{"seq": 4, "receipt": latest}]
        writer.revoke(workspace, "reader")
        with pytest.raises(Refused):
            again.poll()
    finally:
        observer.close()
        writer.close()


def test_semantic_filter_and_checkpoint(tmp_path, monkeypatch):
    class Embedder:
        def embed_query(self, query):
            assert query == "vehicle"
            return [1., 0.]
        def embed_documents(self, texts):
            return [[1., 0.] if text == "car" else [0., 1.] for text in texts]
    monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Embedder)
    b = Broker(tmp_path / "stream.db")
    try:
        b.create_workspace("lab")
        s = b.session(b.enrol("lab", "reader"))
        stream = _engine.Subscription(s, query="vehicle", threshold=.9)
        for text in ("rain", "car", "sun"):
            receipt = s.share(text, agents=["reader"])
            if text == "car":
                match = receipt
        assert stream.poll() == [{"seq": 2, "receipt": match, "similarity": 1.}]
        assert stream.cursor == 3
    finally:
        b.close()


def test_canonical_stream_subjects_and_persisted_resume(tmp_path, monkeypatch):
    from atmem.memory import Memory

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    db = tmp_path / "owner.db"
    memory = Memory(db, auto_vectors=False)
    try:
        with pytest.raises(ValueError, match="enable streaming"):
            memory.subscribe("alice")
        _engine.mode(tmp_path, "streaming")
        subscription = memory.subscribe("alice")
        memory.add("My preferred editor is Vim.", user_id="bob", infer=False)
        memory.add("My preferred editor is Zed.", user_id="alice", infer=False)
        events = subscription.poll()
        assert events and any(event["type"] == "memory.record_created" for event in events)
        assert all("Zed" not in str(event) for event in events)
        last = subscription.cursor
        assert subscription.poll() == []
    finally:
        memory.close()
    reopened = Memory(db, auto_vectors=False)
    try:
        resumed = reopened.subscribe("alice", after=last)
        assert resumed.poll() == []
        reopened.add("I prefer tea.", user_id="alice", infer=False)
        assert resumed.poll()[0]["seq"] > last
    finally:
        reopened.close()


def test_mcp_subscription_uses_current_permissions(tmp_path, monkeypatch):
    from atmem.broker.cli import invoke
    import json

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    broker = Broker(tmp_path / "broker.db")
    try:
        broker.create_workspace("lab")
        key = broker.enrol("lab", "agent")
        session = broker.session(key)
        receipt = session.share("example", agents=["agent"])
        with pytest.raises(ValueError, match="mode"):
            invoke(session, "events", {})
        _engine.mode(tmp_path, "streaming")
        page = json.loads(invoke(session, "events", {"after": 0}))
        assert page == {"events": [{"seq": 1, "receipt": receipt}], "cursor": 1}
        for bad_args in ({"after": True}, {"threshold": False}, {"caller": "owner"}):
            with pytest.raises(ValueError):
                invoke(session, "events", bad_args)
        broker.revoke("lab", "agent")
        with pytest.raises(Refused):
            invoke(session, "events", {})
    finally:
        broker.close()
