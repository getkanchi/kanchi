"""Queue depth as each transport reports it (services/broker_queues.py)."""

from types import SimpleNamespace

from services.broker_queues import (
    AmqpQueueProbe,
    RedisQueueProbe,
    UnavailableProbe,
    message_task_id,
    probe_for,
)
from tests.unit.fake_brokers import (
    FakeAmqpConnection,
    FakeRedis,
    celery_message,
    unacked_entry,
)

KOMBU_SEP = "\x06\x16"


def test_redis_depth_counts_the_queue_list():
    redis = FakeRedis()
    for task_id in ("t1", "t2", "t3"):
        redis.lpush("default", celery_message(task_id))

    reading = RedisQueueProbe(redis).read(["default"])

    assert reading.available is True
    queue = reading.queues["default"]
    assert queue.ready == 3
    assert queue.consumers is None  # Redis does not know its consumers
    assert queue.exists is None
    assert queue.by_priority == {"": 3}
    # LPUSH puts new messages on the left, so the right end is the oldest.
    assert queue.oldest_task_ids == ("t1",)


def test_redis_depth_adds_kombu_default_priority_lists():
    redis = FakeRedis()
    redis.lpush("q", celery_message("p0"))
    redis.lpush(f"q{KOMBU_SEP}3", celery_message("p3"))
    redis.lpush(f"q{KOMBU_SEP}9", celery_message("p9a"))
    redis.lpush(f"q{KOMBU_SEP}9", celery_message("p9b"))

    queue = RedisQueueProbe(redis).read(["q"]).queues["q"]

    assert queue.ready == 4
    assert queue.by_priority == {"": 1, f"{KOMBU_SEP}3": 1, f"{KOMBU_SEP}9": 2}
    assert set(queue.oldest_task_ids) == {"p0", "p3", "p9a"}


def test_redis_depth_adds_the_colon_separated_lists_celery_documents():
    # broker_transport_options = {"sep": ":", "priority_steps": list(range(10))}
    redis = FakeRedis()
    for priority in range(10):
        key = "jobs" if priority == 0 else f"jobs:{priority}"
        redis.lpush(key, celery_message(f"t{priority}"))

    assert RedisQueueProbe(redis).read(["jobs"]).queues["jobs"].ready == 10


def test_a_known_queue_named_like_a_priority_list_is_not_counted_twice():
    redis = FakeRedis()
    redis.lpush("a", celery_message("1"))
    redis.lpush("a:1", celery_message("2"))

    reading = RedisQueueProbe(redis).read(["a", "a:1"])

    assert reading.queues["a"].ready == 1
    assert reading.queues["a:1"].ready == 1


def test_redis_depth_of_an_empty_or_unknown_queue_is_zero_not_missing():
    reading = RedisQueueProbe(FakeRedis()).read(["nobody-sends-here"])

    queue = reading.queues["nobody-sends-here"]
    assert queue.ready == 0
    assert queue.oldest_task_ids == ()
    assert reading.unacked_total == 0


def test_redis_unacked_is_counted_per_queue_by_routing_key():
    redis = FakeRedis()
    redis.hashes["unacked"] = {
        "tag1": unacked_entry("a", "default"),
        "tag2": unacked_entry("b", "default"),
        "tag3": unacked_entry("c", "emails"),
        "tag4": unacked_entry("d", "elsewhere"),
    }

    reading = RedisQueueProbe(redis).read(["default", "emails", "idle"])

    assert reading.unacked_total == 4
    assert reading.queues["default"].unacked == 2
    assert reading.queues["emails"].unacked == 1
    assert reading.queues["idle"].unacked == 0


def test_redis_unacked_per_queue_is_unknown_when_the_hash_is_too_large_to_read():
    redis = FakeRedis()
    redis.hashes["unacked"] = {f"tag{i}": unacked_entry(str(i), "default") for i in range(5)}

    reading = RedisQueueProbe(redis, unacked_scan_limit=3).read(["default"])

    assert reading.unacked_total == 5
    assert reading.queues["default"].unacked is None


def test_redis_reads_every_queue_in_one_round_trip():
    redis = FakeRedis()
    probe = RedisQueueProbe(redis)
    pipelines = []
    original = redis.pipeline

    def counting_pipeline(transaction=True):
        pipelines.append(1)
        return original(transaction)

    redis.pipeline = counting_pipeline
    probe.read([f"q{i}" for i in range(50)])

    assert len(pipelines) == 1  # no message waits, so no second round trip for the oldest


def test_redis_discovers_declared_queues_from_kombu_bindings():
    redis = FakeRedis()
    redis.sets["_kombu.binding.celery"] = {f"celery{KOMBU_SEP}{KOMBU_SEP}celery".encode()}
    redis.sets["_kombu.binding.reports"] = {f"reports{KOMBU_SEP}{KOMBU_SEP}reports".encode()}
    redis.sets["_kombu.binding.celeryev"] = {f"#{KOMBU_SEP}*{KOMBU_SEP}celeryev.abc".encode()}
    redis.sets["_kombu.binding.celery.pidbox"] = {
        f"{KOMBU_SEP}{KOMBU_SEP}celery@w1.celery.pidbox".encode()
    }
    redis.sets["_kombu.binding.reply.celery.pidbox"] = {
        f"x{KOMBU_SEP}{KOMBU_SEP}y.reply.celery.pidbox".encode()
    }

    assert RedisQueueProbe(redis).discover() == ["celery", "reports"]


def test_message_task_id_reads_protocol_2_headers_and_falls_back_to_correlation_id():
    assert message_task_id(celery_message("abc")) == "abc"
    assert message_task_id(b'{"properties": {"correlation_id": "xyz"}}') == "xyz"
    assert message_task_id(b"not json") is None
    assert message_task_id(b"[1, 2]") is None


def test_amqp_passive_declare_gives_ready_and_consumers():
    connection = FakeAmqpConnection({"default": (7, 2), "idle": (0, 0)})

    reading = AmqpQueueProbe(connection).read(["default", "idle"])

    assert reading.available is True
    assert reading.queues["default"].ready == 7
    assert reading.queues["default"].consumers == 2
    assert reading.queues["default"].exists is True
    assert reading.queues["default"].unacked is None  # not available over AMQP
    assert reading.queues["idle"].ready == 0
    assert reading.unacked_total is None


def test_amqp_missing_queue_is_reported_and_the_closed_channel_is_replaced():
    connection = FakeAmqpConnection({"after": (3, 1)})

    reading = AmqpQueueProbe(connection).read(["missing", "after"])

    missing = reading.queues["missing"]
    assert missing.exists is False
    assert missing.ready is None
    assert "no queue" in (missing.error or "")
    # The queue after the 404 was read on a fresh channel.
    assert reading.queues["after"].ready == 3
    assert len(connection.channels) == 2
    assert all(channel.closed for channel in connection.channels)


def test_probe_for_picks_the_probe_by_transport():
    redis = FakeRedis()
    redis_connection = SimpleNamespace(
        transport=SimpleNamespace(driver_type="redis"),
        default_channel=SimpleNamespace(client=redis),
    )
    assert isinstance(probe_for(redis_connection), RedisQueueProbe)
    assert isinstance(probe_for(FakeAmqpConnection({})), AmqpQueueProbe)


def test_unknown_transport_reports_not_available_and_never_zero():
    connection = SimpleNamespace(transport=SimpleNamespace(driver_type="sqs"))

    probe = probe_for(connection)
    reading = probe.read(["default"])

    assert isinstance(probe, UnavailableProbe)
    assert reading.available is False
    assert reading.queues == {}
    assert "sqs" in (reading.reason or "")
