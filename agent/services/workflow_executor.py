"""Workflow executor for running workflow actions."""

import asyncio
import logging
import traceback
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from models import WorkflowDefinition, WorkflowExecutionRecord
from services.action_executor import ACTION_TIMEOUT_SECONDS, ActionExecutor
from services.workflow_service import INTERRUPTED_MESSAGE, WorkflowService

logger = logging.getLogger(__name__)


class WorkflowExecutor:
    """Executes workflow actions and manages execution lifecycle."""

    def __init__(
        self,
        session: Session,
        db_manager,
        monitor_instance=None,
        *,
        inflight: set[int] | None = None,
        action_timeout: float = ACTION_TIMEOUT_SECONDS,
        on_run: Callable[[WorkflowExecutionRecord], None] | None = None,
    ):
        self.session = session
        self.db_manager = db_manager
        self.monitor_instance = monitor_instance
        # The engine's set of execution ids that are running, so shutdown can mark the
        # ones it had to cancel.
        self.inflight = inflight if inflight is not None else set()
        self.action_timeout = action_timeout
        self.on_run = on_run

    async def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        context: dict[str, Any],
        event: Any = None,
        circuit_breaker_key: str | None = None,
    ) -> int:
        """Record an execution, run the workflow's actions in order, record the outcome.

        Returns the execution id. An action that fails stops the workflow unless it has
        ``continue_on_failure``. If the run is cancelled (shutdown), the execution is
        marked failed as interrupted and the cancellation propagates.
        """
        workflow_service = WorkflowService(self.session, on_run=self.on_run)

        if circuit_breaker_key is None:
            circuit_breaker_key, _ = workflow_service.resolve_circuit_breaker_key(workflow, context)

        execution_id = workflow_service.record_workflow_execution_start(
            workflow_id=workflow.id,
            trigger_type=workflow.trigger.type,
            trigger_event=context,
            workflow_snapshot=workflow.dict(),
            circuit_breaker_key=circuit_breaker_key,
        )
        self.inflight.add(execution_id)

        logger.info(f"Started workflow execution: {workflow.name} (execution_id={execution_id})")

        action_context = {**context, "workflow_id": workflow.id, "workflow_name": workflow.name}
        action_results: list[dict[str, Any]] = []
        overall_status = "completed"
        error_message = None
        stack_trace = None

        try:
            action_executor = ActionExecutor(
                session=self.session,
                db_manager=self.db_manager,
                monitor_instance=self.monitor_instance,
                timeout=self.action_timeout,
            )

            for idx, action_config in enumerate(workflow.actions):
                logger.info(
                    f"Executing action {idx + 1}/{len(workflow.actions)}: "
                    f"{action_config.type} (workflow={workflow.name})"
                )

                result = await action_executor.execute(
                    action_type=action_config.type,
                    context=action_context,
                    params=action_config.params,
                )

                action_results.append(
                    {
                        "action_type": result.action_type,
                        "status": result.status,
                        "result": result.result,
                        "error_message": result.error_message,
                        "duration_ms": result.duration_ms,
                    }
                )

                if result.status == "failed":
                    logger.warning(
                        f"Action failed: {action_config.type} - {result.error_message} "
                        f"(workflow={workflow.name})"
                    )
                    # The execution failed if any action failed; continue_on_failure only
                    # decides whether the remaining actions still run.
                    overall_status = "failed"
                    error_message = error_message or (
                        f"Action {action_config.type} failed: {result.error_message}"
                    )

                    if not action_config.continue_on_failure:
                        logger.info("Stopping workflow execution due to action failure")
                        break

            workflow_service.update_workflow_stats(
                workflow_id=workflow.id, success=(overall_status == "completed")
            )

            logger.info(
                f"Completed workflow execution: {workflow.name} "
                f"(status={overall_status}, actions={len(action_results)})"
            )

        except asyncio.CancelledError:
            overall_status = "failed"
            error_message = INTERRUPTED_MESSAGE
            raise

        except Exception as e:
            overall_status = "failed"
            error_message = str(e)
            stack_trace = traceback.format_exc()
            logger.error(f"Workflow execution error: {workflow.name} - {e}", exc_info=True)

        finally:
            try:
                workflow_service.update_workflow_execution(
                    execution_id=execution_id,
                    status=overall_status,
                    actions_executed=action_results,
                    error_message=error_message,
                    stack_trace=stack_trace,
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Could not record the end of execution %s: %s", execution_id, exc)
                self.session.rollback()
            else:
                self.inflight.discard(execution_id)

        return execution_id
