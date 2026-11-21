"""Retention policy cleanup service for operational database tables."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, inspect, not_, or_, select
from sqlalchemy.orm import Query, Session

from constants import EventType
from database import (
    TaskActionDB,
    TaskActionItemDB,
    TaskDailyStatsDB,
    TaskEventDB,
    TaskLatestDB,
    TaskProgressDB,
    TaskProgressLatestDB,
    TaskStepsDB,
    UserSessionDB,
    WorkerEventDB,
    WorkflowExecutionDB,
)
from models import DataRetentionConfig, RetentionCleanupResponse, RetentionCleanupResult
from services.app_config_service import AppConfigService

logger = logging.getLogger(__name__)
_cleanup_lock = threading.Lock()

# Rows deleted per transaction. Each chunk commits, so a large cleanup never holds the
# write lock (SQLite) or a huge transaction for long, and ingest keeps going in between.
DELETE_CHUNK_SIZE = 5000


@dataclass(frozen=True)
class RetentionTarget:
    key: str
    label: str
    retention_days: Callable[[DataRetentionConfig], int]
    apply: Callable[[Session, datetime, bool], int]


class RetentionService:
    """Calculate and execute retention cleanup against persisted data."""

    def __init__(self, session: Session):
        self.session = session
        self.config_service = AppConfigService(session)

    def get_policy(self) -> DataRetentionConfig:
        return self.config_service.get_data_retention_config()

    def cleanup(self, *, dry_run: bool = False) -> RetentionCleanupResponse:
        if not _cleanup_lock.acquire(blocking=False):
            raise RuntimeError("Retention cleanup is already running")

        try:
            policy = self.get_policy()
            now = datetime.now(UTC)
            results: list[RetentionCleanupResult] = []
            logger.info(
                "Retention cleanup started: dry_run=%s now=%s "
                "task_successful_days=%s task_unsuccessful_days=%s worker_events_days=%s "
                "workflow_executions_days=%s task_daily_stats_days=%s inactive_sessions_days=%s",
                dry_run,
                now.isoformat(),
                policy.task_successful_days,
                policy.task_unsuccessful_days,
                policy.worker_events_days,
                policy.workflow_executions_days,
                policy.task_daily_stats_days,
                policy.inactive_sessions_days,
            )

            for target in RETENTION_TARGETS:
                retention_days = target.retention_days(policy)
                cutoff = now - timedelta(days=retention_days)
                deleted = target.apply(self.session, cutoff, dry_run)
                logger.info(
                    "Retention cleanup target processed: key=%s label=%s dry_run=%s "
                    "retention_days=%s cutoff=%s rows=%s",
                    target.key,
                    target.label,
                    dry_run,
                    retention_days,
                    cutoff.isoformat(),
                    deleted,
                )
                results.append(
                    RetentionCleanupResult(
                        key=target.key,
                        label=target.label,
                        retention_days=retention_days,
                        deleted=deleted,
                    )
                )

            if dry_run:
                self.session.rollback()
            else:
                self.session.commit()

            response = RetentionCleanupResponse(
                dry_run=dry_run,
                total_deleted=sum(item.deleted for item in results),
                policy=policy,
                results=results,
            )
            logger.info(
                "Retention cleanup completed: dry_run=%s total_deleted=%s",
                response.dry_run,
                response.total_deleted,
            )
            return response
        finally:
            _cleanup_lock.release()


def _delete_in_chunks(session: Session, query: Query, dry_run: bool) -> int:
    """Count (dry run) or delete the rows ``query`` selects, committing every chunk.

    The primary keys of a chunk are read first and deleted by key, which works the same
    on SQLite, PostgreSQL and MySQL (MySQL rejects LIMIT inside an IN subquery).
    """
    if dry_run:
        return query.count()

    model = query.column_descriptions[0]["entity"]
    primary_key = inspect(model).primary_key[0]
    deleted = 0
    while True:
        ids = [row[0] for row in query.with_entities(primary_key).limit(DELETE_CHUNK_SIZE)]
        if not ids:
            break
        session.query(model).filter(primary_key.in_(ids)).delete(synchronize_session=False)
        session.commit()
        deleted += len(ids)
        if len(ids) < DELETE_CHUNK_SIZE:
            break
    return deleted


def _delete_by_datetime(model, column_name: str):
    def apply(session: Session, cutoff: datetime, dry_run: bool) -> int:
        query = session.query(model).filter(getattr(model, column_name) < cutoff)
        return _delete_in_chunks(session, query, dry_run)

    return apply


def _delete_daily_stats(session: Session, cutoff: datetime, dry_run: bool) -> int:
    query = session.query(TaskDailyStatsDB).filter(TaskDailyStatsDB.date < cutoff.date())
    return _delete_in_chunks(session, query, dry_run)


def _successful_task_filter(model):
    return and_(
        model.event_type == EventType.TASK_SUCCEEDED,
        model.is_orphan.is_(False),
    )


def _expired_task_family_cleanup(model, time_column: str, successful: bool):
    def apply(session: Session, cutoff: datetime, dry_run: bool) -> int:
        latest_query = session.query(TaskLatestDB.task_id).filter(TaskLatestDB.timestamp < cutoff)
        if successful:
            latest_query = latest_query.filter(_successful_task_filter(TaskLatestDB))
        else:
            latest_query = latest_query.filter(not_(_successful_task_filter(TaskLatestDB)))
        expired_task_ids = latest_query.subquery()

        query = session.query(model).filter(
            getattr(model, time_column) < cutoff,
            model.task_id.in_(select(expired_task_ids.c.task_id)),
        )
        return _delete_in_chunks(session, query, dry_run)

    return apply


def _expired_task_latest_cleanup(successful: bool):
    def apply(session: Session, cutoff: datetime, dry_run: bool) -> int:
        query = session.query(TaskLatestDB).filter(TaskLatestDB.timestamp < cutoff)
        if successful:
            query = query.filter(_successful_task_filter(TaskLatestDB))
        else:
            query = query.filter(not_(_successful_task_filter(TaskLatestDB)))
        return _delete_in_chunks(session, query, dry_run)

    return apply


def _orphaned_task_action_items_cleanup(session: Session, cutoff: datetime, dry_run: bool) -> int:
    live_task_ids = select(TaskLatestDB.task_id)
    query = session.query(TaskActionItemDB).filter(
        TaskActionItemDB.created_at < cutoff,
        TaskActionItemDB.original_task_id.notin_(live_task_ids),
        or_(
            TaskActionItemDB.rerun_task_id.is_(None),
            TaskActionItemDB.rerun_task_id.notin_(live_task_ids),
        ),
    )
    return _delete_in_chunks(session, query, dry_run)


def _empty_task_actions_cleanup(session: Session, cutoff: datetime, dry_run: bool) -> int:
    action_ids_with_items = select(TaskActionItemDB.action_id)
    query = session.query(TaskActionDB).filter(
        TaskActionDB.created_at < cutoff,
        TaskActionDB.id.notin_(action_ids_with_items),
    )
    return _delete_in_chunks(session, query, dry_run)


RETENTION_TARGETS: list[RetentionTarget] = [
    RetentionTarget(
        key="task_events_successful",
        label="Successful task events",
        retention_days=lambda policy: policy.task_successful_days,
        apply=_expired_task_family_cleanup(TaskEventDB, "timestamp", True),
    ),
    RetentionTarget(
        key="task_events_unsuccessful",
        label="Unsuccessful task events",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_expired_task_family_cleanup(TaskEventDB, "timestamp", False),
    ),
    RetentionTarget(
        key="task_progress_successful",
        label="Successful task progress events",
        retention_days=lambda policy: policy.task_successful_days,
        apply=_expired_task_family_cleanup(TaskProgressDB, "timestamp", True),
    ),
    RetentionTarget(
        key="task_progress_unsuccessful",
        label="Unsuccessful task progress events",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_expired_task_family_cleanup(TaskProgressDB, "timestamp", False),
    ),
    RetentionTarget(
        key="task_progress_latest_successful",
        label="Successful task progress snapshots",
        retention_days=lambda policy: policy.task_successful_days,
        apply=_expired_task_family_cleanup(TaskProgressLatestDB, "updated_at", True),
    ),
    RetentionTarget(
        key="task_progress_latest_unsuccessful",
        label="Unsuccessful task progress snapshots",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_expired_task_family_cleanup(TaskProgressLatestDB, "updated_at", False),
    ),
    RetentionTarget(
        key="task_steps_successful",
        label="Successful task step definitions",
        retention_days=lambda policy: policy.task_successful_days,
        apply=_expired_task_family_cleanup(TaskStepsDB, "defined_at", True),
    ),
    RetentionTarget(
        key="task_steps_unsuccessful",
        label="Unsuccessful task step definitions",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_expired_task_family_cleanup(TaskStepsDB, "defined_at", False),
    ),
    RetentionTarget(
        key="task_latest_successful",
        label="Successful task snapshots",
        retention_days=lambda policy: policy.task_successful_days,
        apply=_expired_task_latest_cleanup(True),
    ),
    RetentionTarget(
        key="task_latest_unsuccessful",
        label="Unsuccessful task snapshots",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_expired_task_latest_cleanup(False),
    ),
    RetentionTarget(
        key="task_action_items",
        label="Task action history items",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_orphaned_task_action_items_cleanup,
    ),
    RetentionTarget(
        key="task_actions",
        label="Task action history",
        retention_days=lambda policy: policy.task_unsuccessful_days,
        apply=_empty_task_actions_cleanup,
    ),
    RetentionTarget(
        key="worker_events",
        label="Worker events",
        retention_days=lambda policy: policy.worker_events_days,
        apply=_delete_by_datetime(WorkerEventDB, "timestamp"),
    ),
    RetentionTarget(
        key="workflow_executions",
        label="Workflow executions",
        retention_days=lambda policy: policy.workflow_executions_days,
        apply=_delete_by_datetime(WorkflowExecutionDB, "triggered_at"),
    ),
    RetentionTarget(
        key="task_daily_stats",
        label="Task daily stats",
        retention_days=lambda policy: policy.task_daily_stats_days,
        apply=_delete_daily_stats,
    ),
    RetentionTarget(
        key="inactive_sessions",
        label="Inactive sessions",
        retention_days=lambda policy: policy.inactive_sessions_days,
        apply=_delete_by_datetime(UserSessionDB, "last_active"),
    ),
]
