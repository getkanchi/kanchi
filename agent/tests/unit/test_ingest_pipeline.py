"""The bounded queue and writer thread: batching, backpressure, failures and shutdown."""

import threading
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import exc as sa_exc

from ingest_pipeline import (
    WHEN_FULL_DROP,
    IngestPipeline,
    IngestSettings,
    OrphanCheck,
)
from models import TaskEvent
from services.ingest_service import Envelope


def task(n: int) -> Envelope:
    return Envelope(
        TaskEvent(
            task_id=f"t{n}",
            task_name="app.x",
            event_type="task-received",
            timestamp=datetime.now(UTC),
        )
    )


class Writer:
    """Records batches; can be stalled or made to fail."""

    def __init__(self):
        self.batches: list[list] = []
        self.gate = threading.Event()
        self.gate.set()
        self.fail_with: list[BaseException] = []
        self.poison: set[str] = set()

    def __call__(self, batch):
        self.gate.wait()
        if self.fail_with:
            raise self.fail_with.pop(0)
        if len(batch) > 1 and any(getattr(e.item, "task_id", None) in self.poison for e in batch):
            raise ValueError("bad event in batch")
        if len(batch) == 1 and getattr(batch[0].item, "task_id", None) in self.poison:
            raise ValueError("bad event")
        self.batches.append([e.item for e in batch])
        return len(batch)

    @property
    def written(self):
        return [item for batch in self.batches for item in batch]


def pipeline(writer, **settings) -> IngestPipeline:
    defaults = {"batch_size": 100, "batch_wait_seconds": 0.05, "queue_size": 1000}
    p = IngestPipeline(writer, IngestSettings(**{**defaults, **settings}))
    p.start()
    return p


def test_batches_by_size_and_keeps_arrival_order():
    writer = Writer()
    writer.gate.clear()  # let the queue fill first
    p = pipeline(writer, batch_size=40)
    for n in range(100):
        assert p.submit(task(n))
    writer.gate.set()
    assert p.wait_idle(5)
    p.stop()

    sizes = [len(b) for b in writer.batches]
    assert sum(sizes) == 100 and max(sizes) == 40
    assert [e.task_id for e in writer.written] == [f"t{n}" for n in range(100)]


def test_a_lone_event_is_written_after_the_batch_wait():
    writer = Writer()
    p = pipeline(writer, batch_wait_seconds=0.1)
    started = time.monotonic()
    p.submit(task(1))
    assert p.wait_idle(5)
    assert 0.09 <= time.monotonic() - started < 2
    p.stop()


def test_control_items_run_alone_after_what_came_before():
    writer = Writer()
    writer.gate.clear()
    p = pipeline(writer)
    p.submit(task(1))
    p.submit(task(2))
    p.submit_control(OrphanCheck("w1", datetime.now(UTC)))
    p.submit(task(3))
    writer.gate.set()
    assert p.wait_idle(5)
    p.stop()

    shapes = [[type(i).__name__ for i in b] for b in writer.batches]
    assert shapes == [["TaskEvent", "TaskEvent"], ["OrphanCheck"], ["TaskEvent"]]


def test_a_stall_shorter_than_the_queue_loses_nothing():
    writer = Writer()
    writer.gate.clear()  # the database stalls
    p = pipeline(writer, queue_size=500)
    for n in range(500):
        assert p.submit(task(n))  # never waits: the queue holds the stall
    assert not p.receiver_blocked()
    writer.gate.set()
    assert p.wait_idle(5)
    p.stop()
    assert len(writer.written) == 500
    assert p.status()["events_dropped"] == {}


def test_a_full_queue_blocks_the_receiver_until_there_is_room():
    writer = Writer()
    writer.gate.clear()
    p = pipeline(writer, queue_size=10, batch_size=5)
    for n in range(10):
        p.submit(task(n))
    time.sleep(0.1)  # the writer holds its first batch; the queue refills to 10
    for n in range(10, 15):
        p.submit(task(n))

    waits = []
    p.on_wait = lambda: waits.append(1)
    done = threading.Event()
    threading.Thread(target=lambda: (p.submit(task(99)), done.set()), daemon=True).start()
    time.sleep(0.2)
    assert not done.is_set()
    assert p.receiver_blocked()
    assert p.falling_behind() == "queue_full"

    writer.gate.set()  # the database is back
    assert done.wait(5)
    assert p.wait_idle(5)
    p.stop()
    assert len(writer.written) == 16
    assert p.status()["events_dropped"] == {}


def test_a_stall_longer_than_max_block_drops_and_counts():
    writer = Writer()
    writer.gate.clear()
    p = pipeline(writer, queue_size=5, batch_size=5, max_block_seconds=0.2)
    for n in range(5):
        p.submit(task(n))
    deadline = time.monotonic() + 2
    while p.depth and time.monotonic() < deadline:  # the writer holds these 5
        time.sleep(0.01)
    for n in range(5, 10):  # and 5 fill the queue
        assert p.submit(task(n))
    started = time.monotonic()
    assert not p.submit(task(10))  # waited max_block, then dropped
    assert time.monotonic() - started >= 0.2
    # Still full: further events are dropped at once instead of waiting again.
    started = time.monotonic()
    assert not p.submit(task(11))
    assert time.monotonic() - started < 0.1
    assert p.falling_behind() == "queue_full"

    writer.gate.set()
    assert p.wait_idle(5)
    assert p.submit(task(12))  # room again: accepted
    assert p.wait_idle(5)
    p.stop()
    assert p.status()["events_dropped"] == {"queue_full": 2}
    assert len(writer.written) == 11


def test_drop_policy_never_waits():
    writer = Writer()
    writer.gate.clear()
    p = pipeline(writer, queue_size=2, batch_size=2, when_full=WHEN_FULL_DROP)
    results = [p.submit(task(n)) for n in range(10)]
    assert results.count(False) >= 6
    writer.gate.set()
    p.stop()
    dropped = p.status()["events_dropped"]["queue_full"]
    assert dropped + len(writer.written) == 10


def test_a_database_outage_is_retried_without_losing_the_batch():
    writer = Writer()
    outage = sa_exc.OperationalError("INSERT", {}, Exception("database is locked"))
    writer.fail_with = [outage, outage]
    p = pipeline(writer)
    for n in range(3):
        p.submit(task(n))
    assert p.wait_idle(10)
    p.stop()
    assert [e.task_id for e in writer.written] == ["t0", "t1", "t2"]
    assert p.status()["events_dropped"] == {}


def test_a_bad_event_is_dropped_alone():
    writer = Writer()
    writer.poison = {"t1"}
    writer.gate.clear()
    p = pipeline(writer)
    for n in range(3):
        p.submit(task(n))
    writer.gate.set()
    assert p.wait_idle(5)
    p.stop()
    assert [e.task_id for e in writer.written] == ["t0", "t2"]
    assert p.status()["events_dropped"] == {"write_error": 1}


def test_stop_flushes_what_is_queued():
    writer = Writer()
    writer.gate.clear()
    p = pipeline(writer, batch_wait_seconds=5)  # a long wait: stop must not wait for it
    for n in range(250):
        p.submit(task(n))
    writer.gate.set()
    started = time.monotonic()
    assert p.stop(timeout=5)
    assert time.monotonic() - started < 2
    assert len(writer.written) == 250
    assert not p.is_alive()
    # After stop, events are refused and counted.
    assert not p.submit(task(999))
    assert p.status()["events_dropped"] == {"shutdown": 1}


def test_stop_gives_up_on_a_dead_database_and_counts_the_rest():
    writer = Writer()
    outage = sa_exc.OperationalError("INSERT", {}, Exception("connection refused"))
    writer.fail_with = [outage] * 1000
    p = pipeline(writer)
    for n in range(5):
        p.submit(task(n))
    time.sleep(0.2)
    assert not p.stop(timeout=0.5)
    assert p.status()["events_dropped"] == {"shutdown": 5}
    assert not p.is_alive()


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, IngestSettings()),
        (
            {
                "KANCHI_INGEST_QUEUE_SIZE": "50",
                "KANCHI_INGEST_BATCH_SIZE": "7",
                "KANCHI_INGEST_BATCH_WAIT_MS": "20",
                "KANCHI_INGEST_WHEN_FULL": "DROP",
                "KANCHI_INGEST_MAX_BLOCK_SECONDS": "3",
            },
            IngestSettings(
                queue_size=50,
                batch_size=7,
                batch_wait_seconds=0.02,
                when_full="drop",
                max_block_seconds=3.0,
            ),
        ),
        ({"KANCHI_INGEST_WHEN_FULL": "sometimes"}, IngestSettings()),
        ({"KANCHI_INGEST_QUEUE_SIZE": "lots"}, IngestSettings()),
    ],
)
def test_settings_from_env(monkeypatch, env, expected):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert IngestSettings.from_env() == expected


def test_how_long_the_receiver_waits_depends_on_the_broker(monkeypatch):
    monkeypatch.delenv("KANCHI_INGEST_MAX_BLOCK_SECONDS", raising=False)
    settings = IngestSettings.from_env()
    # RabbitMQ keeps events in Kanchi's queue for its message TTL.
    assert settings.for_broker("amqp://guest@rabbit//").max_block == 300.0
    # Redis closes a pub/sub subscriber that falls a few MB behind.
    assert settings.for_broker("redis://localhost:6379/0").max_block == 2.0
    monkeypatch.setenv("KANCHI_INGEST_MAX_BLOCK_SECONDS", "42")
    assert IngestSettings.from_env().for_broker("redis://x").max_block == 42.0
