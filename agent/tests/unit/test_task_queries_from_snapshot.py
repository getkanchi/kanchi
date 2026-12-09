"""The failed and active task views read task_latest, never group task_events."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import event

from services.task_service import TaskService
from tests.base import DatabaseTestCase


class TestTaskQueriesFromSnapshot(DatabaseTestCase):
    maintain_task_latest = True

    def setUp(self):
        super().setUp()
        self.service = TaskService(self.session)
        now = datetime.now(UTC)
        self.create_task_event_db(task_id="failed", event_type="task-failed", timestamp=now)
        self.create_task_event_db(
            task_id="running", event_type="task-started", timestamp=now - timedelta(seconds=1)
        )
        self.create_task_event_db(
            task_id="queued", event_type="task-sent", timestamp=now - timedelta(seconds=2)
        )
        self.create_task_event_db(
            task_id="lost", event_type="task-started", is_orphan=True, orphaned_at=now
        )
        self.create_task_event_db(task_id="done", event_type="task-succeeded", timestamp=now)
        self.statements = []
        event.listen(self.engine, "before_cursor_execute", self.record)

    def tearDown(self):
        event.remove(self.engine, "before_cursor_execute", self.record)
        super().tearDown()

    def record(self, conn, cursor, statement, parameters, context, executemany):
        self.statements.append(statement)

    def main_query(self):
        return self.statements[0]

    def test_failed_tasks(self):
        failed = self.service.get_recent_failed_tasks(hours=24)

        self.assertEqual([task.task_id for task in failed], ["failed"])
        self.assertIn("FROM task_latest", self.main_query())
        self.assertNotIn("GROUP BY", self.main_query())

    def test_failed_tasks_exclude_retried_originals_even_with_a_stale_flag(self):
        # A snapshot written before retries were mirrored into task_latest.
        self.create_retry_relationship("retry-1", "failed", retry_chain=[], total_retries=0)

        self.assertEqual(self.service.get_recent_failed_tasks(hours=24), [])

    def test_active_tasks_newest_first_without_orphans(self):
        active = self.service.get_active_tasks()

        self.assertEqual([task.task_id for task in active], ["running", "queued"])
        self.assertIn("FROM task_latest", self.main_query())
        self.assertNotIn("GROUP BY", self.main_query())
        self.assertEqual(len(self.service.get_active_tasks(limit=1)), 1)
