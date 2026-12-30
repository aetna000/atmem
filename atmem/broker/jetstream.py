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
        ack = await js.publish(self.subject, receipt.encode("ascii"), stream=self.stream,
                               headers={"Nats-Msg-Id": f"{self.subject}:{receipt}"}, timeout=timeout)
        if ack.stream != self.stream or not ack.seq:
            raise RuntimeError("JetStream delivery unconfirmed")
        await asyncio.to_thread(self.reader.confirm, receipt)
        return receipt
