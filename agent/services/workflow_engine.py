"""Workflow engine: matches events to workflows and runs them on one background worker.

Execution model
    ``process_event`` runs on the thread that ingests events. It looks the trigger up in an
    in-memory set of triggers that have an enabled workflow, builds the event context and
    puts it on a bounded queue; it never blocks and never touches the database (except to
    load the trigger set once if it was never loaded). When the queue is full the event is
    dropped for workflow purposes, counted, and logged at most once a minute.

    One worker thread with its own asyncio event loop takes events off the queue one at a
    time. For each enabled workflow of the trigger it evaluates the conditions, applies
    the guards (cooldown, hourly limit, circuit breaker) and runs the actions. Because a
    single worker does all of this in order, a guard check and the execution it allows
    cannot interleave with another execution: there are no check-then-act races. Every
    action has a timeout (60 s), so one slow receiver delays others by at most that.

    The worker also reloads the trigger set every minute (workflows written by the seed
    script or another process are picked up) and marks executions left ``running`` by a
    crashed process as failed.

Lifecycle
    ``start()`` starts the worker; ``process_event`` also starts it on first use. ``stop()``
    stops accepting events, lets the running event finish for up to ``timeout`` seconds,
    then cancels it, drops the events still queued, and marks executions that did not
    finish as failed ("Interrupted").
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from database import WorkflowDB
from models import TaskEvent, WorkerEvent, WorkflowDefinition, WorkflowExecutionRecord
from services.action_executor import ACTION_TIMEOUT_SECONDS
from services.workflow_catalog import EVENT_TRIGGER_MAP
from services.workflow_conditions import evaluate_conditions
from services.workflow_context import build_event_context, fill_from_earlier_events, task_url
from services.workflow_executor import WorkflowExecutor
from services.workflow_service import WorkflowService

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_SIZE = 1000
DEFAULT_REFRESH_SECONDS = 60.0
DROP_LOG_INTERVAL_SECONDS = 60.0
# An execution cannot legitimately run this long (every action has a timeout).
STALE_RUNNING_AFTER = timedelta(minutes=15)


@dataclass(frozen=True)
class _Job:
    trigger_type: str
    context: dict[str, Any]
    enqueued_at: float


class WorkflowEngine:
    """Engine for processing events and triggering workflows."""

    def __init__(
        self,
        db_manager,
        monitor_instance=None,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        refresh_seconds: float = DEFAULT_REFRESH_SECONDS,
        action_timeout: float = ACTION_TIMEOUT_SECONDS,
        poll_seconds: float = 0.5,
    ):
        self.db_manager = db_manager
        self.monitor_instance = monitor_instance
        # Called with every run recorded or changed (app.py sets the WebSocket broadcast).
        self.on_run: Callable[[WorkflowExecutionRecord], None] | None = None
        # Trigger types with at least one enabled workflow; None until first loaded.
        self._enabled_triggers: frozenset[str] | None = None

        self._queue: queue.Queue[_Job] = queue.Queue(maxsize=queue_size)
        self._refresh_seconds = refresh_seconds
        self._action_timeout = action_timeout
        self._poll_seconds = poll_seconds

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._current: asyncio.Task | None = None
        self._stop_requested = threading.Event()
        self._accepting = True
        self._inflight: set[int] = set()

        self._dropped_total = 0
        self._dropped_since_log = 0
        self._last_drop_log = 0.0
        self._processed = 0

    # ==================== Trigger set ====================

    def refresh_triggers(self) -> None:
        """Reload the trigger types that have an enabled workflow.

        The workflow API calls it after any change; the worker calls it every minute.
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

    # ==================== Intake ====================

    def process_event(self, event: TaskEvent | WorkerEvent) -> None:
        """Queue an event for workflow evaluation; return at once.

        Called on the ingest thread after the event is stored. It does nothing when no
        enabled workflow uses the event's trigger, and drops the event (counted, logged at
        a limited rate) when the queue is full or the engine is stopping.
        """
        try:
            trigger_type = EVENT_TRIGGER_MAP.get(event.event_type)
            if not trigger_type or not self.has_workflows_for(trigger_type):
                return
            if not self._accepting:
                self._count_drop("the workflow engine is stopping")
                return

            # Copy what the worker needs now: the event object is shared with other
            # consumers and must not be read later from another thread.
            job = _Job(trigger_type, build_event_context(event, trigger_type), time.monotonic())
            try:
                self._queue.put_nowait(job)
            except queue.Full:
                self._count_drop(f"the queue is full ({self._queue.maxsize} events)")
                return
            self._ensure_started()
        except Exception as e:  # pylint: disable=broad-except
            logger.error(f"Error processing event for workflows: {e}", exc_info=True)

    def _count_drop(self, why: str) -> None:
        with self._lock:
            self._dropped_total += 1
            self._dropped_since_log += 1
            now = time.monotonic()
            if self._last_drop_log and now - self._last_drop_log < DROP_LOG_INTERVAL_SECONDS:
                return
            count, self._dropped_since_log = self._dropped_since_log, 0
            self._last_drop_log = now
            total = self._dropped_total
        logger.warning(
            "Workflow engine dropped %d event(s) because %s (%d dropped since start); "
            "workflows did not see them",
            count,
            why,
            total,
        )

    def stats(self) -> dict[str, Any]:
        """Queue depth and counters, for diagnostics."""
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "accepting": self._accepting,
            "queued": self._queue.qsize(),
            "capacity": self._queue.maxsize,
            "processed": self._processed,
            "dropped": self._dropped_total,
            "in_flight_executions": len(self._inflight),
        }

    # ==================== Lifecycle ====================

    def start(self) -> None:
        """Start the worker thread (idempotent)."""
        with self._lock:
            if self._thread is not None or self._stop_requested.is_set():
                return
            self._thread = threading.Thread(
                target=self._run_worker, name="workflow-engine", daemon=True
            )
            self._thread.start()

    def _ensure_started(self) -> None:
        if self._thread is None:
            self.start()

    def stop(self, timeout: float = 5.0, cancel_timeout: float = 2.0) -> None:
        """Stop accepting events, finish or cancel the running one, mark leftovers.

        The event being processed gets ``timeout`` seconds to finish; then it is cancelled
        and gets ``cancel_timeout`` more. Queued events that never started are dropped.
        Executions still running afterwards are marked failed ("Interrupted").
        """
        with self._lock:
            self._accepting = False
            self._stop_requested.set()
            thread = self._thread

        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                loop, task = self._loop, self._current
                if loop is not None and task is not None:
                    logger.warning("Cancelling a workflow execution still running at shutdown")
                    try:
                        loop.call_soon_threadsafe(task.cancel)
                    except RuntimeError:  # loop already closed
                        pass
                thread.join(cancel_timeout)
            if thread.is_alive():
                logger.error("Workflow worker did not stop within %.1f s", timeout + cancel_timeout)

        dropped = 0
        while True:
            try:
                self._queue.get_nowait()
                dropped += 1
            except queue.Empty:
                break
        if dropped:
            self._dropped_total += dropped
            logger.warning("Workflow engine stopped with %d queued event(s) not processed", dropped)

        self._mark_inflight_interrupted()

    def _mark_inflight_interrupted(self) -> None:
        ids = list(self._inflight.copy())
        if not ids:
            return
        try:
            with self.db_manager.get_session() as session:
                changed = WorkflowService(session, on_run=self.on_run).mark_executions_interrupted(
                    ids
                )
            self._inflight.difference_update(ids)
            if changed:
                logger.warning("Marked %d unfinished workflow execution(s) as interrupted", changed)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Could not mark unfinished workflow executions: %s", exc)

    # ==================== Worker ====================

    def _run_worker(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        next_maintenance = 0.0
        try:
            while not self._stop_requested.is_set():
                if time.monotonic() >= next_maintenance:
                    self._maintenance()
                    next_maintenance = time.monotonic() + self._refresh_seconds
                try:
                    job = self._queue.get(timeout=self._poll_seconds)
                except queue.Empty:
                    continue
                self._current = loop.create_task(self._process_job(job))
                try:
                    loop.run_until_complete(self._current)
                except asyncio.CancelledError:
                    logger.warning("Workflow evaluation cancelled (%s)", job.trigger_type)
                except Exception as exc:  # pylint: disable=broad-except
                    logger.error("Workflow evaluation failed: %s", exc, exc_info=True)
                finally:
                    self._current = None
                    self._processed += 1
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                self._loop = None
                loop.close()

    def _maintenance(self) -> None:
        """Reload the trigger set and sweep executions a crashed process left running."""
        try:
            self.refresh_triggers()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Could not refresh workflow triggers: %s", exc)
        try:
            with self.db_manager.get_session() as session:
                swept = WorkflowService(session, on_run=self.on_run).mark_executions_interrupted(
                    started_before=datetime.now(UTC) - STALE_RUNNING_AFTER
                )
            if swept:
                logger.warning("Marked %d stale running workflow execution(s) as failed", swept)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Could not sweep stale workflow executions: %s", exc)

    async def _process_job(self, job: _Job) -> None:
        context = job.context
        with self.db_manager.get_session() as session:
            workflow_service = WorkflowService(session, on_run=self.on_run)
            workflows = workflow_service.get_active_workflows_for_trigger(job.trigger_type)
            if not workflows:
                return
            if context.get("task_id"):
                fill_from_earlier_events(context, session)
                context["task_url"] = task_url(context["task_id"])

            logger.debug(f"Found {len(workflows)} workflows for trigger {job.trigger_type}")

            for workflow in workflows:
                try:
                    await self._run_workflow(session, workflow_service, workflow, context)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # pylint: disable=broad-except
                    session.rollback()
                    logger.error(f"Error evaluating workflow {workflow.name}: {e}", exc_info=True)

    async def _run_workflow(
        self,
        session,
        workflow_service: WorkflowService,
        workflow: WorkflowDefinition,
        context: dict[str, Any],
    ) -> None:
        if not evaluate_conditions(workflow.conditions, context):
            logger.debug(f"Workflow conditions not met: {workflow.name}")
            return

        decision = workflow_service.check_guards(workflow, context)
        if not decision.allowed:
            if decision.record_skip:
                logger.warning(
                    f"Circuit breaker skipped workflow {workflow.name}: {decision.reason}"
                )
                workflow_service.record_circuit_breaker_skip(
                    workflow=workflow,
                    trigger_type=workflow.trigger.type,
                    trigger_event=context,
                    workflow_snapshot=workflow.dict(),
                    circuit_breaker_key=decision.circuit_breaker_key,
                    reason=decision.reason or "Circuit breaker open",
                )
            else:
                logger.debug(f"Skipping workflow {workflow.name}: {decision.reason}")
            return

        logger.info(f"Executing workflow: {workflow.name} (trigger={workflow.trigger.type})")
        executor = WorkflowExecutor(
            session=session,
            db_manager=self.db_manager,
            monitor_instance=self.monitor_instance,
            inflight=self._inflight,
            action_timeout=self._action_timeout,
            on_run=self.on_run,
        )
        await executor.execute_workflow(
            workflow, context, circuit_breaker_key=decision.circuit_breaker_key
        )

    # ==================== Helpers kept for callers ====================

    @staticmethod
    def evaluate_conditions(workflow: WorkflowDefinition, context: dict[str, Any]) -> bool:
        return evaluate_conditions(workflow.conditions, context)

    _evaluate_conditions = evaluate_conditions
