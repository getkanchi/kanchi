"""Database models and session management for Kanchi."""

import datetime as dt
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    event,
    text,
    true,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Dialect, Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.expression import ColumnElement, Executable, FromClause
from sqlalchemy.types import TypeEngine


class Base(DeclarativeBase):
    """Declarative base of every Kanchi model."""


def utc_now() -> datetime:
    """Return current UTC time with timezone info."""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """A timezone-aware datetime column that always stores and returns UTC.

    SQLite (and MySQL's DATETIME) keep no offset: SQLAlchemy writes the wall-clock
    digits of an aware value and drops the offset, and reads every value back naive.
    Comparing such a value with ``datetime.now(UTC)`` raises ``TypeError``, and a value
    written with a non-UTC offset is silently shifted. This type converts every bound
    value to UTC (naive values are taken as UTC) and makes every loaded value aware
    UTC, on all three databases.

    The column is ``DateTime(timezone=True)`` (``timestamptz`` on PostgreSQL) except on
    MySQL, where it is ``DATETIME(6)``: a plain ``DATETIME`` has no fractional seconds and
    rounds every value to the nearest second, so events within one second lose their
    order and runtimes computed from timestamps are wrong.
    """

    impl = DateTime
    cache_ok = True

    def __init__(self) -> None:
        super().__init__(timezone=True)

    def load_dialect_impl(self, dialect: Dialect):
        if dialect.name in ("mysql", "mariadb"):
            return dialect.type_descriptor(mysql.DATETIME(fsp=6))
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value, dialect):
        if isinstance(value, datetime):
            return as_utc(value)
        return value

    def process_result_value(self, value, dialect):
        if isinstance(value, datetime):
            return as_utc(value)
        return value


class CurrentTimestamp(ColumnElement[datetime]):
    """``CURRENT_TIMESTAMP`` as a server default for a ``UTCDateTime`` column.

    MySQL refuses ``DATETIME(6) DEFAULT CURRENT_TIMESTAMP``: the default must carry the
    column's precision, ``CURRENT_TIMESTAMP(6)``.
    """

    inherit_cache = True
    type = DateTime(timezone=True)


@compiles(CurrentTimestamp)
def _compile_current_timestamp(element: CurrentTimestamp, compiler: SQLCompiler, **kw) -> str:
    return "CURRENT_TIMESTAMP"


@compiles(CurrentTimestamp, "mysql")
@compiles(CurrentTimestamp, "mariadb")
def _compile_current_timestamp_mysql(element: CurrentTimestamp, compiler: SQLCompiler, **kw) -> str:
    return "CURRENT_TIMESTAMP(6)"


# MySQL's TEXT holds at most 64 KB, and an event with a longer traceback or exception
# failed to save and was lost; MEDIUMTEXT holds 16 MB. MySQL's FLOAT is single precision
# (about seven digits: a runtime of 1234.56789 s came back as 1234.57); DOUBLE matches
# SQLite's REAL and PostgreSQL's FLOAT. Elsewhere the types are unchanged.
LONG_TEXT = Text().with_variant(mysql.MEDIUMTEXT(), "mysql", "mariadb")
DOUBLE_FLOAT = Float().with_variant(mysql.DOUBLE(asdecimal=False), "mysql", "mariadb")

# MySQL's default collation (utf8mb4_0900_ai_ci) compares text without regard to case or
# accents: 'app.tasks.SendEmail' = 'app.tasks.sendemail' and 'Zürich' = 'zurich'. Every
# equality, IN list, join, GROUP BY, DISTINCT and unique index on such a column merged
# values that SQLite and PostgreSQL keep apart, and ingest lost every event of a task
# whose name differed only in case from a registered one (a duplicate key on
# task_registry.name). These collations compare code point by code point and do not pad
# trailing spaces, as SQLite and PostgreSQL do; MariaDB has no utf8mb4_0900_bin.
EXACT_COLLATIONS = {"mysql": "utf8mb4_0900_bin", "mariadb": "utf8mb4_nopad_bin"}


def exact_string(length: int) -> TypeEngine[str]:
    """A VARCHAR for an identifier: compared exactly on every database.

    Use it for values a program writes and the database compares (task ids and names,
    hosts, queues, states, keys, foreign keys). Text that people write and search
    (messages, tracebacks, descriptions, display names) stays a plain ``String`` or
    ``LONG_TEXT``, so it keeps MySQL's case-insensitive collation. Searches use
    ``ilike``, which is case-insensitive on every database and for either kind.
    Only MySQL and MariaDB get a collation; elsewhere this is ``String(length)``.
    """
    column_type: TypeEngine[str] = String(length)
    for dialect_name, collation in EXACT_COLLATIONS.items():
        column_type = column_type.with_variant(
            mysql.VARCHAR(length, collation=collation), dialect_name
        )
    return column_type


def as_utc(dt: datetime | None) -> datetime | None:
    """Return ``dt`` as an aware UTC datetime; naive values are taken to be UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def ensure_utc_isoformat(dt: datetime | None) -> str | None:
    """
    Convert datetime to ISO format string with UTC timezone.
    If datetime is naive, assume it's UTC and add timezone info.
    """
    if dt is None:
        return None
    # If naive (no timezone), treat as UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


class TaskEventColumns:
    """The event columns that ``task_events`` and its per-task snapshot ``task_latest`` share.

    Declarative places a class's own columns before the ones it inherits, so each table keeps
    its column order: its keys first, then these. Indexes differ per table, so each table
    declares its own.
    """

    task_name: Mapped[str | None] = mapped_column(exact_string(255))
    event_type: Mapped[str] = mapped_column(exact_string(50))
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime())
    hostname: Mapped[str | None] = mapped_column(exact_string(255))
    worker_name: Mapped[str | None] = mapped_column(exact_string(255))
    queue: Mapped[str | None] = mapped_column(exact_string(255))
    exchange: Mapped[str | None] = mapped_column(exact_string(255))
    routing_key: Mapped[str | None] = mapped_column(exact_string(255))

    root_id: Mapped[str | None] = mapped_column(exact_string(255))
    parent_id: Mapped[str | None] = mapped_column(exact_string(255))

    args: Mapped[Any | None] = mapped_column(JSON)
    kwargs: Mapped[Any | None] = mapped_column(JSON)
    retries: Mapped[int | None] = mapped_column(Integer, default=0)
    eta: Mapped[str | None] = mapped_column(exact_string(50))
    expires: Mapped[str | None] = mapped_column(exact_string(50))

    result: Mapped[Any | None] = mapped_column(JSON)
    runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    exception: Mapped[str | None] = mapped_column(LONG_TEXT)
    traceback: Mapped[str | None] = mapped_column(LONG_TEXT)

    retry_of: Mapped[str | None] = mapped_column(exact_string(255))
    retried_by: Mapped[str | None] = mapped_column(LONG_TEXT)  # JSON-serialised list of task IDs
    is_retry: Mapped[bool | None] = mapped_column(Boolean, default=False)
    has_retries: Mapped[bool | None] = mapped_column(Boolean, default=False)
    retry_count: Mapped[int | None] = mapped_column(Integer, default=0)

    is_orphan: Mapped[bool | None] = mapped_column(Boolean, default=False)
    orphaned_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TaskEventDB(TaskEventColumns, Base):
    """SQLAlchemy model for task events."""

    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(exact_string(255))

    __table_args__ = (
        Index("ix_task_events_root_id", "root_id"),
        Index("ix_task_events_parent_id", "parent_id"),
        Index("ix_task_events_retry_of", "retry_of"),
        Index("idx_event_type_timestamp", "event_type", "timestamp"),
        Index("idx_recent_events_optimized", "timestamp", "event_type", "task_id"),
        Index("idx_aggregation_optimized", "task_id", "timestamp", "event_type"),
        Index("idx_orphan_lookup", "is_orphan", "orphaned_at"),
        Index("idx_hostname_routing", "hostname", "routing_key", "timestamp"),
        Index("idx_task_name_search", "task_name", "timestamp"),
        Index("idx_retry_tracking", "task_id", "is_retry", "retry_of"),
        Index("idx_routing_key_timestamp", "routing_key", "timestamp"),
        # Created by migration 1c2f3e4d5a67; serves every lookup by task_id.
        Index("idx_task_latest_lookup", "task_id", "timestamp", "id"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "event_type": self.event_type,
            "timestamp": ensure_utc_isoformat(self.timestamp),
            "hostname": self.hostname,
            "worker_name": self.worker_name,
            "queue": self.queue,
            "exchange": self.exchange or "",
            "routing_key": self.routing_key,
            "root_id": self.root_id,
            "parent_id": self.parent_id,
            "args": self.args if self.args is not None else [],
            "kwargs": self.kwargs if self.kwargs is not None else {},
            "retries": self.retries,
            "eta": self.eta,
            "expires": self.expires,
            "result": self.result,
            "runtime": self.runtime,
            "exception": self.exception,
            "traceback": self.traceback,
            "retry_of": self.retry_of,
            "retried_by": json.loads(self.retried_by) if self.retried_by else [],
            "is_retry": self.is_retry,
            "has_retries": self.has_retries,
            "retry_count": self.retry_count,
            "is_orphan": self.is_orphan,
            "orphaned_at": ensure_utc_isoformat(self.orphaned_at),
        }


class TaskProgressDB(Base):
    """History of progress updates per task."""

    __tablename__ = "task_progress_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(exact_string(255))
    task_name: Mapped[str | None] = mapped_column(exact_string(255), index=True)
    progress: Mapped[float] = mapped_column(DOUBLE_FLOAT)
    step_key: Mapped[str | None] = mapped_column(exact_string(255))
    message: Mapped[str | None] = mapped_column(LONG_TEXT)
    meta: Mapped[Any | None] = mapped_column(JSON)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)

    __table_args__ = (Index("idx_progress_task_ts", "task_id", "timestamp"),)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "progress": self.progress,
            "step_key": self.step_key,
            "message": self.message,
            "meta": self.meta or {},
            "timestamp": ensure_utc_isoformat(self.timestamp),
        }


class TaskProgressLatestDB(Base):
    """Snapshot of latest progress per task."""

    __tablename__ = "task_progress_latest"

    task_id: Mapped[str] = mapped_column(exact_string(255), primary_key=True)
    task_name: Mapped[str | None] = mapped_column(exact_string(255), index=True)
    progress: Mapped[float] = mapped_column(DOUBLE_FLOAT)
    step_key: Mapped[str | None] = mapped_column(exact_string(255))
    message: Mapped[str | None] = mapped_column(LONG_TEXT)
    meta: Mapped[Any | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    __table_args__ = (Index("idx_progress_latest_updated", "updated_at"),)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "progress": self.progress,
            "step_key": self.step_key,
            "message": self.message,
            "meta": self.meta or {},
            "timestamp": ensure_utc_isoformat(self.updated_at),
        }


class TaskStepsDB(Base):
    """Latest set of step definitions per task."""

    __tablename__ = "task_steps"

    task_id: Mapped[str] = mapped_column(exact_string(255), primary_key=True)
    task_name: Mapped[str | None] = mapped_column(exact_string(255), index=True)
    steps: Mapped[Any] = mapped_column(JSON, nullable=False)
    defined_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    __table_args__ = (Index("idx_task_steps_defined", "defined_at"),)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "steps": self.steps or [],
            "timestamp": ensure_utc_isoformat(self.defined_at),
        }


class TaskLatestDB(TaskEventColumns, Base):
    """
    Snapshot of the latest event per task for high-performance aggregated queries.

    This keeps only one row per task_id and mirrors the fields needed by the
    recent-events endpoint without requiring window functions over the full
    task_events table.
    """

    __tablename__ = "task_latest"

    task_id: Mapped[str] = mapped_column(exact_string(255), primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer)
    # sort_order places these after the shared columns, where the table has them.
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, sort_order=1)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), sort_order=1)
    resolved_by: Mapped[str | None] = mapped_column(String(255), sort_order=1)

    __table_args__ = (
        Index("idx_task_latest_timestamp", "timestamp", "task_id"),
        Index("idx_task_latest_hostname_ts", "hostname", "timestamp"),
        Index("idx_task_latest_routing_ts", "routing_key", "timestamp"),
        Index("idx_task_latest_event_type_ts", "event_type", "timestamp"),
    )


class TaskResolutionDB(Base):
    """Tracks manual resolution state per task."""

    __tablename__ = "task_resolutions"

    task_id: Mapped[str] = mapped_column(exact_string(255), primary_key=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    resolved_by: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (Index("idx_task_resolved_flag", "resolved"),)


class TaskActionDB(Base):
    """Persisted user-initiated task action activity."""

    __tablename__ = "task_actions"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)
    action_type: Mapped[str] = mapped_column(exact_string(50))
    status: Mapped[str] = mapped_column(exact_string(50))
    initiated_by_user_id: Mapped[str | None] = mapped_column(exact_string(36), index=True)
    initiated_by: Mapped[str | None] = mapped_column(String(255))
    initiated_session_id: Mapped[str | None] = mapped_column(exact_string(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    original_task_ids: Mapped[Any] = mapped_column(JSON, nullable=False)
    selection_size: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_changed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_noop: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_skipped: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    item_failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    summary: Mapped[Any | None] = mapped_column(JSON)

    items: Mapped[list["TaskActionItemDB"]] = relationship(
        back_populates="action", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_task_actions_type_created", "action_type", "created_at"),
        Index("idx_task_actions_session_created", "initiated_session_id", "created_at"),
        Index("idx_task_actions_status_created", "status", "created_at"),
    )


class TaskActionItemDB(Base):
    """Per-task outcome for a persisted task action."""

    __tablename__ = "task_action_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action_id: Mapped[str] = mapped_column(
        exact_string(36), ForeignKey("task_actions.id", ondelete="CASCADE"), index=True
    )
    original_task_id: Mapped[str] = mapped_column(exact_string(255), index=True)
    original_task_name: Mapped[str | None] = mapped_column(exact_string(255))
    outcome: Mapped[str] = mapped_column(exact_string(50), index=True)
    reason_code: Mapped[str | None] = mapped_column(exact_string(100))
    reason: Mapped[str | None] = mapped_column(LONG_TEXT)
    rerun_task_id: Mapped[str | None] = mapped_column(exact_string(255), index=True)
    rerun_task_name: Mapped[str | None] = mapped_column(exact_string(255))
    attempted_task_id: Mapped[str | None] = mapped_column(exact_string(255), index=True)
    submitted_args: Mapped[Any | None] = mapped_column(JSON)
    submitted_kwargs: Mapped[Any | None] = mapped_column(JSON)
    rerun_kind: Mapped[str | None] = mapped_column(exact_string(50), index=True)
    skip_category: Mapped[str | None] = mapped_column(exact_string(50), index=True)
    review_fingerprint: Mapped[str | None] = mapped_column(exact_string(128))
    target_queue: Mapped[str | None] = mapped_column(exact_string(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    action: Mapped["TaskActionDB"] = relationship(back_populates="items")

    __table_args__ = (Index("idx_task_action_items_action_outcome", "action_id", "outcome"),)


class TaskRerunRelationshipDB(Base):
    """Tracks manual rerun lineage separately from Celery/workflow retries."""

    __tablename__ = "task_rerun_relationships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_task_id: Mapped[str] = mapped_column(exact_string(255))
    rerun_task_id: Mapped[str] = mapped_column(exact_string(255), unique=True)
    action_id: Mapped[str | None] = mapped_column(
        exact_string(36), ForeignKey("task_actions.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)
    created_by: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (Index("idx_task_rerun_original_created", "original_task_id", "created_at"),)


class WorkerEventDB(Base):
    """SQLAlchemy model for worker events."""

    __tablename__ = "worker_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hostname: Mapped[str] = mapped_column(exact_string(255))
    event_type: Mapped[str] = mapped_column(exact_string(50))
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    status: Mapped[str | None] = mapped_column(exact_string(50))
    active_tasks: Mapped[Any | None] = mapped_column(JSON)
    processed: Mapped[int | None] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index("idx_worker_status", "hostname", "event_type", "timestamp"),
        Index("idx_worker_heartbeat", "hostname", "timestamp"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "hostname": self.hostname,
            "event_type": self.event_type,
            "timestamp": ensure_utc_isoformat(self.timestamp),
            "status": self.status,
            "active_tasks": self.active_tasks,
            "processed": self.processed,
        }


class RetryRelationshipDB(Base):
    """SQLAlchemy model for retry relationships."""

    __tablename__ = "retry_relationships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(exact_string(255), unique=True, index=True)
    original_id: Mapped[str] = mapped_column(exact_string(255), index=True)
    retry_chain: Mapped[Any | None] = mapped_column(JSON)  # List of task IDs in retry chain
    total_retries: Mapped[int | None] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now
    )

    __table_args__ = (Index("idx_retry_bulk_lookup", "task_id", "original_id"),)


class TaskRegistryDB(Base):
    """SQLAlchemy model for task registry."""

    __tablename__ = "task_registry"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)  # UUID
    name: Mapped[str] = mapped_column(exact_string(255), unique=True, index=True)
    human_readable_name: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(LONG_TEXT)
    tags: Mapped[Any | None] = mapped_column(JSON)  # Array of strings
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)

    __table_args__ = (Index("idx_last_seen", "last_seen"),)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "human_readable_name": self.human_readable_name,
            "description": self.description,
            "tags": self.tags or [],
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
            "first_seen": ensure_utc_isoformat(self.first_seen),
            "last_seen": ensure_utc_isoformat(self.last_seen),
        }


class TaskDailyStatsDB(Base):
    """Daily aggregated statistics per task."""

    __tablename__ = "task_daily_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_name: Mapped[str] = mapped_column(exact_string(255))
    date: Mapped[dt.date] = mapped_column(Date, index=True)

    # Execution counts
    total_executions: Mapped[int | None] = mapped_column(Integer, default=0)
    succeeded: Mapped[int | None] = mapped_column(Integer, default=0)
    failed: Mapped[int | None] = mapped_column(Integer, default=0)
    pending: Mapped[int | None] = mapped_column(Integer, default=0)
    retried: Mapped[int | None] = mapped_column(Integer, default=0)
    revoked: Mapped[int | None] = mapped_column(Integer, default=0)
    orphaned: Mapped[int | None] = mapped_column(Integer, default=0)

    # Performance metrics
    avg_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    min_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    max_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    # Never written (percentiles need every runtime of the day); not returned by the API.
    p50_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    p95_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)
    p99_runtime: Mapped[float | None] = mapped_column(DOUBLE_FLOAT)

    # Timestamps
    first_execution: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_execution: Mapped[datetime | None] = mapped_column(UTCDateTime())

    # Metadata
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    __table_args__ = (Index("idx_unique_task_date", "task_name", "date", unique=True),)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "task_name": self.task_name,
            "date": self.date.isoformat() if self.date else None,
            "total_executions": self.total_executions,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "pending": self.pending,
            "retried": self.retried,
            "revoked": self.revoked,
            "orphaned": self.orphaned,
            "avg_runtime": self.avg_runtime,
            "min_runtime": self.min_runtime,
            "max_runtime": self.max_runtime,
            "first_execution": ensure_utc_isoformat(self.first_execution),
            "last_execution": ensure_utc_isoformat(self.last_execution),
        }


class EnvironmentDB(Base):
    """SQLAlchemy model for environment filters."""

    __tablename__ = "environments"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)  # UUID
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(LONG_TEXT)

    # Filter patterns (JSON arrays of wildcard patterns)
    queue_patterns: Mapped[Any | None] = mapped_column(JSON)  # e.g., ["prod-*", "staging-queue-?"]
    worker_patterns: Mapped[Any | None] = mapped_column(
        JSON
    )  # e.g., ["worker-*.prod.com", "celery@prod-*"]

    # State
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=False)
    is_default: Mapped[bool | None] = mapped_column(Boolean, default=False)

    # Metadata
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index("idx_env_active", "is_active"),
        Index("idx_env_default", "is_default"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "queue_patterns": self.queue_patterns or [],
            "worker_patterns": self.worker_patterns or [],
            "is_active": self.is_active,
            "is_default": self.is_default,
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
        }


class UserDB(Base):
    """SQLAlchemy model for authenticated users."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)
    email: Mapped[str] = mapped_column(exact_string(255), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    provider: Mapped[str] = mapped_column(exact_string(50))
    provider_account_id: Mapped[str | None] = mapped_column(exact_string(255))
    avatar_url: Mapped[str | None] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    sessions: Mapped[list["UserSessionDB"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_users_provider_email", "provider", "email"),
        UniqueConstraint("provider", "provider_account_id", name="uq_users_provider_account"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "provider": self.provider,
            "provider_account_id": self.provider_account_id,
            "avatar_url": self.avatar_url,
            "is_active": self.is_active,
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
            "last_login_at": ensure_utc_isoformat(self.last_login_at),
        }


class UserSessionDB(Base):
    """SQLAlchemy model for anonymous user sessions."""

    __tablename__ = "user_sessions"

    session_id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)  # UUID

    user_id: Mapped[str | None] = mapped_column(
        exact_string(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    auth_provider: Mapped[str | None] = mapped_column(exact_string(50))

    access_token_hash: Mapped[str | None] = mapped_column(exact_string(128), index=True)
    refresh_token_hash: Mapped[str | None] = mapped_column(exact_string(128), index=True)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    refresh_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    token_scopes: Mapped[Any | None] = mapped_column(JSON, default=list)

    # User preferences
    active_environment_id: Mapped[str | None] = mapped_column(
        exact_string(36), index=True
    )  # FK to environments.id (nullable)
    preferences: Mapped[Any | None] = mapped_column(
        JSON, default=dict
    )  # Flexible JSON for various settings

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    last_active: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)

    user: Mapped["UserDB | None"] = relationship(back_populates="sessions")

    __table_args__ = (
        Index("idx_session_last_active", "last_active"),
        Index("idx_session_user", "user_id"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "session_id": self.session_id,
            "active_environment_id": self.active_environment_id,
            "user_id": self.user_id,
            "auth_provider": self.auth_provider,
            "preferences": self.preferences or {},
            "created_at": ensure_utc_isoformat(self.created_at),
            "last_active": ensure_utc_isoformat(self.last_active),
            "access_token_expires_at": ensure_utc_isoformat(self.access_token_expires_at),
            "refresh_token_expires_at": ensure_utc_isoformat(self.refresh_token_expires_at),
            "token_scopes": self.token_scopes or [],
        }


class WorkflowDB(Base):
    """SQLAlchemy model for workflows."""

    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)  # UUID
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(LONG_TEXT)
    enabled: Mapped[bool | None] = mapped_column(Boolean, default=True)

    # Trigger configuration
    trigger_type: Mapped[str] = mapped_column(exact_string(50), index=True)
    trigger_config: Mapped[Any | None] = mapped_column(JSON)

    # Condition filters (JSON)
    conditions: Mapped[Any | None] = mapped_column(JSON)

    # Actions to execute (JSON array)
    actions: Mapped[Any] = mapped_column(JSON, nullable=False)
    circuit_breaker_config: Mapped[Any | None] = mapped_column(JSON)

    # Execution settings
    priority: Mapped[int | None] = mapped_column(Integer, default=100)
    max_executions_per_hour: Mapped[int | None] = mapped_column(Integer)
    cooldown_seconds: Mapped[int | None] = mapped_column(Integer, default=0)

    # Metadata
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)
    created_by: Mapped[str | None] = mapped_column(String(255))

    # Statistics (denormalized for performance)
    execution_count: Mapped[int | None] = mapped_column(Integer, default=0)
    last_executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    success_count: Mapped[int | None] = mapped_column(Integer, default=0)
    failure_count: Mapped[int | None] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index("idx_workflows_enabled_trigger", "enabled", "trigger_type"),
        Index("idx_workflows_priority", "priority"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "enabled": self.enabled,
            "trigger_type": self.trigger_type,
            "trigger_config": self.trigger_config or {},
            "conditions": self.conditions,
            "actions": self.actions,
            "circuit_breaker": self.circuit_breaker_config,
            "priority": self.priority,
            "max_executions_per_hour": self.max_executions_per_hour,
            "cooldown_seconds": self.cooldown_seconds,
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
            "created_by": self.created_by,
            "execution_count": self.execution_count,
            "last_executed_at": ensure_utc_isoformat(self.last_executed_at),
            "success_count": self.success_count,
            "failure_count": self.failure_count,
        }


class WorkflowExecutionDB(Base):
    """SQLAlchemy model for workflow executions."""

    __tablename__ = "workflow_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_id: Mapped[str] = mapped_column(exact_string(36))

    # Trigger context
    triggered_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)
    trigger_type: Mapped[str] = mapped_column(exact_string(50), index=True)
    trigger_event: Mapped[Any] = mapped_column(JSON, nullable=False)

    # Execution status
    status: Mapped[str] = mapped_column(
        exact_string(20)
    )  # "pending", "running", "completed", "failed", "rate_limited"

    # Results
    actions_executed: Mapped[Any | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(LONG_TEXT)
    stack_trace: Mapped[str | None] = mapped_column(LONG_TEXT)

    # Performance
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    circuit_breaker_key: Mapped[str | None] = mapped_column(exact_string(255))

    # Context for debugging
    workflow_snapshot: Mapped[Any | None] = mapped_column(JSON)

    __table_args__ = (
        Index("idx_workflow_exec_workflow_time", "workflow_id", "triggered_at"),
        Index("idx_workflow_exec_status", "status", "triggered_at"),
        Index(
            "idx_workflow_exec_circuit_key", "workflow_id", "circuit_breaker_key", "triggered_at"
        ),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "triggered_at": ensure_utc_isoformat(self.triggered_at),
            "trigger_type": self.trigger_type,
            "trigger_event": self.trigger_event,
            "status": self.status,
            "actions_executed": self.actions_executed,
            "error_message": self.error_message,
            "stack_trace": self.stack_trace,
            "started_at": ensure_utc_isoformat(self.started_at),
            "completed_at": ensure_utc_isoformat(self.completed_at),
            "duration_ms": self.duration_ms,
            "workflow_snapshot": self.workflow_snapshot,
            "circuit_breaker_key": self.circuit_breaker_key,
        }


class ActionConfigDB(Base):
    """SQLAlchemy model for action configurations."""

    __tablename__ = "action_configs"

    id: Mapped[str] = mapped_column(exact_string(36), primary_key=True)  # UUID
    name: Mapped[str] = mapped_column(String(255), unique=True)
    description: Mapped[str | None] = mapped_column(LONG_TEXT)

    # Action type
    action_type: Mapped[str] = mapped_column(exact_string(50))

    # Configuration (encrypted sensitive fields)
    config: Mapped[Any] = mapped_column(JSON, nullable=False)

    # Metadata
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now)
    created_by: Mapped[str | None] = mapped_column(String(255))

    # Usage tracking
    usage_count: Mapped[int | None] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    __table_args__ = (Index("idx_action_configs_action_type", "action_type"),)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "action_type": self.action_type,
            "config": self.config,
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
            "created_by": self.created_by,
            "usage_count": self.usage_count,
            "last_used_at": ensure_utc_isoformat(self.last_used_at),
        }


class AppSettingDB(Base):
    """Key-value application settings stored in the database."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(exact_string(255), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    value_type: Mapped[str] = mapped_column(
        exact_string(50), default="string", server_default="string"
    )
    label: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(LONG_TEXT)
    category: Mapped[str | None] = mapped_column(exact_string(100))
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, server_default=CurrentTimestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, server_default=CurrentTimestamp()
    )

    __table_args__ = (
        Index("idx_app_settings_category", "category"),
        Index("idx_app_settings_updated_at", "updated_at"),
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "key": self.key,
            "value": self.value,
            "value_type": self.value_type,
            "label": self.label,
            "description": self.description,
            "category": self.category,
            "created_at": ensure_utc_isoformat(self.created_at),
            "updated_at": ensure_utc_isoformat(self.updated_at),
        }


# Every Kanchi process runs the migrations at start-up. Two processes that start together
# (replicas, a rolling deploy) would otherwise both see the old revision and both run it.
MIGRATION_LOCK_KEY = 7_406_206_516_243_810_105  # PostgreSQL advisory lock key (bigint)
MIGRATION_LOCK_NAME = "kanchi_migrations"  # MySQL user-level lock name
MIGRATION_LOCK_TIMEOUT_SECONDS = 3600


@contextmanager
def migration_lock(connection: Connection) -> Iterator[None]:
    """Hold a database-wide lock while the migrations run on ``connection``.

    PostgreSQL takes a session-level advisory lock and MySQL a ``GET_LOCK`` named lock; a
    second process waits until the first has finished and then finds nothing left to do.
    Both locks belong to the session, survive the commits that end each statement's
    implicit transaction, and are released if the process dies.

    SQLite's own locking does not cover a migration run: Alembic's DDL commits statement
    by statement there, so two processes both found no alembic_version table and the
    second failed creating it. A file lock on ``<database>.migration-lock`` serialises
    them instead (POSIX only; on Windows SQLite migrations run unlocked, as before).
    """
    dialect = connection.dialect.name
    if dialect == "sqlite":
        with _sqlite_file_lock(connection.engine.url.database):
            yield
        return
    if dialect == "postgresql":
        acquire = text("SELECT pg_advisory_lock(:key)").bindparams(key=MIGRATION_LOCK_KEY)
        release = text("SELECT pg_advisory_unlock(:key)").bindparams(key=MIGRATION_LOCK_KEY)
    elif dialect in ("mysql", "mariadb"):
        acquire = text("SELECT GET_LOCK(:name, :timeout)").bindparams(
            name=MIGRATION_LOCK_NAME, timeout=MIGRATION_LOCK_TIMEOUT_SECONDS
        )
        release = text("SELECT RELEASE_LOCK(:name)").bindparams(name=MIGRATION_LOCK_NAME)
    else:
        yield
        return

    acquired = connection.execute(acquire).scalar()
    # End the implicit transaction so the migrations start their own.
    connection.commit()
    if dialect != "postgresql" and acquired != 1:
        raise RuntimeError(
            f"Could not take the migration lock {MIGRATION_LOCK_NAME!r} within "
            f"{MIGRATION_LOCK_TIMEOUT_SECONDS} s; another Kanchi process may be migrating."
        )
    try:
        yield
    finally:
        if connection.in_transaction():
            connection.rollback()
        connection.execute(release)
        connection.commit()


@contextmanager
def _sqlite_file_lock(database: str | None) -> Iterator[None]:
    """Hold an exclusive advisory lock on a file next to a SQLite database file."""
    try:
        import fcntl
    except ImportError:  # Windows
        fcntl = None  # type: ignore[assignment]
    if fcntl is None or not database or database == ":memory:" or database.startswith("file:"):
        yield
        return
    with open(f"{database}.migration-lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def compare_server_default(
    context,
    inspected_column,
    metadata_column,
    inspected_default: str | None,
    metadata_default,
    rendered_metadata_default: str | None,
) -> bool | None:
    """Alembic ``compare_server_default`` hook: ignore MySQL's spelling of a boolean default.

    MySQL stores ``DEFAULT true`` as ``'1'`` in a ``TINYINT(1)`` column, which Alembic
    reports as a changed default. Everything else is left to Alembic (``None``).
    """
    if context.dialect.name not in ("mysql", "mariadb") or not isinstance(
        metadata_column.type, Boolean
    ):
        return None
    booleans = {"'1'": "true", "1": "true", "'0'": "false", "0": "false"}
    inspected = booleans.get((inspected_default or "").lower())
    rendered = (rendered_metadata_default or "").strip("'").lower()
    rendered = booleans.get(rendered, rendered)
    if inspected is not None and inspected == rendered:
        return False
    return None


def _configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
    """Put every new SQLite connection in write-ahead-log mode.

    In the default rollback-journal mode a reader holds a shared lock that blocks the
    writer, so one slow dashboard query or a retention run stalls event ingest. In WAL
    mode readers and the single writer do not block each other. synchronous=NORMAL is
    the documented safe setting for WAL (a power loss can drop the last commits, never
    corrupt the file). The journal mode is stored in the database file; an in-memory
    database ignores it.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def _use_utc_session(dbapi_connection, _connection_record, dialect_name: str) -> None:
    """Make a new PostgreSQL or MySQL connection run in UTC.

    The server's own setting decides otherwise, and it is often the host's local zone.
    On PostgreSQL the session time zone decides how a value converts between
    ``timestamp`` and ``timestamptz`` (a comparison or an insert across the two), and
    on MySQL it decides what ``CURRENT_TIMESTAMP`` writes into a ``DATETIME``, which
    Kanchi reads back as UTC. The statement is committed at once: a ``SET`` inside a
    transaction that the pool later rolls back would be undone.
    """
    if dialect_name == "postgresql":
        statement = "SET TIME ZONE 'UTC'"
    elif dialect_name in ("mysql", "mariadb"):
        statement = "SET time_zone = '+00:00'"
    else:
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(statement)
    finally:
        cursor.close()
    dbapi_connection.commit()


def insert_ignoring_duplicates(
    table: FromClause, dialect_name: str, key: Sequence[str]
) -> Executable:
    """An INSERT for ``table`` that skips each row whose unique ``key`` already exists.

    The database decides what "exists" means, by the key's collation, so a caller that
    checked for the row in Python first cannot fail on a duplicate it did not foresee.
    On MySQL the existing row is left exactly as it was (a no-op assignment of the key's
    first column to itself), never given the new row's spelling.
    """
    # Callers pass a model's __table__, which SQLAlchemy types as FromClause.
    table = cast(Table, table)
    if dialect_name == "sqlite":
        return sqlite_insert(table).on_conflict_do_nothing(index_elements=list(key))
    if dialect_name == "postgresql":
        return postgresql_insert(table).on_conflict_do_nothing(index_elements=list(key))
    if dialect_name in ("mysql", "mariadb"):
        return mysql_insert(table).on_duplicate_key_update({key[0]: table.c[key[0]]})
    raise NotImplementedError(f"no insert that ignores duplicates for {dialect_name}")


def dumps_json(value: Any) -> str:
    """Serialise a JSON column value with non-ASCII characters kept as they are.

    The default (``ensure_ascii``) stores "Zürich" as "Z\\u00fcrich". MySQL parses JSON and
    keeps the character, but SQLite and PostgreSQL's ``json`` keep the escaped text, so
    searching task arguments for "Zürich" found nothing there. A value that cannot be
    encoded as UTF-8 (a lone surrogate) keeps the escaped form.
    """
    text_value = json.dumps(value, ensure_ascii=False)
    try:
        text_value.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value)
    return text_value


# Database URL schemes Kanchi installs drivers for and is tested with. MariaDB through
# PyMySQL works too (the MySQL code paths cover it) and is accepted without being advertised.
SUPPORTED_DATABASE_SCHEMES = {
    "sqlite",
    "sqlite+pysqlite",
    "postgresql",
    "postgresql+psycopg2",
    "postgresql+psycopg",
    "mysql+pymysql",
    "mariadb+pymysql",
}
SUPPORTED_DATABASE_FORMS = (
    "sqlite:///path, postgresql:// (psycopg2), postgresql+psycopg:// (psycopg 3) "
    "or mysql+pymysql:// (PyMySQL)"
)


class UnsupportedDatabaseURL(ValueError):
    """DATABASE_URL names a database or driver Kanchi does not ship. One-line message."""


def check_database_url(database_url: str) -> None:
    """Raise UnsupportedDatabaseURL, naming the supported forms, for a URL that cannot work.

    Without this, ``mysql://`` (SQLAlchemy's default MySQL driver, mysqlclient, is not
    installed) and async drivers such as ``mysql+aiomysql://`` failed at start with a bare
    ``ModuleNotFoundError``. A synchronous driver someone installed themselves keeps
    working; Kanchi is tested only with the supported forms.
    """
    try:
        url = make_url(database_url)
    except ArgumentError as exc:
        raise UnsupportedDatabaseURL(
            f"DATABASE_URL is not a database URL. Use {SUPPORTED_DATABASE_FORMS}."
        ) from exc
    scheme = url.drivername
    if scheme in SUPPORTED_DATABASE_SCHEMES:
        return
    try:
        dialect = url.get_dialect()
        if getattr(dialect, "is_async", False):
            problem = "an async driver, which Kanchi cannot use"
        else:
            dialect.import_dbapi()
            return
    except Exception:  # pylint: disable=broad-except - unknown dialect or missing driver
        problem = "a driver Kanchi does not ship"
    family = scheme.split("+", 1)[0]
    hint = ""
    if family in ("mysql", "mariadb"):
        hint = " For MySQL write mysql+pymysql:// instead."
    elif family in ("postgresql", "postgres"):
        hint = " For PostgreSQL write postgresql:// or postgresql+psycopg:// instead."
    raise UnsupportedDatabaseURL(
        f"DATABASE_URL uses {scheme}://, {problem}. Use {SUPPORTED_DATABASE_FORMS}.{hint}"
    )


def create_database_engine(database_url: str, **kwargs: Any) -> Engine:
    """Create an engine for a Kanchi database, the same way for every caller.

    Every engine that touches a Kanchi database (the app, the migrations, the tests)
    goes through here, so all of them run PostgreSQL and MySQL sessions in UTC and write
    JSON the same way.
    """
    check_database_url(database_url)
    kwargs.setdefault("json_serializer", dumps_json)
    engine = create_engine(database_url, **kwargs)
    dialect_name = engine.dialect.name
    if dialect_name != "sqlite":
        event.listen(
            engine,
            "connect",
            lambda dbapi_connection, record: _use_utc_session(
                dbapi_connection, record, dialect_name
            ),
        )
    return engine


class DatabaseManager:
    """Manage database connections and sessions."""

    def __init__(self, database_url: str):
        self.database_url = database_url
        is_sqlite = database_url.startswith("sqlite")

        if is_sqlite:
            # Use NullPool to create a new connection per thread
            # This prevents thread-safety issues and segfaults with SQLite
            self.engine = create_database_engine(
                database_url,
                poolclass=NullPool,  # No connection pooling - new connection per use
                pool_pre_ping=True,
                echo=False,
                connect_args={
                    "check_same_thread": False,  # Allow cross-thread usage
                    "timeout": 30.0,  # Wait up to 30s for database locks
                },
                # Use SQLite's default isolation level (DEFERRED)
                # READ UNCOMMITTED is not properly supported by SQLite
            )
            event.listen(self.engine, "connect", _configure_sqlite_connection)
        else:
            self.engine = create_database_engine(
                database_url,
                pool_size=20,
                max_overflow=30,
                pool_recycle=3600,
                pool_timeout=30,
                pool_pre_ping=True,
                echo=False,
            )

        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

    def run_migrations(self):
        """Run Alembic migrations to upgrade database to latest version."""
        import os

        from alembic import command
        from alembic.config import Config as AlembicConfig

        current_dir = os.path.dirname(os.path.abspath(__file__))
        alembic_ini_path = os.path.join(current_dir, "alembic.ini")
        alembic_cfg = AlembicConfig(alembic_ini_path)
        # Passed as an attribute, not an ini option: options go through configparser
        # interpolation, which fails on a "%" in the URL. env.py reads it from here.
        alembic_cfg.attributes["database_url"] = self.database_url
        command.upgrade(alembic_cfg, "head")

    @contextmanager
    def get_session(self) -> Iterator[Session]:
        """Get a database session context manager."""
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
