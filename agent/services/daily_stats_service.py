"""Service for managing daily task statistics."""

import logging
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Float, Integer, and_, bindparam, case, func, insert, or_, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from constants import EventType
from database import TaskDailyStatsDB, UTCDateTime, as_utc
from models import TaskDailyStatsResponse, TaskEvent

logger = logging.getLogger(__name__)

# Change in the pending count per event type.
_PENDING_DELTA = {
    EventType.TASK_RECEIVED.value: 1,
    EventType.TASK_SUCCEEDED.value: -1,
    EventType.TASK_FAILED.value: -1,
    EventType.TASK_REVOKED.value: -1,
}
_COUNTER = {
    EventType.TASK_SUCCEEDED.value: "succeeded",
    EventType.TASK_FAILED.value: "failed",
    EventType.TASK_RETRIED.value: "retried",
    EventType.TASK_REVOKED.value: "revoked",
}


class _DayTotals:
    """What a batch adds to one task's statistics for one day."""

    __slots__ = (
        "received",
        "succeeded",
        "failed",
        "retried",
        "revoked",
        "pending_sum",
        "pending_low",
        "runtime_count",
        "runtime_sum",
        "runtime_min",
        "runtime_max",
        "first",
        "last",
    )

    def __init__(self) -> None:
        self.received = self.succeeded = self.failed = self.retried = self.revoked = 0
        # Prefix sums of the pending changes: the clamped walk from any start value p
        # ends at max(p + pending_sum, pending_sum - pending_low).
        self.pending_sum = 0
        self.pending_low = 0
        self.runtime_count = 0
        self.runtime_sum = 0.0
        self.runtime_min: float | None = None
        self.runtime_max: float | None = None
        self.first: datetime | None = None
        self.last: datetime | None = None

    def add(self, event_type: str, runtime: float | None, timestamp: datetime) -> None:
        if event_type == EventType.TASK_RECEIVED.value:
            self.received += 1
        counter = _COUNTER.get(event_type)
        if counter:
            setattr(self, counter, getattr(self, counter) + 1)
        delta = _PENDING_DELTA.get(event_type)
        if delta is not None:
            self.pending_sum += delta
            self.pending_low = min(self.pending_low, self.pending_sum)
        if event_type == EventType.TASK_SUCCEEDED.value and runtime is not None:
            self.runtime_count += 1
            self.runtime_sum += runtime
            self.runtime_min = (
                runtime if self.runtime_min is None else min(self.runtime_min, runtime)
            )
            self.runtime_max = (
                runtime if self.runtime_max is None else max(self.runtime_max, runtime)
            )
        self.first = timestamp if self.first is None else min(self.first, timestamp)
        self.last = timestamp if self.last is None else max(self.last, timestamp)

    def parameters(self, task_name: str, day: date) -> dict[str, Any]:
        return {
            "k_task_name": task_name,
            "k_date": day,
            "d_received": self.received,
            "d_succeeded": self.succeeded,
            "d_failed": self.failed,
            "d_retried": self.retried,
            "d_revoked": self.revoked,
            "d_pending_sum": self.pending_sum,
            # The lowest value the walk can end at: pending_sum - min(0, lowest prefix).
            "d_pending_floor": self.pending_sum - self.pending_low,
            "d_rt_count": self.runtime_count,
            "d_rt_sum": self.runtime_sum,
            "d_rt_min": self.runtime_min,
            "d_rt_max": self.runtime_max,
            "d_first": self.first,
            "d_last": self.last,
            "d_now": datetime.now(UTC),
        }


def _increment_statement():
    """One UPDATE per task and day; executed with a list of parameter sets."""
    table = TaskDailyStatsDB.__table__
    c = table.c
    rt_count = bindparam("d_rt_count", type_=Integer)
    rt_sum = bindparam("d_rt_sum", type_=Float)
    rt_min = bindparam("d_rt_min", type_=Float)
    rt_max = bindparam("d_rt_max", type_=Float)
    first = bindparam("d_first", type_=UTCDateTime())
    last = bindparam("d_last", type_=UTCDateTime())
    succeeded = func.coalesce(c.succeeded, 0)
    pending = func.coalesce(c.pending, 0) + bindparam("d_pending_sum", type_=Integer)
    pending_floor = bindparam("d_pending_floor", type_=Integer)
    # Ordered: MySQL evaluates SET left to right with the values already assigned, so
    # the mean must read "succeeded" before it is incremented (as PostgreSQL and SQLite
    # always do).
    return (
        update(table)
        .where(and_(c.task_name == bindparam("k_task_name"), c.date == bindparam("k_date")))
        .ordered_values(
            (
                c.avg_runtime,
                case(
                    (rt_count == 0, c.avg_runtime),
                    (or_(c.avg_runtime.is_(None), succeeded <= 0), rt_sum / rt_count),
                    else_=(c.avg_runtime * succeeded + rt_sum) / (succeeded + rt_count),
                ),
            ),
            (
                c.min_runtime,
                case(
                    (rt_count == 0, c.min_runtime),
                    (or_(c.min_runtime.is_(None), rt_min < c.min_runtime), rt_min),
                    else_=c.min_runtime,
                ),
            ),
            (
                c.max_runtime,
                case(
                    (rt_count == 0, c.max_runtime),
                    (or_(c.max_runtime.is_(None), rt_max > c.max_runtime), rt_max),
                    else_=c.max_runtime,
                ),
            ),
            (c.pending, case((pending > pending_floor, pending), else_=pending_floor)),
            (
                c.total_executions,
                func.coalesce(c.total_executions, 0) + bindparam("d_received", type_=Integer),
            ),
            (c.succeeded, succeeded + bindparam("d_succeeded", type_=Integer)),
            (c.failed, func.coalesce(c.failed, 0) + bindparam("d_failed", type_=Integer)),
            (c.retried, func.coalesce(c.retried, 0) + bindparam("d_retried", type_=Integer)),
            (c.revoked, func.coalesce(c.revoked, 0) + bindparam("d_revoked", type_=Integer)),
            (
                c.first_execution,
                case(
                    (or_(c.first_execution.is_(None), first < c.first_execution), first),
                    else_=c.first_execution,
                ),
            ),
            (
                c.last_execution,
                case(
                    (or_(c.last_execution.is_(None), last > c.last_execution), last),
                    else_=c.last_execution,
                ),
            ),
            (c.updated_at, bindparam("d_now", type_=UTCDateTime())),
        )
    )


_INCREMENT = _increment_statement()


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
        """Count one task event. The caller commits."""
        self.apply_events([task_event])
        # The counters were changed in SQL; reload any row this session already holds.
        self.session.expire_all()

    def apply_events(self, task_events: list[TaskEvent]) -> None:
        """Count a batch of task events, in order, with one increment per task and day.

        The counters are summed in memory and applied as ``column = column + n`` (after
        creating missing rows with an insert that ignores conflicts), so a row is
        never read here and another writer, such as orphan marking on the health
        monitor's thread, cannot lose an update. The caller commits.

        Semantics per event are those of counting one event at a time: task-received
        adds an execution and a pending task; success, failure and revocation remove a
        pending task, never below zero; a success's runtime goes into min, max and the
        running mean, weighted by the successes already counted.
        """
        totals: dict[tuple[str, date], _DayTotals] = {}
        for task_event in task_events:
            timestamp = as_utc(task_event.timestamp)
            key = (task_event.task_name, timestamp.date())
            totals.setdefault(key, _DayTotals()).add(
                task_event.event_type, task_event.runtime, timestamp
            )
        if not totals:
            return
        self._ensure_rows(list(totals))
        self.session.execute(
            _INCREMENT,
            [day.parameters(name, day_date) for (name, day_date), day in totals.items()],
        )

    def _ensure_rows(self, keys: list[tuple[str, date]]) -> None:
        table = TaskDailyStatsDB.__table__
        rows = [
            {
                "task_name": name,
                "date": day,
                "total_executions": 0,
                "succeeded": 0,
                "failed": 0,
                "pending": 0,
                "retried": 0,
                "revoked": 0,
                "orphaned": 0,
            }
            for name, day in keys
        ]
        dialect = self.session.get_bind().dialect.name
        if dialect == "sqlite":
            stmt = sqlite_insert(table).on_conflict_do_nothing(index_elements=["task_name", "date"])
        elif dialect == "postgresql":
            stmt = pg_insert(table).on_conflict_do_nothing(index_elements=["task_name", "date"])
        elif dialect in ("mysql", "mariadb"):
            insert_stmt = mysql_insert(table)
            # A no-op update: ON DUPLICATE KEY needs one assignment.
            stmt = insert_stmt.on_duplicate_key_update(task_name=insert_stmt.inserted.task_name)
        else:
            existing = {
                (row.task_name, row.date)
                for row in self.session.query(TaskDailyStatsDB.task_name, TaskDailyStatsDB.date)
                .filter(TaskDailyStatsDB.task_name.in_({name for name, _ in keys}))
                .all()
            }
            rows = [row for row in rows if (row["task_name"], row["date"]) not in existing]
            if not rows:
                return
            stmt = insert(table)
        self.session.execute(stmt, rows)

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
