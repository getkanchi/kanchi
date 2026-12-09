"""The workflow retry action must not write task arguments to the log."""

import asyncio
import uuid

from services.actions.retry_action import RetryActionHandler
from tests.base import DatabaseTestCase
from tests.dispatch import install_fake_dispatcher


class TestRetryActionLogging(DatabaseTestCase):
    def test_retry_log_line_has_no_arguments(self):
        task_id = str(uuid.uuid4())
        self.create_task_event_db(
            task_id=task_id,
            task_name="tasks.charge",
            event_type="task-failed",
            queue="default",
            args=["card-4242424242424242"],
            kwargs={"password": "s3cret-value"},
        )
        handler = RetryActionHandler(self.session, None, None)
        install_fake_dispatcher(self)

        with self.assertLogs("services.actions.retry_action", level="INFO") as logs:
            result = asyncio.run(handler.execute({"task_id": task_id}, {"max_retries": 3}))

        self.assertEqual(result.status, "success")
        output = "\n".join(logs.output)
        self.assertIn(task_id, output)
        self.assertNotIn("s3cret-value", output)
        self.assertNotIn("4242424242424242", output)
