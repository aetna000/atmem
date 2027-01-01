"""Optional integration test using a disposable private cluster on this machine."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

import pytest

from atmem.broker import Conflict, PostgresBroker, Refused


@pytest.mark.skipif(not os.getenv("ATMEM_TEST_PG_BIN"), reason="requires local PostgreSQL binaries")
def test_postgres_parallel_delivery_and_rollback():
    from benchmarks.memory_broker.cluster import LocalPair

    cluster = LocalPair(Path(os.environ["ATMEM_TEST_PG_BIN"]))
    brokers = []
    try:
        cluster.start()
        for i in range(4):
            brokers.append(PostgresBroker(cluster.dsn, initialize=i == 0))
        owner = brokers[0]
        owner.create_workspace("lab")
        key = owner.enrol("lab", "worker")
        writer = owner.session(owner.enrol("lab", "writer"))
        readers = [b.session(key) for b in brokers]
        first = writer.share("100% ready", agents=["worker"], request_id="A")
        with pytest.raises(Conflict):
            writer.share("other", agents=["worker"], request_id="A")
        assert [r.receipt for r in readers[0].search("%")] == [first]
        assert not readers[0].search("_")
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda reader: reader.pull(), readers))
        assert [r.receipt for r in results if r] == [first]
        # Different inboxes can progress while a lease is held. The same
        # inbox and legacy b1 writers still see a locked transaction.
        other = brokers[1].session(owner.enrol("lab", "second"))
        brokers[1]._db.execute("SET lock_timeout = '3s'")
        with owner._change(delivery_key=readers[0]._key):
            assert other.pull() is None
            assert not brokers[2]._one(
                "SELECT pg_try_advisory_xact_lock(1827015181,hashtext(?)) AS ok", readers[0]._key
            )["ok"]
            assert not brokers[2]._one("SELECT pg_try_advisory_xact_lock(1827015181) AS ok")["ok"]
        readers[1].confirm(first)
        assert writer.status(first) == {"worker": "acknowledged"}
        owner.revoke("lab", "worker")
        for reader in readers:
            with pytest.raises(Refused):
                reader.open(first)
    finally:
        for broker in brokers:
            broker.close()
        cluster.close()
