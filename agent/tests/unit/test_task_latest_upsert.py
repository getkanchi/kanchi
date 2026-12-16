"""The task_latest snapshot takes every column from the newest event, on every database.

On MySQL the upsert is ON DUPLICATE KEY UPDATE, whose assignments run left to right and
see the columns already assigned. With timestamp assigned before the other columns, the
"is this event newer" check turned false halfway, and every column after timestamp
(hostname, kwargs, exception, result, runtime, ...) kept the previous event's value.
"""

from datetime import UTC, datetime, timedelta

from database import TaskLatestDB
from services.task_service import TaskService
from tests.base import DatabaseTestCase

BASE = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


class TestTaskLatestUpsert(DatabaseTestCase):
    def save(self, **fields):
        TaskService(self.session).save_task_event(
            self.create_task_event(task_id="snapshot-task", task_name="tasks.snapshot", **fields)
        )

    def latest(self) -> TaskLatestDB:
        self.session.expire_all()
        return self.session.query(TaskLatestDB).filter_by(task_id="snapshot-task").one()

    def test_newer_event_replaces_every_column(self):
        self.save(event_type="task-started", timestamp=BASE, hostname="worker-a", runtime=None)
        self.save(
            event_type="task-failed",
            timestamp=BASE + timedelta(seconds=3),
            hostname="worker-b",
            runtime=2.5,
            exception="ValueError: boom",
            traceback="Traceback ...",
            retries=2,
            worker_name="celery@worker-b",
        )

        latest = self.latest()
        self.assertEqual(latest.event_type, "task-failed")
        self.assertEqual(latest.timestamp, BASE + timedelta(seconds=3))
        self.assertEqual(latest.hostname, "worker-b")
        self.assertEqual(latest.runtime, 2.5)
        self.assertEqual(latest.exception, "ValueError: boom")
        self.assertEqual(latest.traceback, "Traceback ...")
        self.assertEqual(latest.retries, 2)
        self.assertEqual(latest.worker_name, "celery@worker-b")

    def test_newer_event_with_the_same_timestamp_wins_by_id(self):
        self.save(event_type="task-started", timestamp=BASE, hostname="worker-a")
        self.save(event_type="task-succeeded", timestamp=BASE, hostname="worker-b", runtime=0.1)

        latest = self.latest()
        self.assertEqual(latest.event_type, "task-succeeded")
        self.assertEqual(latest.hostname, "worker-b")
        self.assertEqual(latest.runtime, 0.1)

    def test_older_event_arriving_late_changes_nothing(self):
        self.save(
            event_type="task-succeeded",
            timestamp=BASE + timedelta(seconds=3),
            hostname="worker-b",
            runtime=1.0,
        )
        self.save(event_type="task-started", timestamp=BASE, hostname="worker-a")

        latest = self.latest()
        self.assertEqual(latest.event_type, "task-succeeded")
        self.assertEqual(latest.timestamp, BASE + timedelta(seconds=3))
        self.assertEqual(latest.hostname, "worker-b")
        self.assertEqual(latest.runtime, 1.0)
