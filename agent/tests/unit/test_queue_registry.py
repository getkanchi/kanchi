"""Known queues, worker queues and history (services/queue_registry.py) and event counts
(services/worker_activity.py)."""

from datetime import UTC, datetime

from models import TaskEvent
from services.broker_queues import QueueReading
from services.queue_registry import (
    SOURCE_BROKER,
    SOURCE_CONFIG,
    SOURCE_TASK_SENT,
    SOURCE_WORKER,
    TASK_SENT_QUEUE_TTL_SECONDS,
    QueueRegistry,
    history_change,
)
from services.worker_activity import WorkerActivity


def test_queues_from_every_source_and_never_internal_ones():
    registry = QueueRegistry(["reports"])
    registry.set_worker_queues("celery@w1", ["default", "celery@w1.celery.pidbox"], at=1)
    registry.add("emails", SOURCE_TASK_SENT, 1)
    registry.add("celeryev.abc", SOURCE_TASK_SENT)
    registry.set_broker_queues(["default", "legacy"])

    assert registry.names() == ["default", "emails", "legacy", "reports"]
    assert registry.get("default").sources == {SOURCE_WORKER, SOURCE_BROKER}
    assert registry.get("reports").sources == {SOURCE_CONFIG}


def test_a_queue_leaves_with_its_last_source():
    registry = QueueRegistry()
    registry.set_worker_queues("celery@w1", ["default"], at=1)
    registry.forget_worker("celery@w1")
    assert registry.names() == []

    registry.set_broker_queues(["a"])
    registry.set_broker_queues([])
    assert registry.names() == []


def test_the_number_of_queues_is_capped_but_configured_queues_always_fit():
    registry = QueueRegistry(max_queues=2)
    assert registry.add("a", SOURCE_TASK_SENT)
    assert registry.add("b", SOURCE_TASK_SENT)
    assert not registry.add("c", SOURCE_TASK_SENT)
    assert registry.add("d", SOURCE_CONFIG)
    assert registry.names() == ["a", "b", "d"]
    assert registry.rejected == {"c"}


def test_history_is_a_ring_buffer():
    registry = QueueRegistry(["q"], history_seconds=60, poll_seconds=10)
    for i in range(20):
        registry.record(QueueReading(name="q", ready=i), at=float(i * 10), consumers=1)

    history = registry.get("q").history
    assert len(history) == registry.history_length == 7
    assert [s.ready for s in history] == list(range(13, 20))


def test_history_change_over_a_window():
    registry = QueueRegistry(["q"])
    for at, ready in [(0, 100), (60, 80), (120, None), (180, 30), (240, 20)]:
        registry.record(QueueReading(name="q", ready=ready), at=float(at), consumers=None)

    change, covered = history_change(registry.get("q").history, 200, now=240)
    assert (change, covered) == (-60, 180)
    assert history_change(registry.get("q").history, 30, now=240) == (None, None)


def test_queues_seen_only_in_old_task_sent_events_are_forgotten_when_empty():
    registry = QueueRegistry()
    registry.add("old", SOURCE_TASK_SENT, at=0)
    registry.add("busy", SOURCE_TASK_SENT, at=0)
    registry.record(QueueReading(name="busy", ready=5), at=1, consumers=0)

    assert registry.expire(TASK_SENT_QUEUE_TTL_SECONDS + 10) == ["old"]
    assert registry.names() == ["busy"]


def test_consumers_of_a_queue_are_the_online_workers_that_consume_it():
    registry = QueueRegistry()
    registry.set_worker_queues("w1", ["a", "b"], at=1)
    registry.set_worker_queues("w2", ["a"], at=1)

    assert registry.consumers_of("a") == ["w1", "w2"]
    assert registry.consumers_of("a", online={"w2"}) == ["w2"]
    assert registry.consumers_of("c") == []


def event(event_type, task_id="t1", **fields):
    return TaskEvent(
        task_id=task_id,
        task_name=fields.pop("task_name", "tasks.add"),
        event_type=event_type,
        timestamp=datetime.now(UTC),
        **fields,
    )


class Clock:
    def __init__(self, now=600.0):
        self.now = now

    def __call__(self):
        return self.now


def test_activity_attributes_later_events_to_the_queue_of_task_sent():
    clock = Clock()
    activity = WorkerActivity(clock=clock)
    activity.started_at = 0.0
    activity.observe_task(event("task-sent", queue="emails"))
    activity.observe_task(event("task-received", hostname="w1"))
    activity.observe_task(event("task-succeeded", hostname="w1"))

    sent, finished = activity.queue_rates("emails")
    assert sent > 0 and finished > 0
    assert activity.worker_tasks_per_minute("w1") > 0
    assert [s.name for s in activity.queue_task_names("emails")] == ["tasks.add"]


def test_activity_falls_back_to_the_workers_only_queue():
    clock = Clock()
    activity = WorkerActivity(queue_of_worker={"w1": "solo"}.get, clock=clock)
    activity.started_at = 0.0
    activity.observe_task(event("task-received", task_name="tasks.mail", hostname="w1"))
    activity.observe_task(event("task-failed", hostname="w1"))

    assert activity.queue_rates("solo")[1] > 0
    assert [s.name for s in activity.queue_task_names("solo")] == ["tasks.mail"]


def test_activity_rate_is_events_per_minute_over_the_last_five_minutes():
    clock = Clock(now=10_000.0)
    activity = WorkerActivity(clock=clock)
    activity.started_at = 0.0
    for i in range(30):
        clock.now = 10_000.0 - 290 + i * 10  # 30 tasks over the last 5 minutes
        activity.observe_task(event("task-succeeded", task_id=f"t{i}", hostname="w1"))
    clock.now = 10_000.0
    rate = activity.worker_tasks_per_minute("w1")
    assert 5.0 <= rate <= 7.5


def test_activity_never_raises_on_odd_events():
    activity = WorkerActivity(queue_of_worker=lambda host: 1 / 0)
    activity.observe_task(event("task-succeeded", hostname="w1"))
    activity.observe_task(object())
