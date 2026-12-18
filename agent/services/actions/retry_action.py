"""Task retry action handler."""

import logging
from datetime import datetime
from typing import Any

from models import ActionResult
from services.task_dispatcher import RerunSourceReader, get_task_dispatcher
from services.task_lineage import LineageKind, TaskLineage

from .base import ActionHandler

logger = logging.getLogger(__name__)


class RetryActionHandler(ActionHandler):
    """Handler for retrying tasks: sends the task again through the task dispatcher."""

    async def execute(self, context: dict[str, Any], params: dict[str, Any]) -> ActionResult:
        """Retry a task."""
        start_time = datetime.now()

        def failed(message: str, result: dict[str, Any] | None = None) -> ActionResult:
            return ActionResult(
                action_type="task.retry",
                status="failed",
                error_message=message,
                result=result,
                duration_ms=int((datetime.now() - start_time).total_seconds() * 1000),
            )

        try:
            is_valid, error = self.validate_params(params)
            if not is_valid:
                return failed(error)

            task_id = context.get("task_id")
            if not task_id:
                return failed("No task_id in context")

            dispatcher = get_task_dispatcher()
            if dispatcher is None or not dispatcher.available:
                return failed("Kanchi has no broker connection to send tasks with")

            source = RerunSourceReader(self.session).read(task_id)
            if source is None:
                return failed(f"Task not found: {task_id}")

            max_retries = params.get("max_retries", 10)
            current_retry_count = TaskLineage(self.session).retry_depth(task_id)
            if current_retry_count >= max_retries:
                return failed(
                    f"Max retry limit reached ({current_retry_count}/{max_retries}). "
                    f"Task {task_id} will not be retried to prevent infinite loops.",
                    {
                        "task_id": task_id,
                        "root_id": source.root_id,
                        "retry_count": current_retry_count,
                        "max_retries": max_retries,
                    },
                )

            if not source.inputs.reconstructable:
                # An automation cannot review inputs; a person can, through a rerun.
                paths = [
                    *(f"args{issue.path[1:]}" for issue in source.inputs.args.issues),
                    *(f"kwargs{issue.path[1:]}" for issue in source.inputs.kwargs.issues),
                ]
                return failed(
                    f"Kanchi cannot rebuild the arguments of task {task_id} "
                    f"({', '.join(paths)} truncated or unreadable). Rerun it from Kanchi "
                    "and supply them."
                )

            delay_seconds = params.get("delay_seconds", 0)
            args = source.inputs.args.value
            kwargs = source.inputs.kwargs.value
            sent = dispatcher.send(
                self.session,
                source,
                args=args,
                kwargs=kwargs,
                kind=LineageKind.RETRY,
                created_by="workflow",
                countdown=delay_seconds if delay_seconds > 0 else None,
            )
            self.session.commit()

            # Task arguments often carry secrets; they are never written to the log.
            logger.info(
                "Workflow action retried task %s -> %s (retry %d/%d)",
                task_id,
                sent.task_id,
                current_retry_count + 1,
                max_retries,
            )

            return ActionResult(
                action_type="task.retry",
                status="success",
                result={
                    "original_task_id": task_id,
                    "new_task_id": sent.task_id,
                    "task_name": sent.task_name,
                    "queue": sent.routing.queue,
                    "queue_source": sent.routing.source.value,
                    "delay_seconds": delay_seconds,
                    "retry_count": current_retry_count + 1,
                    "max_retries": max_retries,
                    "args": args,
                    "kwargs": kwargs,
                },
                duration_ms=int((datetime.now() - start_time).total_seconds() * 1000),
            )

        except Exception as e:
            logger.error(f"Task retry failed: {e}", exc_info=True)
            self.session.rollback()
            return failed(str(e))

    def validate_params(self, params: dict[str, Any]) -> tuple[bool, str]:
        """Validate retry action parameters."""
        if "delay_seconds" in params:
            if not isinstance(params["delay_seconds"], (int, float)):
                return False, "delay_seconds must be a number"
            if params["delay_seconds"] < 0:
                return False, "delay_seconds cannot be negative"

        if "max_retries" in params:
            if not isinstance(params["max_retries"], int):
                return False, "max_retries must be an integer"
            if params["max_retries"] < 1:
                return False, "max_retries must be at least 1"
            if params["max_retries"] > 100:
                return False, "max_retries cannot exceed 100 (safety limit)"

        return True, ""
