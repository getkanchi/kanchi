from datetime import UTC, date, datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from utils.payload_sanitizer import sanitize_payload
from utils.task_payload import decode_args, decode_kwargs


class TaskEvent(BaseModel):
    """Represents a Celery task event"""

    task_id: str
    task_name: str
    event_type: str
    timestamp: datetime
    args: list = Field(default_factory=list)
    kwargs: dict = Field(default_factory=dict)
    retries: int = 0
    eta: str | None = None
    expires: str | None = None
    hostname: str | None = None
    worker_name: str | None = None
    queue: str | None = None
    exchange: str = ""
    routing_key: str = "default"
    root_id: str | None = None
    parent_id: str | None = None
    result: Any | None = None
    runtime: float | None = None
    exception: str | None = None
    traceback: str | None = None
    retry_of: Optional["TaskEvent"] = None
    retried_by: list["TaskEvent"] = Field(default_factory=list)
    is_retry: bool = False
    has_retries: bool = False
    retry_count: int = 0
    rerun_of: Optional["TaskEvent"] = None
    rerun_by: list["TaskEvent"] = Field(default_factory=list)
    is_rerun: bool = False
    has_reruns: bool = False
    rerun_count: int = 0
    is_orphan: bool = False
    orphaned_at: datetime | None = None
    resolved: bool = False
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    submitted_rerun_args: list[Any] | None = None
    submitted_rerun_kwargs: dict[str, Any] | None = None
    submitted_rerun_kind: str | None = None

    model_config = {
        "from_attributes": True,
        "json_encoders": {datetime: lambda v: v.isoformat() if v else None},
    }

    @classmethod
    def from_celery_event(cls, event: dict, task_name: str | None = None) -> "TaskEvent":
        return cls(
            task_id=event.get("uuid", ""),
            task_name=task_name or event.get("name", "unknown"),
            event_type=event.get("type", "unknown"),
            timestamp=datetime.now(UTC),
            args=event.get("args"),
            kwargs=event.get("kwargs"),
            retries=event.get("retries", 0),
            eta=event.get("eta"),
            expires=event.get("expires"),
            hostname=event.get("hostname"),
            queue=event.get("queue"),
            exchange=event.get("exchange") or "",
            routing_key=event.get("routing_key") or "default",
            root_id=event.get("root_id", event.get("uuid", "")),
            parent_id=event.get("parent_id"),
            result=event.get("result"),
            runtime=event.get("runtime"),
            exception=event.get("exception"),
            traceback=event.get("traceback"),
        )

    @field_validator("args", mode="before")
    @classmethod
    def validate_args(cls, v):
        # Celery's argsrepr text, or a stored list; see utils.task_payload for the contract.
        return decode_args(v).value

    @field_validator("kwargs", mode="before")
    @classmethod
    def validate_kwargs(cls, v):
        # A kwargs text that cannot be read becomes one marker object keeping the text.
        return decode_kwargs(v).value

    @field_validator("timestamp", "orphaned_at", "resolved_at", mode="before")
    @classmethod
    def validate_datetime(cls, v):
        if v is None:
            return None
        if isinstance(v, datetime):
            return v if v.tzinfo else v.replace(tzinfo=UTC)
        return v

    @field_validator("result", mode="before")
    @classmethod
    def sanitize_result(cls, v):
        sanitized, _ = sanitize_payload(v)
        return sanitized


TaskEvent.model_rebuild()


class StepDefinition(BaseModel):
    """Single step definition for task progress."""

    key: str
    label: str
    description: str | None = None
    total: int | None = None
    order: int | None = None


class TaskStepsEvent(BaseModel):
    """Progress steps definition event."""

    task_id: str
    task_name: str
    steps: list[StepDefinition]
    timestamp: datetime
    event_type: Literal["kanchi-task-steps"] = "kanchi-task-steps"

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat() if v else None}}


class TaskProgressEvent(BaseModel):
    """Task progress update event."""

    task_id: str
    task_name: str
    progress: float
    timestamp: datetime
    step_key: str | None = None
    message: str | None = None
    meta: dict[str, Any] | None = None
    event_type: Literal["kanchi-task-progress"] = "kanchi-task-progress"

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat() if v else None}}

    @classmethod
    def from_celery_event(cls, event: dict) -> "TaskProgressEvent":
        sanitized_meta, _ = sanitize_payload(event.get("meta"))
        ts_value = event.get("timestamp")
        if isinstance(ts_value, (int, float)):
            ts = datetime.fromtimestamp(ts_value, tz=UTC)
        elif isinstance(ts_value, str):
            try:
                ts = datetime.fromisoformat(ts_value)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
            except Exception:
                ts = datetime.now(UTC)
        else:
            ts = datetime.now(UTC)
        return cls(
            task_id=event.get("task_id", ""),
            task_name=event.get("task_name", ""),
            progress=float(event.get("progress", 0)),
            timestamp=ts,
            step_key=event.get("step_key"),
            message=event.get("message"),
            meta=sanitized_meta if isinstance(sanitized_meta, dict) else None,
        )


class TaskProgressSnapshot(BaseModel):
    """Aggregate view of progress and steps for a task."""

    task_id: str
    latest: TaskProgressEvent | None = None
    steps: list[StepDefinition] = Field(default_factory=list)
    history: list[TaskProgressEvent] = Field(default_factory=list)


class TaskActionType(str, Enum):
    """Supported user-initiated task actions."""

    RERUN = "rerun"
    RESOLVE = "resolve"
    UNRESOLVE = "unresolve"


class TaskActionStatus(str, Enum):
    """Overall persisted status for a task action."""

    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL_SUCCESS = "partial_success"
    FAILED = "failed"


class TaskActionItemOutcome(str, Enum):
    """Per-task outcome for a task action item."""

    PENDING = "pending"
    CHANGED = "changed"
    NOOP = "noop"
    CREATED = "created"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    USER_SKIPPED = "user_skipped"
    BLOCKED_SKIPPED = "blocked_skipped"
    FAILED = "failed"


class RerunReviewState(str, Enum):
    """Availability state for a manual rerun review item."""

    REPLAYABLE = "replayable"
    REPAIRABLE = "repairable"
    BLOCKED = "blocked"


class RerunSubmitDecision(str, Enum):
    """Per-task decision made in the rerun review drawer."""

    SUBMIT = "submit"
    USER_SKIP = "user_skip"
    BLOCKED_SKIP = "blocked_skip"


class RerunKind(str, Enum):
    """Audit category for submitted manual rerun inputs."""

    REPLAY = "replay"
    EDITED_OVERRIDE = "edited_override"
    REPAIRED_OVERRIDE = "repaired_override"


class RerunUnavailableReason(str, Enum):
    """Reasons a task cannot be manually rerun."""

    TASK_NOT_FOUND = "task_not_found"
    MISSING_TASK_NAME = "missing_task_name"
    TRUNCATED_PAYLOAD = "truncated_payload"
    UNPARSEABLE_PAYLOAD = "unparseable_payload"
    MONITOR_UNAVAILABLE = "monitor_unavailable"


class RerunInputIssue(BaseModel):
    """Path-addressed rerun input issue."""

    path: str
    reason_code: str
    message: str


class RerunQueueSource(str, Enum):
    """How Kanchi knows the queue a rerun is sent to (see services.task_dispatcher)."""

    TASK_SENT_EVENT = "task_sent_event"
    KANCHI_RERUN_RECORD = "kanchi_rerun_record"
    ORIGINAL_TASK = "original_task"
    UNKNOWN = "unknown"


class RerunSubmissionTarget(BaseModel):
    """Read-only task identity and routing target for manual rerun submission."""

    task_name: str | None = None
    # The queue the rerun is sent to; null when Kanchi does not know it (queue_source
    # "unknown"): the rerun is then sent without a queue and Celery's default routing applies.
    queue: str | None = None
    routing_key: str | None = None
    exchange: str | None = None
    queue_source: RerunQueueSource | None = None
    note: str | None = None


class RerunInputBaseline(BaseModel):
    """Starting rerun inputs shown to the user."""

    args: list[Any] = Field(default_factory=list)
    kwargs: dict[str, Any] = Field(default_factory=dict)
    source: str = "observed_task_inputs"
    source_version: str | None = None


class TaskActionCreateRequest(BaseModel):
    """Create and execute a task action."""

    action_type: TaskActionType
    task_ids: list[str] = Field(min_length=1)


class RerunPreflightRequest(BaseModel):
    """Preflight manual rerun availability for selected tasks."""

    task_ids: list[str] = Field(min_length=1)


class RerunPreflightItem(BaseModel):
    """Per-task rerun preflight result."""

    task_id: str
    task_name: str | None = None
    ready: bool = False
    review_state: RerunReviewState = RerunReviewState.BLOCKED
    reason_code: str | None = None
    reason: str | None = None
    task: TaskEvent | None = None
    baseline: RerunInputBaseline = Field(default_factory=RerunInputBaseline)
    target: RerunSubmissionTarget = Field(default_factory=RerunSubmissionTarget)
    required_replacements: list[RerunInputIssue] = Field(default_factory=list)
    fingerprint: str | None = None


class RerunPreflightResponse(BaseModel):
    """Rerun preflight summary."""

    total: int
    ready_count: int
    unavailable_count: int
    replayable_count: int = 0
    repairable_count: int = 0
    blocked_count: int = 0
    max_selection_size: int
    items: list[RerunPreflightItem] = Field(default_factory=list)


class RerunSubmitItem(BaseModel):
    """A single rerun review decision submitted by the frontend."""

    task_id: str
    decision: RerunSubmitDecision
    fingerprint: str
    args: list[Any] | None = None
    kwargs: dict[str, Any] | None = None


class RerunSubmitRequest(BaseModel):
    """Submit a manual rerun review."""

    items: list[RerunSubmitItem] = Field(min_length=1)


class TaskActionItem(BaseModel):
    """Per-task action item response."""

    id: int
    action_id: str
    original_task_id: str
    original_task_name: str | None = None
    outcome: TaskActionItemOutcome
    reason_code: str | None = None
    reason: str | None = None
    rerun_task_id: str | None = None
    rerun_task_name: str | None = None
    rerun_task: TaskEvent | None = None
    attempted_task_id: str | None = None
    submitted_args: list[Any] | None = None
    submitted_kwargs: dict[str, Any] | None = None
    rerun_kind: RerunKind | None = None
    skip_category: str | None = None
    review_fingerprint: str | None = None
    target_queue: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {
        "from_attributes": True,
        "json_encoders": {datetime: lambda v: v.isoformat() if v else None},
    }


class TaskActionSummary(BaseModel):
    """Compact persisted task action summary."""

    id: str
    action_type: TaskActionType
    status: TaskActionStatus
    initiated_by_user_id: str | None = None
    initiated_by: str | None = None
    # The initiator's session ID is a credential-like value (it names an auth session), so it
    # is kept for server-side use and never serialised to clients.
    initiated_session_id: str | None = Field(default=None, exclude=True)
    # Set per client (its X-Session-Id, or its WebSocket): true when its session started it.
    initiated_by_current_session: bool = False
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    original_task_ids: list[str] = Field(default_factory=list)
    selection_size: int = 0
    item_total: int = 0
    item_changed: int = 0
    item_noop: int = 0
    item_created: int = 0
    item_skipped: int = 0
    item_failed: int = 0
    summary: dict[str, Any] = Field(default_factory=dict)

    model_config = {
        "from_attributes": True,
        "json_encoders": {datetime: lambda v: v.isoformat() if v else None},
    }


class TaskActionDetail(TaskActionSummary):
    """Task action with item rows and live rerun lifecycle summary."""

    items: list[TaskActionItem] = Field(default_factory=list)
    rerun_lifecycle_counts: dict[str, int] = Field(default_factory=dict)


class TaskActionListResponse(BaseModel):
    """Paginated task action list response."""

    data: list[TaskActionSummary]
    max_selection_size: int


class TaskActionConfigResponse(BaseModel):
    """Limits the UI needs before it builds a task action."""

    max_selection_size: int


class LegacyTaskRetryResponse(BaseModel):
    """Response of the deprecated POST /api/tasks/{task_id}/retry."""

    status: Literal["success"] = "success"
    message: str
    original_task_id: str
    new_task_id: str
    task_name: str
    was_orphaned: bool
    timestamp: str
    # The task action that recorded this rerun.
    action_id: str


class TaskListPagination(BaseModel):
    page: int
    limit: int
    total: int
    total_pages: int
    has_next: bool
    has_prev: bool


class TaskListResponse(BaseModel):
    """One page of the task list (GET /api/events/recent)."""

    data: list[TaskEvent]
    pagination: TaskListPagination


class TaskActionWebSocketEvent(TaskActionDetail):
    """WebSocket message for task action updates."""

    event_type: Literal["kanchi-task-action"] = "kanchi-task-action"


class WorkerInfo(BaseModel):
    """Worker information model"""

    hostname: str
    status: str
    timestamp: datetime
    active_tasks: int = 0
    processed_tasks: int = 0
    sw_ident: str | None = None
    sw_ver: str | None = None
    sw_sys: str | None = None
    loadavg: list[float] | None = None
    freq: float | None = None
    # The queues the worker consumes (its answer to inspect().active_queues(), see
    # queue_monitor.py); None until it answered. Tasks it finished per minute over the last
    # 5 minutes, from events; None when this process does not receive events.
    queues: list[str] | None = None
    tasks_per_minute: float | None = None
    # When Kanchi received its worker-online event (or heard it again after marking it
    # offline); None when Kanchi started after the worker did, or while it is offline.
    online_since: datetime | None = None
    # When Kanchi learned the worker went offline, and how: "shut_down" when the worker
    # said goodbye (worker-offline), "silent" when its heartbeats stopped. None while
    # online. timestamp stays the last time it was heard from.
    offline_since: datetime | None = None
    offline_reason: Literal["shut_down", "silent"] | None = None
    # The heartbeat interval the worker announced (Celery's default 2 s when it did not),
    # the silence after which Kanchi calls its heartbeat late, and after which it marks
    # the worker offline.
    heartbeat_interval_seconds: float = 2.0
    late_after_seconds: float = 15.0
    offline_after_seconds: float = 30.0
    # True when an online worker's heartbeat is overdue at the time of the answer; None
    # when the worker is not online or Kanchi is not receiving events.
    heartbeat_late: bool | None = None

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class WorkerEvent(BaseModel):
    """Worker event model"""

    hostname: str
    event_type: str
    timestamp: datetime
    active: int | None = None
    processed: int | None = None
    pool: dict[str, Any] | None = None
    loadavg: list[float] | None = None
    freq: float | None = None
    sw_ident: str | None = None
    sw_ver: str | None = None
    sw_sys: str | None = None

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }

    @classmethod
    def from_celery_event(cls, event: dict) -> "WorkerEvent":
        """Create WorkerEvent from Celery worker event"""
        event_type = event.get("type", "unknown")

        return cls(
            hostname=event.get("hostname", "unknown"),
            event_type=event_type,
            timestamp=datetime.fromtimestamp(
                event.get("timestamp", datetime.now(UTC).timestamp()), tz=UTC
            ),
            active=event.get("active"),
            processed=event.get("processed"),
            pool=event.get("pool"),
            loadavg=event.get("loadavg"),
            freq=event.get("freq"),
            sw_ident=event.get("sw_ident"),
            sw_ver=event.get("sw_ver"),
            sw_sys=event.get("sw_sys"),
        )


class ConnectionInfo(BaseModel):
    """WebSocket connection info"""

    status: str
    timestamp: datetime
    message: str
    total_connections: int = 0


class SubscriptionResponse(BaseModel):
    """WebSocket subscription response"""

    status: str
    filters: dict
    timestamp: datetime


class LogEntry(BaseModel):
    """Log entry from frontend"""

    level: str
    message: str
    timestamp: datetime | None = None
    context: dict[str, Any] | None = None


class TaskRegistryResponse(BaseModel):
    """Task registry API response model"""

    id: str
    name: str
    human_readable_name: str | None = None
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    first_seen: datetime
    last_seen: datetime

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class TaskRegistryUpdate(BaseModel):
    """Task registry update request model"""

    human_readable_name: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class TaskRegistryStats(BaseModel):
    """Statistics for a specific task"""

    task_name: str
    total_executions: int = 0
    succeeded: int = 0
    failed: int = 0
    pending: int = 0
    retried: int = 0
    avg_runtime: float | None = None
    # The 95th percentile runtime of the runs that succeeded in the window (nearest rank), and
    # how many such runs there were: the run page's "Usual runtime".
    runtime_p95: float | None = None
    runtime_runs: int = 0
    last_execution: datetime | None = None

    class Config:
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat()
                if v and v.tzinfo is None
                else (v.isoformat() if v else None)
            )
        }


class TaskDailyStatsResponse(BaseModel):
    """Daily statistics response model"""

    task_name: str
    date: date
    total_executions: int = 0
    succeeded: int = 0
    failed: int = 0
    pending: int = 0
    retried: int = 0
    revoked: int = 0
    orphaned: int = 0
    avg_runtime: float | None = None
    min_runtime: float | None = None
    max_runtime: float | None = None
    first_execution: datetime | None = None
    last_execution: datetime | None = None

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat()
                if v and v.tzinfo is None
                else (v.isoformat() if v else None)
            ),
            date: lambda v: v.isoformat(),
        }


class EnvironmentResponse(BaseModel):
    """Environment API response model"""

    id: str
    name: str
    description: str | None = None
    queue_patterns: list[str] = Field(default_factory=list)
    worker_patterns: list[str] = Field(default_factory=list)
    is_active: bool = False
    is_default: bool = False
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class EnvironmentCreate(BaseModel):
    """Environment creation request model"""

    name: str
    description: str | None = None
    queue_patterns: list[str] = Field(default_factory=list)
    worker_patterns: list[str] = Field(default_factory=list)
    is_default: bool = False


class EnvironmentUpdate(BaseModel):
    """Environment update request model"""

    name: str | None = None
    description: str | None = None
    queue_patterns: list[str] | None = None
    worker_patterns: list[str] | None = None
    is_default: bool | None = None


class UserSessionResponse(BaseModel):
    """User session API response model"""

    session_id: str
    active_environment_id: str | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    last_active: datetime

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class UserSessionCreate(BaseModel):
    """User session creation request model"""

    session_id: str
    active_environment_id: str | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)


class UserSessionUpdate(BaseModel):
    """User session update request model"""

    active_environment_id: str | None = None
    preferences: dict[str, Any] | None = None


class AppSetting(BaseModel):
    """Database-backed application setting."""

    key: str
    value: Any
    value_type: Literal["string", "number", "boolean", "json"] = "string"
    label: str | None = None
    description: str | None = None
    category: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class AppSettingUpdate(BaseModel):
    """Create/update payload for an application setting."""

    value: Any
    value_type: Literal["string", "number", "boolean", "json"] | None = None
    label: str | None = None
    description: str | None = None
    category: str | None = None


TASK_ISSUE_LOOKBACK_MAX_HOURS = 30 * 24


class TaskIssueConfig(BaseModel):
    """Configuration for the task issue summary section."""

    lookback_hours: int = Field(default=24, ge=1, le=TASK_ISSUE_LOOKBACK_MAX_HOURS)


class DataRetentionConfig(BaseModel):
    """Retention policy for stored operational data."""

    task_successful_days: int = Field(default=14, ge=1, le=3650)
    task_unsuccessful_days: int = Field(default=30, ge=1, le=3650)
    worker_events_days: int = Field(default=30, ge=1, le=3650)
    workflow_executions_days: int = Field(default=30, ge=1, le=3650)
    task_daily_stats_days: int = Field(default=365, ge=1, le=3650)
    inactive_sessions_days: int = Field(default=30, ge=1, le=3650)


class RetentionScheduleConfig(BaseModel):
    """Automatic retention cleanup schedule."""

    enabled: bool = False
    preset: Literal["hourly", "daily", "weekly", "monthly"] = "daily"
    hour: int = Field(default=3, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    weekday: int = Field(default=0, ge=0, le=6)
    month_day: int = Field(default=1, ge=1, le=31)
    timezone: Literal["UTC"] = "UTC"


class RetentionCleanupResult(BaseModel):
    """Result for a single retention target cleanup."""

    key: str
    label: str
    retention_days: int = Field(ge=1)
    deleted: int = Field(ge=0)


class RetentionCleanupResponse(BaseModel):
    """Summary of a retention cleanup run."""

    dry_run: bool = False
    total_deleted: int = Field(ge=0)
    policy: DataRetentionConfig
    results: list[RetentionCleanupResult] = Field(default_factory=list)


class RetentionLastRun(BaseModel):
    """Last automatic retention cleanup run status."""

    status: Literal["never", "success", "error", "running"] = "never"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    total_deleted: int = Field(default=0, ge=0)
    dry_run: bool = False
    error: str | None = None
    results: list[RetentionCleanupResult] = Field(default_factory=list)


class AppConfigSnapshot(BaseModel):
    """Grouped configuration snapshot returned to clients."""

    task_issue_summary: TaskIssueConfig
    data_retention: DataRetentionConfig
    retention_schedule: RetentionScheduleConfig = Field(default_factory=RetentionScheduleConfig)
    retention_last_run: RetentionLastRun = Field(default_factory=RetentionLastRun)


class UserInfo(BaseModel):
    """Authenticated user information returned to clients."""

    id: str
    email: str
    provider: str
    name: str | None = None
    avatar_url: str | None = None


class AuthTokens(BaseModel):
    """Token bundle returned after login/refresh."""

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    refresh_expires_in: int
    session_id: str


class AuthConfigResponse(BaseModel):
    """Backend authentication configuration."""

    auth_enabled: bool
    basic_enabled: bool
    oauth_providers: list[str] = Field(default_factory=list)
    allowed_email_patterns: list[str] = Field(default_factory=list)


class LoginResponse(BaseModel):
    """Login response payload."""

    user: UserInfo
    tokens: AuthTokens
    provider: str


class BasicLoginRequest(BaseModel):
    """Basic authentication request payload."""

    username: str
    password: str
    session_id: str | None = None


class RefreshRequest(BaseModel):
    """Refresh token request payload."""

    refresh_token: str


class LogoutRequest(BaseModel):
    """Logout request payload."""

    session_id: str | None = None


class TimelineBucket(BaseModel):
    """Single time bucket in timeline"""

    timestamp: datetime
    total_executions: int = 0
    succeeded: int = 0
    failed: int = 0
    retried: int = 0

    class Config:
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


class TaskTimelineResponse(BaseModel):
    """Timeline response showing execution frequency over time"""

    task_name: str
    start_time: datetime
    end_time: datetime
    bucket_size_minutes: int
    buckets: list[TimelineBucket]

    class Config:
        json_encoders = {
            datetime: lambda v: (
                v.replace(tzinfo=UTC).isoformat() if v.tzinfo is None else v.isoformat()
            )
        }


OverviewRange = Literal["1h", "6h", "24h", "7d", "30d"]


class UsualRange(BaseModel):
    """Where a measurement was in the same window on each earlier day Kanchi has."""

    low: float
    high: float
    median: float


class OverviewSeries(BaseModel):
    """One measurement over the window, bucket by bucket, beside its usual range.

    ``band`` and ``usual`` are present only when ``history_days`` reaches the minimum the
    service asks for; a bucket's band is null when no earlier day had a value there.
    """

    values: list[float | None]
    total: float | None
    history_days: int
    band: list[UsualRange | None] | None = None
    usual: UsualRange | None = None


class FailingTaskOverview(BaseModel):
    """A task with failed or orphaned runs in the window."""

    task_name: str
    kind: Literal["failed", "orphaned"]
    count: int
    unresolved: int
    # The most runs of this kind in the same window on any earlier day; null without history.
    record: int | None = None
    first_at: datetime
    last_at: datetime
    latest_task_id: str
    exception: str | None = None
    buckets: list[int]
    # Failures beyond their record only: when the latest stretch of buckets holding more failures
    # than around this time on any earlier day began, and how many failed since then.
    unusual_since: datetime | None = None
    count_since: int | None = None


class DashboardOverview(BaseModel):
    """The dashboard's measurements for one time range."""

    range: OverviewRange
    start: datetime
    end: datetime
    # The length of a bucket; on the 30-day range a day, which may be 23 or 25 hours long.
    bucket_minutes: int
    # The time zone whose clock the buckets follow (the one asked for, or UTC).
    timezone: str
    # Day buckets only: the local date each bucket covers, midnight to midnight.
    bucket_dates: list[date] | None
    min_history_days: int
    succeeded: list[int]
    failed: OverviewSeries
    processed: OverviewSeries
    runtime_p95: OverviewSeries
    # The first failing tasks, most unusual first; ``tasks_total`` counts all of them.
    tasks: list[FailingTaskOverview]
    tasks_total: int


class PingMessage(BaseModel):
    """WebSocket ping message"""

    type: Literal["ping"] = "ping"


class PongResponse(BaseModel):
    """WebSocket pong response"""

    type: Literal["pong"] = "pong"
    timestamp: datetime


class SubscribeMessage(BaseModel):
    """WebSocket subscribe message"""

    type: Literal["subscribe"] = "subscribe"
    filters: dict[str, list[str]] | None = Field(default_factory=dict)


class SetModeMessage(BaseModel):
    """WebSocket set mode message"""

    type: Literal["set_mode"] = "set_mode"
    mode: Literal["live", "static"]


class ModeChangedResponse(BaseModel):
    """WebSocket mode changed response"""

    type: Literal["mode_changed"] = "mode_changed"
    mode: Literal["live", "static"]
    timestamp: datetime
    events_count: int | None = None


class GetStoredMessage(BaseModel):
    """WebSocket get stored events message"""

    type: Literal["get_stored"] = "get_stored"
    limit: int | None = None


class StoredEventsResponse(BaseModel):
    """WebSocket stored events response"""

    type: Literal["stored_events_sent"] = "stored_events_sent"
    count: int
    timestamp: datetime


class ConditionOperator(str, Enum):
    """Supported condition operators."""

    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    IN = "in"
    NOT_IN = "not_in"
    MATCHES = "matches"
    GREATER_THAN = "gt"
    LESS_THAN = "lt"
    GREATER_EQUAL = "gte"
    LESS_EQUAL = "lte"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"


class TriggerConfig(BaseModel):
    """Base trigger configuration."""

    type: str
    config: dict[str, Any] = Field(default_factory=dict)


class Condition(BaseModel):
    """Single condition for workflow filtering."""

    field: str
    operator: ConditionOperator
    value: Any


class ConditionGroup(BaseModel):
    """Group of conditions with AND/OR logic."""

    operator: Literal["AND", "OR"] = "AND"
    conditions: list[Condition] = Field(default_factory=list)


class CircuitBreakerConfig(BaseModel):
    """Configuration for workflow-level circuit breaking."""

    enabled: bool = True
    max_executions: int = Field(
        default=1, ge=1, description="Number of executions allowed per window"
    )
    window_seconds: int = Field(default=300, ge=1, description="Sliding window size in seconds")
    context_field: str | None = Field(
        default=None,
        description="Event context field used to group executions (e.g., root_id, task_id)",
    )

    @field_validator("context_field")
    @classmethod
    def validate_context_field(cls, v):
        if v is None:
            return v
        value = v.strip()
        if not value:
            raise ValueError("context_field cannot be empty")
        return value


class CircuitBreakerState(BaseModel):
    """Result of circuit breaker check."""

    is_open: bool
    reason: str | None = None
    key: str | None = None
    field: str | None = None


class ActionConfig(BaseModel):
    """Configuration for a single action."""

    type: str
    config_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    continue_on_failure: bool = True


class ActionResult(BaseModel):
    """Result of action execution."""

    action_type: str
    status: Literal["success", "failed", "skipped"]
    result: dict[str, Any] | None = None
    error_message: str | None = None
    duration_ms: int = 0


class WorkflowDefinition(BaseModel):
    """Complete workflow definition."""

    id: str | None = None
    name: str
    description: str | None = None
    enabled: bool = True

    trigger: TriggerConfig
    conditions: ConditionGroup | None = None
    actions: list[ActionConfig]

    priority: int = 100
    max_executions_per_hour: int | None = None
    cooldown_seconds: int = 0
    circuit_breaker: CircuitBreakerConfig | None = None

    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str | None = None

    execution_count: int = 0
    last_executed_at: datetime | None = None
    success_count: int = 0
    failure_count: int = 0

    class Config:
        from_attributes = True


class WorkflowRunMark(BaseModel):
    """One of a workflow's latest runs, as the workflow list draws it."""

    id: int
    status: Literal["pending", "running", "completed", "failed", "rate_limited", "circuit_open"]
    triggered_at: datetime
    # The first 300 characters of the error, for a run that failed.
    error_message: str | None = None


class WorkflowListItem(WorkflowDefinition):
    """A workflow in the list, with its latest runs (newest first, at most 16)."""

    recent_runs: list[WorkflowRunMark] = Field(default_factory=list)


class WorkflowCreateRequest(BaseModel):
    """Request model for creating a workflow."""

    name: str
    description: str | None = None
    enabled: bool = True
    trigger: TriggerConfig
    conditions: ConditionGroup | None = None
    actions: list[ActionConfig]
    priority: int = 100
    max_executions_per_hour: int | None = None
    cooldown_seconds: int = 0
    circuit_breaker: CircuitBreakerConfig | None = None


class WorkflowUpdateRequest(BaseModel):
    """Request model for updating a workflow."""

    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    trigger: TriggerConfig | None = None
    conditions: ConditionGroup | None = None
    actions: list[ActionConfig] | None = None
    priority: int | None = None
    max_executions_per_hour: int | None = None
    cooldown_seconds: int | None = None
    circuit_breaker: CircuitBreakerConfig | None = None


class WorkflowExecutionRecord(BaseModel):
    """Execution history record."""

    id: int
    workflow_id: str
    triggered_at: datetime
    trigger_type: str
    trigger_event: dict[str, Any]
    status: Literal["pending", "running", "completed", "failed", "rate_limited", "circuit_open"]
    actions_executed: list[dict[str, Any]] | None = None
    error_message: str | None = None
    stack_trace: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
    workflow_snapshot: dict[str, Any] | None = None
    circuit_breaker_key: str | None = None

    class Config:
        from_attributes = True


class WorkflowRunWebSocketEvent(WorkflowExecutionRecord):
    """WebSocket message sent whenever a workflow run is recorded or changes.

    Each message is the run's full current state, as GET /api/workflows/{id}/executions
    returns it.
    """

    event_type: Literal["kanchi-workflow-run"] = "kanchi-workflow-run"


class ActionConfigDefinition(BaseModel):
    """Reusable action configuration."""

    id: str | None = None
    name: str
    description: str | None = None
    action_type: str
    config: dict[str, Any]
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str | None = None
    usage_count: int = 0
    last_used_at: datetime | None = None

    class Config:
        from_attributes = True


class ActionConfigCreateRequest(BaseModel):
    """Request model for creating action config."""

    name: str
    description: str | None = None
    action_type: str
    config: dict[str, Any]


class ActionConfigUpdateRequest(BaseModel):
    """Request model for updating action config."""

    name: str | None = None
    description: str | None = None
    config: dict[str, Any] | None = None


class SlackWebhookTestRequest(BaseModel):
    """Send a test message to a Slack webhook before saving it."""

    webhook_url: str | None = None
    config_id: str | None = None
