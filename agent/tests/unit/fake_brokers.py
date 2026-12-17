"""Small fakes of a Redis client and an AMQP connection, for the queue depth tests."""

from __future__ import annotations

import fnmatch
import json
from collections import namedtuple
from typing import Any

QueueDeclareOk = namedtuple("QueueDeclareOk", "queue message_count consumer_count")


class FakeRedis:
    """The few commands the Redis probe uses, with Redis semantics (lists, hashes, sets)."""

    def __init__(self):
        self.lists: dict[str, list[bytes]] = {}
        self.hashes: dict[str, dict[str, bytes]] = {}
        self.sets: dict[str, set[bytes]] = {}
        self.commands: list[str] = []

    # kombu's Redis transport: LPUSH to publish, RPOP/BRPOP to consume.
    def lpush(self, key: str, value: Any) -> None:
        self.lists.setdefault(key, []).insert(
            0, value if isinstance(value, bytes) else value.encode()
        )

    def llen(self, key: str) -> int:
        self.commands.append("llen")
        return len(self.lists.get(key, []))

    def lindex(self, key: str, index: int) -> bytes | None:
        values = self.lists.get(key, [])
        try:
            return values[index]
        except IndexError:
            return None

    def hlen(self, key: str) -> int:
        return len(self.hashes.get(key, {}))

    def hscan_iter(self, key: str, count: int = 10):
        yield from list(self.hashes.get(key, {}).items())

    def scan(self, cursor: int = 0, match: str | None = None, count: int = 10):
        keys = list(self.lists) + list(self.hashes) + list(self.sets)
        matched = [k.encode() for k in keys if match is None or fnmatch.fnmatchcase(k, match)]
        return 0, matched

    def smembers(self, key: str) -> set[bytes]:
        return set(self.sets.get(key, set()))

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, client: FakeRedis):
        self.client = client
        self.calls: list[tuple[str, tuple]] = []

    def __getattr__(self, name: str):
        def record(*args):
            self.calls.append((name, args))
            return self

        return record

    def execute(self) -> list[Any]:
        return [getattr(self.client, name)(*args) for name, args in self.calls]


def celery_message(task_id: str, queue: str = "celery") -> bytes:
    """A Celery protocol 2 message as kombu stores it in a Redis list."""
    return json.dumps(
        {
            "body": "W1tdLCB7fSwge31d",
            "content-encoding": "utf-8",
            "content-type": "application/json",
            "headers": {"lang": "py", "task": "tasks.add", "id": task_id},
            "properties": {
                "correlation_id": task_id,
                "delivery_info": {"exchange": "", "routing_key": queue},
                "priority": 0,
                "delivery_tag": "tag-" + task_id,
            },
        }
    ).encode()


def unacked_entry(task_id: str, routing_key: str, exchange: str = "") -> bytes:
    return json.dumps([celery_message(task_id).decode(), exchange, routing_key]).encode()


class NotFound(Exception):
    code = 404


class FakeAmqpChannel:
    def __init__(self, broker: FakeAmqpConnection):
        self.broker = broker
        self.closed = False

    def queue_declare(self, queue: str, passive: bool = False):
        assert passive, "the probe must never create a queue"
        assert not self.closed, "a channel the broker closed was used again"
        if queue not in self.broker.queues:
            self.closed = True  # RabbitMQ closes the channel on 404
            raise NotFound(f"NOT_FOUND - no queue '{queue}' in vhost '/'")
        ready, consumers = self.broker.queues[queue]
        return QueueDeclareOk(queue, ready, consumers)

    def close(self) -> None:
        self.closed = True


class FakeAmqpConnection:
    channel_errors = (NotFound,)

    class transport:
        driver_type = "amqp"

    def __init__(self, queues: dict[str, tuple[int, int]]):
        self.queues = queues
        self.channels: list[FakeAmqpChannel] = []

    def channel(self) -> FakeAmqpChannel:
        channel = FakeAmqpChannel(self)
        self.channels.append(channel)
        return channel
