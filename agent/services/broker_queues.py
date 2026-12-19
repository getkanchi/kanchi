"""Read how many messages wait in Celery queues, from the broker itself.

What "depth" means depends on the transport, and each probe says what it can and cannot tell.

Redis (``redis://``, ``rediss://``, ``sentinel://``)
    kombu keeps a queue as a Redis list: producers ``LPUSH``, workers ``BRPOP``. A queue with
    message priorities is several lists: the queue's own name for priority 0 and
    ``<queue><sep><priority>`` for the others. kombu's defaults are the separator
    ``"\\x06\\x16"`` and the steps 0, 3, 6, 9; Celery's documentation recommends
    ``{"sep": ":", "priority_steps": list(range(10))}``. Kanchi does not know the producer's
    transport options, so it reads every list either convention can create (priorities 1 to 9,
    both separators) and adds them up: ``ready`` is the number of messages no worker has
    fetched yet. A candidate key that is itself a queue Kanchi knows is skipped, so a queue
    named ``a:1`` is not counted twice.

    A worker fetches more than it runs (``worker_prefetch_multiplier``, and every task with an
    ETA or countdown, which waits on the worker until it is due). kombu moves a fetched
    message to the ``unacked`` hash until the worker acknowledges it: at the start of the task,
    or at its end with ``acks_late``. So ``unacked`` counts messages that left the queue but
    have not finished: prefetched, scheduled (ETA) and, with ``acks_late``, running. The hash
    holds every queue's messages; per queue it is counted by the routing key stored with each
    message (Celery's routing key is the queue name unless routes say otherwise), and only
    while the hash holds at most ``unacked_scan_limit`` entries, because counting reads each
    message. Redis keeps no time with a message: the probe reports the ids of the oldest
    message in each list, and Kanchi finds their age from the task-sent events it stored.
    Redis does not know consumers either; Kanchi counts the online workers that consume
    the queue instead.

RabbitMQ (``amqp://``, ``amqps://``, ``pyamqp://``)
    A passive ``queue.declare`` returns the queue's ready message count (messages not
    delivered to any consumer; a message prefetched by a worker is delivered and no longer
    counts) and its consumer count, without creating the queue. Priority queues are one queue
    there, so the count includes every priority. The unacknowledged count, message rates and
    the age of the oldest message are only available through the management plugin's HTTP API,
    which Kanchi does not use: they are reported as unknown. A queue that does not exist answers
    404 (which closes the channel); it is reported with ``exists = False``.

Anything else
    Not available. The probe never guesses zero.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

TRANSPORT_REDIS = "redis"
TRANSPORT_AMQP = "amqp"

REDIS_SEPARATORS = ("\x06\x16", ":")
REDIS_MAX_PRIORITY = 9
REDIS_UNACKED_KEY = "unacked"
REDIS_BINDING_PREFIX = "_kombu.binding."
# SCAN calls per discovery, each over about 1000 keys.
REDIS_DISCOVERY_MAX_CALLS = 200

# Queues that are Celery's own plumbing, never a task queue.
_INTERNAL_EXCHANGES = ("celeryev", "celery.pidbox", "reply.celery.pidbox")


def is_internal_queue(name: str) -> bool:
    """Event, broadcast-reply and remote-control queues: not where tasks wait."""
    return (
        not name
        or name.startswith("celeryev.")
        or name.endswith(".pidbox")
        or name.endswith(".reply.celery.pidbox")
    )


@dataclass(frozen=True)
class QueueReading:
    """One queue as the broker reports it. ``None`` means the broker cannot tell."""

    name: str
    ready: int | None = None
    consumers: int | None = None
    unacked: int | None = None
    # False: the broker has no such queue (RabbitMQ). None: the broker cannot tell (Redis
    # has no empty lists).
    exists: bool | None = None
    # Redis: messages per priority list that holds any, keyed by the list's suffix ("" for
    # the queue's own list).
    by_priority: dict[str, int] = field(default_factory=dict)
    # Redis: the task id of the oldest message in each non-empty list.
    oldest_task_ids: tuple[str, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class BrokerReading:
    transport: str
    available: bool
    reason: str | None = None
    queues: dict[str, QueueReading] = field(default_factory=dict)
    # Redis: every message delivered to a worker and not yet acknowledged, all queues.
    unacked_total: int | None = None


def transport_of(connection: Any) -> str:
    """kombu's driver type: ``redis`` (also Sentinel), ``amqp``, ``sqs``, ``memory``, ..."""
    transport = getattr(connection, "transport", None)
    return str(getattr(transport, "driver_type", None) or "unknown")


class QueueProbe:
    """Reads queue depth from one transport. Subclasses implement ``read``."""

    transport = "unknown"
    available = False
    reason: str | None = None

    def read(self, names: list[str]) -> BrokerReading:
        raise NotImplementedError

    def discover(self) -> list[str]:
        """Task queues the broker knows by itself, if it can list them."""
        return []


class UnavailableProbe(QueueProbe):
    def __init__(self, transport: str, reason: str):
        self.transport = transport
        self.reason = reason

    def read(self, names: list[str]) -> BrokerReading:
        return BrokerReading(transport=self.transport, available=False, reason=self.reason)


def unsupported_reason(transport: str) -> str:
    return (
        f"Kanchi reads queue depth from Redis and RabbitMQ; the {transport!r} transport is not "
        "supported, so queue depth is unknown."
    )


def probe_for(connection: Any, **redis_options: Any) -> QueueProbe:
    """The probe for ``connection``'s transport (a connected kombu Connection)."""
    transport = transport_of(connection)
    if transport == TRANSPORT_REDIS:
        channel = connection.default_channel
        return RedisQueueProbe(channel.client, **redis_options)
    if transport == TRANSPORT_AMQP:
        return AmqpQueueProbe(connection)
    return UnavailableProbe(transport, unsupported_reason(transport))


# --------------------------------------------------------------------------- Redis


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def message_task_id(raw: Any) -> str | None:
    """The task id of a kombu message as stored in a Redis list (JSON), if it has one."""
    try:
        message = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(message, dict):
        return None
    headers = message.get("headers")
    if isinstance(headers, dict) and headers.get("id"):
        return str(headers["id"])  # Celery message protocol 2
    properties = message.get("properties")
    if isinstance(properties, dict) and properties.get("correlation_id"):
        return str(properties["correlation_id"])
    return None


class RedisQueueProbe(QueueProbe):
    transport = TRANSPORT_REDIS
    available = True

    def __init__(
        self,
        client: Any,
        *,
        separators: Iterable[str] = REDIS_SEPARATORS,
        max_priority: int = REDIS_MAX_PRIORITY,
        unacked_key: str = REDIS_UNACKED_KEY,
        unacked_scan_limit: int = 1000,
    ):
        self.client = client
        self.separators = tuple(separators)
        self.max_priority = max_priority
        self.unacked_key = unacked_key
        self.unacked_scan_limit = unacked_scan_limit

    def list_keys(self, name: str, known: set[str]) -> list[tuple[str, str]]:
        """(suffix, key) of every list that can hold ``name``'s messages."""
        keys = [("", name)]
        for separator in self.separators:
            for priority in range(1, self.max_priority + 1):
                key = f"{name}{separator}{priority}"
                if key not in known:
                    keys.append((f"{separator}{priority}", key))
        return keys

    def read(self, names: list[str]) -> BrokerReading:
        known = set(names)
        plan = [(name, self.list_keys(name, known)) for name in names]
        pipe = self.client.pipeline(transaction=False)
        for _name, keys in plan:
            for _suffix, key in keys:
                pipe.llen(key)
        pipe.hlen(self.unacked_key)
        results = pipe.execute()
        unacked_total = int(results[-1] or 0)

        lengths: dict[str, dict[str, int]] = {}
        position = 0
        tails: list[tuple[str, str]] = []
        for name, keys in plan:
            found: dict[str, int] = {}
            for suffix, key in keys:
                size = results[position]
                position += 1
                if isinstance(size, int) and size > 0:
                    found[suffix] = size
                    tails.append((name, key))
            lengths[name] = found

        oldest: dict[str, list[str]] = {name: [] for name in names}
        if tails:
            pipe = self.client.pipeline(transaction=False)
            for _name, key in tails:
                pipe.lindex(key, -1)  # LPUSH + BRPOP: the oldest message is at the right
            for (name, _key), raw in zip(tails, pipe.execute(), strict=True):
                task_id = message_task_id(raw) if raw is not None else None
                if task_id:
                    oldest[name].append(task_id)

        unacked = self._unacked_by_queue(known, unacked_total)
        queues = {
            name: QueueReading(
                name=name,
                ready=sum(lengths[name].values()),
                unacked=unacked.get(name, 0) if unacked is not None else None,
                by_priority=lengths[name],
                oldest_task_ids=tuple(oldest[name]),
            )
            for name in names
        }
        return BrokerReading(
            transport=self.transport,
            available=True,
            queues=queues,
            unacked_total=unacked_total,
        )

    def _unacked_by_queue(self, names: set[str], total: int) -> dict[str, int] | None:
        if total == 0:
            return {}
        if total > self.unacked_scan_limit:
            return None
        counts: dict[str, int] = {}
        for _tag, raw in self.client.hscan_iter(self.unacked_key, count=500):
            try:
                _message, exchange, routing_key = json.loads(raw)
            except (TypeError, ValueError):
                continue
            queue = _text(routing_key) if routing_key else _text(exchange or "")
            if queue in names:
                counts[queue] = counts.get(queue, 0) + 1
        return counts

    def discover(self) -> list[str]:
        """Queues with a kombu binding: every queue a worker or producer declared.

        Bindings are kept after the last consumer leaves, so a queue nobody consumes any more
        still shows up (with its depth).
        """
        names: set[str] = set()
        cursor = 0
        binding_keys: list[str] = []
        for _ in range(REDIS_DISCOVERY_MAX_CALLS):
            cursor, keys = self.client.scan(
                cursor=cursor, match=f"{REDIS_BINDING_PREFIX}*", count=1000
            )
            binding_keys.extend(_text(key) for key in keys)
            if not cursor:
                break
        for key in binding_keys:
            exchange = key[len(REDIS_BINDING_PREFIX) :]
            if exchange in _INTERNAL_EXCHANGES or exchange.endswith(".pidbox"):
                continue
            for member in self.client.smembers(key):
                queue = self._queue_of_binding(_text(member))
                if queue and not is_internal_queue(queue):
                    names.add(queue)
        return sorted(names)

    def _queue_of_binding(self, member: str) -> str | None:
        # routing_key <sep> pattern <sep> queue
        for separator in self.separators:
            parts = member.split(separator)
            if len(parts) >= 3:
                return parts[-1]
        return None


# --------------------------------------------------------------------------- RabbitMQ


class AmqpQueueProbe(QueueProbe):
    transport = TRANSPORT_AMQP
    available = True

    def __init__(self, connection: Any):
        self.connection = connection

    def read(self, names: list[str]) -> BrokerReading:
        channel_errors = tuple(getattr(self.connection, "channel_errors", ())) or (Exception,)
        queues: dict[str, QueueReading] = {}
        channel = self.connection.channel()
        try:
            for name in names:
                try:
                    ok = channel.queue_declare(queue=name, passive=True)
                except channel_errors as exc:
                    # 404 NOT_FOUND (or 405 RESOURCE_LOCKED for another connection's
                    # exclusive queue). The broker closed the channel: open a new one.
                    queues[name] = QueueReading(
                        name=name, exists=False, error=_amqp_error_text(exc)
                    )
                    _close_quietly(channel)
                    channel = self.connection.channel()
                    continue
                queues[name] = QueueReading(
                    name=name,
                    ready=int(_ok_field(ok, "message_count", 1)),
                    consumers=int(_ok_field(ok, "consumer_count", 2)),
                    exists=True,
                )
        finally:
            _close_quietly(channel)
        return BrokerReading(transport=self.transport, available=True, queues=queues)


def _ok_field(ok: Any, name: str, index: int) -> Any:
    value = getattr(ok, name, None)
    if value is None:
        value = ok[index]
    return value or 0


def _amqp_error_text(exc: Exception) -> str:
    code = getattr(exc, "code", None) or getattr(exc, "reply_code", None)
    if code == 404:
        return "The broker has no queue of this name."
    return f"The broker refused to report this queue: {exc}"


def _close_quietly(channel: Any) -> None:
    try:
        channel.close()
    except Exception:  # pylint: disable=broad-except
        pass
