"""Prometheus gauges follow each task through received, started and finished."""

import uuid
from datetime import UTC, datetime

import pytest
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

import metrics
from models import TaskEvent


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
