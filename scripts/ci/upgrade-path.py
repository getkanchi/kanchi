#!/usr/bin/env python3
"""Upgrade a database that holds data from the released schema to head, and check it.

    agent/.venv/bin/python scripts/ci/upgrade-path.py DATABASE_URL [--events N] [--reset]

1. Migrates an empty database to the released schema (--from, the newest migration on
   main when this was written) and fills every table: N task events (four per task,
   with microseconds, arguments and results), their task_latest snapshots, worker
   heartbeats, and a few hundred rows in every other table. It writes the way the
   released version did: aware UTC datetimes through a session in the server's default
   time zone. Some task names and hosts differ only in case or accent, and so do some
   task_registry names where the released schema allows it (not on MySQL, whose
   case-insensitive unique index refused them).
2. Upgrades one migration at a time to head and prints how long each took.
3. Checks that every table kept its rows and every timestamp its instant, read back
   through a session in a time zone far from UTC, and that the task list and the dashboard
   overview answer (the overview prints its time per range). Before
   the upgrade, PostgreSQL's columns without a time zone hold wall-clock time in the
   database's default zone, so that is how they are read (as migration 2f2c708b40e6
   converts them). Each name or host that differs only in case or accent must find
   exactly its own rows, and task_registry must accept the spellings it refused before.
4. Downgrades to --from one migration at a time, upgrades again, and checks again.

Works on SQLite, PostgreSQL and MySQL. The database must be empty, or pass --reset to
drop every table in it first: use a scratch database. Exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

AGENT_DIR = Path(__file__).resolve().parents[2] / "agent"
sys.path.insert(0, str(AGENT_DIR))
os.chdir(AGENT_DIR)

from alembic import command  # noqa: E402
from alembic.config import Config as AlembicConfig  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import (  # noqa: E402
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    func,
    select,
    text,
)
from sqlalchemy.engine import Engine  # noqa: E402

from database import DatabaseManager, as_utc, create_database_engine  # noqa: E402

# The newest migration on main (1 December 2026), i.e. the schema users run today.
RELEASED_REVISION = "c8a4e7d9b123"
BATCH = 5000
OTHER_ROWS = 200
# A session time zone far from UTC, with a half-hour offset to catch any rounding.
OTHER_TIME_ZONE = {
    "postgresql": "SET TIME ZONE 'Asia/Kolkata'",
    "mysql": "SET time_zone = '+05:30'",
}

# Names and hosts that differ only in case or accent: one value on MySQL before
# migration dfbf8a47aa12, which gives identifier columns a binary collation.
CASE_NAMES = ["app.tasks.SendEmail", "app.tasks.sendemail", "app.tasks.sendémail"]
CASE_HOSTS = ["celery@worker-0", "celery@Worker-0"]
TASK_NAMES = (
    [f"app.tasks.{name}" for name in ("charge_card", "send_email", "build_report")]
    + [f"app.tasks.job_{i}" for i in range(37)]
    + CASE_NAMES
)
HOSTS = [f"celery@worker-{i}" for i in range(12)] + CASE_HOSTS[1:]
QUEUES = ["default", "high", "low", "payments", "reports"]
NOW = datetime.now(UTC)


def alembic_config(url: str) -> AlembicConfig:
    config = AlembicConfig(str(AGENT_DIR / "alembic.ini"))
    config.attributes["database_url"] = url
    return config


def revisions_between(config: AlembicConfig, lower: str) -> list[str]:
    """Revision ids after ``lower`` up to head, oldest first."""
    script = ScriptDirectory.from_config(config)
    return [rev.revision for rev in script.iterate_revisions("heads", lower)][::-1]


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def reflect(engine: Engine) -> MetaData:
    metadata = MetaData()
    metadata.reflect(engine)
    return metadata


# --- data -------------------------------------------------------------------------------


def generic_value(column, i: int) -> Any:
    """A plausible value for any column, unique per ``i`` where a type allows it."""
    column_type = column.type
    if isinstance(column_type, Boolean):
        return i % 3 == 0
    if isinstance(column_type, DateTime):
        return NOW - timedelta(seconds=i * 37, microseconds=(i * 7919) % 1_000_000)
    if isinstance(column_type, Date):
        return (NOW - timedelta(days=i)).date()
    if column_type.__class__.__name__ == "TINYINT":  # MySQL's boolean
        return i % 2
    if isinstance(column_type, Integer):
        return i % 100
    if isinstance(column_type, Float):
        return round((i * 0.137) % 100, 3)
    if isinstance(column_type, JSON) or column_type.__class__.__name__ == "JSON":
        return {"n": i, "tags": ["alpha", "beta"]}
    if isinstance(column_type, Text):
        return f"{column.name} {i} " * 3
    if isinstance(column_type, String):
        value = f"{column.name}-{i}"
        return value[: column_type.length] if column_type.length else value
    raise TypeError(f"no generator for {column.table.name}.{column.name}: {column_type!r}")


def generic_rows(table: Table, count: int, **fixed) -> list[dict[str, Any]]:
    rows = []
    for i in range(count):
        row = {}
        for column in table.columns:
            single_integer_key = isinstance(column.type, Integer) and len(table.primary_key) == 1
            if column.primary_key and single_integer_key:
                continue  # autoincrement
            value = fixed.get(column.name)
            row[column.name] = value(i) if callable(value) else generic_value(column, i)
        rows.append(row)
    return rows


def event_rows(task_count: int) -> tuple[list[dict], list[dict]]:
    """Four events per task, the way Celery reports them, plus each task's last event."""
    rng = random.Random(144)
    events, latest = [], []
    for t in range(task_count):
        task_id = f"{t:08d}-{rng.getrandbits(48):012x}"
        name = rng.choice(TASK_NAMES)
        host = rng.choice(HOSTS)
        queue = rng.choice(QUEUES)
        start = NOW - timedelta(seconds=rng.uniform(0, 30 * 86400))
        failed = rng.random() < 0.05
        args = [rng.randint(1, 10**6), f"customer-{rng.randint(1, 10**5)}"]
        kwargs = {"order_id": rng.randint(1, 10**7), "region": rng.choice(["eu", "us"])}
        for k, event_type in enumerate(
            [
                "task-sent",
                "task-received",
                "task-started",
                "task-failed" if failed else "task-succeeded",
            ]
        ):
            terminal = k == 3
            row = {
                "task_id": task_id,
                "task_name": name,
                "event_type": event_type,
                # Sub-second spacing: four events of one task fall within one second.
                "timestamp": start + timedelta(milliseconds=137 * k + (t % 997)),
                "hostname": "producer-1" if k == 0 else host,
                "worker_name": None if k == 0 else host,
                "queue": queue,
                "exchange": "",
                "routing_key": queue,
                "root_id": task_id,
                "parent_id": None,
                "args": args,
                "kwargs": kwargs,
                "retries": 0,
                "result": {"status": "ok", "rows": t % 50} if terminal and not failed else None,
                "runtime": round(rng.uniform(0.01, 5), 6) if terminal else None,
                "exception": "ValueError('boom')" if terminal and failed else None,
                "traceback": "Traceback (most recent call last):\n  File x\n" * 10
                if terminal and failed
                else None,
                "retry_of": None,
                "retried_by": None,
                "is_retry": False,
                "has_retries": False,
                "retry_count": 0,
                "is_orphan": False,
                "orphaned_at": None,
            }
            events.append(row)
        latest.append({**row, "resolved": False})
    return events, latest


def insert(engine: Engine, table: Table, rows: list[dict]) -> None:
    columns = set(table.columns.keys())
    with engine.begin() as connection:
        for start in range(0, len(rows), BATCH):
            chunk = [
                {k: v for k, v in row.items() if k in columns}
                for row in rows[start : start + BATCH]
            ]
            connection.execute(table.insert(), chunk)


def fill(engine: Engine, events: int) -> dict[str, Any]:
    """Fill every table; return how many events each case-variant name and host has."""
    metadata = reflect(engine)
    tables = metadata.tables
    task_count = max(events // 4, 1)
    event_list, latest_list = event_rows(task_count)
    expected = {
        "task_name": {n: sum(r["task_name"] == n for r in event_list) for n in CASE_NAMES},
        "hostname": {h: sum(r["hostname"] == h for r in event_list) for h in CASE_HOSTS},
    }

    insert(engine, tables["task_events"], event_list)
    with engine.connect() as connection:
        ids = dict(
            connection.execute(
                select(
                    tables["task_events"].c.task_id, func.max(tables["task_events"].c.id)
                ).group_by(tables["task_events"].c.task_id)
            ).all()
        )
    for row in latest_list:
        row["event_id"] = ids[row["task_id"]]
    insert(engine, tables["task_latest"], latest_list)

    insert(
        engine,
        tables["worker_events"],
        generic_rows(
            tables["worker_events"],
            max(events // 10, 1),
            hostname=lambda i: HOSTS[i % len(HOSTS)],
            event_type=lambda i: "worker-heartbeat",
            status=lambda i: "online",
            active_tasks=lambda i: [],
        ),
    )

    # Every other table: a few hundred generic rows, foreign keys pointing at real rows.
    insert(engine, tables["users"], generic_rows(tables["users"], OTHER_ROWS))
    insert(engine, tables["task_actions"], generic_rows(tables["task_actions"], OTHER_ROWS))
    with engine.connect() as connection:
        user_ids = connection.execute(select(tables["users"].c.id)).scalars().all()
        action_ids = connection.execute(select(tables["task_actions"].c.id)).scalars().all()
    references = {
        "user_sessions": {"user_id": lambda i: user_ids[i % len(user_ids)]},
        "task_action_items": {"action_id": lambda i: action_ids[i % len(action_ids)]},
        "task_rerun_relationships": {"action_id": lambda i: action_ids[i % len(action_ids)]},
    }
    # task_registry.name is unique: MySQL's released schema holds one of the spellings.
    registry = CASE_NAMES[:1] if engine.dialect.name in ("mysql", "mariadb") else CASE_NAMES
    references["task_registry"] = {
        "name": lambda i: registry[i] if i < len(registry) else f"name-{i}"
    }
    expected["registry"] = registry
    done = {
        "task_events",
        "task_latest",
        "worker_events",
        "users",
        "task_actions",
        "alembic_version",
    }
    for name, table in sorted(tables.items()):
        if name not in done:
            insert(engine, table, generic_rows(table, OTHER_ROWS, **references.get(name, {})))

    return expected


# --- checks -----------------------------------------------------------------------------


def counts(engine: Engine) -> dict[str, int]:
    metadata = reflect(engine)
    with engine.connect() as connection:
        return {
            name: connection.execute(select(func.count()).select_from(table)).scalar_one()
            for name, table in sorted(metadata.tables.items())
            if name != "alembic_version"
        }


def database_time_zone(engine: Engine) -> ZoneInfo:
    """The zone sessions get by default; a plain session wrote in it (PostgreSQL only)."""
    if engine.dialect.name != "postgresql":
        return ZoneInfo("UTC")
    with engine.connect() as connection:
        zone = connection.execute(
            text("SELECT reset_val FROM pg_settings WHERE name = 'TimeZone'")
        ).scalar()
    return ZoneInfo(zone or "UTC")


def as_instant(value: datetime | None, column, dialect: str, zone: ZoneInfo) -> datetime | None:
    """The instant a stored value means: zone-less PostgreSQL values are in ``zone``."""
    if value is None or value.tzinfo is not None or not isinstance(column.type, DateTime):
        return as_utc(value)
    if dialect == "postgresql" and not column.type.timezone:
        # PostgreSQL resolves a wall-clock time in a daylight-saving fold to the later
        # instant, which is fold=1.
        return value.replace(tzinfo=zone, fold=1).astimezone(UTC)
    return as_utc(value)


def instants(url: str) -> dict[tuple[str, str], dict[Any, datetime | None]]:
    """Every datetime value by table, column and primary key, read in a non-UTC session.

    A plain engine (not Kanchi's, which pins UTC), so the check does not depend on it.
    """
    engine = create_engine(url)
    result: dict[tuple[str, str], dict[Any, datetime | None]] = {}
    try:
        zone = database_time_zone(engine)
        metadata = reflect(engine)
        with engine.connect() as connection:
            statement = OTHER_TIME_ZONE.get(engine.dialect.name)
            if statement:
                connection.execute(text(statement))
            for name, table in sorted(metadata.tables.items()):
                datetime_columns = [c for c in table.columns if isinstance(c.type, DateTime)]
                if not datetime_columns:
                    continue
                key = list(table.primary_key.columns)
                rows = connection.execute(select(*key, *datetime_columns)).all()
                for index, column in enumerate(datetime_columns, start=len(key)):
                    result[(name, column.name)] = {
                        tuple(row[: len(key)]): as_instant(
                            row[index], column, engine.dialect.name, zone
                        )
                        for row in rows
                    }
    finally:
        engine.dispose()
    return result


def compare(label: str, before_counts, before_instants, url: str, engine: Engine) -> None:
    after_counts = counts(engine)
    if after_counts != before_counts:
        raise SystemExit(f"{label}: row counts changed:\n{before_counts}\n{after_counts}")
    after_instants = instants(url)
    if after_instants.keys() != before_instants.keys():
        raise SystemExit(
            f"{label}: datetime columns changed: {after_instants.keys() ^ before_instants.keys()}"
        )
    changed = 0
    for key, values in before_instants.items():
        for pk, value in values.items():
            if after_instants[key].get(pk) != value:
                changed += 1
                if changed <= 5:
                    print(f"  {key} {pk}: {value} -> {after_instants[key].get(pk)}")
    if changed:
        raise SystemExit(f"{label}: {changed} timestamps changed their instant")
    values = sum(len(v) for v in before_instants.values())
    print(f"== {label}: {sum(after_counts.values())} rows and {values} timestamps unchanged")


def check_exact_names(label: str, engine: Engine, expected: dict[str, Any]) -> None:
    """Each case-variant name and host finds exactly its own rows; the registry takes
    every spelling (the ones added here are removed again, so the counts stay)."""
    metadata = reflect(engine)
    events, registry = metadata.tables["task_events"], metadata.tables["task_registry"]
    with engine.begin() as connection:
        for column in ("task_name", "hostname"):
            for value, count in expected[column].items():
                found = connection.execute(
                    select(func.count()).select_from(events).where(events.c[column] == value)
                ).scalar_one()
                if found != count:
                    raise SystemExit(f"{label}: {count} events with {column} {value!r}, {found}")
        missing = [name for name in CASE_NAMES if name not in expected["registry"]]
        if missing:
            connection.execute(
                registry.insert(),
                [
                    {**generic_rows(registry, 1)[0], "id": f"case-{i}", "name": name}
                    for i, name in enumerate(missing)
                ],
            )
        for name in CASE_NAMES:
            found = (
                connection.execute(select(registry.c.name).where(registry.c.name == name))
                .scalars()
                .all()
            )
            if found != [name]:
                raise SystemExit(f"{label}: task_registry name {name!r} found {found}")
        connection.execute(registry.delete().where(registry.c.id.like("case-%")))
    print(
        f"== {label}: {len(CASE_NAMES)} task names and {len(CASE_HOSTS)} hosts that differ "
        "only in case or accent find exactly their own rows"
    )


def list_tasks(url: str, expected_tasks: int) -> None:
    from services.task_service import TaskService

    manager = DatabaseManager(url)
    try:
        with manager.get_session() as session:
            page = TaskService(session).get_recent_events(limit=10)
    finally:
        manager.engine.dispose()
    total = page["pagination"]["total"]
    if total != expected_tasks or len(page["data"]) != 10:
        raise SystemExit(
            f"task list: total {total}, {len(page['data'])} rows; expected {expected_tasks}"
        )
    print(f"== task list: {total} tasks, newest {page['data'][0].timestamp.isoformat()}")


def overview(url: str) -> None:
    """The dashboard's overview answers for every range; prints how long each took."""
    from services.overview_service import RANGES, OverviewService

    manager = DatabaseManager(url)
    try:
        timings = []
        for range_key in RANGES:
            with manager.get_session() as session:
                start = time.perf_counter()
                result = OverviewService(session).overview(range_key, now=NOW)  # type: ignore[arg-type]
                timings.append(f"{range_key} {time.perf_counter() - start:.2f} s")
            if result.processed.total is None or len(result.succeeded) != RANGES[range_key][0]:
                raise SystemExit(f"overview {range_key}: unexpected {result.processed}")
    finally:
        manager.engine.dispose()
    print("== dashboard overview: " + ", ".join(timings))


def timed(action, *args) -> float:
    start = time.perf_counter()
    action(*args)
    return time.perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("url")
    parser.add_argument("--events", type=int, default=20_000)
    parser.add_argument("--from", dest="from_revision", default=RELEASED_REVISION)
    parser.add_argument("--reset", action="store_true", help="drop every table first")
    options = parser.parse_args()

    url = options.url
    engine = create_database_engine(url)
    existing = reflect(engine).tables
    if existing and not options.reset:
        raise SystemExit(
            f"the database has tables ({', '.join(sorted(existing)[:5])}, ...); pass --reset"
        )
    if existing:
        reflect(engine).drop_all(engine)

    config = alembic_config(url)
    steps = revisions_between(config, options.from_revision)
    print(f"== {engine.dialect.name}: {len(steps)} migrations from {options.from_revision} to head")

    seconds = timed(command.upgrade, config, options.from_revision)
    print(f"== released schema built in {seconds:.1f} s")
    # A plain engine, as the released version used: its sessions take the server's zone.
    released_engine = create_engine(url)
    start = time.perf_counter()
    expected = fill(released_engine, options.events)
    seconds = time.perf_counter() - start
    released_engine.dispose()
    before_counts = counts(engine)
    print(
        f"== filled in {seconds:.1f} s: "
        + ", ".join(f"{k} {v}" for k, v in before_counts.items() if v)
    )
    before_instants = instants(url)

    for revision in steps:
        seconds = timed(command.upgrade, config, revision)
        print(f"   upgrade   {revision}  {seconds:7.2f} s")
    assert current_revision(engine) == steps[-1]
    compare("upgrade", before_counts, before_instants, url, engine)
    check_exact_names("upgrade", engine, expected)
    list_tasks(url, before_counts["task_latest"])
    overview(url)

    for revision in reversed([options.from_revision, *steps[:-1]]):
        seconds = timed(command.downgrade, config, revision)
        print(f"   downgrade to {revision}  {seconds:7.2f} s")
    for revision in steps:
        seconds = timed(command.upgrade, config, revision)
        print(f"   upgrade   {revision}  {seconds:7.2f} s")
    compare("downgrade and upgrade again", before_counts, before_instants, url, engine)
    check_exact_names("downgrade and upgrade again", engine, expected)
    list_tasks(url, before_counts["task_latest"])
    engine.dispose()
    print("== ok")


if __name__ == "__main__":
    main()
