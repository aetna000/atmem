"""Optional Kafka transport. Use a dedicated writer per source and a reader per export topic."""

import hashlib
import json

from atmem.extract.validation import screen_content

from .core import MAX_BODY, Session


def _screen(value):
    if isinstance(value, str):
        if not screen_content(value).admissible:
            raise ValueError("untrusted Kafka content refused")
    elif isinstance(value, dict):
        for key, item in value.items():
            _screen(key)
            _screen(item)
    elif isinstance(value, list):
        for item in value:
            _screen(item)


class KafkaSource:
    """One ordered consumer. Stop on any failure so later offsets cannot skip a rejected event."""

    def __init__(self, writer: Session, topic: str, agents, config):
        from confluent_kafka import Consumer

        if not topic or not config.get("group.id") or isinstance(agents, str):
            raise ValueError("configure a topic, consumer group and list of recipients")
        self.writer, self.topic, self.agents = writer, topic, tuple(agents)
        if not self.agents:
            raise ValueError("configure at least one recipient")
        self.consumer = Consumer({"auto.offset.reset": "earliest", **config,
                                  "enable.auto.commit": False, "enable.auto.offset.store": False})
        self.consumer.subscribe([topic])

    def close(self):
        if self.consumer is not None:
            consumer, self.consumer = self.consumer, None
            consumer.close()

    def poll(self, timeout=1.0):
        """Return the receipt after AtMem storage and synchronous Kafka commit, or None on timeout."""
        if self.consumer is None:
            raise RuntimeError("consumer closed")
        try:
            msg = self.consumer.poll(timeout)
            if msg is None:
                return None
            if msg.error() or msg.topic() != self.topic:
                raise RuntimeError("Kafka poll failed or returned an unexpected topic")
            raw = msg.value()
            if not raw or len(raw) > MAX_BODY:
                raise ValueError("missing or oversized Kafka value")
            body = json.loads(raw.decode("utf-8"))
            _screen(body)
            position = json.dumps([self.topic, msg.partition(), msg.offset()])
            request = "kafka:" + hashlib.sha256(position.encode()).hexdigest()
            receipt = self.writer.share(body, agents=self.agents, request_id=request)
            offsets = self.consumer.commit(message=msg, asynchronous=False)
            if not offsets or any(p.error for p in offsets):
                raise RuntimeError("Kafka offset commit failed")
            return receipt
        except BaseException:
            self.close()
            raise


class KafkaSink:
    """Export receipt notices at least once. A successful delivery confirms only this reader."""

    def __init__(self, reader: Session, topic: str, config):
        from confluent_kafka import Producer

        if not topic:
            raise ValueError("configure an export topic")
        self.reader, self.topic = reader, topic
        self.producer = Producer({**config, "acks": "all", "enable.idempotence": True})

    def publish(self, timeout=10.0):
        record = self.reader.pull()
        if record is None:
            return None
        errors = []
        self.producer.produce(self.topic, key=record.receipt, value=record.receipt,
                              on_delivery=lambda err, msg: errors.append(err))
        if self.producer.flush(timeout) or errors != [None]:
            raise RuntimeError("Kafka delivery unconfirmed")
        self.reader.confirm(record.receipt)
        return record.receipt
