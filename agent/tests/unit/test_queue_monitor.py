"""One polling round of the queue monitor, with the broker and workers faked."""

from types import SimpleNamespace

from metrics import queue_metrics
from queue_monitor import QueueMetricsExporter, QueueMonitor, QueueSettings
from tests.unit.fake_brokers import FakeAmqpConnection, FakeRedis, celery_message


class FakeMonitor:
    def __init__(self, workers):
        self.workers = workers

    def get_workers_info(self):
        return dict(self.workers)


class FakeInspector:
    def __init__(self, answers):
        self.answers = answers
        self.asked: list[list[str]] = []

    def active_queues(self, destination=None, connection=None):
        self.asked.append(list(destination or []))
        replies = {host: self.answers[host] for host in destination or [] if host in self.answers}
        return replies or None


def redis_connection(redis):
    return SimpleNamespace(
        transport=SimpleNamespace(driver_type="redis"),
        default_channel=SimpleNamespace(client=redis),
        release=lambda: None,
    )


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def make(redis=None, workers=None, answers=None, leader=True, settings=None, **kwargs):
    redis = redis if redis is not None else FakeRedis()
    clock = Clock()
    monitor = QueueMonitor(
        settings or QueueSettings(queues=("reports",)),
        broker_url="redis://localhost:1/0",
        monitor=FakeMonitor(workers or {}),
        is_leader=lambda: leader,
        inspector=FakeInspector(answers or {}),
        connection_factory=lambda: redis_connection(redis),
        clock=clock,
        **kwargs,
    )
    return monitor, redis, clock


def test_a_queue_nobody_consumes_shows_its_backlog():
    redis = FakeRedis()
    for i in range(5):
        redis.lpush("reports", celery_message(f"t{i}"))
    monitor, _redis, _clock = make(redis)

    monitor.poll_once()

    [summary] = monitor.summaries()
    assert summary["name"] == "reports"
    assert summary["depth"] == 5
    assert summary["sources"] == ["config"]
    # No worker has told Kanchi its queues, so consumers are unknown rather than zero.
    assert summary["consumers"] is None
    assert summary["oldest_task_id"] == "t0"
    assert queue_metrics.queue_messages.labels(queue="reports")._value.get() == 5
    assert monitor.status.available is True
    assert monitor.status.transport == "redis"


def test_workers_are_asked_for_their_queues_once_and_consumers_are_counted():
    workers = {"w1": {"status": "online"}, "w2": {"status": "online"}, "w3": {"status": "offline"}}
    answers = {"w1": ["default", "reports"], "w2": ["default"]}
    monitor, _redis, clock = make(workers=workers, answers=answers)

    monitor.poll_once()
    clock.now += 10
    monitor.poll_once()

    assert monitor.inspector.asked == [["w1", "w2"]]
    by_name = {s["name"]: s for s in monitor.summaries()}
    assert by_name["default"]["consumers"] == 2
    assert by_name["default"]["consumers_from"] == "workers"
    assert by_name["default"]["workers"] == ["w1", "w2"]
    assert by_name["reports"]["consumers"] == 1
    assert monitor.queue_of_worker("w2") == "default"
    assert monitor.queue_of_worker("w1") is None  # two queues: ambiguous


def test_a_worker_that_comes_online_is_asked_at_the_next_round():
    workers = {"w1": {"status": "online"}}
    monitor, _redis, clock = make(workers=workers, answers={"w1": ["a"]})
    monitor.poll_once()
    monitor.inspector.answers["w1"] = ["b"]

    monitor.worker_online("w1", "worker-online")
    clock.now += 10
    monitor.poll_once()

    assert monitor.registry.worker_queues("w1") == ("b",)


def test_a_worker_that_just_came_online_is_asked_once_its_remote_control_is_up():
    # Celery sends worker-online before the worker's control consumer runs: an inspect at
    # that moment gets no answer.
    workers = {"w1": {"status": "online"}}
    monitor, _redis, clock = make(workers=workers, answers={"w1": ["a"]})
    monitor.worker_online("w1", "worker-online")

    monitor.poll_once()
    assert monitor.inspector.asked == []
    clock.now += 3
    monitor.poll_once()

    assert monitor.inspector.asked == [["w1"]]
    assert monitor.registry.worker_queues("w1") == ("a",)


def test_no_consumer_is_not_said_while_an_online_worker_has_not_answered():
    # A deploy: the old pod is gone, the new one took over "media" but has not answered yet.
    redis = FakeRedis()
    for i in range(3):
        redis.lpush("media", celery_message(f"m{i}"))
    workers = {
        "old": {"status": "offline"},
        "new": {"status": "online"},
        "w2": {"status": "online"},
    }
    monitor, _redis, clock = make(
        redis,
        workers=workers,
        answers={"w2": ["default"]},
        settings=QueueSettings(queues=("media",)),
    )

    monitor.poll_once()

    media = {s["name"]: s for s in monitor.summaries()}["media"]
    assert media["depth"] == 3
    assert media["consumers"] is None
    assert media["attention"]["level"] == "ok"

    monitor.inspector.answers["new"] = ["media"]
    clock.now += 15
    monitor.poll_once()
    media = {s["name"]: s for s in monitor.summaries()}["media"]
    assert (media["consumers"], media["workers"]) == (1, ["new"])


def test_a_worker_that_does_not_answer_is_not_asked_every_round():
    workers = {"w1": {"status": "online"}}
    monitor, _redis, clock = make(workers=workers, answers={})
    for _ in range(5):
        monitor.poll_once()
        clock.now += 2
    assert len(monitor.inspector.asked) == 1
    clock.now += 15
    monitor.poll_once()
    assert len(monitor.inspector.asked) == 2


def test_queues_that_need_attention_are_counted_for_prometheus():
    redis = FakeRedis()
    redis.lpush("reports", celery_message("x"))
    workers = {"w1": {"status": "online"}}
    monitor, redis, clock = make(redis, workers=workers, answers={"w1": ["default"]})

    monitor.poll_once()

    # Messages wait in "reports" and the only worker consumes "default".
    by_name = {s["name"]: s for s in monitor.summaries()}
    assert by_name["reports"]["attention"]["level"] == "bad"
    assert queue_metrics.queues_needing_attention._value.get() == 1

    monitor.stop()
    assert queue_metrics.queues_needing_attention._value.get() == 0


def test_a_standby_process_does_not_poll_and_says_why():
    monitor, _redis, _clock = make(leader=False)

    monitor.poll_once()

    assert monitor.status.role == "standby"
    assert monitor.status.available is False
    assert "ingest lock" in monitor.status.reason
    assert monitor.summaries()[0]["depth"] is None


def test_a_broker_error_makes_depth_unknown_and_removes_the_series():
    redis = FakeRedis()
    redis.lpush("reports", celery_message("x"))
    monitor, redis, clock = make(redis)
    monitor.poll_once()

    def broken(*_args, **_kwargs):
        raise ConnectionError("connection refused")

    redis.pipeline = broken
    clock.now += 10
    monitor.poll_once()

    assert monitor.status.available is False
    assert "connection refused" in monitor.status.reason
    assert monitor.summaries()[0]["depth"] is None
    assert "reports" not in monitor.exporter.exported


def test_unknown_transport_reports_not_available():
    connection = SimpleNamespace(transport=SimpleNamespace(driver_type="sqs"), release=lambda: None)
    monitor = QueueMonitor(
        QueueSettings(queues=("q",)),
        broker_url="sqs://",
        connection_factory=lambda: connection,
        clock=Clock(),
    )

    monitor.poll_once()

    assert monitor.status.available is False
    assert "sqs" in monitor.status.reason
    assert monitor.summaries()[0]["depth"] is None


def test_rabbitmq_consumers_come_from_the_broker():
    connection = FakeAmqpConnection({"reports": (12, 3)})
    connection.release = lambda: None
    monitor = QueueMonitor(
        QueueSettings(queues=("reports",)),
        broker_url="amqp://",
        connection_factory=lambda: connection,
        clock=Clock(),
    )

    monitor.poll_once()

    [summary] = monitor.summaries()
    assert (summary["depth"], summary["consumers"], summary["consumers_from"]) == (12, 3, "broker")
    assert summary["unacked"] is None


def test_metric_series_are_capped():
    exporter = QueueMetricsExporter(max_series=2)
    exporter.publish(dict.fromkeys(("a", "b", "c"), (1, None, None, None)))

    assert exporter.exported == ["a", "b"]
    assert queue_metrics.queue_series_dropped._value.get() == 1

    exporter.publish(dict.fromkeys(("b", "c"), (1, None, None, None)))
    assert exporter.exported == ["b", "c"]
    assert queue_metrics.queue_series_dropped._value.get() == 0
    exporter.clear()


def test_the_event_monitor_feeds_activity_and_announces_workers_that_come_online():
    from unittest.mock import MagicMock, patch

    from monitor import CeleryEventMonitor
    from services.worker_activity import WorkerActivity

    with patch("monitor.Celery") as celery:
        celery.return_value = MagicMock()
        events = CeleryEventMonitor(broker_url="redis://localhost/0")
    seen_queues = []
    events.activity = WorkerActivity(on_queue_seen=lambda name, at: seen_queues.append(name))
    online = []
    events.worker_listeners.append(lambda host, event_type: online.append((host, event_type)))

    events._handle_task_event(
        {"type": "task-sent", "uuid": "t1", "name": "tasks.a", "queue": "reports"}
    )
    events._handle_worker_event({"hostname": "w1"}, "worker-heartbeat")
    events._handle_worker_event({"hostname": "w1"}, "worker-online")

    assert seen_queues == ["reports"]
    # Only coming online asks the worker for its queues; heartbeats do not.
    assert online == [("w1", "worker-online")]
