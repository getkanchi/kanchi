"""Worker online and offline transitions are stored; heartbeats are not."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from database import Base, DatabaseManager
from event_handler import EventHandler
from models import WorkerEvent
from services import WorkerService


@pytest.fixture
def handler(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 'workers.db'}")
    Base.metadata.create_all(db.engine)
    yield EventHandler(db, Mock(), None)
    db.engine.dispose()


def worker_event(event_type, at):
    return WorkerEvent(hostname="celery@w1", event_type=event_type, timestamp=at, active=0)


def recent(handler):
    with handler.db_manager.get_session() as session:
        return WorkerService(session).get_recent_worker_events(limit=10)


def test_transitions_are_listed_newest_first(handler):
    start = datetime.now(UTC) - timedelta(minutes=10)
    handler.handle_worker_event(worker_event("worker-online", start))
    handler.handle_worker_event(worker_event("worker-heartbeat", start + timedelta(seconds=2)))
    with patch.object(handler, "schedule_orphan_marking"):
        handler.handle_worker_event(worker_event("worker-offline", start + timedelta(minutes=1)))

    events = recent(handler)

    assert [(e["event_type"], e["status"]) for e in events] == [
        ("worker-offline", "offline"),
        ("worker-online", "online"),
    ]


def test_worker_lost_by_the_health_monitor_is_stored(handler):
    handler.mark_worker_tasks_orphaned = Mock(return_value=[])
    handler.handle_worker_lost("celery@w1", datetime.now(UTC))

    assert [e["event_type"] for e in recent(handler)] == ["worker-offline"]
