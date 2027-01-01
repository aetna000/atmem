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
def test_replay_live_permissions_and_independent_readers(tmp_path, backend, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "distributed" if backend == "postgres" else "streaming")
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
        private = w.share("private", agents=["writer"])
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
        w.pass_on(private, "reader")
        w.pass_on(private, "reader")
        assert again.poll() == [{"seq": 5, "receipt": private}]
        assert reader.events(after=5) == {"events": [], "cursor": 5}
        writer.revoke(workspace, "reader")
        with pytest.raises(Refused):
            again.poll()
    finally:
        observer.close()
        writer.close()


def test_semantic_filter_and_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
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


@pytest.mark.parametrize("mode", ["classic", "streaming", "distributed"])
def test_watch_rejects_unrelated_and_missing_files_without_writes(tmp_path, monkeypatch, capsys, mode):
    import sqlite3
    import sys
    from atmem.cli import main

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    _engine.mode(tmp_path / "home", mode)
    path = tmp_path / "other #1.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated (payload TEXT)")
    db.close()
    lookalike = tmp_path / "unrelated.db"
    with sqlite3.connect(lookalike) as db:
        for table in ("schema_migrations", "audit_log", "records", "retrieval_exclusions"):
            db.execute(f"CREATE TABLE {table} (identifier TEXT)")
    db.close()
    originals = {p: p.read_bytes() for p in (path, lookalike)}
    entries = set(tmp_path.iterdir())
    for target in (path, lookalike, tmp_path / "missing.db"):
        monkeypatch.setattr(sys, "argv", ["atmem", "watch", "--subject", "alice", "--once", "--db", str(target)])
        with pytest.raises(SystemExit) as error:
            main()
        assert error.value.code == 2
        assert "Traceback" not in capsys.readouterr().err
        assert all(p.read_bytes() == before for p, before in originals.items())
        assert set(tmp_path.iterdir()) == entries


@pytest.mark.parametrize("encrypted", [False, True])
def test_read_only_watch_sees_later_commits_and_all_deletions(tmp_path, monkeypatch, encrypted):
    from atmem.memory import Memory
    from atmem.store.sqlite import watch_connection

    class Model:
        def embed_query(self, text):
            return [1.]
        def embed_documents(self, texts):
            return [[1.] for _ in texts]

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
    _engine.mode(tmp_path / "home", "streaming")
    path = tmp_path / "memory #1.db"
    writer = Memory(path, encrypted=encrypted, auto_vectors=False)
    writer.close()
    with watch_connection(path) as conn:
        plain = _engine.MemorySubscription(conn, "alice")
        semantic = _engine.MemorySubscription(conn, "alice", query="editor")
        writer = Memory(path, auto_vectors=False)
        try:
            ids = set()
            for word in ("red", "blue"):
                result = writer.add(f"My favourite paint is {word}.", user_id="alice", infer=False)
                ids.add(result["results"][0]["id"])
            assert len(ids) == 2
            assert plain.poll() and semantic.poll()
            writer.delete_all(user_id="alice")
            for stream in (plain, semantic):
                event, = stream.poll()
                assert event["type"] == "memory.forget"
                assert set(event["purged_record_ids"]) == ids
                assert "similarity" not in event
                assert stream.poll() == []
            with pytest.raises(Exception, match="readonly|read.only"):
                conn.execute("DELETE FROM audit_log")
        finally:
            writer.close()


@pytest.mark.parametrize("change", ["withdraw", "revoke", "block"])
def test_semantic_page_authorized_after_last_embedding(tmp_path, monkeypatch, change):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    broker = Broker(tmp_path / "broker.db")
    try:
        broker.create_workspace("lab")
        writer = broker.session(broker.enrol("lab", "writer", rights=["read", "write", "share", "admin"]))
        reader = broker.session(broker.enrol("lab", "reader", group="team"))
        first = writer.share("first", group="team")
        second = writer.share("second", agents=["reader"])

        class Model:
            def embed_query(self, text):
                return [1.]
            def embed_documents(self, texts):
                if texts == ["second"]:
                    if change == "revoke":
                        broker.revoke("lab", "reader")
                    elif change == "block":
                        writer.block("reader", "team")
                    else:
                        writer.withdraw(first)
                return [[1.]]

        monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
        if change == "revoke":
            with pytest.raises(Refused):
                reader.events(query="match")
        else:
            page = reader.events(query="match")
            assert [event["receipt"] for event in page["events"]] == [second]
    finally:
        broker.close()


def test_mode_switch_and_semantic_setup_errors(tmp_path, monkeypatch, capsys):
    import sys
    from atmem.broker.mcp import BrokerMCP
    from atmem.cli import main

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.setenv("ATMEM_MODEL_DIR", str(tmp_path / "model"))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "lab.db"
    broker = Broker(path)
    try:
        broker.create_workspace("lab")
        key = broker.enrol("lab", "reader")
        session = broker.session(key)
        subscription = _engine.Subscription(session)
        response = BrokerMCP(session)._call_tool(1, "broker_events", {"query": "music"})
        assert response["result"]["isError"]
        assert "atmem semantic download" in response["result"]["content"][0]["text"]
        key_file = tmp_path / "reader.key"
        key_file.write_text(key)
        monkeypatch.setattr(sys, "argv", ["atmem", "broker", "--db", str(path), "watch", "--once",
                                          "--query", "music", "--key-file", str(key_file)])
        with pytest.raises(SystemExit) as error:
            main()
        message = capsys.readouterr().err
        assert error.value.code == 2 and "atmem semantic download" in message and "Traceback" not in message
        for mode in ("distributed", "classic"):
            _engine.mode(tmp_path, mode)
            for operation in (session.events, subscription.poll, lambda: _engine.Subscription(session)):
                with pytest.raises(ValueError):
                    operation()
    finally:
        broker.close()


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
def test_unblock_and_legacy_writer_restore_receipts_after_checkpoint(tmp_path, monkeypatch, backend):
    from uuid import uuid4

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "distributed" if backend == "postgres" else "streaming")
    if backend == "postgres":
        if not (dsn := os.environ.get("ATMEM_TEST_BROKER_DSN")):
            pytest.skip("requires a disposable PostgreSQL database")
        broker = PostgresBroker(dsn)
    else:
        broker = Broker(tmp_path / "broker.db")
    try:
        space = uuid4().hex
        broker.create_workspace(space)
        writer = broker.session(broker.enrol(space, "writer", rights=["admin", "share", "write", "read"]))
        reader = broker.session(broker.enrol(space, "reader", group="team"))
        writer.block("reader", "team")
        hidden = [writer.share(i, group="team") for i in range(67)]
        private = writer.share("old", agents=["writer"])
        latest = writer.share("new", agents=["reader"])
        page = reader.events()
        assert [e["receipt"] for e in page["events"]] == [latest]
        # b1's complete pass_on write, without a call to any b2 engine function.
        with broker._change():
            broker._db.execute("INSERT INTO broker_recipients VALUES (?,?,?) ON CONFLICT DO NOTHING",
                               (private, "reader", "writer"))
        writer.pass_on(private, "reader")
        writer.unblock("reader", "team")
        receipts = []
        while True:
            page = reader.events(after=page["cursor"])
            if not page["events"]:
                break
            receipts.extend(e["receipt"] for e in page["events"])
        assert receipts == [private, *hidden]
        writer.unblock("reader", "team")
        assert reader.events(after=page["cursor"])["events"] == []

        # Dashboard rights can be suspended independently of group blocks.
        from types import SimpleNamespace
        from atmem.broker.management import sync

        def set_access(rights, blocks):
            def exchange(path, method, body):
                return {"pending": dict(id=uuid4().hex, version=body["snapshot"]["version"],
                                        action="update", agent="reader", group="team",
                                        rights=rights, blocks=blocks)}
            result = sync(broker, space, SimpleNamespace(request=exchange), "a" * 32, allow_changes=True)
            assert result["result"] == "applied"

        writer.block("reader", "team")
        waiting = writer.share("waiting", group="team")
        writer.share("checkpoint", agents=["reader"])
        checkpoint = reader.events(after=page["cursor"])["cursor"]
        set_access(["write"], ["team"])
        writer.unblock("reader", "team")
        with pytest.raises(Refused):
            reader.events(after=checkpoint)
        set_access(["read"], [])
        restored = []
        while True:
            page = reader.events(after=checkpoint)
            if not page["events"]:
                break
            restored.extend(e["receipt"] for e in page["events"])
            checkpoint = page["cursor"]
        assert restored == [*hidden, waiting]
    finally:
        broker.close()


def test_owner_deletion_during_scoring_suppresses_result(tmp_path, monkeypatch):
    from atmem import Memory
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    memory = Memory(tmp_path / "owner.db", auto_vectors=False)
    try:
        memory.add("I use Vim.", user_id="alice", infer=False)
        class Model:
            def embed_query(self, query):
                return [1.]
            def embed_documents(self, docs):
                memory.delete_all(user_id="alice")
                return [[1.]]
        monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
        stream = memory.subscribe("alice", query="editor")
        assert stream.poll() == []
        assert stream.poll()[0]["purged_record_ids"]
    finally:
        memory.close()


@pytest.mark.parametrize("broker", [True, False])
def test_watch_cli_reports_cursor_overflow_and_corruption(tmp_path, monkeypatch, capsys, broker):
    import sys
    from atmem import Memory
    from atmem.cli import main
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "store.db"
    if broker:
        store = Broker(path)
        store.create_workspace("lab")
        key = tmp_path / "reader.key"
        key.write_text(store.enrol("lab", "reader"))
        args = ["broker", "--db", str(path), "watch", "--key-file", str(key)]
    else:
        store = Memory(path, encrypted=False, auto_vectors=False)
        args = ["watch", "--db", str(path), "--subject", "alice"]
    store.close()
    for bad_db in [False, True]:
        if bad_db:
            path.write_bytes(b"SQLite format 3\0" + b"x" * 900)
        monkeypatch.setattr(sys, "argv", ["atmem", *args, "--once", "--after", "0" if bad_db else str(2**63)])
        with pytest.raises(SystemExit) as exc:
            main()
        message = capsys.readouterr().err
        assert exc.value.code == 2
        assert ("database" if bad_db else "--after") in message and "Traceback" not in message


def test_watch_cli_reports_corrupt_encrypted_audit_page(tmp_path, monkeypatch, capsys):
    import sys
    from atmem import Memory
    from atmem.cli import main
    from atmem.store.sqlite import watch_connection

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "encrypted.db"
    memory = Memory(path, encrypted=True, auto_vectors=False)
    try:
        memory.add("My preferred editor is Zed.", user_id="alice", infer=False)
    finally:
        memory.close()
    with watch_connection(path) as conn:
        root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name='audit_log'").fetchone()[0]
        page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
    # Damage only the audit page so that opening the database still succeeds.
    with path.open("r+b") as stream:
        offset = (root - 1) * page_size + 20
        stream.seek(offset)
        original = stream.read(1)
        stream.seek(offset)
        stream.write(bytes([original[0] ^ 1]))

    monkeypatch.setattr(sys, "argv", ["atmem", "watch", "--db", str(path), "--subject", "alice", "--once"])
    with pytest.raises(SystemExit) as exc:
        main()
    message = capsys.readouterr().err
    assert exc.value.code == 2
    assert "atmem: error:" in message and "Traceback" not in message


@pytest.mark.parametrize("encrypted", [False, True])
def test_sdk_poll_uses_fresh_snapshot_with_outstanding_iterator(tmp_path, monkeypatch, encrypted):
    from atmem import Memory

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "owner.db"
    reader = Memory(path, encrypted=encrypted, auto_vectors=False)
    writer = Memory(path, auto_vectors=False)
    iterator = reader.store.iter_records("alice")
    try:
        writer.add("My preferred editor is Zed.", user_id="alice", infer=False)
        writer.add("My favourite colour is green.", user_id="alice", infer=False)
        next(iterator)

        class Model:
            def embed_query(self, query):
                return [1.]

            def embed_documents(self, docs):
                writer.delete_all(user_id="alice")
                return [[1.]]

        monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
        stream = reader.subscribe("alice", query="editor")
        with reader.store.transaction():
            with pytest.raises(ValueError, match="commits"):
                stream.poll()
        assert stream.poll() == []
        deletion, = stream.poll()
        assert deletion["type"] == "memory.forget"
        assert len(deletion["purged_record_ids"]) == 2
    finally:
        iterator.close()
        writer.close()
        reader.close()


def test_correction_and_subject_reset_invalidate_cached_matches(tmp_path, monkeypatch):
    from atmem import Memory

    class Model:
        def embed_query(self, query):
            return [1., 0.]

        def embed_documents(self, docs):
            return [[1., 0.] if "Zed" in doc else [0., 1.] for doc in docs]

    monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "owner.db"
    memory = Memory(path, auto_vectors=False)
    try:
        plain = memory.subscribe("alice")
        semantic = memory.subscribe("alice", query="Zed")
        old = memory.add("My editor is Zed.", user_id="alice", infer=False)["results"][0]["id"]
        for stream in (plain, semantic):
            assert old in [e["record_id"] for e in stream.poll()]
        new = memory.update(old, "My editor is Vim.")["id"]
        assert any(old in e.get("invalidated_record_ids", []) for e in plain.poll())
        events = semantic.poll()
        assert events and all(old in e["invalidated_record_ids"] for e in events)
        assert new not in str(events) and "similarity" not in str(events)
        checkpoint = semantic.cursor
        memory.reset_subject("alice")
        for stream in (plain, semantic):
            reset, = stream.poll()
            assert reset["type"] == "memory.subject_reset" and reset["seq"] > checkpoint
            assert old not in str(reset) and new not in str(reset)
        assert memory.subscribe("bob").poll() == []
    finally:
        memory.close()
    reopened = Memory(path, auto_vectors=False)
    try:
        resumed = reopened.subscribe("alice", after=checkpoint, query="Zed")
        assert [e["type"] for e in resumed.poll()] == ["memory.subject_reset"]
        assert resumed.poll() == []
    finally:
        reopened.close()


@pytest.mark.parametrize("operation", ["prepare", "watch"])
def test_distributed_cli_unavailable_database(tmp_path, monkeypatch, capsys, operation):
    import sys
    import psycopg
    from atmem.cli import main

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError("connection failed password=test-secret")

    monkeypatch.setattr(psycopg, "connect", unavailable)
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.setenv("ATMEM_BROKER_DSN", "host=example.invalid")
    _engine.mode(tmp_path, "distributed")
    command = ["atmem", "broker", "--postgres", operation]
    if operation == "watch":
        command.extend(["--key-file", "reader.key", "--once"])
    monkeypatch.setattr(sys, "argv", command)
    with pytest.raises(SystemExit) as error:
        main()
    message = capsys.readouterr().err
    assert error.value.code == 2 and "ATMEM_BROKER_DSN" in message
    assert "Traceback" not in message and "test-secret" not in message
