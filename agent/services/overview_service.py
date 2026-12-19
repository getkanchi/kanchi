"""The dashboard's measurements, each beside where it usually is at this time of day.

Every number comes from ``task_latest``, one row per run holding its latest event: a run that
finished is counted once, at the time it finished.

The usual range ("the band") is where a measurement was around this time of day on each of the
last 7 days, lowest to highest; its top is the record. A day counts only when Kanchi has data for the
whole of that day's window: the window starts after the earliest run Kanchi still holds and after
the retention cut-off for that kind of run. With fewer than ``MIN_HISTORY_DAYS`` such days there
is no band, so nothing is compared with a range Kanchi does not have.

Buckets follow the clock of the time zone the browser sends: shorter buckets start at round local
times (13:00, 13:20, ...), and the 30-day range has one bucket per local day, midnight to midnight,
including the 23- and 25-hour days of a daylight-saving change.
"""

import logging
import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Integer, and_, case, cast, func, literal, or_
from sqlalchemy.orm import Query, Session

from database import TaskLatestDB
from models import (
    DashboardOverview,
    FailingTaskOverview,
    OverviewRange,
    OverviewSeries,
    UsualRange,
)
from services.app_config_service import AppConfigService
from services.utils import EnvironmentFilter, seconds_since

logger = logging.getLogger(__name__)

# Range: (buckets, minutes per bucket).
RANGES: dict[str, tuple[int, int]] = {
    "1h": (60, 1),
    "6h": (72, 5),
    "24h": (72, 20),
    "7d": (84, 120),
    "30d": (30, 1440),
}
# A range of a week or more has no earlier day with the same window that does not overlap it,
# so it has no band and nothing on it is red.
NO_HISTORY_RANGES = {"7d", "30d"}
# Ranges whose buckets are local days, midnight to midnight.
DAY_RANGES = {"30d"}
HISTORY_DAYS = 7
# Below this many earlier days a "lowest to highest" range says too little to compare with.
MIN_HISTORY_DAYS = 3
# Failing tasks returned, most unusual first.
FAILING_TASK_LIMIT = 20
# The dashboard shows one line of the exception.
EXCEPTION_CHARS = 300

SUCCEEDED = "task-succeeded"
FAILED = "task-failed"


@dataclass
class _Window:
    start: datetime
    end: datetime
    # Day buckets only: where each bucket after the first starts. Days are not all 24 hours
    # long, so these buckets are found by comparing with each start instead of by division.
    bounds: list[datetime] | None = None


@dataclass
class _TaskRuns:
    count: int = 0
    unresolved: int = 0
    first_at: datetime | None = None
    last_at: datetime | None = None
    buckets: list[int] | None = None


def _zone(name: str | None) -> tuple[tzinfo, str]:
    """The time zone the buckets follow, and its name; UTC when none or an unknown one is given."""
    if name:
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError):
            logger.debug("Unknown time zone %r for the overview, using UTC", name)
    return UTC, "UTC"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _clamp(index: Any, buckets: int) -> int:
    # SQLite's float seconds can put a run on a bucket boundary one bucket off; never outside.
    return min(max(int(index), 0), buckets - 1)


def _usual(values: Iterable[float | None]) -> UsualRange | None:
    known = [v for v in values if v is not None]
    if not known:
        return None
    return UsualRange(low=min(known), high=max(known), median=statistics.median(known))


def _band(history: list[list[Any]], buckets: int) -> list[UsualRange | None]:
    """Per bucket: lowest to highest of the earlier days around this time of day.

    "Around" is the bucket and its two neighbours on each earlier day, so a count of 3 in one
    20-minute bucket is compared with what the hour around it held, not with one sample a day.
    """
    return [
        _usual(day[k] for day in history for k in range(max(0, i - 1), min(buckets, i + 2)))
        for i in range(buckets)
    ]


# An unusual stretch carries on through this many quiet buckets in a row.
SINCE_MAX_GAP = 3


def _unusual_since(
    current: list[int], days: list[list[int]], start: datetime, bucket_seconds: int
) -> tuple[datetime, int] | None:
    """When a task's latest stretch of unusual failures began, and how many failed since.

    A bucket is unusual when it holds more failures than the task had around this time of day
    (that bucket and its neighbours) on any earlier day. The stretch is the latest unusual
    bucket and the unusual buckets before it, with at most ``SINCE_MAX_GAP`` other buckets
    between two of them. None when no bucket is unusual.
    """
    buckets = len(current)
    record = [
        max(
            (day[k] for day in days for k in range(max(0, i - 1), min(buckets, i + 2))),
            default=0,
        )
        for i in range(buckets)
    ]
    unusual = [current[i] > record[i] for i in range(buckets)]
    if not any(unusual):
        return None
    first = last = max(i for i in range(buckets) if unusual[i])
    gap = 0
    for i in range(last - 1, -1, -1):
        if unusual[i]:
            first, gap = i, 0
        else:
            gap += 1
            if gap > SINCE_MAX_GAP:
                break
    return start + timedelta(seconds=first * bucket_seconds), sum(current[first:])


def _day_index(column: Any, bounds: list[datetime], lo: int, hi: int) -> Any:
    """Which of the days lo..hi a timestamp falls in, by halving: bounds[i - 1] starts day i.

    A CASE that halves the days takes about five comparisons a row for 30 days, where one that
    tries each bound in turn takes up to 29, and 30 days of runs are many rows.
    """
    if lo == hi:
        return literal(lo, Integer)
    mid = (lo + hi + 1) // 2
    return case(
        (column < bounds[mid - 1], _day_index(column, bounds, lo, mid - 1)),
        else_=_day_index(column, bounds, mid, hi),
    )


class OverviewService:
    """Counts and runtimes per bucket for the dashboard, with their usual range."""

    def __init__(self, session: Session, active_env: Any = None):
        self.session = session
        self.active_env = active_env
        bind = session.get_bind()
        self.dialect = bind.dialect.name

    def overview(
        self, range_key: OverviewRange, now: datetime | None = None, tz: str | None = None
    ) -> DashboardOverview:
        buckets, minutes = RANGES[range_key]
        end = _aware(now or datetime.now(UTC))
        bucket_seconds = minutes * 60
        zone, zone_name = _zone(tz)
        bucket_dates: list[date] | None = None
        if range_key in DAY_RANGES:
            # One bucket per local day; the last is today, up to now.
            today = end.astimezone(zone).date()
            bucket_dates = [today - timedelta(days=k) for k in range(buckets - 1, -1, -1)]
            starts = [
                datetime.combine(day, time(), tzinfo=zone).astimezone(UTC) for day in bucket_dates
            ]
            current = _Window(starts[0], end, bounds=starts[1:])
        else:
            # Buckets follow the local clock (13:00, 13:20, ...) at its offset now; the last one
            # is the one now falls in, and runs until now.
            offset = (end.astimezone(zone).utcoffset() or timedelta()).total_seconds()
            current_bucket = (
                math.floor((end.timestamp() + offset) / bucket_seconds) * bucket_seconds - offset
            )
            current = _Window(
                datetime.fromtimestamp(current_bucket, UTC)
                - timedelta(seconds=(buckets - 1) * bucket_seconds),
                end,
            )
        start = current.start

        earliest = self._earliest_run() if range_key not in NO_HISTORY_RANGES else None
        successful_days = self._history_days(start, end, earliest, successful=True)
        unsuccessful_days = self._history_days(start, end, earliest, successful=False)
        finished_days = min(successful_days, unsuccessful_days)
        days_needed = max(successful_days, unsuccessful_days)
        # Each earlier day's window ends at the same time of day as this one, so its last
        # bucket is as far along as the current one.
        earlier = [
            _Window(start - timedelta(days=d), end - timedelta(days=d))
            for d in range(1, days_needed + 1)
        ]

        counts = [self._counts(w, buckets, bucket_seconds) for w in [current, *earlier]]
        runtimes = [self._runtime_p95(w, buckets, bucket_seconds) for w in [current, *earlier]]

        succeeded = counts[0][0]

        def count_series(values: list[list[int]], days: int) -> OverviewSeries:
            current: list[float | None] = [float(v) for v in values[0]]
            series = OverviewSeries(values=current, total=sum(values[0]), history_days=days)
            if days >= MIN_HISTORY_DAYS:
                history = values[1 : days + 1]
                series.band = _band(history, buckets)
                series.usual = _usual(sum(day) for day in history)
            return series

        failed = count_series([c[1] for c in counts], unsuccessful_days)
        processed = count_series(
            [[s + f for s, f in zip(c[0], c[1], strict=True)] for c in counts], finished_days
        )

        runtime = OverviewSeries(
            values=runtimes[0][0], total=runtimes[0][1], history_days=successful_days
        )
        if successful_days >= MIN_HISTORY_DAYS:
            history = runtimes[1 : successful_days + 1]
            runtime.band = _band([day[0] for day in history], buckets)
            runtime.usual = _usual(day[1] for day in history)

        tasks, tasks_total = self._failing_tasks(
            current, earlier[:unsuccessful_days], buckets, bucket_seconds
        )

        return DashboardOverview(
            range=range_key,
            start=start,
            end=end,
            bucket_minutes=minutes,
            timezone=zone_name,
            bucket_dates=bucket_dates,
            min_history_days=MIN_HISTORY_DAYS,
            succeeded=succeeded,
            failed=failed,
            processed=processed,
            runtime_p95=runtime,
            tasks=tasks,
            tasks_total=tasks_total,
        )

    # History ----------------------------------------------------------------------------------

    def _earliest_run(self) -> datetime | None:
        earliest = self._scoped(self.session.query(func.min(TaskLatestDB.timestamp))).scalar()
        return _aware(earliest) if earliest is not None else None

    def _history_days(
        self, start: datetime, now: datetime, earliest: datetime | None, *, successful: bool
    ) -> int:
        """Earlier days whose whole window Kanchi has data for, up to ``HISTORY_DAYS``."""
        if earliest is None:
            return 0
        successful_days, unsuccessful_days = AppConfigService(
            self.session
        ).get_task_retention_days()
        keep_days = successful_days if successful else unsuccessful_days
        cutoff = now - timedelta(days=keep_days)
        days = 0
        for d in range(1, HISTORY_DAYS + 1):
            window_start = start - timedelta(days=d)
            if window_start < earliest or window_start < cutoff:
                break
            days = d
        return days

    # Queries ----------------------------------------------------------------------------------

    def _scoped(self, query: Query) -> Query:
        return EnvironmentFilter.apply(query, self.active_env, model=TaskLatestDB)

    def _bucket(self, column: Any, window: _Window, bucket_seconds: int) -> Any:
        """The bucket a timestamp in the window falls in, counted from 0."""
        if window.bounds is not None:
            return _day_index(column, window.bounds, 0, len(window.bounds))
        seconds = cast(seconds_since(column, window.start, self.dialect), Integer)
        return cast(seconds // bucket_seconds, Integer)

    def _counts(
        self, window: _Window, buckets: int, bucket_seconds: int
    ) -> tuple[list[int], list[int]]:
        """Runs that succeeded and failed in each bucket."""
        inner = self._scoped(
            self.session.query(
                TaskLatestDB.event_type.label("event_type"),
                self._bucket(TaskLatestDB.timestamp, window, bucket_seconds).label("bucket"),
            ).filter(
                TaskLatestDB.event_type.in_((SUCCEEDED, FAILED)),
                TaskLatestDB.timestamp >= window.start,
                TaskLatestDB.timestamp < window.end,
            )
        ).subquery()
        bucket = inner.c.bucket
        rows = (
            self.session.query(
                bucket,
                func.sum(case((inner.c.event_type == SUCCEEDED, 1), else_=0)),
                func.sum(case((inner.c.event_type == FAILED, 1), else_=0)),
            )
            .group_by(bucket)
            .all()
        )
        succeeded = [0] * buckets
        failed = [0] * buckets
        for index, ok, bad in rows:
            if index is None:
                continue
            i = _clamp(index, buckets)
            succeeded[i] += int(ok or 0)
            failed[i] += int(bad or 0)
        return succeeded, failed

    def _runtime_p95(
        self, window: _Window, buckets: int, bucket_seconds: int
    ) -> tuple[list[float | None], float | None]:
        """The 95th percentile runtime of runs that succeeded, per bucket and for the window.

        Nearest rank: the value at rank ceil(0.95 n) in runtime order, counted by the database
        with window functions (SQLite 3.25, PostgreSQL, MySQL 8.0 and later).
        """
        inner = self._scoped(
            self.session.query(
                TaskLatestDB.runtime.label("runtime"),
                self._bucket(TaskLatestDB.timestamp, window, bucket_seconds).label("bucket"),
            ).filter(
                TaskLatestDB.event_type == SUCCEEDED,
                TaskLatestDB.runtime.isnot(None),
                TaskLatestDB.timestamp >= window.start,
                TaskLatestDB.timestamp < window.end,
            )
        ).subquery()
        ranked = self.session.query(
            inner.c.bucket,
            inner.c.runtime,
            func.row_number()
            .over(partition_by=inner.c.bucket, order_by=inner.c.runtime)
            .label("rank"),
            func.count().over(partition_by=inner.c.bucket).label("n"),
            func.row_number().over(order_by=inner.c.runtime).label("rank_all"),
            func.count().over().label("n_all"),
        ).subquery()

        def at_p95(rank: Any, n: Any) -> Any:
            # rank == ceil(0.95 n), in integers so every database computes it the same way.
            return and_(rank * 100 >= n * 95, (rank - 1) * 100 < n * 95)

        rows = (
            self.session.query(
                ranked.c.bucket,
                ranked.c.runtime,
                ranked.c.rank,
                ranked.c.n,
                ranked.c.rank_all,
                ranked.c.n_all,
            )
            .filter(
                or_(
                    at_p95(ranked.c.rank, ranked.c.n),
                    at_p95(ranked.c.rank_all, ranked.c.n_all),
                )
            )
            .all()
        )
        values: list[float | None] = [None] * buckets
        total: float | None = None
        for index, runtime, rank, n, rank_all, n_all in rows:
            if rank * 100 >= n * 95 and (rank - 1) * 100 < n * 95 and index is not None:
                values[_clamp(index, buckets)] = float(runtime)
            if rank_all * 100 >= n_all * 95 and (rank_all - 1) * 100 < n_all * 95:
                total = float(runtime)
        return values, total

    def _task_runs(
        self, window: _Window, buckets: int, bucket_seconds: int, *, orphaned: bool
    ) -> dict[str, _TaskRuns]:
        """Failed (or orphaned and unresolved) runs per task name, bucket by bucket."""
        time_column = TaskLatestDB.orphaned_at if orphaned else TaskLatestDB.timestamp
        if orphaned:
            condition = and_(
                TaskLatestDB.is_orphan.is_(True),
                TaskLatestDB.event_type != FAILED,
                TaskLatestDB.resolved.is_(False),
            )
        else:
            condition = TaskLatestDB.event_type == FAILED
        inner = self._scoped(
            self.session.query(
                TaskLatestDB.task_name.label("task_name"),
                TaskLatestDB.resolved.label("resolved"),
                time_column.label("at"),
                self._bucket(time_column, window, bucket_seconds).label("bucket"),
            ).filter(
                condition,
                TaskLatestDB.task_name.isnot(None),
                time_column >= window.start,
                time_column < window.end,
            )
        ).subquery()
        bucket = inner.c.bucket
        rows = (
            self.session.query(
                inner.c.task_name,
                bucket,
                func.count(),
                func.sum(case((inner.c.resolved.is_(True), 0), else_=1)),
                func.min(inner.c.at),
                func.max(inner.c.at),
            )
            .group_by(inner.c.task_name, bucket)
            .all()
        )
        runs: dict[str, _TaskRuns] = {}
        for name, index, count, unresolved, first_at, last_at in rows:
            entry = runs.setdefault(name, _TaskRuns(buckets=[0] * buckets))
            assert entry.buckets is not None
            if index is not None:
                entry.buckets[_clamp(index, buckets)] += int(count)
            entry.count += int(count)
            entry.unresolved += int(unresolved or 0)
            first_at, last_at = _aware(first_at), _aware(last_at)
            entry.first_at = first_at if entry.first_at is None else min(entry.first_at, first_at)
            entry.last_at = last_at if entry.last_at is None else max(entry.last_at, last_at)
        return runs

    def _failed_per_task(
        self, window: _Window, buckets: int, bucket_seconds: int
    ) -> dict[str, list[int]]:
        """Failed runs per task name, bucket by bucket."""
        inner = self._scoped(
            self.session.query(
                TaskLatestDB.task_name.label("task_name"),
                self._bucket(TaskLatestDB.timestamp, window, bucket_seconds).label("bucket"),
            ).filter(
                TaskLatestDB.event_type == FAILED,
                TaskLatestDB.task_name.isnot(None),
                TaskLatestDB.timestamp >= window.start,
                TaskLatestDB.timestamp < window.end,
            )
        ).subquery()
        bucket = inner.c.bucket
        rows = self.session.query(inner.c.task_name, bucket, func.count()).group_by(
            inner.c.task_name, bucket
        )
        result: dict[str, list[int]] = {}
        for name, index, count in rows.all():
            if index is None:
                continue
            result.setdefault(name, [0] * buckets)[_clamp(index, buckets)] += int(count)
        return result

    def _latest(self, name: str, window: _Window, *, orphaned: bool) -> TaskLatestDB | None:
        time_column = TaskLatestDB.orphaned_at if orphaned else TaskLatestDB.timestamp
        query = self.session.query(TaskLatestDB).filter(
            TaskLatestDB.task_name == name,
            time_column >= window.start,
            time_column < window.end,
        )
        if orphaned:
            query = query.filter(
                TaskLatestDB.is_orphan.is_(True),
                TaskLatestDB.event_type != FAILED,
                TaskLatestDB.resolved.is_(False),
            )
        else:
            query = query.filter(TaskLatestDB.event_type == FAILED)
        return self._scoped(query).order_by(time_column.desc()).first()

    def _failing_tasks(
        self, current: _Window, earlier: list[_Window], buckets: int, bucket_seconds: int
    ) -> tuple[list[FailingTaskOverview], int]:
        """The first ``FAILING_TASK_LIMIT`` failing tasks, most unusual first, and how many
        there are in all."""
        failed = self._task_runs(current, buckets, bucket_seconds, orphaned=False)
        orphaned = self._task_runs(current, buckets, bucket_seconds, orphaned=True)

        records: dict[str, int] | None = None
        history: dict[str, list[list[int]]] = {}
        if len(earlier) >= MIN_HISTORY_DAYS:
            records = {}
            for day, window in enumerate(earlier):
                for name, counts in self._failed_per_task(window, buckets, bucket_seconds).items():
                    records[name] = max(records.get(name, 0), sum(counts))
                    history.setdefault(name, [[0] * buckets for _ in earlier])[day] = counts

        # Order: failures beyond their record (or with nothing to compare with) and not all
        # resolved, most unusual first; then orphaned runs, which have no usual; then the rest.
        candidates: list[tuple[int, float, str, str, _TaskRuns, int | None]] = []
        for name, runs in failed.items():
            record = records.get(name, 0) if records is not None else None
            unusual = (runs.count + 1) / ((record or 0) + 1)
            beyond = record is None or runs.count > record
            group = 0 if beyond and runs.unresolved > 0 else 2
            candidates.append((group, unusual, "failed", name, runs, record))
        for name, runs in orphaned.items():
            candidates.append((1, float(runs.count), "orphaned", name, runs, None))
        candidates.sort(key=lambda c: (c[0], -c[1], -c[4].count, c[3]))

        result: list[FailingTaskOverview] = []
        for _, _, kind, name, runs, record in candidates[:FAILING_TASK_LIMIT]:
            since: tuple[datetime, int] | None = None
            # Only a task beyond its record is unusual; a usual one has no "since".
            if record is not None and runs.count > record and runs.buckets is not None:
                days = history.get(name, [[0] * buckets for _ in earlier])
                since = _unusual_since(runs.buckets, days, current.start, bucket_seconds)
            latest = self._latest(name, current, orphaned=kind == "orphaned")
            if latest is None or runs.first_at is None or runs.last_at is None:
                continue
            result.append(
                FailingTaskOverview(
                    task_name=name,
                    kind=kind,  # type: ignore[arg-type]
                    count=runs.count,
                    unresolved=runs.unresolved,
                    record=record,
                    first_at=runs.first_at,
                    last_at=runs.last_at,
                    latest_task_id=latest.task_id,
                    exception=(latest.exception or "")[:EXCEPTION_CHARS] or None,
                    unusual_since=since[0] if since else None,
                    count_since=since[1] if since else None,
                    buckets=runs.buckets or [0] * buckets,
                )
            )
        return result, len(result) + max(0, len(candidates) - FAILING_TASK_LIMIT)
