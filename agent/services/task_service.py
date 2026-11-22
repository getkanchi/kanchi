"""Service layer for task-related operations."""

import ast
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    String,
    and_,
    asc,
    case,
    desc,
    func,
    not_,
    or_,
    select,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from constants import ACTIVE_EVENT_TYPES, STATE_TO_EVENT_MAP, EventType, TaskState
from database import (
    RetryRelationshipDB,
    TaskActionItemDB,
    TaskEventDB,
    TaskLatestDB,
    TaskRerunRelationshipDB,
    TaskResolutionDB,
)
from models import TaskEvent
from services.utils import EnvironmentFilter, GenericFilter, parse_filter_string
from utils.payload_sanitizer import find_placeholder_paths

logger = logging.getLogger(__name__)


# Names a task event carries when Kanchi does not know the task's real name.
PLACEHOLDER_TASK_NAMES = ("", "unknown")


def is_placeholder_task_name(name: str | None) -> bool:
    return not name or name in PLACEHOLDER_TASK_NAMES


# Columns the task list may be sorted by. sort_by comes from the query string; anything
# else is rejected instead of being looked up on the model.
SORTABLE_TASK_COLUMNS = frozenset(
    {
        "task_id",
        "task_name",
        "event_type",
        "timestamp",
        "hostname",
        "worker_name",
        "queue",
        "routing_key",
        "exchange",
        "root_id",
        "parent_id",
        "runtime",
        "retries",
        "retry_count",
        "is_orphan",
        "orphaned_at",
    }
)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class TaskService:
    """Service for managing task events and statistics."""

    def __init__(self, session: Session, active_env=None):
        self.session = session
        self.active_env = active_env

    def save_task_event(self, task_event: TaskEvent) -> TaskEventDB:
        """
        Save a task event to the database.

        Args:
            task_event: Task event to save

        Returns:
            Saved database model

        Raises:
            Exception: If database operation fails
        """
        try:
            self.recover_task_name(task_event)
            routing_key, queue = self._inherit_queue_info(task_event)
            args, kwargs = self._parse_task_arguments(task_event)
            self._log_payload_truncation(task_event, args, kwargs, task_event.result)

            # Ensure the in-memory event (used for WebSocket broadcast) carries the
            # inherited data so downstream consumers don't lose it.
            task_event.routing_key = routing_key
            task_event.queue = queue
            task_event.args = args
            task_event.kwargs = kwargs

            task_event_db = self._create_task_event_db(task_event, routing_key, queue, args, kwargs)

            self.session.add(task_event_db)
            self.session.flush()  # Ensure task_event_db.id is available for snapshot upsert
            self._upsert_task_latest(task_event_db)
            self.session.commit()
            return task_event_db

        except Exception as e:
            self.session.rollback()
            logger.error(f"Failed to save task event {task_event.task_id[:8]}: {e}")
            raise

    def recover_task_name(self, task_event: TaskEvent) -> None:
        """
        Give a nameless event the name already stored for its task.

        Only task-sent and task-received carry the name. For later events the monitor
        looks it up in Celery's in-memory State, which keeps only recent tasks and is
        rebuilt on every reconnect, so a long task or one spanning a reconnect arrives
        as "unknown". Without this, that event renamed the stored task to "unknown".
        """
        if not is_placeholder_task_name(task_event.task_name) or not task_event.task_id:
            return

        name = (
            self.session.query(TaskLatestDB.task_name)
            .filter(TaskLatestDB.task_id == task_event.task_id)
            .scalar()
        )
        if is_placeholder_task_name(name):
            name = (
                self.session.query(TaskEventDB.task_name)
                .filter(
                    TaskEventDB.task_id == task_event.task_id,
                    TaskEventDB.task_name.isnot(None),
                    TaskEventDB.task_name.notin_(PLACEHOLDER_TASK_NAMES),
                )
                .limit(1)
                .scalar()
            )
        if not is_placeholder_task_name(name):
            task_event.task_name = name

    def get_task_events(self, task_id: str) -> list[TaskEvent]:
        """
        Get all events for a specific task.

        Args:
            task_id: Task ID to retrieve events for

        Returns:
            List of task events ordered by timestamp
        """
        events_db = (
            self.session.query(TaskEventDB)
            .filter_by(task_id=task_id)
            .order_by(TaskEventDB.timestamp)
            .all()
        )

        events = [self._db_to_task_event(event_db) for event_db in events_db]

        if events:
            self._bulk_enrich_with_retry_info([events[0]])
            self._bulk_enrich_with_rerun_info([events[0]])
            for i in range(1, len(events)):
                events[i].retry_of = events[0].retry_of
                events[i].retried_by = events[0].retried_by
                events[i].is_retry = events[0].is_retry
                events[i].has_retries = events[0].has_retries
                events[i].retry_count = events[0].retry_count
                events[i].rerun_of = events[0].rerun_of
                events[i].rerun_by = events[0].rerun_by
                events[i].is_rerun = events[0].is_rerun
                events[i].has_reruns = events[0].has_reruns
                events[i].rerun_count = events[0].rerun_count

        self._attach_resolution_info(events)
        return events

    def get_recent_events(
        self,
        limit: int = 100,
        page: int = 0,
        aggregate: bool = True,
        sort_by: str | None = None,
        sort_order: str = "desc",
        search: str | None = None,
        filters: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        filter_state: str | None = None,
        filter_worker: str | None = None,
        filter_task: str | None = None,
        filter_queue: str | None = None,
    ) -> dict[str, Any]:
        """
        Get recent task events with filtering and pagination.

        Args:
            limit: Maximum number of events per page
            page: Page number (0-indexed)
            aggregate: If True, show only latest event per task
            sort_by: Column to sort by
            sort_order: Sort order (asc or desc)
            search: Search term for full-text search
            filters: Filter string in format "field:operator:value;..."
            start_time: ISO format start time filter
            end_time: ISO format end time filter
            filter_state: Legacy state filter
            filter_worker: Legacy worker filter
            filter_task: Legacy task name filter
            filter_queue: Legacy queue filter

        Returns:
            Dictionary with 'data' (list of events) and 'pagination' (metadata)
        """
        if aggregate:
            events, total_events = self._get_aggregated_events(
                limit,
                page,
                sort_by,
                sort_order,
                filters,
                start_time,
                end_time,
                filter_state,
                filter_worker,
                filter_task,
                filter_queue,
                search,
            )
        else:
            events, total_events = self._get_all_events(
                limit,
                page,
                sort_by,
                sort_order,
                filters,
                start_time,
                end_time,
                filter_state,
                filter_worker,
                filter_task,
                filter_queue,
                search,
            )

        total_pages = (total_events + limit - 1) // limit if limit > 0 else 1

        return {
            "data": events,
            "pagination": {
                "page": page,
                "limit": limit,
                "total": total_events,
                "total_pages": total_pages,
                "has_next": page < total_pages - 1,
                "has_prev": page > 0,
            },
        }

    def get_active_tasks(self, limit: int = 1000) -> list[TaskEvent]:
        """
        Get currently active tasks, newest first.

        Reads the task_latest snapshot (one row per task) instead of grouping the whole
        task_events table. Orphaned tasks are not active: their worker is gone.

        Returns:
            Up to ``limit`` tasks whose latest event is sent, received or started
        """
        query = self.session.query(TaskLatestDB).filter(
            TaskLatestDB.event_type.in_([et.value for et in ACTIVE_EVENT_TYPES]),
            or_(TaskLatestDB.is_orphan.is_(False), TaskLatestDB.is_orphan.is_(None)),
        )
        query = EnvironmentFilter.apply(query, self.active_env, model=TaskLatestDB)
        active_events_db = query.order_by(TaskLatestDB.timestamp.desc()).limit(limit).all()

        events = [self._db_to_task_event(event_db) for event_db in active_events_db]
        self._bulk_enrich_with_retry_info(events)
        self._bulk_enrich_with_rerun_info(events)
        self._attach_resolution_info(events)

        return events

    def get_unretried_orphaned_tasks(self) -> list[TaskEvent]:
        """Get orphaned tasks that have not been retried and have no final-state event."""
        FINAL_STATES = {
            "task-succeeded",
            "task-failed",
            "task-revoked",
            "task-rejected",
            "task-retried",
        }

        # Latest orphaned event per task (same subquery as before, now in service)
        latest_orphaned_sq = self.session.query(
            TaskEventDB.task_id,
            func.max(TaskEventDB.timestamp).label("max_timestamp"),
        ).filter(TaskEventDB.is_orphan == True)  # noqa: E712 (SQL expression)

        if self.active_env:
            env_conditions = []
            if self.active_env.queue_patterns:
                queue_conditions = [
                    TaskEventDB.queue.like(p.replace("*", "%").replace("?", "_"))
                    for p in self.active_env.queue_patterns
                ]
                env_conditions.append(or_(*queue_conditions))
            if self.active_env.worker_patterns:
                worker_conditions = [
                    TaskEventDB.hostname.like(p.replace("*", "%").replace("?", "_"))
                    for p in self.active_env.worker_patterns
                ]
                env_conditions.append(or_(*worker_conditions))
            if env_conditions:
                latest_orphaned_sq = latest_orphaned_sq.filter(or_(*env_conditions))

        latest_orphaned_sq = latest_orphaned_sq.group_by(TaskEventDB.task_id).subquery()

        orphaned_events_db = (
            self.session.query(TaskEventDB)
            .join(
                latest_orphaned_sq,
                and_(
                    TaskEventDB.task_id == latest_orphaned_sq.c.task_id,
                    TaskEventDB.timestamp == latest_orphaned_sq.c.max_timestamp,
                ),
            )
            .order_by(TaskEventDB.orphaned_at.desc())
            .all()
        )

        orphaned_events = [self._db_to_task_event(e) for e in orphaned_events_db]
        self._bulk_enrich_with_retry_info(orphaned_events)
        self._bulk_enrich_with_rerun_info(orphaned_events)
        self._attach_resolution_info(orphaned_events)

        if not orphaned_events:
            return []

        orphaned_task_ids = [e.task_id for e in orphaned_events]

        # Batch query 1: retry relationships for all orphaned tasks at once
        retry_rels = (
            self.session.query(RetryRelationshipDB)
            .filter(RetryRelationshipDB.task_id.in_(orphaned_task_ids))
            .all()
        )
        retry_map = {r.task_id: r for r in retry_rels}

        # Batch query 2: which tasks have any final-state event
        tasks_with_final_state = {
            row[0]
            for row in self.session.query(TaskEventDB.task_id)
            .filter(
                TaskEventDB.task_id.in_(orphaned_task_ids),
                TaskEventDB.event_type.in_(list(FINAL_STATES)),
            )
            .distinct()
            .all()
        }

        return [
            event
            for event in orphaned_events
            if not (retry_map.get(event.task_id) and retry_map[event.task_id].retry_chain)
            and event.task_id not in tasks_with_final_state
        ]

    def get_recent_failed_tasks(
        self, hours: int = 24, limit: int = 50, exclude_retried: bool = True
    ) -> list[TaskEvent]:
        """
        Get failed tasks in the last ``hours`` where the latest event is a failure.

        Args:
            hours: Lookback window in hours (default 24)
            limit: Maximum number of tasks to return (default 50)
            exclude_retried: If True, exclude tasks that have already been retried

        Returns:
            List of failed task events ordered by most recent failure first
        """
        since = datetime.now(UTC) - timedelta(hours=hours)

        # task_latest holds one row per task, so "latest event is a failure" is a plain
        # filter served by idx_task_latest_event_type_ts, not a GROUP BY over every
        # event of the window. Each open dashboard polls this once a minute.
        query = self.session.query(TaskLatestDB).filter(
            TaskLatestDB.event_type == EventType.TASK_FAILED.value,
            TaskLatestDB.timestamp >= since,
        )
        query = EnvironmentFilter.apply(query, self.active_env, model=TaskLatestDB)

        if exclude_retried:
            rerun_original_ids = select(TaskRerunRelationshipDB.original_task_id)
            # Also read retry_relationships: snapshots written before retries were
            # mirrored into task_latest may still say has_retries = false.
            retried_original_ids = select(RetryRelationshipDB.original_id).where(
                RetryRelationshipDB.task_id != RetryRelationshipDB.original_id
            )
            query = query.filter(
                or_(TaskLatestDB.has_retries.is_(False), TaskLatestDB.has_retries.is_(None)),
                TaskLatestDB.task_id.not_in(rerun_original_ids),
                TaskLatestDB.task_id.not_in(retried_original_ids),
            )

        query = query.order_by(TaskLatestDB.timestamp.desc())

        if limit and limit > 0:
            query = query.limit(limit)

        events_db = query.all()

        events = [self._db_to_task_event(event_db) for event_db in events_db]
        self._bulk_enrich_with_retry_info(events)
        self._bulk_enrich_with_rerun_info(events)
        self._attach_resolution_info(events)

        return events

    def create_retry_relationship(
        self, original_task_id: str, new_task_id: str, retried_by: str = "system"
    ):
        """
        Create a retry relationship between tasks.

        Args:
            original_task_id: Original task ID
            new_task_id: New retry task ID
            retried_by: Source of retry (default: "system")

        Raises:
            Exception: If database operation fails
        """
        try:
            new_retry_rel = RetryRelationshipDB(
                task_id=new_task_id, original_id=original_task_id, retry_chain=[], total_retries=0
            )
            self.session.add(new_retry_rel)

            parent_rel = (
                self.session.query(RetryRelationshipDB).filter_by(task_id=original_task_id).first()
            )

            if parent_rel:
                # Assign a new list: retry_chain is a plain JSON column, so SQLAlchemy does
                # not see an in-place append and the UPDATE would never be written.
                parent_rel.retry_chain = [*(parent_rel.retry_chain or []), new_task_id]
                parent_rel.total_retries = (parent_rel.total_retries or 0) + 1
            else:
                parent_rel = RetryRelationshipDB(
                    task_id=original_task_id,
                    original_id=original_task_id,
                    retry_chain=[new_task_id],
                    total_retries=1,
                )
                self.session.add(parent_rel)

            original_events = (
                self.session.query(TaskEventDB).filter_by(task_id=original_task_id).all()
            )

            for event in original_events:
                existing_retries = json.loads(event.retried_by) if event.retried_by else []
                existing_retries.append(new_task_id)

                event.retried_by = json.dumps(existing_retries)
                event.has_retries = True
                event.retry_count = len(existing_retries)

            # The task list and the failed-tasks view read the task_latest snapshot.
            latest = (
                self.session.query(TaskLatestDB)
                .filter(TaskLatestDB.task_id == original_task_id)
                .one_or_none()
            )
            if latest is not None:
                existing_retries = json.loads(latest.retried_by) if latest.retried_by else []
                existing_retries.append(new_task_id)
                latest.retried_by = json.dumps(existing_retries)
                latest.has_retries = True
                latest.retry_count = len(existing_retries)

            self.session.commit()

        except Exception as e:
            self.session.rollback()
            logger.error(f"Failed to create retry relationship: {e}")
            raise

    def mark_new_task_as_retry(self, new_task_id: str, original_task_id: str):
        """
        Mark events for a new task as being a retry of the original task.

        Args:
            new_task_id: New retry task ID
            original_task_id: Original task ID

        Raises:
            Exception: If database operation fails
        """
        try:
            new_events = self.session.query(TaskEventDB).filter_by(task_id=new_task_id).all()

            for event in new_events:
                event.retry_of = original_task_id
                event.is_retry = True

            if new_events:
                self.session.commit()

        except Exception as e:
            self.session.rollback()
            logger.error(f"Failed to mark task as retry: {e}")
            raise

    def get_task_summary_stats(self) -> dict[str, Any]:
        """
        Get summary statistics for dashboard display.

        Returns:
            Dictionary with event distribution and recent activity stats
        """
        event_stats = (
            self.session.query(
                TaskEventDB.event_type,
                func.count(TaskEventDB.id).label("total_events"),
                func.count(func.distinct(TaskEventDB.task_id)).label("unique_tasks"),
            )
            .group_by(TaskEventDB.event_type)
            .all()
        )

        recent_activity = (
            self.session.query(func.count(TaskEventDB.id).label("last_hour_events"))
            .filter(TaskEventDB.timestamp >= func.datetime("now", "-1 hour"))
            .scalar()
        )

        return {
            "event_distribution": [
                {
                    "event_type": stat.event_type,
                    "total_events": stat.total_events,
                    "unique_tasks": stat.unique_tasks,
                }
                for stat in event_stats
            ],
            "recent_activity": recent_activity or 0,
        }

    def _inherit_queue_info(self, task_event: TaskEvent) -> tuple[str, str]:
        """
        Inherit routing metadata from earlier events in the same task lifecycle.

        Celery does not guarantee that every task event repeats the original queue
        and routing information. Later lifecycle events such as task-succeeded may
        omit queue or fall back to routing_key="default". In those cases we keep
        the most recent meaningful routing metadata already seen for that task.

        Args:
            task_event: Task event to process

        Returns:
            Tuple of (routing_key, queue)
        """
        routing_key = task_event.routing_key
        queue = task_event.queue

        routing_key_missing = not routing_key or routing_key == "default"
        queue_missing = not queue or queue == "default"

        if not routing_key_missing and not queue_missing:
            return routing_key, queue

        existing_event = (
            self.session.query(TaskEventDB)
            .filter(TaskEventDB.task_id == task_event.task_id)
            .filter(
                or_(
                    TaskEventDB.queue.isnot(None),
                    and_(TaskEventDB.routing_key.isnot(None), TaskEventDB.routing_key != "default"),
                )
            )
            .order_by(TaskEventDB.timestamp.desc(), TaskEventDB.id.desc())
            .first()
        )

        if not existing_event:
            return routing_key, queue

        if routing_key_missing and existing_event.routing_key:
            routing_key = existing_event.routing_key

        if queue_missing and existing_event.queue:
            queue = existing_event.queue

        return routing_key, queue

    def _log_payload_truncation(
        self,
        task_event: TaskEvent,
        args: Any,
        kwargs: Any,
        result: Any,
    ) -> None:
        """
        Surface detailed logging whenever Celery truncated parts of the payload.
        """
        truncated_segments = []
        for field_name, value in (("args", args), ("kwargs", kwargs), ("result", result)):
            if value is None:
                continue
            placeholder_paths = find_placeholder_paths(value)
            if placeholder_paths:
                truncated_segments.append((field_name, placeholder_paths))

        if not truncated_segments:
            return

        details = "; ".join(f"{field} @ {', '.join(paths)}" for field, paths in truncated_segments)
        logger.warning(
            "Celery truncated payload data for task %s (%s). %s. "
            "Increase celery.amqp args/kwargs repr limits or serialize large structures "
            "before enqueuing if you need full visibility.",
            task_event.task_id,
            task_event.task_name,
            details,
        )

    def _parse_task_arguments(self, task_event: TaskEvent) -> tuple[Any, Any]:
        """
        Parse and inherit task arguments from previous events if needed.

        Args:
            task_event: Task event to process

        Returns:
            Tuple of (args, kwargs) as Python objects
        """
        args = self._parse_json_field(task_event.args, default=[])
        kwargs = self._parse_json_field(task_event.kwargs, default={})

        args_empty = self._args_are_empty(args)
        kwargs_empty = self._kwargs_are_empty(kwargs)

        if args_empty or kwargs_empty:
            existing_args, existing_kwargs = self._find_prior_argument_values(task_event.task_id)

            if args_empty and existing_args is not None:
                args = existing_args
            if kwargs_empty and existing_kwargs is not None:
                kwargs = existing_kwargs

        return args, kwargs

    def _parse_json_field(self, field_value: Any, default: Any) -> Any:
        """
        Parse a JSON field that might be a string or already a Python object.

        Args:
            field_value: Value to parse
            default: Default value if parsing fails

        Returns:
            Parsed Python object
        """
        if isinstance(field_value, (list, dict)):
            return field_value

        if isinstance(field_value, str):
            try:
                return json.loads(field_value)
            except (json.JSONDecodeError, ValueError):
                try:
                    return ast.literal_eval(field_value)
                except (ValueError, SyntaxError):
                    return field_value

        return field_value if field_value is not None else default

    def _args_are_empty(self, value: Any) -> bool:
        """Return True only when a stored positional-args payload has no values."""
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip() in ("", "()", "[]")
        if isinstance(value, (list, tuple)):
            return len(value) == 0
        return False

    def _kwargs_are_empty(self, value: Any) -> bool:
        """Return True only when a stored keyword-args payload has no values."""
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip() in ("", "{}")
        if isinstance(value, dict):
            return len(value) == 0
        return False

    def _find_prior_argument_values(self, task_id: str) -> tuple[Any, Any]:
        """
        Find earlier captured call inputs, preferring task-received events.

        Celery terminal events often omit args while still carrying metadata
        kwargs. Treat the two fields independently so one missing side can be
        recovered without discarding the side present on the current event.
        """
        rows = (
            self.session.query(TaskEventDB)
            .filter(TaskEventDB.task_id == task_id)
            .order_by(
                case(
                    (TaskEventDB.event_type == EventType.TASK_RECEIVED.value, 0),
                    else_=1,
                ),
                asc(TaskEventDB.timestamp),
                asc(TaskEventDB.id),
            )
            .all()
        )

        args = None
        kwargs = None
        for row in rows:
            if args is None:
                candidate_args = self._parse_json_field(row.args, default=[])
                if not self._args_are_empty(candidate_args):
                    args = candidate_args

            if kwargs is None:
                candidate_kwargs = self._parse_json_field(row.kwargs, default={})
                if not self._kwargs_are_empty(candidate_kwargs):
                    kwargs = candidate_kwargs

            if args is not None and kwargs is not None:
                break

        return args, kwargs

    def _create_task_event_db(
        self, task_event: TaskEvent, routing_key: str, queue: str, args: Any, kwargs: Any
    ) -> TaskEventDB:
        """
        Create a TaskEventDB model from a TaskEvent.

        Args:
            task_event: Source task event
            routing_key: Resolved routing key
            queue: Resolved queue
            args: Parsed args
            kwargs: Parsed kwargs

        Returns:
            TaskEventDB instance ready for insertion
        """
        return TaskEventDB(
            task_id=task_event.task_id,
            task_name=task_event.task_name,
            event_type=task_event.event_type,
            timestamp=task_event.timestamp,
            hostname=task_event.hostname,
            worker_name=task_event.worker_name,
            queue=queue,
            exchange=task_event.exchange,
            routing_key=routing_key,
            root_id=task_event.root_id,
            parent_id=task_event.parent_id,
            args=args,
            kwargs=kwargs,
            retries=task_event.retries,
            eta=task_event.eta,
            expires=task_event.expires,
            result=(
                task_event.result
                if isinstance(task_event.result, (list, dict))
                else str(task_event.result)
                if task_event.result
                else None
            ),
            runtime=task_event.runtime,
            exception=task_event.exception,
            traceback=task_event.traceback,
            retry_of=task_event.retry_of.task_id if task_event.retry_of else None,
            retried_by=(
                json.dumps([t.task_id for t in task_event.retried_by])
                if task_event.retried_by
                else None
            ),
            is_retry=task_event.is_retry,
            has_retries=task_event.has_retries,
            retry_count=task_event.retry_count,
        )

    def _upsert_task_latest(self, event_db: TaskEventDB):
        """
        Maintain the task_latest snapshot table with the newest event per task_id.
        """
        data = {
            "task_id": event_db.task_id,
            "event_id": event_db.id,
            "task_name": event_db.task_name,
            "event_type": event_db.event_type,
            "timestamp": _ensure_utc(event_db.timestamp),
            "hostname": event_db.hostname,
            "worker_name": event_db.worker_name,
            "queue": event_db.queue,
            "exchange": event_db.exchange,
            "routing_key": event_db.routing_key,
            "root_id": event_db.root_id,
            "parent_id": event_db.parent_id,
            "args": event_db.args,
            "kwargs": event_db.kwargs,
            "retries": event_db.retries,
            "eta": event_db.eta,
            "expires": event_db.expires,
            "result": event_db.result,
            "runtime": event_db.runtime,
            "exception": event_db.exception,
            "traceback": event_db.traceback,
            "retry_of": event_db.retry_of,
            "retried_by": event_db.retried_by,
            "is_retry": event_db.is_retry,
            "has_retries": event_db.has_retries,
            "retry_count": event_db.retry_count,
            "is_orphan": event_db.is_orphan,
            "orphaned_at": _ensure_utc(event_db.orphaned_at),
            "resolved": getattr(event_db, "resolved", False),
            "resolved_at": _ensure_utc(getattr(event_db, "resolved_at", None)),
            "resolved_by": getattr(event_db, "resolved_by", None),
        }

        if self._args_are_empty(data["args"]) or self._kwargs_are_empty(data["kwargs"]):
            existing_latest = (
                self.session.query(TaskLatestDB)
                .filter(TaskLatestDB.task_id == event_db.task_id)
                .one_or_none()
            )
            if existing_latest:
                if self._args_are_empty(data["args"]) and not self._args_are_empty(
                    existing_latest.args
                ):
                    data["args"] = existing_latest.args
                if self._kwargs_are_empty(data["kwargs"]) and not self._kwargs_are_empty(
                    existing_latest.kwargs
                ):
                    data["kwargs"] = existing_latest.kwargs

        dialect = self.session.bind.dialect.name if self.session.bind else "sqlite"

        if dialect == "postgresql":
            stmt = pg_insert(TaskLatestDB).values(**data)
            stmt = stmt.on_conflict_do_update(
                index_elements=[TaskLatestDB.task_id],
                set_=data,
                where=(
                    (stmt.excluded.timestamp > TaskLatestDB.timestamp)
                    | (
                        (stmt.excluded.timestamp == TaskLatestDB.timestamp)
                        & (stmt.excluded.event_id > TaskLatestDB.event_id)
                    )
                ),
            )
            self.session.execute(stmt)
            return

        if dialect == "mysql":
            stmt = mysql_insert(TaskLatestDB).values(**data)
            is_newer_event = (stmt.inserted.timestamp > TaskLatestDB.timestamp) | (
                (stmt.inserted.timestamp == TaskLatestDB.timestamp)
                & (stmt.inserted.event_id > TaskLatestDB.event_id)
            )
            update_values = {
                field: case(
                    (is_newer_event, getattr(stmt.inserted, field)),
                    else_=getattr(TaskLatestDB, field),
                )
                for field in data.keys()
            }
            stmt = stmt.on_duplicate_key_update(**update_values)
            self.session.execute(stmt)
            return

        if dialect == "sqlite":
            stmt = sqlite_insert(TaskLatestDB).values(**data)
            stmt = stmt.on_conflict_do_update(
                index_elements=[TaskLatestDB.task_id],
                set_=data,
                where=(
                    (stmt.excluded.timestamp > TaskLatestDB.timestamp)
                    | (
                        (stmt.excluded.timestamp == TaskLatestDB.timestamp)
                        & (stmt.excluded.event_id > TaskLatestDB.event_id)
                    )
                ),
            )
            self.session.execute(stmt)
            return

        # Generic fallback for other dialects
        existing = (
            self.session.query(TaskLatestDB)
            .filter(TaskLatestDB.task_id == event_db.task_id)
            .one_or_none()
        )

        if not existing:
            self.session.add(TaskLatestDB(**data))
            return

        event_ts = _ensure_utc(event_db.timestamp)
        existing_ts = _ensure_utc(existing.timestamp)

        if event_ts > existing_ts or (
            event_ts == existing_ts
            and event_db.id is not None
            and (existing.event_id is None or event_db.id > existing.event_id)
        ):
            for field, value in data.items():
                setattr(existing, field, value)

    def set_task_resolution(self, task_id: str, resolved_by: str | None = None) -> TaskResolutionDB:
        """
        Mark a task as manually resolved.
        """
        now = datetime.now(UTC)
        try:
            resolution = (
                self.session.query(TaskResolutionDB)
                .filter(TaskResolutionDB.task_id == task_id)
                .one_or_none()
            )

            if resolution:
                resolution.resolved = True
                resolution.resolved_at = now
                resolution.resolved_by = resolved_by or resolution.resolved_by
            else:
                resolution = TaskResolutionDB(
                    task_id=task_id,
                    resolved=True,
                    resolved_at=now,
                    resolved_by=resolved_by,
                )
                self.session.add(resolution)

            self._update_task_latest_resolution(task_id, True, resolved_by, now)
            self.session.commit()
            return resolution
        except Exception as exc:
            self.session.rollback()
            logger.error("Failed to set resolution for task %s: %s", task_id, exc)
            raise

    def clear_task_resolution(self, task_id: str) -> None:
        """
        Remove manual resolution mark from a task.
        """
        try:
            (
                self.session.query(TaskResolutionDB)
                .filter(TaskResolutionDB.task_id == task_id)
                .delete()
            )
            self._update_task_latest_resolution(task_id, False, None, None)
            self.session.commit()
        except Exception as exc:
            self.session.rollback()
            logger.error("Failed to clear resolution for task %s: %s", task_id, exc)
            raise

    def _update_task_latest_resolution(
        self,
        task_id: str,
        resolved: bool,
        resolved_by: str | None,
        resolved_at: datetime | None,
    ) -> None:
        """
        Keep resolution fields in the task_latest snapshot in sync.
        """
        latest = (
            self.session.query(TaskLatestDB).filter(TaskLatestDB.task_id == task_id).one_or_none()
        )
        if not latest:
            return

        latest.resolved = resolved
        latest.resolved_by = resolved_by
        latest.resolved_at = _ensure_utc(resolved_at)

    def _db_to_task_event(self, event_db: TaskEventDB | TaskLatestDB) -> TaskEvent:
        """
        Convert database model to TaskEvent object.

        Args:
            event_db: Database model

        Returns:
            TaskEvent object
        """
        args_str = json.dumps(event_db.args) if event_db.args is not None else "()"
        kwargs_str = json.dumps(event_db.kwargs) if event_db.kwargs is not None else "{}"

        task_event = TaskEvent(
            task_id=event_db.task_id,
            task_name=event_db.task_name,
            event_type=event_db.event_type,
            timestamp=event_db.timestamp,
            hostname=event_db.hostname,
            worker_name=event_db.worker_name,
            queue=event_db.queue,
            exchange=event_db.exchange or "",
            routing_key=event_db.routing_key or "",
            root_id=event_db.root_id,
            parent_id=event_db.parent_id,
            args=args_str,
            kwargs=kwargs_str,
            retries=event_db.retries,
            eta=event_db.eta,
            expires=event_db.expires,
            result=event_db.result,
            runtime=event_db.runtime,
            exception=event_db.exception,
            traceback=event_db.traceback,
        )

        task_event.is_orphan = event_db.is_orphan or False
        task_event.orphaned_at = event_db.orphaned_at
        task_event.resolved = getattr(event_db, "resolved", False) or False
        task_event.resolved_at = getattr(event_db, "resolved_at", None)
        task_event.resolved_by = getattr(event_db, "resolved_by", None)

        return task_event

    def _enrich_task_with_retry_info(self, task_event: TaskEvent):
        """
        Enrich a single task event with retry relationship information.

        Args:
            task_event: Task event to enrich
        """
        self._bulk_enrich_with_retry_info([task_event])

    def _bulk_enrich_with_retry_info(self, events: list[TaskEvent]):
        """
        Bulk enrich multiple task events with retry information in a single query.

        Populates nested TaskEvent objects for retry_of and retried_by (1 level only).
        Circular references are prevented by setting nested objects' retry_of and retried_by to None/[].

        Args:
            events: List of task events to enrich
        """
        if not events:
            return

        task_ids = [event.task_id for event in events]

        retry_relationships = (
            self.session.query(RetryRelationshipDB)
            .filter(RetryRelationshipDB.task_id.in_(task_ids))
            .all()
        )

        retry_map = {rel.task_id: rel for rel in retry_relationships}

        parent_task_ids = set()
        retry_task_ids = set()

        for event in events:
            retry_rel = retry_map.get(event.task_id)
            if retry_rel:
                if retry_rel.original_id != event.task_id:
                    parent_task_ids.add(retry_rel.original_id)
                if retry_rel.retry_chain:
                    retry_task_ids.update(retry_rel.retry_chain)

        all_related_task_ids = parent_task_ids | retry_task_ids
        related_tasks_map = {}

        if all_related_task_ids:
            related_tasks_map = self._fetch_related_tasks(all_related_task_ids)

        for event in events:
            retry_rel = retry_map.get(event.task_id)
            if retry_rel:
                self._populate_retry_info(event, retry_rel, related_tasks_map)
            else:
                self._set_default_retry_info(event)

    def _bulk_enrich_with_rerun_info(self, events: list[TaskEvent]):
        """
        Bulk enrich multiple task events with manual rerun lineage.

        Manual reruns are intentionally tracked separately from Celery/workflow
        retry relationships, but the frontend needs the same one-level linking
        behavior for task detail and table rows.
        """
        if not events:
            return

        task_ids = [event.task_id for event in events if event.task_id]
        if not task_ids:
            return

        rels = (
            self.session.query(TaskRerunRelationshipDB)
            .filter(
                or_(
                    TaskRerunRelationshipDB.original_task_id.in_(task_ids),
                    TaskRerunRelationshipDB.rerun_task_id.in_(task_ids),
                )
            )
            .order_by(TaskRerunRelationshipDB.created_at.asc())
            .all()
        )

        by_rerun_id = {rel.rerun_task_id: rel for rel in rels}
        by_original_id: dict[str, list[TaskRerunRelationshipDB]] = {}
        related_ids = set()

        for rel in rels:
            by_original_id.setdefault(rel.original_task_id, []).append(rel)
            if rel.rerun_task_id in task_ids:
                related_ids.add(rel.original_task_id)
            if rel.original_task_id in task_ids:
                related_ids.add(rel.rerun_task_id)

        related_tasks = self._fetch_related_tasks(related_ids) if related_ids else {}
        submitted_items = (
            self.session.query(TaskActionItemDB)
            .filter(
                TaskActionItemDB.rerun_task_id.in_(task_ids),
                TaskActionItemDB.submitted_args.isnot(None),
                TaskActionItemDB.submitted_kwargs.isnot(None),
            )
            .all()
        )
        submitted_by_rerun_id = {
            item.rerun_task_id: item for item in submitted_items if item.rerun_task_id
        }

        for event in events:
            rerun_rel = by_rerun_id.get(event.task_id)
            if rerun_rel:
                event.is_rerun = True
                event.rerun_of = related_tasks.get(rerun_rel.original_task_id)
                submitted_item = submitted_by_rerun_id.get(event.task_id)
                if submitted_item:
                    event.submitted_rerun_args = submitted_item.submitted_args or []
                    event.submitted_rerun_kwargs = submitted_item.submitted_kwargs or {}
                    event.submitted_rerun_kind = submitted_item.rerun_kind
            else:
                event.is_rerun = False
                event.rerun_of = None
                event.submitted_rerun_args = None
                event.submitted_rerun_kwargs = None
                event.submitted_rerun_kind = None

            child_rels = by_original_id.get(event.task_id, [])
            event.rerun_by = [
                related_tasks[rel.rerun_task_id]
                for rel in child_rels
                if rel.rerun_task_id in related_tasks
            ]
            event.has_reruns = bool(event.rerun_by)
            event.rerun_count = len(child_rels)

    def _fetch_related_tasks(self, task_ids: set) -> dict[str, TaskEvent]:
        """
        Fetch latest events for related tasks in bulk.

        Args:
            task_ids: Set of task IDs to fetch

        Returns:
            Dictionary mapping task_id to TaskEvent
        """
        latest_events_subquery = (
            self.session.query(
                TaskEventDB.task_id, func.max(TaskEventDB.timestamp).label("max_timestamp")
            )
            .filter(TaskEventDB.task_id.in_(task_ids))
            .group_by(TaskEventDB.task_id)
            .subquery()
        )

        related_events_db = (
            self.session.query(TaskEventDB)
            .join(
                latest_events_subquery,
                and_(
                    TaskEventDB.task_id == latest_events_subquery.c.task_id,
                    TaskEventDB.timestamp == latest_events_subquery.c.max_timestamp,
                ),
            )
            .all()
        )

        related_tasks_map = {}
        for event_db in related_events_db:
            task_event = self._db_to_task_event(event_db)
            task_event.retry_of = None
            task_event.retried_by = []
            related_tasks_map[event_db.task_id] = task_event

        return related_tasks_map

    def _attach_resolution_info(self, events: list[TaskEvent]) -> None:
        """
        Attach manual resolution metadata to task events in bulk.
        """
        if not events:
            return

        task_ids = [event.task_id for event in events if event.task_id]
        if not task_ids:
            return

        resolutions = (
            self.session.query(TaskResolutionDB)
            .filter(TaskResolutionDB.task_id.in_(task_ids))
            .all()
        )
        resolution_map = {resolution.task_id: resolution for resolution in resolutions}

        for event in events:
            resolution = resolution_map.get(event.task_id)
            event.resolved = bool(resolution.resolved) if resolution else False
            event.resolved_by = resolution.resolved_by if resolution else None
            event.resolved_at = _ensure_utc(resolution.resolved_at) if resolution else None

    def _populate_retry_info(
        self,
        event: TaskEvent,
        retry_rel: RetryRelationshipDB,
        related_tasks_map: dict[str, TaskEvent],
    ):
        """
        Populate retry information for an event.

        Args:
            event: Task event to populate
            retry_rel: Retry relationship from database
            related_tasks_map: Map of related task events
        """
        if retry_rel.original_id != event.task_id:
            parent_task = related_tasks_map.get(retry_rel.original_id)
            if not parent_task:
                parent_task = self._fetch_single_task(retry_rel.original_id)
            event.retry_of = parent_task
            event.is_retry = True
        else:
            event.retry_of = None
            event.is_retry = False

        if retry_rel.retry_chain:
            event.retried_by = []
            for retry_id in retry_rel.retry_chain:
                retry_task = related_tasks_map.get(retry_id)
                if not retry_task:
                    retry_task = self._fetch_single_task(retry_id)
                if retry_task:
                    event.retried_by.append(retry_task)
            event.has_retries = len(event.retried_by) > 0
        else:
            event.retried_by = []
            event.has_retries = False

        event.retry_count = retry_rel.total_retries

    def _fetch_single_task(self, task_id: str) -> TaskEvent | None:
        """
        Fetch a single task event (fallback for missing bulk fetch).

        Args:
            task_id: Task ID to fetch

        Returns:
            TaskEvent or None if not found
        """
        event_db = (
            self.session.query(TaskEventDB)
            .filter_by(task_id=task_id)
            .order_by(TaskEventDB.timestamp.desc())
            .first()
        )

        if event_db:
            task_event = self._db_to_task_event(event_db)
            task_event.retry_of = None
            task_event.retried_by = []
            return task_event

        return None

    def _set_default_retry_info(self, event: TaskEvent):
        """
        Set default retry information when no relationship exists.

        Args:
            event: Task event to set defaults on
        """
        event.retry_of = None
        event.retried_by = []
        event.is_retry = False
        event.has_retries = False
        event.retry_count = 0

    def _get_all_events(
        self,
        limit: int,
        page: int,
        sort_by: str | None,
        sort_order: str,
        filters: str | None,
        start_time: str | None,
        end_time: str | None,
        filter_state: str | None,
        filter_worker: str | None,
        filter_task: str | None,
        filter_queue: str | None,
        search: str | None,
    ) -> tuple[list[TaskEvent], int]:
        """
        Get all task events (non-aggregated) with filtering and pagination.

        Args:
            See get_recent_events for parameter descriptions

        Returns:
            Tuple of (events list, total count)
        """
        query = self.session.query(TaskEventDB)
        query = EnvironmentFilter.apply(query, self.active_env)
        query = self._apply_all_filters(
            query,
            filters,
            start_time,
            end_time,
            filter_state,
            filter_worker,
            filter_task,
            filter_queue,
            search,
        )
        total_events = query.with_entities(func.count(TaskEventDB.id)).scalar()

        query = self._apply_sorting(query, sort_by, sort_order)
        start_idx = page * limit
        events_db = query.offset(start_idx).limit(limit).all()

        events = [self._db_to_task_event(event_db) for event_db in events_db]
        self._bulk_enrich_with_retry_info(events)
        self._bulk_enrich_with_rerun_info(events)
        self._attach_resolution_info(events)

        return events, total_events

    def _get_aggregated_events(
        self,
        limit: int,
        page: int,
        sort_by: str | None,
        sort_order: str,
        filters: str | None,
        start_time: str | None,
        end_time: str | None,
        filter_state: str | None,
        filter_worker: str | None,
        filter_task: str | None,
        filter_queue: str | None,
        search: str | None,
    ) -> tuple[list[TaskEvent], int]:
        """
        Get aggregated task events (latest per task) with filtering and pagination.

        Args:
            See get_recent_events for parameter descriptions

        Returns:
            Tuple of (events list, total count)
        """
        return self._get_aggregated_events_from_latest(
            limit,
            page,
            sort_by,
            sort_order,
            filters,
            start_time,
            end_time,
            filter_state,
            filter_worker,
            filter_task,
            filter_queue,
            search,
        )

    def _get_aggregated_events_from_latest(
        self,
        limit: int,
        page: int,
        sort_by: str | None,
        sort_order: str,
        filters: str | None,
        start_time: str | None,
        end_time: str | None,
        filter_state: str | None,
        filter_worker: str | None,
        filter_task: str | None,
        filter_queue: str | None,
        search: str | None,
    ) -> tuple[list[TaskEvent], int]:
        """
        Fetch aggregated events from the task_latest snapshot table.
        """
        query = self.session.query(TaskLatestDB)
        query = EnvironmentFilter.apply(query, self.active_env, model=TaskLatestDB)
        query = self._apply_all_filters(
            query,
            filters,
            start_time,
            end_time,
            filter_state,
            filter_worker,
            filter_task,
            filter_queue,
            search,
            model=TaskLatestDB,
        )
        total_events = query.with_entities(func.count(TaskLatestDB.task_id)).scalar()

        query = self._apply_sorting(query, sort_by, sort_order, model=TaskLatestDB)
        start_idx = page * limit
        events_db = query.offset(start_idx).limit(limit).all()

        events = [self._db_to_task_event(event_db) for event_db in events_db]
        self._bulk_enrich_with_retry_info(events)
        self._bulk_enrich_with_rerun_info(events)
        self._attach_resolution_info(events)
        return events, total_events

    def _apply_all_filters(
        self,
        query,
        filters: str | None,
        start_time: str | None,
        end_time: str | None,
        filter_state: str | None,
        filter_worker: str | None,
        filter_task: str | None,
        filter_queue: str | None,
        search: str | None,
        model=TaskEventDB,
    ):
        """Apply all filters to a query."""
        query = self._apply_time_filters(query, start_time, end_time, model=model)
        query = self._apply_content_filters(
            query,
            filters,
            filter_state,
            filter_worker,
            filter_task,
            filter_queue,
            search,
            model=model,
        )
        return query

    def _apply_time_filters(
        self, query, start_time: str | None, end_time: str | None, model=TaskEventDB
    ):
        """Apply time range filters to a query."""
        timestamp_column = model.timestamp
        if start_time:
            try:
                from dateutil import parser

                start_dt = parser.isoparse(start_time)
                query = query.filter(timestamp_column >= start_dt)
            except (ValueError, ImportError) as e:
                logger.error(f"Failed to parse start_time: {start_time}, error: {e}")

        if end_time:
            try:
                from dateutil import parser

                end_dt = parser.isoparse(end_time)
                query = query.filter(timestamp_column <= end_dt)
            except (ValueError, ImportError) as e:
                logger.error(f"Failed to parse end_time: {end_time}, error: {e}")

        return query

    def _apply_content_filters(
        self,
        query,
        filters: str | None,
        filter_state: str | None,
        filter_worker: str | None,
        filter_task: str | None,
        filter_queue: str | None,
        search: str | None,
        model=TaskEventDB,
    ):
        """Apply content filters (state, worker, task, queue, search) to a query."""
        parsed_filters = parse_filter_string(filters) if filters else []

        for filter_obj in parsed_filters:
            query = self._apply_single_filter(query, filter_obj, model=model)

        if filter_state:
            query = self._apply_state_filter(query, "is", [filter_state], model=model)

        if filter_worker:
            query = GenericFilter.apply(query, model.hostname, "contains", [filter_worker])

        if filter_task:
            query = GenericFilter.apply(query, model.task_name, "contains", [filter_task])

        if filter_queue:
            query = GenericFilter.apply(query, model.routing_key, "contains", [filter_queue])

        if search:
            search_pattern = f"%{search}%"
            query = query.filter(
                or_(
                    model.task_name.ilike(search_pattern),
                    model.task_id.ilike(search_pattern),
                    model.hostname.ilike(search_pattern),
                    model.event_type.ilike(search_pattern),
                    func.cast(model.args, String).ilike(search_pattern),
                    func.cast(model.kwargs, String).ilike(search_pattern),
                )
            )

        return query

    def _apply_single_filter(self, query, filter_obj: dict[str, Any], model=TaskEventDB):
        """Apply a single parsed filter to the query."""
        field = filter_obj["field"]
        operator = filter_obj["operator"]
        values = filter_obj["values"]

        if field == "state":
            return self._apply_state_filter(query, operator, values, model=model)
        elif field == "worker":
            return GenericFilter.apply(query, model.hostname, operator, values)
        elif field == "task":
            return GenericFilter.apply(query, model.task_name, operator, values)
        elif field == "queue":
            return GenericFilter.apply(query, model.routing_key, operator, values)
        elif field == "id":
            return GenericFilter.apply(query, model.task_id, operator, values)

        return query

    def _apply_state_filter(self, query, operator: str, values: list[str], model=TaskEventDB):
        """Apply a state filter with operator support.

        A task's state is what the task list shows: ORPHANED when the task is flagged
        orphaned (no event of that type is ever stored), otherwise the state of its
        event type. So the other states exclude orphaned tasks.
        """
        all_states = list(TaskState)

        def states_for(value: str) -> list[TaskState]:
            value = value.strip().upper()
            if operator == "contains":
                return [state for state in all_states if value in state.value]
            if operator == "starts":
                return [state for state in all_states if state.value.startswith(value)]
            return [state for state in all_states if state.value == value]

        def condition(state: TaskState):
            if state == TaskState.ORPHANED:
                return model.is_orphan.is_(True)
            event_type = STATE_TO_EVENT_MAP.get(state)
            if event_type is None:
                return None
            return and_(
                model.event_type == event_type.value,
                or_(model.is_orphan.is_(False), model.is_orphan.is_(None)),
            )

        if not values:
            return query
        selected_values = (
            values[:1] if operator in ("is", "", "not", "contains", "starts") else values
        )
        conditions = [
            cond
            for value in selected_values
            for state in states_for(value)
            if (cond := condition(state)) is not None
        ]
        if operator not in GenericFilter.VALID_OPERATORS + [""]:
            logger.warning(f"Unknown operator '{operator}', returning unmodified query")
            return query
        if not conditions:
            return query

        matched = or_(*conditions)
        if operator in ("not", "not_in"):
            return query.filter(not_(matched))
        return query.filter(matched)

    def _apply_sorting(self, query, sort_by: str | None, sort_order: str, model=TaskEventDB):
        """Apply sorting to a query."""
        if sort_by:
            if sort_by not in SORTABLE_TASK_COLUMNS:
                raise ValueError(f"Cannot sort by {sort_by!r}")
            sort_column = getattr(model, sort_by, None)
            if sort_column is not None:
                if sort_order == "desc":
                    query = query.order_by(desc(sort_column))
                else:
                    query = query.order_by(asc(sort_column))
                return query

        timestamp_column = model.timestamp
        id_column = getattr(model, "id", None)
        if id_column is not None:
            query = query.order_by(desc(timestamp_column), desc(id_column))
        else:
            task_id_column = getattr(model, "task_id", None)
            if task_id_column is not None:
                query = query.order_by(desc(timestamp_column), desc(task_id_column))
            else:
                query = query.order_by(desc(timestamp_column))

        return query
