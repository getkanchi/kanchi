"""Workflow engine for evaluating and executing workflows."""

import asyncio
import logging
import threading
from typing import Any

from database import WorkflowDB
from models import TaskEvent, WorkerEvent, WorkflowDefinition
from services.workflow_catalog import EVENT_TRIGGER_MAP
from services.workflow_conditions import evaluate_conditions
from services.workflow_context import build_event_context, fill_from_earlier_events, task_url
from services.workflow_executor import WorkflowExecutor
from services.workflow_service import WorkflowService

logger = logging.getLogger(__name__)


class WorkflowEngine:
    """Engine for processing events and triggering workflows."""

    def __init__(self, db_manager, monitor_instance=None):
        self.db_manager = db_manager
        self.monitor_instance = monitor_instance
        # Trigger types with at least one enabled workflow; None until first loaded.
        self._enabled_triggers: frozenset[str] | None = None

    def refresh_triggers(self) -> None:
        """Reload the trigger types that have an enabled workflow.

        Call it after any workflow is created, changed, enabled, disabled or deleted.
        """
        with self.db_manager.get_session() as session:
            rows = (
                session.query(WorkflowDB.trigger_type)
                .filter(WorkflowDB.enabled.is_(True))
                .distinct()
                .all()
            )
        self._enabled_triggers = frozenset(row[0] for row in rows)
        logger.debug("Workflow triggers in use: %s", sorted(self._enabled_triggers))

    def has_workflows_for(self, trigger_type: str) -> bool:
        if self._enabled_triggers is None:
            try:
                self.refresh_triggers()
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Could not load workflow triggers: %s", exc)
                return True  # Fail open: evaluate rather than silently skip.
        return trigger_type in (self._enabled_triggers or frozenset())

    def process_event(self, event: TaskEvent | WorkerEvent):
        """
        Process an event and trigger matching workflows.

        This is called synchronously from EventHandler, but workflows
        are executed asynchronously to avoid blocking. It returns at once,
        without a thread or a database session, when no enabled workflow
        uses the event's trigger.
        """
        try:
            trigger_type = EVENT_TRIGGER_MAP.get(event.event_type, None)

            if not trigger_type or not self.has_workflows_for(trigger_type):
                return

            context = build_event_context(event, trigger_type)

            thread = threading.Thread(
                target=self._run_async_workflow_evaluation,
                args=(trigger_type, context, event),
                daemon=True,
            )
            thread.start()

        except Exception as e:
            logger.error(f"Error processing event for workflows: {e}", exc_info=True)

    def _run_async_workflow_evaluation(
        self, trigger_type: str, context: dict[str, Any], event: TaskEvent | WorkerEvent
    ):
        """Run async workflow evaluation in a new event loop."""
        try:
            asyncio.run(self._evaluate_and_execute_workflows(trigger_type, context, event))
        except Exception as e:
            logger.error(f"Error running workflow evaluation: {e}", exc_info=True)

    async def _evaluate_and_execute_workflows(
        self, trigger_type: str, context: dict[str, Any], event: TaskEvent | WorkerEvent
    ):
        """Evaluate and execute matching workflows (async)."""
        with self.db_manager.get_session() as session:
            workflow_service = WorkflowService(session)

            workflows = workflow_service.get_active_workflows_for_trigger(trigger_type)

            if not workflows:
                return
            if context.get("task_id"):
                fill_from_earlier_events(context, session)
                context["task_url"] = task_url(context["task_id"])

            logger.debug(f"Found {len(workflows)} workflows for trigger {trigger_type}")

            for workflow in workflows:
                try:
                    can_execute, reason = workflow_service.can_execute_workflow(workflow.id)

                    if not can_execute:
                        logger.debug(f"Skipping workflow {workflow.name}: {reason}")
                        continue

                    if not self._evaluate_conditions(workflow, context):
                        logger.debug(f"Workflow conditions not met: {workflow.name}")
                        continue

                    logger.info(f"Executing workflow: {workflow.name} (trigger={trigger_type})")

                    cb_state = workflow_service.is_circuit_breaker_open(workflow, context)

                    if cb_state.is_open:
                        logger.warning(
                            f"Circuit breaker skipped workflow {workflow.name}: {cb_state.reason}"
                        )
                        workflow_service.record_circuit_breaker_skip(
                            workflow=workflow,
                            trigger_type=trigger_type,
                            trigger_event=context,
                            workflow_snapshot=workflow.dict(),
                            circuit_breaker_key=cb_state.key,
                            reason=cb_state.reason,
                        )
                        continue

                    executor = WorkflowExecutor(
                        session=session,
                        db_manager=self.db_manager,
                        monitor_instance=self.monitor_instance,
                    )

                    await executor.execute_workflow(
                        workflow, context, event, circuit_breaker_key=cb_state.key
                    )

                except Exception as e:
                    logger.error(f"Error evaluating workflow {workflow.name}: {e}", exc_info=True)

    @staticmethod
    def evaluate_conditions(workflow: WorkflowDefinition, context: dict[str, Any]) -> bool:
        return evaluate_conditions(workflow.conditions, context)

    _evaluate_conditions = evaluate_conditions
