"""Retry bookkeeping is written to the database, not only to objects in memory."""

from database import RetryRelationshipDB, TaskLatestDB
from services.task_service import TaskService
from tests.base import DatabaseTestCase


class TestRetryRelationshipPersistence(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.service = TaskService(self.session)
        self.service.save_task_event(
            self.create_task_event(task_id="orig", event_type="task-failed")
        )

    def reload(self, model, task_id):
        self.session.expire_all()
        return self.session.query(model).filter_by(task_id=task_id).one()

    def test_retry_chain_keeps_every_retry(self):
        self.service.create_retry_relationship("orig", "retry-1")
        self.service.create_retry_relationship("orig", "retry-2")

        relationship = self.reload(RetryRelationshipDB, "orig")
        self.assertEqual(relationship.retry_chain, ["retry-1", "retry-2"])
        self.assertEqual(relationship.total_retries, 2)

    def test_retry_marks_the_latest_snapshot(self):
        self.service.create_retry_relationship("orig", "retry-1")

        latest = self.reload(TaskLatestDB, "orig")
        self.assertTrue(latest.has_retries)
        self.assertEqual(latest.retry_count, 1)
