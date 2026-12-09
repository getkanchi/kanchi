"""Service for managing daily task statistics."""

import logging
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from database import TaskDailyStatsDB
from models import TaskDailyStatsResponse, TaskEvent

logger = logging.getLogger(__name__)


class DailyStatsService:
    def __init__(self, session: Session):
        self.session = session

    def _get_or_create(self, task_name: str, day: date, timestamp: datetime) -> TaskDailyStatsDB:
        stats = (
            self.session.query(TaskDailyStatsDB)
            .filter(TaskDailyStatsDB.task_name == task_name, TaskDailyStatsDB.date == day)
            .first()
        )

        if not stats:
            stats = TaskDailyStatsDB(
                task_name=task_name,
                date=day,
                total_executions=0,
                succeeded=0,
                failed=0,
                pending=0,
                retried=0,
                revoked=0,
                orphaned=0,
                first_execution=timestamp,
                last_execution=timestamp,
            )
            self.session.add(stats)
        return stats

    def record_orphaned(self, task_name: str, orphaned_at: datetime) -> None:
        """Count one task orphaned on ``orphaned_at``'s UTC day. The caller commits."""
        orphaned_at = orphaned_at.astimezone(UTC) if orphaned_at.tzinfo else orphaned_at
        stats = self._get_or_create(task_name, orphaned_at.date(), orphaned_at)
        self.session.flush()
        # An increment in SQL: the health monitor's thread and the event consumer can both
        # write this row, and the consumer never writes the orphaned column.
        changes: dict[Any, Any] = {
            TaskDailyStatsDB.orphaned: func.coalesce(TaskDailyStatsDB.orphaned, 0) + 1,
            TaskDailyStatsDB.updated_at: datetime.now(UTC),
        }
        self.session.query(TaskDailyStatsDB).filter(TaskDailyStatsDB.id == stats.id).update(
            changes, synchronize_session=False
        )
        self.session.expire(stats)

    def update_daily_stats(self, task_event: TaskEvent):
        event_date = task_event.timestamp.date()
        task_name = task_event.task_name

        stats = self._get_or_create(task_name, event_date, task_event.timestamp)

        event_type = task_event.event_type

        # Before the counters move: the running mean needs the number of runtimes it
        # already holds, which is the number of successes counted so far.
        if event_type == "task-succeeded" and task_event.runtime is not None:
            self._update_runtime_stats(stats, task_event.runtime)

        if event_type == "task-received":
            stats.total_executions += 1
            stats.pending += 1
        elif event_type == "task-succeeded":
            stats.succeeded += 1
            if stats.pending > 0:
                stats.pending -= 1
        elif event_type == "task-failed":
            stats.failed += 1
            if stats.pending > 0:
                stats.pending -= 1
        elif event_type == "task-retried":
            stats.retried += 1
        elif event_type == "task-revoked":
            stats.revoked += 1
            if stats.pending > 0:
                stats.pending -= 1

        # Orphans are counted by record_orphaned when a worker is found gone; task events
        # from Celery never carry the flag.

        event_ts = task_event.timestamp
        if event_ts.tzinfo is None:
            event_ts = event_ts.replace(tzinfo=UTC)

        if stats.first_execution is None:
            stats.first_execution = event_ts
        else:
            first_exec = stats.first_execution
            if first_exec.tzinfo is None:
                first_exec = first_exec.replace(tzinfo=UTC)
            if event_ts < first_exec:
                stats.first_execution = event_ts

        if stats.last_execution is None:
            stats.last_execution = event_ts
        else:
            last_exec = stats.last_execution
            if last_exec.tzinfo is None:
                last_exec = last_exec.replace(tzinfo=UTC)
            if event_ts > last_exec:
                stats.last_execution = event_ts

        stats.updated_at = datetime.now(UTC)

        try:
            self.session.commit()
        except Exception as e:
            logger.error(f"Error updating daily stats for {task_name} on {event_date}: {e}")
            self.session.rollback()
            raise

    def _update_runtime_stats(self, stats: TaskDailyStatsDB, runtime: float):
        """
        Fold one successful execution's runtime into min, max and the running mean.

        Call it before ``succeeded`` is incremented for the same event: ``succeeded``
        is then the number of runtimes already in the mean. Percentiles are not
        computed (that needs every runtime of the day); the p50/p95/p99 columns stay
        empty and the API does not return them.
        """
        if stats.min_runtime is None or runtime < stats.min_runtime:
            stats.min_runtime = runtime
        if stats.max_runtime is None or runtime > stats.max_runtime:
            stats.max_runtime = runtime

        count = stats.succeeded or 0
        if stats.avg_runtime is None or count <= 0:
            stats.avg_runtime = runtime
        else:
            stats.avg_runtime = ((stats.avg_runtime * count) + runtime) / (count + 1)

    def get_daily_stats(
        self,
        task_name: str,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 30,
    ) -> list[TaskDailyStatsResponse]:
        """
        Get daily statistics for a task within a date range.

        Args:
            task_name: The task to get stats for
            start_date: Optional start date (inclusive)
            end_date: Optional end date (inclusive)
            limit: Maximum number of days to return (default: 30)
        """
        query = self.session.query(TaskDailyStatsDB).filter(TaskDailyStatsDB.task_name == task_name)

        if start_date:
            query = query.filter(TaskDailyStatsDB.date >= start_date)
        if end_date:
            query = query.filter(TaskDailyStatsDB.date <= end_date)

        stats = query.order_by(TaskDailyStatsDB.date.desc()).limit(limit).all()
        return [TaskDailyStatsResponse.model_validate(s) for s in stats]

    def get_stats_for_date(
        self, task_name: str, target_date: date
    ) -> TaskDailyStatsResponse | None:
        """Get statistics for a specific task on a specific date."""
        stats = (
            self.session.query(TaskDailyStatsDB)
            .filter(TaskDailyStatsDB.task_name == task_name, TaskDailyStatsDB.date == target_date)
            .first()
        )

        if stats:
            return TaskDailyStatsResponse.model_validate(stats)
        return None

    def get_all_tasks_stats_for_date(self, target_date: date) -> list[TaskDailyStatsResponse]:
        """Get statistics for all tasks on a specific date."""
        stats = (
            self.session.query(TaskDailyStatsDB)
            .filter(TaskDailyStatsDB.date == target_date)
            .order_by(TaskDailyStatsDB.total_executions.desc())
            .all()
        )

        return [TaskDailyStatsResponse.model_validate(s) for s in stats]

    def get_task_trend_summary(self, task_name: str, days: int = 7) -> dict:
        """
        Get a summary of trends for a task over the last N days.

        Returns metrics like:
        - Total executions
        - Success rate
        - Failure rate
        - Average runtime trend
        """
        from datetime import timedelta

        end_date = datetime.now(UTC).date()
        start_date = end_date - timedelta(days=days - 1)

        stats = self.get_daily_stats(task_name, start_date, end_date, limit=days)

        if not stats:
            return {
                "task_name": task_name,
                "days": days,
                "total_executions": 0,
                "avg_success_rate": 0,
                "avg_failure_rate": 0,
                "avg_runtime": None,
            }

        total_executions = sum(s.total_executions for s in stats)
        total_succeeded = sum(s.succeeded for s in stats)
        total_failed = sum(s.failed for s in stats)

        runtimes = [s.avg_runtime for s in stats if s.avg_runtime is not None]
        avg_runtime = sum(runtimes) / len(runtimes) if runtimes else None

        success_rate = (total_succeeded / total_executions * 100) if total_executions > 0 else 0
        failure_rate = (total_failed / total_executions * 100) if total_executions > 0 else 0

        return {
            "task_name": task_name,
            "days": days,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "total_executions": total_executions,
            "total_succeeded": total_succeeded,
            "total_failed": total_failed,
            "avg_success_rate": round(success_rate, 2),
            "avg_failure_rate": round(failure_rate, 2),
            "avg_runtime": avg_runtime,
        }
