import logging
import threading
from datetime import UTC, datetime

from connection_manager import ConnectionManager
from constants import EventType
from database import DatabaseManager
from metrics import metrics_collector
from models import TaskEvent, WorkerEvent
from services import (
    DailyStatsService,
    OrphanDetectionService,
    ProgressService,
    TaskRegistryService,
    TaskService,
    WorkerService,
)

logger = logging.getLogger(__name__)

# Seconds between a worker-offline event and marking that worker's tasks as orphaned.
ORPHAN_GRACE_SECONDS = 2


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

    def handle_task_event(self, task_event: TaskEvent):
        try:
            with self.db_manager.get_session() as session:
                task_service = TaskService(session)
                try:
                    # Before metrics, the registry and daily stats use the name.
                    task_service.recover_task_name(task_event)
                except Exception as exc:  # pylint: disable=broad-except
                    logger.error("Failed to recover name of task %s: %s", task_event.task_id, exc)

                try:
                    metrics_collector.record_task_event(task_event)
                except Exception as exc:  # pylint: disable=broad-except
                    logger.error(
                        "Failed to record metrics for task event %s: %s",
                        task_event.task_id,
                        exc,
                    )

                registry_service = TaskRegistryService(session)
                registry_service.ensure_task_registered(task_event.task_name)

                daily_stats_service = DailyStatsService(session)

                task_service._enrich_task_with_retry_info(task_event)
                task_service.save_task_event(task_event)
                daily_stats_service.update_daily_stats(task_event)

            self.connection_manager.queue_broadcast(task_event)

            if self.workflow_engine:
                self.workflow_engine.process_event(task_event)

        except Exception as e:
            logger.error(f"Error handling task event {task_event.task_id}: {e}", exc_info=True)

    def handle_progress_event(self, progress_event):
        try:
            with self.db_manager.get_session() as session:
                progress_service = ProgressService(session)
                progress_service.save_progress_event(progress_event)

            self.connection_manager.queue_progress_broadcast(progress_event)

            if self.workflow_engine:
                self.workflow_engine.process_event(progress_event)
        except Exception as exc:
            logger.error(
                f"Error handling progress event {progress_event.task_id}: {exc}", exc_info=True
            )

    def handle_steps_event(self, steps_event):
        try:
            with self.db_manager.get_session() as session:
                progress_service = ProgressService(session)
                progress_service.save_steps_event(steps_event)

            self.connection_manager.queue_progress_broadcast(steps_event)

            if self.workflow_engine:
                self.workflow_engine.process_event(steps_event)
        except Exception as exc:
            logger.error(f"Error handling steps event {steps_event.task_id}: {exc}", exc_info=True)

    def handle_worker_event(self, worker_event: WorkerEvent):
        try:
            try:
                metrics_collector.record_worker_event(worker_event)
            except Exception as exc:  # pylint: disable=broad-except
                logger.error(
                    "Failed to record metrics for worker event %s: %s",
                    worker_event.hostname,
                    exc,
                )

            if worker_event.event_type in (
                EventType.WORKER_ONLINE.value,
                EventType.WORKER_OFFLINE.value,
            ):
                self._save_worker_transition(worker_event)

            if worker_event.event_type == EventType.WORKER_OFFLINE.value:
                logger.info(
                    f"Worker {worker_event.hostname} went offline, marking tasks as orphaned "
                    f"in {self.orphan_grace_seconds}s"
                )
                self.schedule_orphan_marking(worker_event.hostname, datetime.now(UTC))

            self.connection_manager.queue_worker_broadcast(worker_event)

            if self.workflow_engine:
                self.workflow_engine.process_event(worker_event)

        except Exception as e:
            logger.error(f"Error handling worker event {worker_event.hostname}: {e}", exc_info=True)

    def handle_worker_lost(self, hostname: str, detected_at: datetime) -> None:
        """A worker stopped sending heartbeats: treat it like a worker-offline event.

        Called by the health monitor on its own thread. Clients see the worker go
        offline, worker.heartbeat (Heartbeat Missed) and worker.offline workflows run,
        and the worker's unfinished tasks are marked orphaned at once: the worker has
        been silent for the whole timeout, so no grace period is needed.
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
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to store %s for worker %s: %s",
                worker_event.event_type,
                worker_event.hostname,
                exc,
            )

    def schedule_orphan_marking(self, hostname: str, orphaned_at: datetime) -> None:
        """Mark the worker's unfinished tasks as orphaned after the grace period.

        Runs on a timer thread: this is called on the thread that consumes every broker
        event, which must not sleep. The grace period lets task events the worker sent
        just before going offline arrive first.
        """
        timer = threading.Timer(
            self.orphan_grace_seconds,
            self.mark_worker_tasks_orphaned,
            args=(hostname, orphaned_at),
        )
        timer.daemon = True
        timer.start()

    def mark_worker_tasks_orphaned(self, hostname: str, orphaned_at: datetime) -> list:
        """Mark, broadcast and dispatch to workflows the worker's unfinished tasks."""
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
