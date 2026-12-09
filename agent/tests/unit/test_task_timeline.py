"""The task timeline puts each execution in the right bucket on every database.

The bucket index is the event's offset from the window start divided by the bucket size,
rounded down. MySQL has no julianday() (the query failed there), and a CAST to integer
rounds on PostgreSQL and MySQL where SQLite truncates, so an execution late in a bucket
was counted in the next one.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from services.task_registry_service import TaskRegistryService
from tests.base import DatabaseTestCase

NOW = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz else NOW.replace(tzinfo=None)


class TestTaskTimeline(DatabaseTestCase):
    def test_executions_land_in_their_bucket(self):
        # Window 10:00-12:00 in two one-hour buckets.
        for task_id, minutes_after_start in (("a", 10), ("b", 45), ("c", 100)):
            self.create_task_event_db(
                task_id=task_id,
                task_name="tasks.timeline",
                event_type="task-received",
                timestamp=NOW - timedelta(hours=2) + timedelta(minutes=minutes_after_start),
            )
        self.create_task_event_db(
            task_id="a",
            task_name="tasks.timeline",
            event_type="task-failed",
            timestamp=NOW
            - timedelta(hours=2)
            + timedelta(minutes=59, seconds=59, milliseconds=900),
        )

        with patch("services.task_registry_service.datetime", FrozenDatetime):
            timeline = TaskRegistryService(self.session).get_task_timeline(
                "tasks.timeline", hours=2, bucket_size_minutes=60
            )

        buckets = [(b.total_executions, b.failed) for b in timeline.buckets]
        self.assertEqual(buckets, [(2, 1), (1, 0)])
        self.assertEqual(timeline.buckets[0].timestamp, NOW - timedelta(hours=2))
