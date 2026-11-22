"""Database models and session management for Kanchi."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import Session, relationship, sessionmaker
from sqlalchemy.pool import NullPool

Base = declarative_base()


def utc_now():
    """Return current UTC time with timezone info."""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """A timezone-aware datetime column that always stores and returns UTC.

    SQLite (and MySQL's DATETIME) keep no offset: SQLAlchemy writes the wall-clock
    digits of an aware value and drops the offset, and reads every value back naive.
    Comparing such a value with ``datetime.now(UTC)`` raises ``TypeError``, and a value
    written with a non-UTC offset is silently shifted. This type converts every bound
    value to UTC (naive values are taken as UTC) and makes every loaded value aware
    UTC, on all three databases. The DDL is unchanged (``DateTime(timezone=True)``),
    so no migration is needed.
    """

    impl = DateTime
    cache_ok = True

    def __init__(self) -> None:
        super().__init__(timezone=True)

    def process_bind_param(self, value, dialect):
        if isinstance(value, datetime):
            return as_utc(value)
        return value

    def process_result_value(self, value, dialect):
        if isinstance(value, datetime):
            return as_utc(value)
        return value


def as_utc(dt: datetime | None) -> datetime | None:
    """Return ``dt`` as an aware UTC datetime; naive values are taken to be UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def ensure_utc_isoformat(dt: datetime) -> str:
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


class TaskEventDB(Base):
    """SQLAlchemy model for task events."""

    __tablename__ = "task_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(255), nullable=False, index=True)
    task_name = Column(String(255), index=True)
    event_type = Column(String(50), nullable=False, index=True)
    timestamp = Column(type_=UTCDateTime(), nullable=False, index=True)
    hostname = Column(String(255))
    worker_name = Column(String(255))
    queue = Column(String(255))
    exchange = Column(String(255))
    routing_key = Column(String(255))

    root_id = Column(String(255), index=True)
    parent_id = Column(String(255), index=True)

    args = Column(JSON)
    kwargs = Column(JSON)
    retries = Column(Integer, default=0)
    eta = Column(String(50))
    expires = Column(String(50))

    result = Column(JSON)
    runtime = Column(Float)
    exception = Column(Text)
    traceback = Column(Text)

    retry_of = Column(String(255), index=True)
    retried_by = Column(Text)  # JSON serialized list
    is_retry = Column(Boolean, default=False)
    has_retries = Column(Boolean, default=False)
    retry_count = Column(Integer, default=0)

    is_orphan = Column(Boolean, default=False, index=True)
    orphaned_at = Column(type_=UTCDateTime())

    __table_args__ = (
        Index("idx_task_timestamp", "task_id", "timestamp"),
        Index("idx_event_type_timestamp", "event_type", "timestamp"),
        Index("idx_recent_events_optimized", "timestamp", "event_type", "task_id"),
        Index("idx_aggregation_optimized", "task_id", "timestamp", "event_type"),
        Index("idx_orphan_lookup", "is_orphan", "orphaned_at"),
        Index("idx_hostname_routing", "hostname", "routing_key", "timestamp"),
        Index("idx_task_name_search", "task_name", "timestamp"),
        Index("idx_retry_tracking", "task_id", "is_retry", "retry_of"),
        Index("idx_active_tasks", "event_type", "timestamp"),
        Index("idx_routing_key_timestamp", "routing_key", "timestamp"),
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

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(255), nullable=False, index=True)
    task_name = Column(String(255), index=True)
    progress = Column(Float, nullable=False)
    step_key = Column(String(255))
    message = Column(Text)
    meta = Column(JSON)
    timestamp = Column(type_=UTCDateTime(), nullable=False, index=True, default=utc_now)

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

    task_id = Column(String(255), primary_key=True)
    task_name = Column(String(255), index=True)
    progress = Column(Float, nullable=False)
    step_key = Column(String(255))
    message = Column(Text)
    meta = Column(JSON)
    updated_at = Column(type_=UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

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

    task_id = Column(String(255), primary_key=True)
    task_name = Column(String(255), index=True)
    steps = Column(JSON, nullable=False)
    defined_at = Column(type_=UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    __table_args__ = (Index("idx_task_steps_defined", "defined_at"),)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "steps": self.steps or [],
            "timestamp": ensure_utc_isoformat(self.defined_at),
        }


class TaskLatestDB(Base):
    """
    Snapshot of the latest event per task for high-performance aggregated queries.

    This keeps only one row per task_id and mirrors the fields needed by the
    recent-events endpoint without requiring window functions over the full
    task_events table.
    """

    __tablename__ = "task_latest"

    task_id = Column(String(255), primary_key=True)
    event_id = Column(Integer, nullable=False)

    task_name = Column(String(255), index=True)
    event_type = Column(String(50), nullable=False, index=True)
    timestamp = Column(type_=UTCDateTime(), nullable=False, index=True)
    hostname = Column(String(255))
    worker_name = Column(String(255))
    queue = Column(String(255))
    exchange = Column(String(255))
    routing_key = Column(String(255))

    root_id = Column(String(255), index=True)
    parent_id = Column(String(255), index=True)

    args = Column(JSON)
    kwargs = Column(JSON)
    retries = Column(Integer, default=0)
    eta = Column(String(50))
    expires = Column(String(50))

    result = Column(JSON)
    runtime = Column(Float)
    exception = Column(Text)
    traceback = Column(Text)

    retry_of = Column(String(255), index=True)
    retried_by = Column(Text)  # JSON serialized list of task IDs
    is_retry = Column(Boolean, default=False)
    has_retries = Column(Boolean, default=False)
    retry_count = Column(Integer, default=0)

    is_orphan = Column(Boolean, default=False, index=True)
    orphaned_at = Column(type_=UTCDateTime())
    resolved = Column(Boolean, default=False, nullable=False)
    resolved_at = Column(type_=UTCDateTime())
    resolved_by = Column(String(255))

    __table_args__ = (
        Index("idx_task_latest_timestamp", "timestamp", "task_id"),
        Index("idx_task_latest_hostname_ts", "hostname", "timestamp"),
        Index("idx_task_latest_routing_ts", "routing_key", "timestamp"),
        Index("idx_task_latest_event_type_ts", "event_type", "timestamp"),
    )


class TaskResolutionDB(Base):
    """Tracks manual resolution state per task."""

    __tablename__ = "task_resolutions"

    task_id = Column(String(255), primary_key=True)
    resolved = Column(Boolean, default=True, nullable=False)
    resolved_at = Column(type_=UTCDateTime())
    resolved_by = Column(String(255))

    __table_args__ = (Index("idx_task_resolved_flag", "resolved"),)


class TaskActionDB(Base):
    """Persisted user-initiated task action activity."""

    __tablename__ = "task_actions"

    id = Column(String(36), primary_key=True)
    action_type = Column(String(50), nullable=False, index=True)
    status = Column(String(50), nullable=False, index=True)
    initiated_by_user_id = Column(String(36), index=True)
    initiated_by = Column(String(255))
    initiated_session_id = Column(String(36), index=True)
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False, index=True)
    started_at = Column(type_=UTCDateTime())
    completed_at = Column(type_=UTCDateTime(), index=True)
    original_task_ids = Column(JSON, nullable=False)
    selection_size = Column(Integer, default=0, nullable=False)
    item_total = Column(Integer, default=0, nullable=False)
    item_changed = Column(Integer, default=0, nullable=False)
    item_noop = Column(Integer, default=0, nullable=False)
    item_created = Column(Integer, default=0, nullable=False)
    item_skipped = Column(Integer, default=0, nullable=False)
    item_failed = Column(Integer, default=0, nullable=False)
    summary = Column(JSON)

    items = relationship("TaskActionItemDB", back_populates="action", cascade="all, delete-orphan")

    __table_args__ = (
        Index("idx_task_actions_type_created", "action_type", "created_at"),
        Index("idx_task_actions_session_created", "initiated_session_id", "created_at"),
        Index("idx_task_actions_status_created", "status", "created_at"),
    )


class TaskActionItemDB(Base):
    """Per-task outcome for a persisted task action."""

    __tablename__ = "task_action_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    action_id = Column(
        String(36), ForeignKey("task_actions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    original_task_id = Column(String(255), nullable=False, index=True)
    original_task_name = Column(String(255))
    outcome = Column(String(50), nullable=False, index=True)
    reason_code = Column(String(100))
    reason = Column(Text)
    rerun_task_id = Column(String(255), index=True)
    rerun_task_name = Column(String(255))
    attempted_task_id = Column(String(255), index=True)
    submitted_args = Column(JSON)
    submitted_kwargs = Column(JSON)
    rerun_kind = Column(String(50), index=True)
    skip_category = Column(String(50), index=True)
    review_fingerprint = Column(String(128))
    target_queue = Column(String(255))
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    action = relationship("TaskActionDB", back_populates="items")

    __table_args__ = (Index("idx_task_action_items_action_outcome", "action_id", "outcome"),)


class TaskRerunRelationshipDB(Base):
    """Tracks manual rerun lineage separately from Celery/workflow retries."""

    __tablename__ = "task_rerun_relationships"

    id = Column(Integer, primary_key=True, autoincrement=True)
    original_task_id = Column(String(255), nullable=False, index=True)
    rerun_task_id = Column(String(255), nullable=False, unique=True, index=True)
    action_id = Column(String(36), ForeignKey("task_actions.id", ondelete="SET NULL"), index=True)
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False, index=True)
    created_by = Column(String(255))

    __table_args__ = (Index("idx_task_rerun_original_created", "original_task_id", "created_at"),)


class WorkerEventDB(Base):
    """SQLAlchemy model for worker events."""

    __tablename__ = "worker_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    hostname = Column(String(255), nullable=False, index=True)
    event_type = Column(String(50), nullable=False)
    timestamp = Column(type_=UTCDateTime(), nullable=False, index=True)
    status = Column(String(50))
    active_tasks = Column(JSON)
    processed = Column(Integer, default=0)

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

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(255), nullable=False, unique=True, index=True)
    original_id = Column(String(255), nullable=False, index=True)
    retry_chain = Column(JSON)  # List of task IDs in retry chain
    total_retries = Column(Integer, default=0)
    created_at = Column(type_=UTCDateTime(), default=utc_now)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now)

    __table_args__ = (Index("idx_retry_bulk_lookup", "task_id", "original_id"),)


class TaskRegistryDB(Base):
    """SQLAlchemy model for task registry."""

    __tablename__ = "task_registry"

    id = Column(String(36), primary_key=True)  # UUID
    name = Column(String(255), unique=True, nullable=False, index=True)
    human_readable_name = Column(String(255))
    description = Column(Text)
    tags = Column(JSON)  # Array of strings
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    first_seen = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    last_seen = Column(type_=UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        Index("idx_task_name_lookup", "name"),
        Index("idx_last_seen", "last_seen"),
    )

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

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_name = Column(String(255), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)

    # Execution counts
    total_executions = Column(Integer, default=0)
    succeeded = Column(Integer, default=0)
    failed = Column(Integer, default=0)
    pending = Column(Integer, default=0)
    retried = Column(Integer, default=0)
    revoked = Column(Integer, default=0)
    orphaned = Column(Integer, default=0)

    # Performance metrics
    avg_runtime = Column(Float)
    min_runtime = Column(Float)
    max_runtime = Column(Float)
    # Never written (percentiles need every runtime of the day); not returned by the API.
    p50_runtime = Column(Float)
    p95_runtime = Column(Float)
    p99_runtime = Column(Float)

    # Timestamps
    first_execution = Column(type_=UTCDateTime())
    last_execution = Column(type_=UTCDateTime())

    # Metadata
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        Index("idx_unique_task_date", "task_name", "date", unique=True),
        Index("idx_task_name_date_range", "task_name", "date"),
        Index("idx_date_lookup", "date"),
    )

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

    id = Column(String(36), primary_key=True)  # UUID
    name = Column(String(255), unique=True, nullable=False, index=True)
    description = Column(Text)

    # Filter patterns (JSON arrays of wildcard patterns)
    queue_patterns = Column(JSON)  # e.g., ["prod-*", "staging-queue-?"]
    worker_patterns = Column(JSON)  # e.g., ["worker-*.prod.com", "celery@prod-*"]

    # State
    is_active = Column(Boolean, default=False, index=True)
    is_default = Column(Boolean, default=False)

    # Metadata
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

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

    id = Column(String(36), primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(255))
    provider = Column(String(50), nullable=False, index=True)
    provider_account_id = Column(String(255), index=True)
    avatar_url = Column(String(512))
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    last_login_at = Column(type_=UTCDateTime())

    sessions = relationship("UserSessionDB", back_populates="user", cascade="all, delete-orphan")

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

    session_id = Column(String(36), primary_key=True)  # UUID

    user_id = Column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    auth_provider = Column(String(50), index=True)

    access_token_hash = Column(String(128), index=True, nullable=True)
    refresh_token_hash = Column(String(128), index=True, nullable=True)
    access_token_expires_at = Column(type_=UTCDateTime())
    refresh_token_expires_at = Column(type_=UTCDateTime())
    token_scopes = Column(JSON, default=list)

    # User preferences
    active_environment_id = Column(String(36), index=True)  # FK to environments.id (nullable)
    preferences = Column(JSON, default=dict)  # Flexible JSON for various settings

    # Timestamps
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    last_active = Column(
        type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False, index=True
    )

    user = relationship("UserDB", back_populates="sessions")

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

    id = Column(String(36), primary_key=True)  # UUID
    name = Column(String(255), nullable=False)
    description = Column(Text)
    enabled = Column(Boolean, default=True)

    # Trigger configuration
    trigger_type = Column(String(50), nullable=False, index=True)
    trigger_config = Column(JSON)

    # Condition filters (JSON)
    conditions = Column(JSON)

    # Actions to execute (JSON array)
    actions = Column(JSON, nullable=False)
    circuit_breaker_config = Column(JSON)

    # Execution settings
    priority = Column(Integer, default=100, index=True)
    max_executions_per_hour = Column(Integer)
    cooldown_seconds = Column(Integer, default=0)

    # Metadata
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    created_by = Column(String(255))

    # Statistics (denormalized for performance)
    execution_count = Column(Integer, default=0)
    last_executed_at = Column(type_=UTCDateTime())
    success_count = Column(Integer, default=0)
    failure_count = Column(Integer, default=0)

    __table_args__ = (
        Index("idx_workflows_enabled", "enabled"),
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

    id = Column(Integer, primary_key=True, autoincrement=True)
    workflow_id = Column(String(36), nullable=False, index=True)

    # Trigger context
    triggered_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False, index=True)
    trigger_type = Column(String(50), nullable=False, index=True)
    trigger_event = Column(JSON, nullable=False)

    # Execution status
    status = Column(
        String(20), nullable=False, index=True
    )  # "pending", "running", "completed", "failed", "rate_limited"

    # Results
    actions_executed = Column(JSON)
    error_message = Column(Text)
    stack_trace = Column(Text)

    # Performance
    started_at = Column(type_=UTCDateTime())
    completed_at = Column(type_=UTCDateTime())
    duration_ms = Column(Integer)
    circuit_breaker_key = Column(String(255), index=True)

    # Context for debugging
    workflow_snapshot = Column(JSON)

    __table_args__ = (
        Index("idx_workflow_exec_workflow_id", "workflow_id"),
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

    id = Column(String(36), primary_key=True)  # UUID
    name = Column(String(255), unique=True, nullable=False, index=True)
    description = Column(Text)

    # Action type
    action_type = Column(String(50), nullable=False, index=True)

    # Configuration (encrypted sensitive fields)
    config = Column(JSON, nullable=False)

    # Metadata
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    created_by = Column(String(255))

    # Usage tracking
    usage_count = Column(Integer, default=0)
    last_used_at = Column(type_=UTCDateTime())

    __table_args__ = (
        Index("idx_action_configs_action_type", "action_type"),
        Index("idx_action_configs_name", "name"),
    )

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

    key = Column(String(255), primary_key=True)
    value = Column(JSON, nullable=False)
    value_type = Column(String(50), nullable=False, default="string")
    label = Column(String(255))
    description = Column(Text)
    category = Column(String(100))
    created_at = Column(type_=UTCDateTime(), default=utc_now, nullable=False)
    updated_at = Column(type_=UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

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


class DatabaseManager:
    """Manage database connections and sessions."""

    def __init__(self, database_url: str):
        self.database_url = database_url
        is_sqlite = database_url.startswith("sqlite")

        if is_sqlite:
            # Use NullPool to create a new connection per thread
            # This prevents thread-safety issues and segfaults with SQLite
            self.engine = create_engine(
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
            self.engine = create_engine(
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
