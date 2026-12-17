"""Task registry service for auto-discovery and management of Celery tasks."""

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, and_, case, cast, func
from sqlalchemy.orm import Session

from database import (
    RetryRelationshipDB,
    TaskEventDB,
    TaskRegistryDB,
    TaskRerunRelationshipDB,
    insert_ignoring_duplicates,
)
from models import (
    TaskRegistryResponse,
    TaskRegistryStats,
    TaskRegistryUpdate,
    TaskTimelineResponse,
    TimelineBucket,
)
from services.utils import EnvironmentFilter

logger = logging.getLogger(__name__)


class TaskRegistryService:
    """Service for managing task registry with thread-safe in-memory cache."""

    _cache: set = set()
    _cache_initialized: bool = False
    _cache_lock = threading.Lock()

    def __init__(self, session: Session, active_env=None):
        self.session = session
        self.active_env = active_env

        with TaskRegistryService._cache_lock:
            if not TaskRegistryService._cache_initialized:
                self._load_cache()
                TaskRegistryService._cache_initialized = True

    def _load_cache(self):
        """
        Load all task names into in-memory cache on startup.

        Note: This method should only be called while holding _cache_lock.
        """
        try:
            task_names = self.session.query(TaskRegistryDB.name).all()
            TaskRegistryService._cache = {name[0] for name in task_names}
            logger.info(
                f"Task registry cache initialized with {len(TaskRegistryService._cache)} tasks"
            )
        except Exception as e:
            logger.error(f"Error loading task registry cache: {e}", exc_info=True)
            TaskRegistryService._cache = set()

    def record_seen_tasks(self, names: set[str], touch: set[str]) -> set[str]:
        """Register task names seen by ingest and refresh ``last_seen``. No commit.

        ``names`` are every real task name in an ingest batch; ``touch`` the cached ones
        whose ``last_seen`` is due for a refresh (the caller throttles it). Names not in
        the cache are looked up once, inserted when new and refreshed when found.
        Returns the names to add to the cache once the transaction has committed:
        adding them earlier would hide a name whose insert was rolled back.

        The insert skips a name the database already holds, whatever Python thought:
        under a case-insensitive collation the lookup for "app.tasks.sendemail" returns
        "app.tasks.SendEmail", and a plain insert failed with a duplicate key, which
        failed the whole ingest batch and lost every event of that task.
        """
        with TaskRegistryService._cache_lock:
            unknown = {name for name in names if name not in TaskRegistryService._cache}
        now = datetime.now(UTC)
        stored: set[str] = set()
        if unknown:
            # Compare in Python as well: the database may match more loosely than ``==``.
            stored = unknown & {
                row[0]
                for row in self.session.query(TaskRegistryDB.name)
                .filter(TaskRegistryDB.name.in_(unknown))
                .all()
            }
            new = sorted(unknown - stored)
            if new:
                dialect_name = self.session.get_bind().dialect.name
                self.session.execute(
                    insert_ignoring_duplicates(TaskRegistryDB.__table__, dialect_name, ["name"]),
                    [
                        {
                            "id": str(uuid.uuid4()),
                            "name": name,
                            "created_at": now,
                            "updated_at": now,
                            "first_seen": now,
                            "last_seen": now,
                            "tags": [],
                        }
                        for name in new
                    ],
                )
                for name in new:
                    logger.info(f"Auto-discovered new task: '{name}'")
        refresh = (touch - unknown) | stored
        if refresh:
            self.session.query(TaskRegistryDB).filter(TaskRegistryDB.name.in_(refresh)).update(
                {"last_seen": now}, synchronize_session=False
            )
        return unknown

    @staticmethod
    def remember(names: set[str]) -> None:
        """Add committed task names to the cache."""
        if names:
            with TaskRegistryService._cache_lock:
                TaskRegistryService._cache.update(names)

    def list_tasks(
        self, tag: str | None = None, name_filter: str | None = None
    ) -> list[TaskRegistryResponse]:
        """
        List all registered tasks with optional filters.

        Args:
            tag: Filter by tag (case-insensitive partial match)
            name_filter: Filter by task name (case-insensitive partial match)

        Returns:
            List of task registry responses ordered by last_seen descending
        """
        query = self.session.query(TaskRegistryDB)

        if name_filter:
            query = query.filter(TaskRegistryDB.name.ilike(f"%{name_filter}%"))

        if tag:
            query = query.filter(cast(TaskRegistryDB.tags, String).contains(f'"{tag}"'))

        tasks = query.order_by(TaskRegistryDB.last_seen.desc()).all()
        return [TaskRegistryResponse.model_validate(task) for task in tasks]

    def get_task(self, task_name: str) -> TaskRegistryResponse | None:
        """
        Get a specific task by name.

        Args:
            task_name: Name of task to retrieve

        Returns:
            TaskRegistryResponse or None if not found
        """
        task = self.session.query(TaskRegistryDB).filter(TaskRegistryDB.name == task_name).first()

        if task:
            return TaskRegistryResponse.model_validate(task)
        return None

    def update_task(
        self, task_name: str, update_data: TaskRegistryUpdate
    ) -> TaskRegistryResponse | None:
        """
        Update task metadata (human_readable_name, description, tags).

        Args:
            task_name: Name of task to update
            update_data: Update data containing fields to change

        Returns:
            Updated task or None if not found

        Raises:
            Exception: If database operation fails
        """
        try:
            task = (
                self.session.query(TaskRegistryDB).filter(TaskRegistryDB.name == task_name).first()
            )

            if not task:
                return None

            if update_data.human_readable_name is not None:
                task.human_readable_name = update_data.human_readable_name

            if update_data.description is not None:
                task.description = update_data.description

            if update_data.tags is not None:
                task.tags = update_data.tags

            task.updated_at = datetime.now(UTC)

            self.session.commit()
            return TaskRegistryResponse.model_validate(task)

        except Exception as e:
            self.session.rollback()
            logger.error(f"Failed to update task {task_name}: {e}")
            raise

    def get_task_stats(self, task_name: str, hours: int = 24) -> TaskRegistryStats:
        """
        Get statistics for a specific task over the last N hours.
        Uses database aggregation for optimal performance.

        Args:
            task_name: The task name to get stats for
            hours: Number of hours to look back (default: 24)

        Returns:
            TaskRegistryStats object with execution statistics
        """
        since = datetime.now(UTC) - timedelta(hours=hours)

        base_query = self.session.query(TaskEventDB).filter(
            and_(TaskEventDB.task_name == task_name, TaskEventDB.timestamp >= since)
        )

        base_query = EnvironmentFilter.apply(base_query, self.active_env)

        stats_query = base_query.with_entities(
            func.count(func.distinct(TaskEventDB.task_id)).label("total_executions"),
            func.sum(case((TaskEventDB.event_type == "task-succeeded", 1), else_=0)).label(
                "succeeded"
            ),
            func.sum(case((TaskEventDB.event_type == "task-received", 1), else_=0)).label(
                "pending"
            ),
            func.sum(case((TaskEventDB.event_type == "task-retried", 1), else_=0)).label("retried"),
            func.avg(
                case((TaskEventDB.runtime.isnot(None), TaskEventDB.runtime), else_=None)
            ).label("avg_runtime"),
            func.max(TaskEventDB.timestamp).label("last_execution"),
        )

        result = stats_query.one()

        failed_task_ids = (
            base_query.filter(TaskEventDB.event_type == "task-failed")
            .with_entities(TaskEventDB.task_id)
            .distinct()
            .all()
        )
        failed_task_ids = {row[0] for row in failed_task_ids}

        if not failed_task_ids:
            unretried_failures = 0
        else:
            retry_relationships = (
                self.session.query(RetryRelationshipDB)
                .filter(RetryRelationshipDB.task_id.in_(failed_task_ids))
                .all()
            )

            retried_task_ids = {rel.task_id for rel in retry_relationships if rel.total_retries > 0}

            rerun_task_ids = {
                row[0]
                for row in (
                    self.session.query(TaskRerunRelationshipDB.original_task_id)
                    .filter(TaskRerunRelationshipDB.original_task_id.in_(failed_task_ids))
                    .distinct()
                    .all()
                )
            }

            addressed_task_ids = retried_task_ids | rerun_task_ids
            unretried_failures = len(failed_task_ids - addressed_task_ids)

        runtime_p95, runtime_runs = self._runtime_p95(base_query)

        return TaskRegistryStats(
            task_name=task_name,
            total_executions=result.total_executions or 0,
            succeeded=result.succeeded or 0,
            failed=unretried_failures,
            pending=result.pending or 0,
            retried=result.retried or 0,
            avg_runtime=float(result.avg_runtime) if result.avg_runtime else None,
            runtime_p95=runtime_p95,
            runtime_runs=runtime_runs,
            last_execution=result.last_execution,
        )

    @staticmethod
    def _runtime_p95(base_query) -> tuple[float | None, int]:
        """The nearest-rank 95th percentile of succeeded runtimes: the value at rank
        ceil(0.95 n) in runtime order. Two plain queries, the same on every database."""
        succeeded = base_query.filter(
            TaskEventDB.event_type == "task-succeeded", TaskEventDB.runtime.isnot(None)
        )
        n = succeeded.with_entities(func.count(TaskEventDB.id)).scalar() or 0
        if not n:
            return None, 0
        rank = -(-n * 95 // 100)
        row = (
            succeeded.with_entities(TaskEventDB.runtime)
            .order_by(TaskEventDB.runtime.asc())
            .offset(rank - 1)
            .limit(1)
            .first()
        )
        return (float(row[0]) if row and row[0] is not None else None), int(n)

    def get_all_tags(self) -> list[str]:
        """
        Get all unique tags across all tasks.

        Returns:
            Sorted list of unique tags
        """
        tasks = self.session.query(TaskRegistryDB.tags).all()
        all_tags = set()

        for (tags,) in tasks:
            if tags:
                all_tags.update(tags)

        return sorted(all_tags)

    def get_task_timeline(
        self, task_name: str, hours: int = 24, bucket_size_minutes: int = 60
    ) -> TaskTimelineResponse:
        """
        Get execution timeline with time buckets for visualizing task frequency.
        Uses database aggregation for optimal performance.

        Args:
            task_name: The task name to get timeline for
            hours: Number of hours to look back (default: 24)
            bucket_size_minutes: Size of each time bucket in minutes (default: 60)

        Returns:
            TaskTimelineResponse with bucketed execution counts
        """
        end_time = datetime.now(UTC)
        start_time = end_time - timedelta(hours=hours)
        bucket_seconds = bucket_size_minutes * 60
        num_buckets = int((hours * 60) / bucket_size_minutes)

        base_query = self.session.query(TaskEventDB).filter(
            and_(
                TaskEventDB.task_name == task_name,
                TaskEventDB.timestamp >= start_time,
                TaskEventDB.timestamp <= end_time,
            )
        )

        base_query = EnvironmentFilter.apply(base_query, self.active_env)

        from sqlalchemy import ColumnElement, Integer, cast, literal, literal_column
        from sqlalchemy.types import DateTime as SADateTime

        dialect_name = getattr(getattr(self.session.bind, "dialect", None), "name", "sqlite")
        start_time_literal = literal(start_time, type_=SADateTime(timezone=True))

        # Whole seconds since the window start, rounded down: CAST rounds on PostgreSQL
        # and MySQL (SQLite truncates), and MySQL has no julianday().
        seconds_from_start_expr: ColumnElement[float]
        if dialect_name == "postgresql":
            seconds_from_start_expr = func.floor(
                func.extract("epoch", TaskEventDB.timestamp)
                - func.extract("epoch", start_time_literal)
            )
        elif dialect_name in ("mysql", "mariadb"):
            seconds_from_start_expr = func.timestampdiff(
                literal_column("SECOND"), start_time_literal, TaskEventDB.timestamp
            )
        else:
            seconds_from_start_expr = (
                func.julianday(TaskEventDB.timestamp) - func.julianday(start_time_literal)
            ) * 86400

        base_query_cte = base_query.add_columns(
            cast(seconds_from_start_expr, Integer).label("seconds_from_start")
        ).subquery()

        from sqlalchemy import case as sql_case

        bucket_query = (
            self.session.query(
                cast(base_query_cte.c.seconds_from_start // bucket_seconds, Integer).label(
                    "bucket_index"
                ),
                func.sum(
                    sql_case((base_query_cte.c.event_type == "task-received", 1), else_=0)
                ).label("total_executions"),
                func.sum(
                    sql_case((base_query_cte.c.event_type == "task-succeeded", 1), else_=0)
                ).label("succeeded"),
                func.sum(
                    sql_case((base_query_cte.c.event_type == "task-failed", 1), else_=0)
                ).label("failed"),
                func.sum(
                    sql_case((base_query_cte.c.event_type == "task-retried", 1), else_=0)
                ).label("retried"),
            )
            .group_by("bucket_index")
            .all()
        )

        bucket_stats = {
            result.bucket_index: {
                "total_executions": result.total_executions or 0,
                "succeeded": result.succeeded or 0,
                "failed": result.failed or 0,
                "retried": result.retried or 0,
            }
            for result in bucket_query
        }

        timeline_buckets = []
        current_bucket_start = start_time
        bucket_delta = timedelta(minutes=bucket_size_minutes)

        for i in range(num_buckets):
            stats = bucket_stats.get(
                i, {"total_executions": 0, "succeeded": 0, "failed": 0, "retried": 0}
            )

            timeline_buckets.append(
                TimelineBucket(
                    timestamp=current_bucket_start,
                    total_executions=stats["total_executions"],
                    succeeded=stats["succeeded"],
                    failed=stats["failed"],
                    retried=stats["retried"],
                )
            )
            current_bucket_start += bucket_delta

        non_empty_buckets = [b for b in timeline_buckets if b.total_executions > 0]
        logger.info(
            f"Timeline for {task_name}: "
            f"Returning {len(non_empty_buckets)}/{len(timeline_buckets)} non-empty buckets"
        )

        return TaskTimelineResponse(
            task_name=task_name,
            start_time=start_time,
            end_time=end_time,
            bucket_size_minutes=bucket_size_minutes,
            buckets=timeline_buckets,
        )
