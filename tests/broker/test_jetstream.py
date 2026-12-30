import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from atmem.broker import Broker
from atmem.broker.jetstream import JetStreamSink


@pytest.fixture
def route(tmp_path):
    now = [0]
    broker = Broker(tmp_path / "out.db", clock=lambda: now[0], retry_after=1)
    broker.create_workspace("team")
    writer = broker.session(broker.enrol("team", "author"))
    admin = broker.session(broker.enrol("team", "owner", rights=["admin"]))
    reader = broker.session(broker.enrol("team", "notices", group="team", rights=["read"]))
    receipt = writer.share({"body": "private"}, group="team")
    try:
        yield writer, admin, reader, receipt, now
    finally:
        broker.close()


def test_retry_and_withdraw_access(route):
    writer, admin, reader, receipt, now = route
    sink = JetStreamSink(reader, "a.b", "events")
    js = SimpleNamespace(publish=AsyncMock(side_effect=TimeoutError))
    with pytest.raises(TimeoutError):
        asyncio.run(sink.publish(js))
    assert writer.status(receipt) == {"notices": "delivered"}
    admin.block("notices", "team")
    now[0] += 2
    assert asyncio.run(sink.publish(js)) is None
    assert js.publish.await_count == 1
    admin.unblock("notices", "team")
    js.publish.side_effect = None
    js.publish.return_value = SimpleNamespace(stream="events", seq=1)
    assert asyncio.run(sink.publish(js)) == receipt
    first, second = js.publish.await_args_list
    assert first == second
    assert first.args == ("a.b", receipt.encode())
    assert writer.status(receipt) == {"notices": "acknowledged"}


@pytest.mark.skipif(not os.getenv("ATMEM_TEST_NATS"), reason="requires disposable JetStream")
def test_live_jetstream(route):
    import nats

    async def run():
        writer, _, reader, receipt, _ = route
        nc = await nats.connect(os.environ["ATMEM_TEST_NATS"])
        stream = "test_" + uuid4().hex
        subject = "notices." + stream
        js = nc.jetstream()
        try:
            await js.add_stream(name=stream, subjects=[subject])
            try:
                sink = JetStreamSink(reader, subject, stream)
                assert await sink.publish(js) == receipt
                assert await sink.publish(js) is None
                msg = await js.get_msg(stream, seq=1)
                assert msg.data == receipt.encode()
                assert writer.status(receipt) == {"notices": "acknowledged"}
            finally:
                await js.delete_stream(stream)
        finally:
            await nc.close()

    asyncio.run(run())
