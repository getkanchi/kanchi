import unittest
from datetime import UTC, datetime, timedelta

from database import RetryRelationshipDB, TaskRerunRelationshipDB
from services.task_registry_service import TaskRegistryService
from tests.base import DatabaseTestCase


class TestTaskRegistryServiceStats(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.service = TaskRegistryService(self.session)
        self.now = datetime.now(UTC)

    def test_runtime_p95_is_the_nearest_rank_of_succeeded_runs(self):
        # 20 succeeded runs of 1..20 s: rank ceil(0.95 * 20) = 19, so 19 s. Failures and runs
        # of another task do not count.
        for i in range(1, 21):
            self.create_task_event_db(
                task_id=f"ok-{i}",
                task_name="tasks.example",
                event_type="task-succeeded",
                timestamp=self.now - timedelta(minutes=i),
                runtime=float(i),
            )
        self.create_task_event_db(
            task_id="slow-failure",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=1),
            runtime=500.0,
        )
        self.create_task_event_db(
            task_id="other",
            task_name="tasks.other",
            event_type="task-succeeded",
            timestamp=self.now - timedelta(minutes=1),
            runtime=900.0,
        )

        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertEqual(stats.runtime_p95, 19.0)
        self.assertEqual(stats.runtime_runs, 20)

    def test_runtime_p95_is_unknown_without_succeeded_runs(self):
        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertIsNone(stats.runtime_p95)
        self.assertEqual(stats.runtime_runs, 0)

    def test_failed_stat_counts_unaddressed_failures(self):
        self.create_task_event_db(
            task_id="failed-unaddressed",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=30),
        )

        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertEqual(stats.failed, 1)

    def test_failed_stat_excludes_celery_retried_failures(self):
        self.create_task_event_db(
            task_id="failed-retried",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=30),
        )
        self.session.add(
            RetryRelationshipDB(
                task_id="failed-retried",
                original_id="failed-retried",
                retry_chain=["retry-child"],
                total_retries=1,
            )
        )
        self.session.commit()

        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertEqual(stats.failed, 0)

    def test_failed_stat_excludes_manually_rerun_failures(self):
        self.create_task_event_db(
            task_id="failed-rerun",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=30),
        )
        self.session.add(
            TaskRerunRelationshipDB(
                original_task_id="failed-rerun",
                rerun_task_id="rerun-child",
                created_by="tester",
            )
        )
        self.session.commit()

        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertEqual(stats.failed, 0)

    def test_failed_rerun_child_counts_as_its_own_unaddressed_failure(self):
        self.create_task_event_db(
            task_id="failed-rerun",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=30),
        )
        self.create_task_event_db(
            task_id="rerun-child",
            task_name="tasks.example",
            event_type="task-failed",
            timestamp=self.now - timedelta(minutes=20),
        )
        self.session.add(
            TaskRerunRelationshipDB(
                original_task_id="failed-rerun",
                rerun_task_id="rerun-child",
                created_by="tester",
            )
        )
        self.session.commit()

        stats = self.service.get_task_stats("tasks.example", hours=24)

        self.assertEqual(stats.failed, 1)


if __name__ == "__main__":
    unittest.main()
