"""Opt-in JetStream notices backed by a dedicated AtMem reader's durable inbox."""

import asyncio

from .core import Session


class JetStreamSink:
    """Call publish with a connected JetStream context. This module starts no network clients."""

    def __init__(self, reader: Session, subject: str, stream: str):
        if not stream or not subject or any(not token or "*" in token or ">" in token
                                            for token in subject.split(".")) or any(c.isspace() for c in subject):
            raise ValueError("configure a stream and a concrete NATS subject")
        self.reader, self.subject, self.stream = reader, subject, stream

    async def publish(self, js, timeout=5.0):
        record = await asyncio.to_thread(self.reader.pull)
        if record is None:
            return None
        receipt = record.receipt
        from atmem import _engine
        notice, headers = _engine.jetstream_notice(self.subject, receipt)
        ack = await js.publish(self.subject, notice, stream=self.stream, headers=headers, timeout=timeout)
        _engine.check_ack(ack, self.stream)
        await asyncio.to_thread(self.reader.confirm, receipt)
        return receipt
