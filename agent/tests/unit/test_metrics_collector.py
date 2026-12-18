"""Prometheus gauges follow each task through received, started and finished."""

import uuid
from datetime import UTC, datetime

import pytest
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

import metrics
from models import TaskEvent, WorkerEvent


@pytest.fixture
def collector(monkeypatch):
    registry = CollectorRegistry()
    for name, cls in (("Counter", Counter), ("Gauge", Gauge), ("Histogram", Histogram)):
        monkeypatch.setattr(
            metrics, name, lambda *a, _cls=cls, **k: _cls(*a, registry=registry, **k)
        )
    instance = metrics.MetricsCollector()
    instance.registry = registry
    return instance


def event(task_id, event_type, runtime=None):
    return TaskEvent(
        task_id=task_id,
        task_name="m",
        event_type=event_type,
        timestamp=datetime.now(UTC),
        hostname="celery@w1",
        runtime=runtime,
    )


def sample(collector, name, **labels):
    return collector.registry.get_sample_value(name, labels)


def test_prefetch_counts_tasks_reserved_but_not_started(collector):
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    collector.record_task_event(event(a, "task-received"))
    collector.record_task_event(event(b, "task-received"))
    collector.record_task_event(event(a, "task-started"))
    collector.record_task_event(event(a, "task-succeeded", runtime=0.1))

    prefetched = sample(
        collector, "kanchi_worker_prefetch_count", task_name="m", worker="celery@w1"
    )
    assert prefetched == 1.0
    assert sample(collector, "kanchi_worker_active_tasks", worker="celery@w1") == 0.0


def test_revoked_before_start_releases_the_prefetch_slot_only(collector):
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    collector.record_task_event(event(a, "task-received"))
    collector.record_task_event(event(a, "task-started"))
    collector.record_task_event(event(b, "task-received"))
    collector.record_task_event(event(b, "task-revoked"))

    prefetched = sample(
        collector, "kanchi_worker_prefetch_count", task_name="m", worker="celery@w1"
    )
    assert prefetched == 0.0
    assert sample(collector, "kanchi_worker_active_tasks", worker="celery@w1") == 1.0


def test_runtime_histogram_has_no_worker_label(collector):
    collector.record_task_event(event("a", "task-started"))
    collector.record_task_event(event("a", "task-succeeded", runtime=0.5))

    assert sample(collector, "kanchi_task_execution_duration_seconds_count", task_name="m") == 1.0
    labels = {
        tuple(sorted(s.labels))
        for metric in collector.registry.collect()
        if metric.name == "kanchi_task_execution_duration_seconds"
        for s in metric.samples
    }
    assert all("worker" not in names for names in labels)


def test_tasks_that_never_finish_are_forgotten(collector, monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr(metrics.time, "time", lambda: now)
    collector._track_received("stale", now - metrics._TRACKING_MAX_AGE_SECONDS - 1)
    collector._track_started("stale", now - metrics._TRACKING_MAX_AGE_SECONDS - 1)
    collector._track_received("fresh", now)
    collector._track_started("fresh", now)

    assert list(collector._received_at) == ["fresh"]
    assert list(collector._started_at) == ["fresh"]


def test_tracking_is_bounded(collector, monkeypatch):
    monkeypatch.setattr(metrics, "_TRACKING_MAX_ENTRIES", 3)
    for index in range(10):
        collector.record_task_event(event(f"t{index}", "task-received"))

    assert list(collector._received_at) == ["t7", "t8", "t9"]


def test_forget_worker_removes_its_series(collector):
    collector.record_task_event(event("a", "task-received"))
    collector.record_task_event(event("a", "task-started"))
    collector.record_task_event(event("b", "task-received"))
    collector.record_worker_event(
        WorkerEvent(hostname="celery@w1", event_type="worker-offline", timestamp=datetime.now(UTC))
    )

    collector.forget_worker("celery@w1")

    remaining = [
        s
        for metric in collector.registry.collect()
        for s in metric.samples
        if s.labels.get("worker") == "celery@w1" and not s.name.startswith("kanchi_task_events")
    ]
    assert remaining == []


def test_monitor_prunes_workers_offline_for_long():
    from datetime import timedelta

    from monitor import CeleryEventMonitor

    monitor = CeleryEventMonitor(broker_url="memory://")
    now = datetime.now(UTC)
    monitor.workers = {
        "gone": {"status": "offline", "timestamp": now - timedelta(hours=2)},
        "just-left": {"status": "offline", "timestamp": now - timedelta(minutes=5)},
        "alive": {"status": "online", "timestamp": now - timedelta(hours=2)},
    }

    assert monitor.prune_offline_workers(now - timedelta(hours=1)) == ["gone"]
    assert set(monitor.workers) == {"just-left", "alive"}
