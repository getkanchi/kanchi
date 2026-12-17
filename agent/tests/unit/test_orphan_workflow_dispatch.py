import time
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from unittest.mock import ANY, Mock, patch

from database import Base, DatabaseManager, TaskLatestDB
from event_handler import EventHandler
from models import TaskEvent, WorkerEvent
from services.task_service import TaskService
from tests.base import DatabaseTestCase
from worker_health_monitor import WorkerHealthMonitor


class ImmediateTimer:
    """Stands in for threading.Timer: runs the function at start(), on this thread."""

    def __init__(self, interval, function, args=()):
        self.function, self.args = function, args
        self.daemon = False

    def start(self):
        self.function(*self.args)


class TestOrphanWorkflowDispatch(DatabaseTestCase):
    maintain_task_latest = True

    def setUp(self):
        super().setUp()
        self.now = datetime.now(UTC)
        self.db_manager = Mock()
        self.db_manager.get_session.side_effect = lambda: nullcontext(self.session)
        self.connections = Mock()
        self.workflows = Mock()
        self.handler = EventHandler(self.db_manager, self.connections, self.workflows)
        self.monitor = Mock()
        self.monitor.prune_offline_workers.return_value = []
        self.monitor.get_workers_info.return_value = {
            "worker1": {
                "status": "online",
                "timestamp": self.now - timedelta(seconds=60),
            }
        }
        self.health_monitor = WorkerHealthMonitor(self.monitor, self.db_manager, self.handler)
        self.worker_event = WorkerEvent(
            hostname="worker1",
            event_type="worker-offline",
            timestamp=self.now,
        )
        for task_id in ("orphan-1", "orphan-2"):
            self.create_task_event_db(task_id=task_id, timestamp=self.now)
        self.create_task_event_db(task_id="completed", event_type="task-succeeded")
        self.create_task_event_db(task_id="already-orphaned", is_orphan=True)
        self.create_task_event_db(task_id="other-worker", hostname="worker2")

    def detect_orphans(self, path):
        if path == "offline":
            with patch("event_handler.threading.Timer", ImmediateTimer):
                self.handler.handle_worker_event(self.worker_event)
        else:
            self.health_monitor._check_worker_health()

    def workflow_events(self, event_type):
        return [
            c.args[0]
            for c in self.workflows.process_event.call_args_list
            if c.args[0].event_type == event_type
        ]

    def assert_orphan_dispatch(self, path):
        self.detect_orphans(path)
        events = [args.args[0] for args in self.connections.queue_broadcast.call_args_list]
        self.assertEqual({event.task_id for event in events}, {"orphan-1", "orphan-2"})
        self.assertEqual(len(events), 2)
        for event in events:
            self.assertEqual(event.event_type, "task-orphaned")
            self.assertEqual(event.task_name, "tasks.example")
            self.assertEqual(event.hostname, "worker1")
            self.assertTrue(event.is_orphan)
            self.assertTrue(self.get_task_events_by_id(event.task_id)[0].is_orphan)

        self.assertEqual(self.workflow_events("task-orphaned"), events)
        if path == "offline":
            self.assertEqual(self.workflow_events("worker-offline"), [self.worker_event])
        else:
            # A silent worker raises Heartbeat Missed and Worker Offline, and clients see
            # it go offline.
            [missed] = self.workflow_events("worker-heartbeat-missed")
            [offline] = self.workflow_events("worker-offline")
            self.assertEqual((missed.hostname, offline.hostname), ("worker1", "worker1"))
            self.connections.queue_worker_broadcast.assert_called_once_with(offline)
            self.monitor.mark_worker_offline.assert_called_once_with("worker1", ANY)

        self.connections.reset_mock()
        self.workflows.reset_mock()
        # Both detection paths must skip tasks already marked by the first detection.
        self.detect_orphans("offline")
        self.detect_orphans("heartbeat")
        self.connections.queue_broadcast.assert_not_called()
        self.assertEqual(self.workflow_events("task-orphaned"), [])

    def test_worker_offline_dispatches_orphans_to_workflows(self):
        self.assert_orphan_dispatch("offline")

    def test_heartbeat_timeout_dispatches_orphans_to_workflows(self):
        self.assert_orphan_dispatch("heartbeat")

    def test_worker_offline_without_workflow_engine_still_broadcasts(self):
        self.handler.workflow_engine = None
        self.detect_orphans("offline")
        self.assertEqual(self.connections.queue_broadcast.call_count, 2)

    def test_heartbeat_timeout_without_workflow_engine_still_broadcasts(self):
        self.handler.workflow_engine = None
        self.detect_orphans("heartbeat")
        self.assertEqual(self.connections.queue_broadcast.call_count, 2)


def test_offline_event_returns_at_once_and_marks_after_the_grace_period(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 'grace.db'}")
    Base.metadata.create_all(db.engine)
    handler = EventHandler(db, Mock(), None)
    handler.orphan_grace_seconds = 0.3
    with db.get_session() as session:
        TaskService(session).save_task_event(
            TaskEvent(
                task_id="lost",
                task_name="tasks.example",
                event_type="task-started",
                timestamp=datetime.now(UTC),
                hostname="worker1",
            )
        )

    def is_orphan():
        with db.get_session() as session:
            return session.get(TaskLatestDB, "lost").is_orphan

    started = time.monotonic()
    handler.handle_worker_event(
        WorkerEvent(hostname="worker1", event_type="worker-offline", timestamp=datetime.now(UTC))
    )
    assert time.monotonic() - started < 0.2
    assert not is_orphan()

    deadline = time.monotonic() + 5
    while not is_orphan() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert is_orphan()
    db.engine.dispose()
