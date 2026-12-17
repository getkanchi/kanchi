"""The dashboard overview counts runs per bucket and compares them with earlier days.

The usual range is where a measurement was in the same window on each of the last 7 days.
It exists only when Kanchi holds at least three such days; otherwise the overview says how
many it has and gives no band, so the dashboard never compares with a range it made up.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from database import AppSettingDB, TaskLatestDB
from models import AppSettingUpdate
from services.app_config_service import RETENTION_TASK_SUCCESSFUL_DAYS_KEY, AppConfigService
from services.overview_service import (
    FAILING_TASK_LIMIT,
    MIN_HISTORY_DAYS,
    OverviewService,
    _unusual_since,
)
from tests.base import DatabaseTestCase

NOW = datetime(2026, 12, 16, 14, 0, 0, tzinfo=UTC)


class OverviewTestCase(DatabaseTestCase):
    maintain_task_latest = True

    def run_task(
        self,
        task_id: str,
        at: datetime,
        *,
        state: str = "task-succeeded",
        name: str = "tasks.send_mail",
        runtime: float | None = 1.0,
        exception: str | None = None,
    ) -> None:
        self.create_task_event_db(
            task_id=task_id,
            task_name=name,
            event_type="task-received",
            timestamp=at - timedelta(seconds=2),
        )
        outcome: dict[str, Any] = {"exception": exception}
        if state == "task-succeeded":
            outcome["runtime"] = runtime
        self.create_task_event_db(
            task_id=task_id, task_name=name, event_type=state, timestamp=at, **outcome
        )

    def overview(self, range_key: str = "1h", now: datetime = NOW, tz: str | None = None):
        return OverviewService(self.session).overview(range_key, now=now, tz=tz)  # type: ignore[arg-type]


class TestOverviewCounts(OverviewTestCase):
    def test_each_run_counts_once_in_the_bucket_it_finished_in(self):
        # 1h in one-minute buckets that follow the clock: 13:01 up to the one now is in, 14:00.
        self.run_task("a", NOW - timedelta(minutes=58, seconds=30))
        self.run_task("b", NOW - timedelta(minutes=10, seconds=1))
        self.run_task("c", NOW - timedelta(minutes=10, seconds=1), state="task-failed")
        self.run_task("old", NOW - timedelta(minutes=61))
        self.create_task_event_db(
            task_id="running", event_type="task-started", timestamp=NOW - timedelta(minutes=5)
        )

        result = self.overview("1h")

        self.assertEqual(len(result.succeeded), 60)
        self.assertEqual(result.succeeded[0], 1)
        self.assertEqual(result.succeeded[48], 1)
        self.assertEqual(result.failed.values[48], 1)
        self.assertEqual(sum(result.succeeded), 2)
        self.assertEqual(result.failed.total, 1)
        self.assertEqual(result.processed.total, 3)
        self.assertEqual(result.start, NOW - timedelta(minutes=59))
        self.assertEqual(result.end, NOW)
        self.assertEqual(result.bucket_minutes, 1)

    def test_runtime_p95_is_the_nearest_rank(self):
        for i in range(1, 21):
            self.run_task(f"r{i}", NOW - timedelta(minutes=30, seconds=i), runtime=float(i))
        self.run_task("alone", NOW - timedelta(minutes=5, seconds=30), runtime=0.5)

        result = self.overview("1h")

        # 20 runs: rank ceil(0.95 * 20) = 19.
        self.assertEqual(result.runtime_p95.values[28], 19.0)
        self.assertEqual(result.runtime_p95.values[53], 0.5)
        self.assertIsNone(result.runtime_p95.values[0])
        # 21 runs over the hour: rank ceil(19.95) = 20, the second slowest.
        self.assertEqual(result.runtime_p95.total, 19.0)


class TestOverviewHistory(OverviewTestCase):
    def test_no_band_without_enough_earlier_days(self):
        self.run_task("first", NOW - timedelta(days=1, minutes=90))
        self.run_task("now", NOW - timedelta(minutes=3), state="task-failed")

        result = self.overview("1h")

        self.assertEqual(result.failed.history_days, 1)
        self.assertLess(result.failed.history_days, MIN_HISTORY_DAYS)
        self.assertIsNone(result.failed.band)
        self.assertIsNone(result.failed.usual)
        self.assertIsNone(result.runtime_p95.band)
        self.assertIsNone(result.tasks[0].record)

    def test_band_is_lowest_to_highest_at_this_time_on_the_last_seven_days(self):
        self.run_task("origin", NOW - timedelta(days=9))
        for day in range(1, 8):
            # Day d had d failures and one success at 13:30, and a runtime of d seconds.
            for n in range(day):
                self.run_task(
                    f"d{day}-{n}",
                    NOW - timedelta(days=day, minutes=30),
                    state="task-failed",
                )
            self.run_task(f"d{day}-ok", NOW - timedelta(days=day, minutes=30), runtime=day)
        self.run_task("today", NOW - timedelta(minutes=30), state="task-failed")

        result = self.overview("1h")

        self.assertEqual(result.failed.history_days, 7)
        band = result.failed.band
        assert band is not None
        # 13:30 is bucket 29; its band takes 13:29 to 13:31 on each day, where most were empty.
        self.assertEqual((band[29].low, band[29].high), (0, 7))
        self.assertEqual((band[30].low, band[30].high), (0, 7))
        self.assertEqual((band[31].low, band[31].high), (0, 0))
        usual = result.failed.usual
        assert usual is not None
        self.assertEqual((usual.low, usual.median, usual.high), (1, 4, 7))
        processed = result.processed.usual
        assert processed is not None
        self.assertEqual((processed.low, processed.high), (2, 8))
        runtime_band = result.runtime_p95.band
        assert runtime_band is not None
        self.assertEqual((runtime_band[29].low, runtime_band[29].high), (1.0, 7.0))
        self.assertIsNone(runtime_band[10])

    def test_history_starts_with_the_earliest_run_kanchi_holds(self):
        self.run_task("origin", NOW - timedelta(days=4, hours=2))
        self.run_task("now", NOW - timedelta(minutes=3))

        result = self.overview("1h")

        # Windows start at 13:01 on each earlier day; 4 days back is still after the origin.
        self.assertEqual(result.processed.history_days, 4)
        self.assertIsNotNone(result.processed.band)

    def test_history_stops_where_retention_deletes_runs(self):
        AppConfigService(self.session).upsert_setting(
            RETENTION_TASK_SUCCESSFUL_DAYS_KEY, AppSettingUpdate(value=4)
        )
        self.session.commit()
        settings = self.session.query(AppSettingDB).count()
        self.run_task("origin", NOW - timedelta(days=20))
        self.run_task("now", NOW - timedelta(minutes=3))

        result = self.overview("1h")

        # 13:01 three days ago is within four days of now; four days ago is not.
        self.assertEqual(result.runtime_p95.history_days, 3)
        self.assertEqual(result.processed.history_days, 3)
        self.assertEqual(result.failed.history_days, 7)
        # Reading the policy writes nothing.
        self.assertEqual(self.session.query(AppSettingDB).count(), settings)

    def test_seven_days_has_no_band(self):
        self.run_task("origin", NOW - timedelta(days=30))
        self.run_task("now", NOW - timedelta(minutes=3))

        result = self.overview("7d")

        self.assertEqual(len(result.succeeded), 84)
        self.assertEqual(result.bucket_minutes, 120)
        self.assertEqual(result.processed.history_days, 0)
        self.assertIsNone(result.processed.band)


class TestFailingTasks(OverviewTestCase):
    def test_failing_tasks_most_unusual_first_with_their_record(self):
        self.run_task("origin", NOW - timedelta(days=9))
        for day in range(1, 8):
            # usual: fails 3 times in this hour every day.
            for n in range(3):
                self.run_task(
                    f"u{day}-{n}",
                    NOW - timedelta(days=day, minutes=20),
                    state="task-failed",
                    name="tasks.usual",
                )
            # rare: failed once, two days ago.
            if day == 2:
                self.run_task(
                    "rare-old",
                    NOW - timedelta(days=day, minutes=20),
                    state="task-failed",
                    name="tasks.rare",
                )
        # usual fails twice now, at another minute than on earlier days: that minute alone is
        # beyond its record, the hour is not, so the task is usual and has no "since".
        for n in range(2):
            self.run_task(
                f"u-now-{n}", NOW - timedelta(minutes=50), state="task-failed", name="tasks.usual"
            )
        for n in range(5):
            self.run_task(
                f"rare-now-{n}",
                NOW - timedelta(minutes=40 - n),
                state="task-failed",
                name="tasks.rare",
                exception=f"TimeoutError: call {n}",
            )
        self.create_task_event_db(
            task_id="lost",
            task_name="tasks.lost",
            event_type="task-started",
            timestamp=NOW - timedelta(minutes=15),
            is_orphan=True,
            orphaned_at=NOW - timedelta(minutes=12),
        )

        # handled: never failed before, but someone resolved both failures.
        for n in range(2):
            self.run_task(
                f"handled-{n}",
                NOW - timedelta(minutes=8),
                state="task-failed",
                name="tasks.handled",
            )
            self.session.get(TaskLatestDB, f"handled-{n}").resolved = True
        self.session.commit()

        result = self.overview("1h")

        # Unusual failures first, then orphaned runs, then the usual and the resolved.
        names = [(t.task_name, t.kind, t.count, t.record, t.unresolved) for t in result.tasks]
        self.assertEqual(
            names,
            [
                ("tasks.rare", "failed", 5, 1, 5),
                ("tasks.lost", "orphaned", 1, None, 1),
                ("tasks.handled", "failed", 2, 0, 0),
                ("tasks.usual", "failed", 2, 3, 2),
            ],
        )
        rare = result.tasks[0]
        self.assertEqual(rare.latest_task_id, "rare-now-4")
        self.assertEqual(rare.exception, "TimeoutError: call 4")
        self.assertEqual(rare.first_at, NOW - timedelta(minutes=40))
        self.assertEqual(rare.last_at, NOW - timedelta(minutes=36))
        self.assertEqual(rare.unresolved, 5)
        self.assertEqual(sum(rare.buckets), 5)
        # Every bucket from 13:20 to 13:24 held more than ever around that time: since 13:20.
        self.assertEqual(rare.unusual_since, NOW - timedelta(minutes=40))
        self.assertEqual(rare.count_since, 5)
        self.assertIsNone(result.tasks[3].unusual_since)
        self.assertEqual(result.tasks[1].first_at, NOW - timedelta(minutes=12))
        self.assertIsNone(result.tasks[1].exception)


class TestUnusualSince(OverviewTestCase):
    def test_the_latest_stretch_with_short_gaps(self):
        start = NOW - timedelta(minutes=13)
        # Earlier days: one failure in bucket 5 every day, so the record is 1 in buckets 4 to 6.
        days = [[0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0]] * 3
        current = [1, 0, 0, 0, 0, 0, 2, 1, 0, 0, 0, 3, 4]

        since, count = _unusual_since(current, days, start, 60)

        # Unusual: 0, 6, 7, 11 and 12. Three quiet buckets (8 to 10) do not end the stretch;
        # five (1 to 5) do, so bucket 0 is an earlier, separate one.
        self.assertEqual(since, start + timedelta(minutes=6))
        self.assertEqual(count, 2 + 1 + 3 + 4)

    def test_nothing_unusual(self):
        self.assertIsNone(_unusual_since([1, 0], [[1, 0]] * 3, NOW, 60))


BERLIN = ZoneInfo("Europe/Berlin")


def berlin(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=BERLIN).astimezone(UTC)


class TestTimeZones(OverviewTestCase):
    def test_thirty_days_are_local_days_across_a_clock_change(self):
        # 10 November, 15:00 in Berlin. The 30 days start on 12 October, in summer time;
        # 25 October is 25 hours long.
        now = berlin(2026, 11, 10, 15, 0)
        self.run_task("before", berlin(2026, 10, 11, 23, 30))
        self.run_task("first", berlin(2026, 10, 12, 0, 30))
        self.run_task("long-day", berlin(2026, 10, 25, 23, 30))
        self.run_task("next-day", berlin(2026, 10, 26, 0, 30), state="task-failed")
        self.run_task("today", berlin(2026, 11, 10, 0, 10))

        result = self.overview("30d", now=now, tz="Europe/Berlin")

        self.assertEqual(result.timezone, "Europe/Berlin")
        self.assertEqual(result.bucket_minutes, 1440)
        self.assertEqual(len(result.succeeded), 30)
        self.assertEqual(result.bucket_dates[0], date(2026, 10, 12))
        self.assertEqual(result.bucket_dates[13], date(2026, 10, 25))
        self.assertEqual(result.bucket_dates[-1], date(2026, 11, 10))
        self.assertEqual(result.start, berlin(2026, 10, 12, 0, 0))
        self.assertEqual(result.start, datetime(2026, 10, 11, 22, 0, tzinfo=UTC))
        self.assertEqual(result.succeeded[0], 1)
        # 23:30 on the long day is still that day, 00:30 after it the next one.
        self.assertEqual(result.succeeded[13], 1)
        self.assertEqual(result.failed.values[14], 1)
        self.assertEqual(result.succeeded[29], 1)
        self.assertEqual(sum(result.succeeded), 3)
        self.assertEqual(result.processed.total, 4)

    def test_thirty_days_have_no_band_and_no_record(self):
        # Runs on every one of the last 40 days: still nothing to compare a month with.
        for day in range(40):
            self.run_task(f"ok-{day}", NOW - timedelta(days=day, hours=1))
            self.run_task(
                f"bad-{day}",
                NOW - timedelta(days=day, hours=2),
                state="task-failed",
                name="tasks.flaky",
            )

        result = self.overview("30d")

        for series in (result.failed, result.processed, result.runtime_p95):
            self.assertEqual(series.history_days, 0)
            self.assertIsNone(series.band)
            self.assertIsNone(series.usual)
        [flaky] = result.tasks
        self.assertIsNone(flaky.record)
        self.assertIsNone(flaky.unusual_since)
        self.assertEqual(flaky.count, sum(flaky.buckets))
        self.assertEqual(len(flaky.buckets), 30)
        # UTC days without a time zone: today, 16 December, is the last one.
        self.assertEqual(result.timezone, "UTC")
        self.assertEqual(result.bucket_dates[-1], date(2026, 12, 16))
        self.assertEqual(result.start, datetime(2026, 11, 17, tzinfo=UTC))

    def test_an_unknown_time_zone_is_utc(self):
        for name in ("Mars/Olympus_Mons", "../../etc/passwd", ""):
            result = self.overview("24h", tz=name)
            self.assertEqual(result.timezone, "UTC")
            self.assertEqual(result.start, NOW - timedelta(hours=23, minutes=40))

    def test_clock_buckets_start_at_round_local_times(self):
        # 14:00 UTC is 19:30 in India: 20-minute buckets start at 19:20 local, 13:50 UTC.
        result = self.overview("24h", tz="Asia/Kolkata")
        self.assertEqual(result.start, datetime(2026, 12, 15, 14, 10, tzinfo=UTC))
        self.assertIsNone(result.bucket_dates)
        # Two-hour buckets in Berlin start at even hours there, so midnight starts one.
        result = self.overview("7d", tz="Europe/Berlin")
        local = result.start.astimezone(BERLIN)
        self.assertEqual((local.hour % 2, local.minute), (0, 0))


class TestFailingTaskTotal(OverviewTestCase):
    def test_the_total_counts_the_tasks_beyond_the_limit(self):
        for n in range(FAILING_TASK_LIMIT + 3):
            self.run_task(
                f"f{n}", NOW - timedelta(minutes=5), state="task-failed", name=f"tasks.t{n:02d}"
            )

        result = self.overview("1h")

        self.assertEqual(len(result.tasks), FAILING_TASK_LIMIT)
        self.assertEqual(result.tasks_total, FAILING_TASK_LIMIT + 3)

    def test_the_total_is_the_list_when_nothing_is_cut(self):
        self.run_task("f", NOW - timedelta(minutes=5), state="task-failed")
        self.assertEqual(self.overview("1h").tasks_total, 1)
        self.assertEqual(
            OverviewService(self.session).overview("1h", now=NOW + timedelta(days=60)).tasks_total,
            0,
        )  # type: ignore[arg-type]
