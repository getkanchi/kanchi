"""Orphan state reaches the task list, its state filter and the daily counter."""

from datetime import UTC, datetime, timedelta

from database import TaskDailyStatsDB, TaskLatestDB
from services.orphan_detection_service import OrphanDetectionService
from services.task_service import TaskService
from tests.base import DatabaseTestCase


class TestOrphanStateVisibility(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.service = TaskService(self.session)
        start = datetime.now(UTC) - timedelta(minutes=5)
        for task_id, event_types in {
            "lost": ("task-received", "task-started"),
            "done": ("task-received", "task-started", "task-succeeded"),
            "running-elsewhere": ("task-received", "task-started"),
        }.items():
            host = "worker2" if task_id == "running-elsewhere" else "worker1"
            for offset, event_type in enumerate(event_types):
                self.service.save_task_event(
                    self.create_task_event(
                        task_id=task_id,
                        event_type=event_type,
                        hostname=host,
                        timestamp=start + timedelta(seconds=offset),
                    )
                )
        self.orphaned_at = datetime.now(UTC)
        marked = OrphanDetectionService(self.session).find_and_mark_orphaned_tasks(
            "worker1", self.orphaned_at, 0
        )
        self.assertEqual([task.task_id for task in marked], ["lost"])

    def task_ids(self, filters):
        result = self.service.get_recent_events(limit=50, filters=filters)
        return sorted(event.task_id for event in result["data"])

    def test_latest_snapshot_is_flagged(self):
        self.session.expire_all()
        latest = self.session.get(TaskLatestDB, "lost")
        self.assertTrue(latest.is_orphan)
        self.assertEqual(latest.orphaned_at, self.orphaned_at)

        listed = self.service.get_recent_events(limit=50, search="lost")["data"]
        self.assertTrue(listed[0].is_orphan)

    def test_state_filter_matches_the_shown_state(self):
        self.assertEqual(self.task_ids("state:is:orphaned"), ["lost"])
        self.assertEqual(self.task_ids("state:is:running"), ["running-elsewhere"])
        self.assertEqual(self.task_ids("state:not:orphaned"), ["done", "running-elsewhere"])
        self.assertEqual(self.task_ids("state:in:orphaned,success"), ["done", "lost"])
        self.assertEqual(self.task_ids("state:not_in:orphaned,success"), ["running-elsewhere"])
        self.assertEqual(self.task_ids("state:is:nonsense"), ["done", "lost", "running-elsewhere"])

    def test_non_aggregated_list_filters_orphans_too(self):
        result = self.service.get_recent_events(
            limit=50, aggregate=False, filters="state:is:orphaned"
        )
        self.assertEqual({event.task_id for event in result["data"]}, {"lost"})

    def test_daily_orphaned_counter(self):
        stats = (
            self.session.query(TaskDailyStatsDB)
            .filter_by(task_name="tasks.example", date=self.orphaned_at.date())
            .one()
        )
        self.assertEqual(stats.orphaned, 1)

    def test_broadcast_event_carries_the_flag(self):
        latest = self.session.get(TaskLatestDB, "lost")
        events = OrphanDetectionService(self.session).create_orphan_events(
            [latest], self.orphaned_at
        )
        self.assertTrue(events[0].is_orphan)
        self.assertEqual(events[0].orphaned_at, self.orphaned_at)
