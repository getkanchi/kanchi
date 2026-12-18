"""Turns Celery events into rows, broadcasts and workflow runs.

``process_batch`` is the one way in: the ingest pipeline's writer thread calls it with a
batch from the queue, and the ``handle_*`` methods call it with a batch of one (tests and
callers without a pipeline). A batch is written in one transaction; only after the commit
are its events, in arrival order, recorded in the metrics, broadcast to WebSocket clients
and handed to the workflow engine.
"""

import logging
import threading
import time
from datetime import UTC, datetime

from connection_manager import ConnectionManager
from constants import EventType
from database import DatabaseManager
from ingest_pipeline import CONTROL_ITEMS, OrphanCheck, WorkerLost
from metrics import ingest_metrics, metrics_collector
from models import TaskEvent, TaskProgressEvent, TaskStepsEvent, WorkerEvent
from services import OrphanDetectionService, WorkerService
from services.ingest_service import Envelope, IngestMemory, IngestService
from services.task_registry_service import TaskRegistryService

logger = logging.getLogger(__name__)

# Seconds between a worker-offline event and marking that worker's tasks as orphaned.
ORPHAN_GRACE_SECONDS = 2

_TRANSITIONS = (EventType.WORKER_ONLINE.value, EventType.WORKER_OFFLINE.value)


class EventHandler:
    def __init__(
        self,
        db_manager: DatabaseManager,
        connection_manager: ConnectionManager,
        workflow_engine=None,
    ):
        self.db_manager = db_manager
        self.connection_manager = connection_manager
        self.workflow_engine = workflow_engine
        self.orphan_grace_seconds = ORPHAN_GRACE_SECONDS
        self.memory = IngestMemory()
        # Set when events flow through an IngestPipeline: work found on other threads
        # (orphan marking, a worker lost) then queues behind the events already received.
        self.pipeline = None

    # ------------------------------------------------------------------ batches

    def process_batch(self, items: list) -> int:
        """Write a batch in one transaction, then dispatch it. Returns events written.

        Raises when the transaction fails; nothing has then been dispatched, so the
        caller may retry the same batch. A control item (orphan check, worker lost) is
        expected alone in its batch.
        """
        envelopes = [item if isinstance(item, Envelope) else Envelope(item) for item in items]
        if len(envelopes) == 1 and isinstance(envelopes[0].item, CONTROL_ITEMS):
            self._run_control(envelopes[0].item)
            return 0

        tasks, progress, steps, transitions = [], [], [], []
        for envelope in envelopes:
            item = envelope.item
            if isinstance(item, TaskEvent):
                tasks.append(envelope)
            elif isinstance(item, TaskProgressEvent):
                progress.append(item)
            elif isinstance(item, TaskStepsEvent):
                steps.append(item)
            elif isinstance(item, WorkerEvent):
                if item.event_type in _TRANSITIONS:
                    transitions.append(item)
            else:
                raise TypeError(f"Cannot ingest {type(item).__name__}")

        duplicates: set[int] = set()
        if tasks or progress or steps or transitions:
            with self.db_manager.get_session() as session:
                result = IngestService(session, self.memory).write(
                    tasks, progress, steps, transitions
                )
                session.commit()
            self.memory.remember(e.key for e in result.task_envelopes if e.key is not None)
            TaskRegistryService.remember(result.new_task_names)
            self.memory.touched(result.touched_task_names, time.monotonic())
            duplicates = {id(envelope) for envelope in result.duplicates}
            if duplicates:
                ingest_metrics.duplicate_events_total.inc(len(duplicates))
                logger.debug("Dropped %d duplicate task events", len(duplicates))

        written = 0
        for envelope in envelopes:
            if id(envelope) in duplicates:
                continue
            written += 1
            self._dispatch(envelope.item)
        return written

    def _dispatch(self, item) -> None:
        """Everything that must wait for the commit; never raises."""
        try:
            if isinstance(item, TaskEvent):
                self._safely(metrics_collector.record_task_event, item)
                self._safely(self.connection_manager.queue_broadcast, item)
            elif isinstance(item, (TaskProgressEvent, TaskStepsEvent)):
                self._safely(self.connection_manager.queue_progress_broadcast, item)
            elif isinstance(item, WorkerEvent):
                self._safely(metrics_collector.record_worker_event, item)
                if item.event_type == EventType.WORKER_OFFLINE.value:
                    logger.info(
                        f"Worker {item.hostname} went offline, marking tasks as orphaned "
                        f"in {self.orphan_grace_seconds}s"
                    )
                    self.schedule_orphan_marking(item.hostname, item.timestamp)
                self._safely(self.connection_manager.queue_worker_broadcast, item)
            if self.workflow_engine:
                self._safely(self.workflow_engine.process_event, item)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Error dispatching %s: %s", type(item).__name__, exc, exc_info=True)

    @staticmethod
    def _safely(function, item) -> None:
        try:
            function(item)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "%s failed for %s: %s",
                getattr(function, "__qualname__", function),
                type(item).__name__,
                exc,
                exc_info=True,
            )

    def _run_control(self, item) -> None:
        if isinstance(item, OrphanCheck):
            self.mark_worker_tasks_orphaned(item.hostname, item.orphaned_at)
        elif isinstance(item, WorkerLost):
            self._worker_lost(item.hostname, item.detected_at)

    # ------------------------------------------------------------------ one at a time

    def _handle_now(self, item, label: str) -> None:
        try:
            self.process_batch([item])
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(f"Error handling {label}: {exc}", exc_info=True)

    def handle_task_event(self, task_event: TaskEvent):
        self._handle_now(task_event, f"task event {task_event.task_id}")

    def handle_progress_event(self, progress_event):
        self._handle_now(progress_event, f"progress event {progress_event.task_id}")

    def handle_steps_event(self, steps_event):
        self._handle_now(steps_event, f"steps event {steps_event.task_id}")

    def handle_worker_event(self, worker_event: WorkerEvent):
        self._handle_now(worker_event, f"worker event {worker_event.hostname}")

    # ------------------------------------------------------------------ workers

    def handle_worker_lost(self, hostname: str, detected_at: datetime) -> None:
        """A worker stopped sending heartbeats: treat it like a worker-offline event.

        Called by the health monitor on its own thread. With a pipeline, the work queues
        behind the events already received, so a task that finished just before is not
        marked orphaned.
        """
        if self.pipeline is not None:
            self.pipeline.submit_control(WorkerLost(hostname, detected_at))
            return
        self._worker_lost(hostname, detected_at)

    def _worker_lost(self, hostname: str, detected_at: datetime) -> None:
        """Clients see the worker go offline, worker.heartbeat (Heartbeat Missed) and
        worker.offline workflows run, and the worker's unfinished tasks are marked
        orphaned at once: the worker has been silent for the whole timeout, so no grace
        period is needed.
        """
        offline_event = WorkerEvent(
            hostname=hostname,
            event_type=EventType.WORKER_OFFLINE.value,
            timestamp=detected_at,
        )
        try:
            metrics_collector.record_worker_event(offline_event)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to record metrics for lost worker %s: %s", hostname, exc)

        self._save_worker_transition(offline_event)
        self.connection_manager.queue_worker_broadcast(offline_event)

        if self.workflow_engine:
            self.workflow_engine.process_event(
                WorkerEvent(
                    hostname=hostname,
                    event_type=EventType.WORKER_HEARTBEAT_MISSED.value,
                    timestamp=detected_at,
                )
            )
            self.workflow_engine.process_event(offline_event)

        self.mark_worker_tasks_orphaned(hostname, detected_at)

    def _save_worker_transition(self, worker_event: WorkerEvent) -> None:
        """Store a worker going online or offline (heartbeats are not stored)."""
        try:
            with self.db_manager.get_session() as session:
                WorkerService(session).save_worker_event(worker_event)
                session.commit()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to store %s for worker %s: %s",
                worker_event.event_type,
                worker_event.hostname,
                exc,
            )

    def schedule_orphan_marking(self, hostname: str, orphaned_at: datetime) -> None:
        """Mark the worker's unfinished tasks as orphaned after the grace period.

        The grace period lets task events the worker sent just before going offline
        arrive first. With a pipeline, the marking then queues behind everything
        received meanwhile, so it judges tasks by events that are already written.
        """
        timer = threading.Timer(
            self.orphan_grace_seconds,
            self._orphan_check_due,
            args=(hostname, orphaned_at),
        )
        timer.daemon = True
        timer.start()

    def _orphan_check_due(self, hostname: str, orphaned_at: datetime) -> None:
        if self.pipeline is not None:
            self.pipeline.submit_control(OrphanCheck(hostname, orphaned_at))
            return
        self.mark_worker_tasks_orphaned(hostname, orphaned_at)

    def mark_worker_tasks_orphaned(self, hostname: str, orphaned_at: datetime) -> list:
        """Mark, broadcast and dispatch to workflows the worker's unfinished tasks."""
        orphaned_at = orphaned_at if orphaned_at.tzinfo else orphaned_at.replace(tzinfo=UTC)
        try:
            with self.db_manager.get_session() as session:
                orphan_service = OrphanDetectionService(session)
                orphaned_tasks = orphan_service.find_and_mark_orphaned_tasks(
                    hostname=hostname,
                    orphaned_at=orphaned_at,
                    grace_period_seconds=self.orphan_grace_seconds,
                )

                if orphaned_tasks:
                    orphan_service.broadcast_orphan_events(
                        orphaned_tasks, orphaned_at, self.connection_manager, self.workflow_engine
                    )
                return orphaned_tasks

        except Exception as e:
            logger.error(
                f"Error marking tasks as orphaned for worker {hostname}: {e}", exc_info=True
            )
            return []
