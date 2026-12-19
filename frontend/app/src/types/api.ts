/* eslint-disable */
/* tslint:disable */
// @ts-nocheck
/*
 * ---------------------------------------------------------------
 * ## THIS FILE WAS GENERATED VIA SWAGGER-TYPESCRIPT-API        ##
 * ##                                                           ##
 * ## AUTHOR: acacode                                           ##
 * ## SOURCE: https://github.com/acacode/swagger-typescript-api ##
 * ---------------------------------------------------------------
 */

/**
 * TaskActionType
 * Supported user-initiated task actions.
 */
export type TaskActionType = "rerun" | "resolve" | "unresolve";

/**
 * TaskActionStatus
 * Overall persisted status for a task action.
 */
export type TaskActionStatus =
  | "running"
  | "completed"
  | "partial_success"
  | "failed";

/**
 * TaskActionItemOutcome
 * Per-task outcome for a task action item.
 */
export type TaskActionItemOutcome =
  | "pending"
  | "changed"
  | "noop"
  | "created"
  | "skipped_unavailable"
  | "user_skipped"
  | "blocked_skipped"
  | "failed";

/**
 * RerunSubmitDecision
 * Per-task decision made in the rerun review drawer.
 */
export type RerunSubmitDecision = "submit" | "user_skip" | "blocked_skip";

/**
 * RerunReviewState
 * Availability state for a manual rerun review item.
 */
export type RerunReviewState = "replayable" | "repairable" | "blocked";

/**
 * RerunQueueSource
 * How Kanchi knows the queue a rerun is sent to (see services.task_dispatcher).
 */
export type RerunQueueSource =
  | "task_sent_event"
  | "kanchi_rerun_record"
  | "original_task"
  | "unknown";

/**
 * RerunKind
 * Audit category for submitted manual rerun inputs.
 */
export type RerunKind = "replay" | "edited_override" | "repaired_override";

/**
 * ConditionOperator
 * Supported condition operators.
 */
export type ConditionOperator =
  | "equals"
  | "not_equals"
  | "in"
  | "not_in"
  | "matches"
  | "gt"
  | "lt"
  | "gte"
  | "lte"
  | "contains"
  | "starts_with"
  | "ends_with";

/**
 * ActionConfig
 * Configuration for a single action.
 */
export interface ActionConfig {
  /** Type */
  type: string;
  /** Config Id */
  config_id?: string | null;
  /** Params */
  params?: Record<string, any>;
  /**
   * Continue On Failure
   * @default true
   */
  continue_on_failure?: boolean;
}

/**
 * ActionConfigCreateRequest
 * Request model for creating action config.
 */
export interface ActionConfigCreateRequest {
  /** Name */
  name: string;
  /** Description */
  description?: string | null;
  /** Action Type */
  action_type: string;
  /** Config */
  config: Record<string, any>;
}

/**
 * ActionConfigDefinition
 * Reusable action configuration.
 */
export interface ActionConfigDefinition {
  /** Id */
  id: string | null;
  /** Name */
  name: string;
  /** Description */
  description: string | null;
  /** Action Type */
  action_type: string;
  /** Config */
  config: Record<string, any>;
  /** Created At */
  created_at: string | null;
  /** Updated At */
  updated_at: string | null;
  /** Created By */
  created_by: string | null;
  /**
   * Usage Count
   * @default 0
   */
  usage_count: number;
  /** Last Used At */
  last_used_at: string | null;
}

/**
 * ActionConfigUpdateRequest
 * Request model for updating action config.
 */
export interface ActionConfigUpdateRequest {
  /** Name */
  name?: string | null;
  /** Description */
  description?: string | null;
  /** Config */
  config?: Record<string, any> | null;
}

/**
 * ActionResult
 * Result of action execution.
 */
export interface ActionResult {
  /** Action Type */
  action_type: string;
  /** Status */
  status: "success" | "failed" | "skipped";
  /** Result */
  result: Record<string, any> | null;
  /** Error Message */
  error_message: string | null;
  /**
   * Duration Ms
   * @default 0
   */
  duration_ms: number;
}

/**
 * ActionTestRequest
 * Send one action once, with a sample event, without saving anything.
 */
export interface ActionTestRequest {
  /** Type */
  type: string;
  /** Params */
  params?: Record<string, any>;
  /**
   * Trigger Type
   * @default "task.failed"
   */
  trigger_type?: string;
  /**
   * Context
   * Event fields to use instead of the sample ones
   */
  context?: Record<string, any> | null;
}

/**
 * AppConfigSnapshot
 * Grouped configuration snapshot returned to clients.
 */
export interface AppConfigSnapshot {
  /** Configuration for the task issue summary section. */
  task_issue_summary: TaskIssueConfig;
  /** Retention policy for stored operational data. */
  data_retention: DataRetentionConfig;
  /** Automatic retention cleanup schedule. */
  retention_schedule: RetentionScheduleConfig;
  /** Last automatic retention cleanup run status. */
  retention_last_run: RetentionLastRun;
}

/**
 * AppSetting
 * Database-backed application setting.
 */
export interface AppSetting {
  /** Key */
  key: string;
  /** Value */
  value: any;
  /**
   * Value Type
   * @default "string"
   */
  value_type: "string" | "number" | "boolean" | "json";
  /** Label */
  label: string | null;
  /** Description */
  description: string | null;
  /** Category */
  category: string | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/**
 * AppSettingUpdate
 * Create/update payload for an application setting.
 */
export interface AppSettingUpdate {
  /** Value */
  value: any;
  /** Value Type */
  value_type?: "string" | "number" | "boolean" | "json" | null;
  /** Label */
  label?: string | null;
  /** Description */
  description?: string | null;
  /** Category */
  category?: string | null;
}

/**
 * AuthConfigResponse
 * Backend authentication configuration.
 */
export interface AuthConfigResponse {
  /** Auth Enabled */
  auth_enabled: boolean;
  /** Basic Enabled */
  basic_enabled: boolean;
  /** Oauth Providers */
  oauth_providers: string[];
  /** Allowed Email Patterns */
  allowed_email_patterns: string[];
}

/**
 * AuthTokens
 * Token bundle returned after login/refresh.
 */
export interface AuthTokens {
  /** Access Token */
  access_token: string;
  /** Refresh Token */
  refresh_token: string;
  /**
   * Token Type
   * @default "bearer"
   */
  token_type: "bearer";
  /** Expires In */
  expires_in: number;
  /** Refresh Expires In */
  refresh_expires_in: number;
  /** Session Id */
  session_id: string;
}

/**
 * BasicLoginRequest
 * Basic authentication request payload.
 */
export interface BasicLoginRequest {
  /** Username */
  username: string;
  /** Password */
  password: string;
  /** Session Id */
  session_id?: string | null;
}

/**
 * CircuitBreakerConfig
 * Configuration for workflow-level circuit breaking.
 */
export interface CircuitBreakerConfig {
  /**
   * Enabled
   * @default true
   */
  enabled?: boolean;
  /**
   * Max Executions
   * Number of executions allowed per window
   * @min 1
   * @default 1
   */
  max_executions?: number;
  /**
   * Window Seconds
   * Sliding window size in seconds
   * @min 1
   * @default 300
   */
  window_seconds?: number;
  /**
   * Context Field
   * Event context field used to group executions (e.g., root_id, task_id)
   */
  context_field?: string | null;
}

/**
 * Condition
 * Single condition for workflow filtering.
 */
export interface Condition {
  /** Field */
  field: string;
  /** Supported condition operators. */
  operator: ConditionOperator;
  /** Value */
  value: any;
}

/**
 * ConditionGroup
 * Group of conditions with AND/OR logic.
 */
export interface ConditionGroup {
  /**
   * Operator
   * @default "AND"
   */
  operator?: "AND" | "OR";
  /** Conditions */
  conditions?: Condition[];
}

/**
 * DashboardOverview
 * The dashboard's measurements for one time range.
 */
export interface DashboardOverview {
  /** Range */
  range: "1h" | "6h" | "24h" | "7d" | "30d";
  /**
   * Start
   * @format date-time
   */
  start: string;
  /**
   * End
   * @format date-time
   */
  end: string;
  /** Bucket Minutes */
  bucket_minutes: number;
  /** Timezone */
  timezone: string;
  /** Bucket Dates */
  bucket_dates: string[] | null;
  /** Min History Days */
  min_history_days: number;
  /** Succeeded */
  succeeded: number[];
  /**
   * One measurement over the window, bucket by bucket, beside its usual range.
   *
   * ``band`` and ``usual`` are present only when ``history_days`` reaches the minimum the
   * service asks for; a bucket's band is null when no earlier day had a value there.
   */
  failed: OverviewSeries;
  /**
   * One measurement over the window, bucket by bucket, beside its usual range.
   *
   * ``band`` and ``usual`` are present only when ``history_days`` reaches the minimum the
   * service asks for; a bucket's band is null when no earlier day had a value there.
   */
  processed: OverviewSeries;
  /**
   * One measurement over the window, bucket by bucket, beside its usual range.
   *
   * ``band`` and ``usual`` are present only when ``history_days`` reaches the minimum the
   * service asks for; a bucket's band is null when no earlier day had a value there.
   */
  runtime_p95: OverviewSeries;
  /** Tasks */
  tasks: FailingTaskOverview[];
  /** Tasks Total */
  tasks_total: number;
}

/**
 * DataRetentionConfig
 * Retention policy for stored operational data.
 */
export interface DataRetentionConfig {
  /**
   * Task Successful Days
   * @min 1
   * @max 3650
   * @default 14
   */
  task_successful_days: number;
  /**
   * Task Unsuccessful Days
   * @min 1
   * @max 3650
   * @default 30
   */
  task_unsuccessful_days: number;
  /**
   * Worker Events Days
   * @min 1
   * @max 3650
   * @default 30
   */
  worker_events_days: number;
  /**
   * Workflow Executions Days
   * @min 1
   * @max 3650
   * @default 30
   */
  workflow_executions_days: number;
  /**
   * Task Daily Stats Days
   * @min 1
   * @max 3650
   * @default 365
   */
  task_daily_stats_days: number;
  /**
   * Inactive Sessions Days
   * @min 1
   * @max 3650
   * @default 30
   */
  inactive_sessions_days: number;
}

/**
 * EnvironmentCreate
 * Environment creation request model
 */
export interface EnvironmentCreate {
  /** Name */
  name: string;
  /** Description */
  description?: string | null;
  /** Queue Patterns */
  queue_patterns?: string[];
  /** Worker Patterns */
  worker_patterns?: string[];
  /**
   * Is Default
   * @default false
   */
  is_default?: boolean;
}

/**
 * EnvironmentResponse
 * Environment API response model
 */
export interface EnvironmentResponse {
  /** Id */
  id: string;
  /** Name */
  name: string;
  /** Description */
  description: string | null;
  /** Queue Patterns */
  queue_patterns: string[];
  /** Worker Patterns */
  worker_patterns: string[];
  /**
   * Is Active
   * @default false
   */
  is_active: boolean;
  /**
   * Is Default
   * @default false
   */
  is_default: boolean;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/**
 * EnvironmentUpdate
 * Environment update request model
 */
export interface EnvironmentUpdate {
  /** Name */
  name?: string | null;
  /** Description */
  description?: string | null;
  /** Queue Patterns */
  queue_patterns?: string[] | null;
  /** Worker Patterns */
  worker_patterns?: string[] | null;
  /** Is Default */
  is_default?: boolean | null;
}

/**
 * FailingTaskOverview
 * A task with failed or orphaned runs in the window.
 */
export interface FailingTaskOverview {
  /** Task Name */
  task_name: string;
  /** Kind */
  kind: "failed" | "orphaned";
  /** Count */
  count: number;
  /** Unresolved */
  unresolved: number;
  /** Record */
  record: number | null;
  /**
   * First At
   * @format date-time
   */
  first_at: string;
  /**
   * Last At
   * @format date-time
   */
  last_at: string;
  /** Latest Task Id */
  latest_task_id: string;
  /** Exception */
  exception: string | null;
  /** Buckets */
  buckets: number[];
  /** Unusual Since */
  unusual_since: string | null;
  /** Count Since */
  count_since: number | null;
}

/** HTTPValidationError */
export interface HTTPValidationError {
  /** Detail */
  detail?: ValidationError[];
}

/**
 * LegacyTaskRetryResponse
 * Response of the deprecated POST /api/tasks/{task_id}/retry.
 */
export interface LegacyTaskRetryResponse {
  /**
   * Status
   * @default "success"
   */
  status: "success";
  /** Message */
  message: string;
  /** Original Task Id */
  original_task_id: string;
  /** New Task Id */
  new_task_id: string;
  /** Task Name */
  task_name: string;
  /** Was Orphaned */
  was_orphaned: boolean;
  /** Timestamp */
  timestamp: string;
  /** Action Id */
  action_id: string;
}

/**
 * LogEntry
 * Log entry from frontend
 */
export interface LogEntry {
  /** Level */
  level: string;
  /** Message */
  message: string;
  /** Timestamp */
  timestamp?: string | null;
  /** Context */
  context?: Record<string, any> | null;
}

/**
 * LoginResponse
 * Login response payload.
 */
export interface LoginResponse {
  /** Authenticated user information returned to clients. */
  user: UserInfo;
  /** Token bundle returned after login/refresh. */
  tokens: AuthTokens;
  /** Provider */
  provider: string;
}

/**
 * LogoutRequest
 * Logout request payload.
 */
export interface LogoutRequest {
  /** Session Id */
  session_id?: string | null;
}

/**
 * OverviewSeries
 * One measurement over the window, bucket by bucket, beside its usual range.
 *
 * ``band`` and ``usual`` are present only when ``history_days`` reaches the minimum the
 * service asks for; a bucket's band is null when no earlier day had a value there.
 */
export interface OverviewSeries {
  /** Values */
  values: (number | null)[];
  /** Total */
  total: number | null;
  /** History Days */
  history_days: number;
  /** Band */
  band: (UsualRange | null)[] | null;
  usual: UsualRange | null;
}

/**
 * QueueAttention
 * Kanchi's verdict on a queue (services/queue_health.py).
 */
export interface QueueAttention {
  /** Level */
  level: "bad" | "warn" | "unknown" | "ok" | "quiet";
  /**
   * Label
   * One or two words for a status column.
   */
  label: string;
  /**
   * Detail
   * A sentence that says why.
   */
  detail: string;
  /**
   * Needs Attention
   * True for bad and warn.
   */
  needs_attention: boolean;
}

/**
 * QueueBrokerStatus
 * Whether this process reads queue depth, and from what.
 */
export interface QueueBrokerStatus {
  /**
   * Role
   * leader: this process polls the broker; standby: another Kanchi process ingests and polls, so this one does not know; stopped: not running.
   */
  role: "leader" | "standby" | "stopped";
  /**
   * Transport
   * kombu driver type: redis, amqp, or another (unsupported) one.
   */
  transport: string | null;
  /**
   * Available
   * True while depth is read from the broker.
   */
  available: boolean;
  /**
   * Reason
   * Why depth is not available.
   */
  reason: string | null;
  /** Polled At */
  polled_at: string | null;
  /** Poll Interval Seconds */
  poll_interval_seconds: number;
  /**
   * Unacked Total
   * Redis: messages delivered to workers and not yet acknowledged, all queues.
   */
  unacked_total: number | null;
  /**
   * Depth Meaning
   * What depth counts on this broker, in one sentence.
   */
  depth_meaning: string;
}

/** QueueDetail */
export interface QueueDetail {
  /** Name */
  name: string;
  /**
   * Sources
   * How Kanchi knows this queue.
   */
  sources: ("config" | "worker" | "task_sent" | "broker")[];
  /**
   * Exists
   * False: the broker has no queue of this name (RabbitMQ).
   */
  exists: boolean | null;
  /**
   * Depth
   * Messages waiting, not yet delivered to a worker. null: unknown.
   */
  depth: number | null;
  /**
   * Unacked
   * Redis: messages of this queue delivered to a worker and not acknowledged (prefetched, waiting for their ETA, or running with acks_late). null: unknown.
   */
  unacked: number | null;
  /**
   * Consumers
   * null: unknown.
   */
  consumers: number | null;
  /**
   * Consumers From
   * broker: the broker's own count (RabbitMQ); workers: online workers that said they consume this queue (Redis).
   */
  consumers_from: "broker" | "workers" | null;
  /**
   * Workers
   * Online workers that consume this queue.
   */
  workers: string[];
  /**
   * Depth Change
   * Change in depth over the last change_window_seconds.
   */
  depth_change: number | null;
  /** Change Window Seconds */
  change_window_seconds: number | null;
  /**
   * Oldest Task Id
   * Redis: the task of the oldest waiting message.
   */
  oldest_task_id: string | null;
  /**
   * Oldest Age Seconds
   * Redis: how long the oldest message waits, when Kanchi saw it sent.
   */
  oldest_age_seconds: number | null;
  /**
   * By Priority
   * Redis: waiting messages per priority list ('' is the queue's own list).
   */
  by_priority: Record<string, number>;
  /**
   * Sent Per Minute
   * task-sent events naming this queue, per minute (last 5 minutes).
   */
  sent_per_minute: number | null;
  /**
   * Finished Per Minute
   * Tasks of this queue that finished, per minute (last 5 minutes).
   */
  finished_per_minute: number | null;
  /** Measured At */
  measured_at: string | null;
  /** Error */
  error: string | null;
  /** Whether the queue needs attention, and why. */
  attention: QueueAttention | null;
  /**
   * History
   * Oldest first, one sample per poll.
   */
  history: QueueSample[];
  /**
   * Task Names
   * Task names recently seen on it.
   */
  task_names: QueueTaskName[];
  /** Whether this process reads queue depth, and from what. */
  broker: QueueBrokerStatus;
}

/** QueueListResponse */
export interface QueueListResponse {
  /** Whether this process reads queue depth, and from what. */
  broker: QueueBrokerStatus;
  /** Queues */
  queues: QueueSummary[];
  /**
   * Untracked Queues
   * Queues seen but not tracked because KANCHI_QUEUE_MAX was reached.
   * @default 0
   */
  untracked_queues: number;
}

/** QueueSample */
export interface QueueSample {
  /**
   * At
   * @format date-time
   */
  at: string;
  /** Depth */
  depth: number | null;
  /** Unacked */
  unacked: number | null;
  /** Consumers */
  consumers: number | null;
}

/** QueueSummary */
export interface QueueSummary {
  /** Name */
  name: string;
  /**
   * Sources
   * How Kanchi knows this queue.
   */
  sources: ("config" | "worker" | "task_sent" | "broker")[];
  /**
   * Exists
   * False: the broker has no queue of this name (RabbitMQ).
   */
  exists: boolean | null;
  /**
   * Depth
   * Messages waiting, not yet delivered to a worker. null: unknown.
   */
  depth: number | null;
  /**
   * Unacked
   * Redis: messages of this queue delivered to a worker and not acknowledged (prefetched, waiting for their ETA, or running with acks_late). null: unknown.
   */
  unacked: number | null;
  /**
   * Consumers
   * null: unknown.
   */
  consumers: number | null;
  /**
   * Consumers From
   * broker: the broker's own count (RabbitMQ); workers: online workers that said they consume this queue (Redis).
   */
  consumers_from: "broker" | "workers" | null;
  /**
   * Workers
   * Online workers that consume this queue.
   */
  workers: string[];
  /**
   * Depth Change
   * Change in depth over the last change_window_seconds.
   */
  depth_change: number | null;
  /** Change Window Seconds */
  change_window_seconds: number | null;
  /**
   * Oldest Task Id
   * Redis: the task of the oldest waiting message.
   */
  oldest_task_id: string | null;
  /**
   * Oldest Age Seconds
   * Redis: how long the oldest message waits, when Kanchi saw it sent.
   */
  oldest_age_seconds: number | null;
  /**
   * By Priority
   * Redis: waiting messages per priority list ('' is the queue's own list).
   */
  by_priority: Record<string, number>;
  /**
   * Sent Per Minute
   * task-sent events naming this queue, per minute (last 5 minutes).
   */
  sent_per_minute: number | null;
  /**
   * Finished Per Minute
   * Tasks of this queue that finished, per minute (last 5 minutes).
   */
  finished_per_minute: number | null;
  /** Measured At */
  measured_at: string | null;
  /** Error */
  error: string | null;
  /** Whether the queue needs attention, and why. */
  attention: QueueAttention | null;
}

/** QueueTaskName */
export interface QueueTaskName {
  /** Name */
  name: string;
  /**
   * Count
   * Events seen for this name on this queue since start-up.
   */
  count: number;
  /**
   * Last Seen
   * @format date-time
   */
  last_seen: string;
}

/**
 * RefreshRequest
 * Refresh token request payload.
 */
export interface RefreshRequest {
  /** Refresh Token */
  refresh_token: string;
}

/**
 * RerunInputBaseline
 * Starting rerun inputs shown to the user.
 */
export interface RerunInputBaseline {
  /** Args */
  args: any[];
  /** Kwargs */
  kwargs: Record<string, any>;
  /**
   * Source
   * @default "observed_task_inputs"
   */
  source: string;
  /** Source Version */
  source_version: string | null;
}

/**
 * RerunInputIssue
 * Path-addressed rerun input issue.
 */
export interface RerunInputIssue {
  /** Path */
  path: string;
  /** Reason Code */
  reason_code: string;
  /** Message */
  message: string;
}

/**
 * RerunPreflightItem
 * Per-task rerun preflight result.
 */
export interface RerunPreflightItem {
  /** Task Id */
  task_id: string;
  /** Task Name */
  task_name: string | null;
  /**
   * Ready
   * @default false
   */
  ready: boolean;
  /**
   * Availability state for a manual rerun review item.
   * @default "blocked"
   */
  review_state: RerunReviewState;
  /** Reason Code */
  reason_code: string | null;
  /** Reason */
  reason: string | null;
  task: TaskEvent | null;
  /** Starting rerun inputs shown to the user. */
  baseline: RerunInputBaseline;
  /** Read-only task identity and routing target for manual rerun submission. */
  target: RerunSubmissionTarget;
  /** Required Replacements */
  required_replacements: RerunInputIssue[];
  /** Fingerprint */
  fingerprint: string | null;
}

/**
 * RerunPreflightRequest
 * Preflight manual rerun availability for selected tasks.
 */
export interface RerunPreflightRequest {
  /**
   * Task Ids
   * @minItems 1
   */
  task_ids: string[];
}

/**
 * RerunPreflightResponse
 * Rerun preflight summary.
 */
export interface RerunPreflightResponse {
  /** Total */
  total: number;
  /** Ready Count */
  ready_count: number;
  /** Unavailable Count */
  unavailable_count: number;
  /**
   * Replayable Count
   * @default 0
   */
  replayable_count: number;
  /**
   * Repairable Count
   * @default 0
   */
  repairable_count: number;
  /**
   * Blocked Count
   * @default 0
   */
  blocked_count: number;
  /** Max Selection Size */
  max_selection_size: number;
  /** Items */
  items: RerunPreflightItem[];
}

/**
 * RerunSubmissionTarget
 * Read-only task identity and routing target for manual rerun submission.
 */
export interface RerunSubmissionTarget {
  /** Task Name */
  task_name: string | null;
  /** Queue */
  queue: string | null;
  /** Routing Key */
  routing_key: string | null;
  /** Exchange */
  exchange: string | null;
  queue_source: RerunQueueSource | null;
  /** Note */
  note: string | null;
}

/**
 * RerunSubmitItem
 * A single rerun review decision submitted by the frontend.
 */
export interface RerunSubmitItem {
  /** Task Id */
  task_id: string;
  /** Per-task decision made in the rerun review drawer. */
  decision: RerunSubmitDecision;
  /** Fingerprint */
  fingerprint: string;
  /** Args */
  args?: any[] | null;
  /** Kwargs */
  kwargs?: Record<string, any> | null;
}

/**
 * RerunSubmitRequest
 * Submit a manual rerun review.
 */
export interface RerunSubmitRequest {
  /**
   * Items
   * @minItems 1
   */
  items: RerunSubmitItem[];
}

/** ResolveTaskRequest */
export interface ResolveTaskRequest {
  /** Resolved By */
  resolved_by?: string | null;
}

/**
 * RetentionCleanupResponse
 * Summary of a retention cleanup run.
 */
export interface RetentionCleanupResponse {
  /**
   * Dry Run
   * @default false
   */
  dry_run: boolean;
  /**
   * Total Deleted
   * @min 0
   */
  total_deleted: number;
  /** Retention policy for stored operational data. */
  policy: DataRetentionConfig;
  /** Results */
  results: RetentionCleanupResult[];
}

/**
 * RetentionCleanupResult
 * Result for a single retention target cleanup.
 */
export interface RetentionCleanupResult {
  /** Key */
  key: string;
  /** Label */
  label: string;
  /**
   * Retention Days
   * @min 1
   */
  retention_days: number;
  /**
   * Deleted
   * @min 0
   */
  deleted: number;
}

/**
 * RetentionLastRun
 * Last automatic retention cleanup run status.
 */
export interface RetentionLastRun {
  /**
   * Status
   * @default "never"
   */
  status: "never" | "success" | "error" | "running";
  /** Started At */
  started_at: string | null;
  /** Finished At */
  finished_at: string | null;
  /**
   * Total Deleted
   * @min 0
   * @default 0
   */
  total_deleted: number;
  /**
   * Dry Run
   * @default false
   */
  dry_run: boolean;
  /** Error */
  error: string | null;
  /** Results */
  results: RetentionCleanupResult[];
}

/**
 * RetentionScheduleConfig
 * Automatic retention cleanup schedule.
 */
export interface RetentionScheduleConfig {
  /**
   * Enabled
   * @default false
   */
  enabled: boolean;
  /**
   * Preset
   * @default "daily"
   */
  preset: "hourly" | "daily" | "weekly" | "monthly";
  /**
   * Hour
   * @min 0
   * @max 23
   * @default 3
   */
  hour: number;
  /**
   * Minute
   * @min 0
   * @max 59
   * @default 0
   */
  minute: number;
  /**
   * Weekday
   * @min 0
   * @max 6
   * @default 0
   */
  weekday: number;
  /**
   * Month Day
   * @min 1
   * @max 31
   * @default 1
   */
  month_day: number;
  /**
   * Timezone
   * @default "UTC"
   */
  timezone: "UTC";
}

/**
 * SlackWebhookTestRequest
 * Send a test message to a Slack webhook before saving it.
 */
export interface SlackWebhookTestRequest {
  /** Webhook Url */
  webhook_url?: string | null;
  /** Config Id */
  config_id?: string | null;
}

/**
 * StepDefinition
 * Single step definition for task progress.
 */
export interface StepDefinition {
  /** Key */
  key: string;
  /** Label */
  label: string;
  /** Description */
  description: string | null;
  /** Total */
  total: number | null;
  /** Order */
  order: number | null;
}

/**
 * TaskActionConfigResponse
 * Limits the UI needs before it builds a task action.
 */
export interface TaskActionConfigResponse {
  /** Max Selection Size */
  max_selection_size: number;
}

/**
 * TaskActionCreateRequest
 * Create and execute a task action.
 */
export interface TaskActionCreateRequest {
  /** Supported user-initiated task actions. */
  action_type: TaskActionType;
  /**
   * Task Ids
   * @minItems 1
   */
  task_ids: string[];
}

/**
 * TaskActionDetail
 * Task action with item rows and live rerun lifecycle summary.
 */
export interface TaskActionDetail {
  /** Id */
  id: string;
  /** Supported user-initiated task actions. */
  action_type: TaskActionType;
  /** Overall persisted status for a task action. */
  status: TaskActionStatus;
  /** Initiated By User Id */
  initiated_by_user_id: string | null;
  /** Initiated By */
  initiated_by: string | null;
  /**
   * Initiated By Current Session
   * @default false
   */
  initiated_by_current_session: boolean;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Started At */
  started_at: string | null;
  /** Completed At */
  completed_at: string | null;
  /** Original Task Ids */
  original_task_ids: string[];
  /**
   * Selection Size
   * @default 0
   */
  selection_size: number;
  /**
   * Item Total
   * @default 0
   */
  item_total: number;
  /**
   * Item Changed
   * @default 0
   */
  item_changed: number;
  /**
   * Item Noop
   * @default 0
   */
  item_noop: number;
  /**
   * Item Created
   * @default 0
   */
  item_created: number;
  /**
   * Item Skipped
   * @default 0
   */
  item_skipped: number;
  /**
   * Item Failed
   * @default 0
   */
  item_failed: number;
  /** Summary */
  summary: Record<string, any>;
  /** Items */
  items: TaskActionItem[];
  /** Rerun Lifecycle Counts */
  rerun_lifecycle_counts: Record<string, number>;
}

/**
 * TaskActionItem
 * Per-task action item response.
 */
export interface TaskActionItem {
  /** Id */
  id: number;
  /** Action Id */
  action_id: string;
  /** Original Task Id */
  original_task_id: string;
  /** Original Task Name */
  original_task_name: string | null;
  /** Per-task outcome for a task action item. */
  outcome: TaskActionItemOutcome;
  /** Reason Code */
  reason_code: string | null;
  /** Reason */
  reason: string | null;
  /** Rerun Task Id */
  rerun_task_id: string | null;
  /** Rerun Task Name */
  rerun_task_name: string | null;
  rerun_task: TaskEvent | null;
  /** Attempted Task Id */
  attempted_task_id: string | null;
  /** Submitted Args */
  submitted_args: any[] | null;
  /** Submitted Kwargs */
  submitted_kwargs: Record<string, any> | null;
  rerun_kind: RerunKind | null;
  /** Skip Category */
  skip_category: string | null;
  /** Review Fingerprint */
  review_fingerprint: string | null;
  /** Target Queue */
  target_queue: string | null;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
}

/**
 * TaskActionListResponse
 * Paginated task action list response.
 */
export interface TaskActionListResponse {
  /** Data */
  data: TaskActionSummary[];
  /** Max Selection Size */
  max_selection_size: number;
}

/**
 * TaskActionSummary
 * Compact persisted task action summary.
 */
export interface TaskActionSummary {
  /** Id */
  id: string;
  /** Supported user-initiated task actions. */
  action_type: TaskActionType;
  /** Overall persisted status for a task action. */
  status: TaskActionStatus;
  /** Initiated By User Id */
  initiated_by_user_id: string | null;
  /** Initiated By */
  initiated_by: string | null;
  /**
   * Initiated By Current Session
   * @default false
   */
  initiated_by_current_session: boolean;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /** Started At */
  started_at: string | null;
  /** Completed At */
  completed_at: string | null;
  /** Original Task Ids */
  original_task_ids: string[];
  /**
   * Selection Size
   * @default 0
   */
  selection_size: number;
  /**
   * Item Total
   * @default 0
   */
  item_total: number;
  /**
   * Item Changed
   * @default 0
   */
  item_changed: number;
  /**
   * Item Noop
   * @default 0
   */
  item_noop: number;
  /**
   * Item Created
   * @default 0
   */
  item_created: number;
  /**
   * Item Skipped
   * @default 0
   */
  item_skipped: number;
  /**
   * Item Failed
   * @default 0
   */
  item_failed: number;
  /** Summary */
  summary: Record<string, any>;
}

/**
 * TaskDailyStatsResponse
 * Daily statistics response model
 */
export interface TaskDailyStatsResponse {
  /** Task Name */
  task_name: string;
  /**
   * Date
   * @format date
   */
  date: string;
  /**
   * Total Executions
   * @default 0
   */
  total_executions: number;
  /**
   * Succeeded
   * @default 0
   */
  succeeded: number;
  /**
   * Failed
   * @default 0
   */
  failed: number;
  /**
   * Pending
   * @default 0
   */
  pending: number;
  /**
   * Retried
   * @default 0
   */
  retried: number;
  /**
   * Revoked
   * @default 0
   */
  revoked: number;
  /**
   * Orphaned
   * @default 0
   */
  orphaned: number;
  /** Avg Runtime */
  avg_runtime: number | null;
  /** Min Runtime */
  min_runtime: number | null;
  /** Max Runtime */
  max_runtime: number | null;
  /** First Execution */
  first_execution: string | null;
  /** Last Execution */
  last_execution: string | null;
}

/**
 * TaskEvent
 * Represents a Celery task event
 */
export interface TaskEvent {
  /** Task Id */
  task_id: string;
  /** Task Name */
  task_name: string;
  /** Event Type */
  event_type: string;
  /**
   * Timestamp
   * @format date-time
   */
  timestamp: string;
  /** Args */
  args: any[];
  /** Kwargs */
  kwargs: Record<string, any>;
  /**
   * Retries
   * @default 0
   */
  retries: number;
  /** Eta */
  eta: string | null;
  /** Expires */
  expires: string | null;
  /** Hostname */
  hostname: string | null;
  /** Worker Name */
  worker_name: string | null;
  /** Queue */
  queue: string | null;
  /**
   * Exchange
   * @default ""
   */
  exchange: string;
  /**
   * Routing Key
   * @default "default"
   */
  routing_key: string;
  /** Root Id */
  root_id: string | null;
  /** Parent Id */
  parent_id: string | null;
  /** Result */
  result: any;
  /** Runtime */
  runtime: number | null;
  /** Exception */
  exception: string | null;
  /** Traceback */
  traceback: string | null;
  retry_of: TaskEvent | null;
  /** Retried By */
  retried_by: TaskEvent[];
  /**
   * Is Retry
   * @default false
   */
  is_retry: boolean;
  /**
   * Has Retries
   * @default false
   */
  has_retries: boolean;
  /**
   * Retry Count
   * @default 0
   */
  retry_count: number;
  rerun_of: TaskEvent | null;
  /** Rerun By */
  rerun_by: TaskEvent[];
  /**
   * Is Rerun
   * @default false
   */
  is_rerun: boolean;
  /**
   * Has Reruns
   * @default false
   */
  has_reruns: boolean;
  /**
   * Rerun Count
   * @default 0
   */
  rerun_count: number;
  /**
   * Is Orphan
   * @default false
   */
  is_orphan: boolean;
  /** Orphaned At */
  orphaned_at: string | null;
  /**
   * Resolved
   * @default false
   */
  resolved: boolean;
  /** Resolved By */
  resolved_by: string | null;
  /** Resolved At */
  resolved_at: string | null;
  /** Submitted Rerun Args */
  submitted_rerun_args: any[] | null;
  /** Submitted Rerun Kwargs */
  submitted_rerun_kwargs: Record<string, any> | null;
  /** Submitted Rerun Kind */
  submitted_rerun_kind: string | null;
}

/**
 * TaskIssueConfig
 * Configuration for the task issue summary section.
 */
export interface TaskIssueConfig {
  /**
   * Lookback Hours
   * @min 1
   * @max 720
   * @default 24
   */
  lookback_hours: number;
}

/** TaskListPagination */
export interface TaskListPagination {
  /** Page */
  page: number;
  /** Limit */
  limit: number;
  /** Total */
  total: number;
  /** Total Pages */
  total_pages: number;
  /** Has Next */
  has_next: boolean;
  /** Has Prev */
  has_prev: boolean;
}

/**
 * TaskListResponse
 * One page of the task list (GET /api/events/recent).
 */
export interface TaskListResponse {
  /** Data */
  data: TaskEvent[];
  pagination: TaskListPagination;
}

/**
 * TaskProgressEvent
 * Task progress update event.
 */
export interface TaskProgressEvent {
  /** Task Id */
  task_id: string;
  /** Task Name */
  task_name: string;
  /** Progress */
  progress: number;
  /**
   * Timestamp
   * @format date-time
   */
  timestamp: string;
  /** Step Key */
  step_key: string | null;
  /** Message */
  message: string | null;
  /** Meta */
  meta: Record<string, any> | null;
  /**
   * Event Type
   * @default "kanchi-task-progress"
   */
  event_type: "kanchi-task-progress";
}

/**
 * TaskProgressSnapshot
 * Aggregate view of progress and steps for a task.
 */
export interface TaskProgressSnapshot {
  /** Task Id */
  task_id: string;
  latest: TaskProgressEvent | null;
  /** Steps */
  steps: StepDefinition[];
  /** History */
  history: TaskProgressEvent[];
}

/**
 * TaskRegistryResponse
 * Task registry API response model
 */
export interface TaskRegistryResponse {
  /** Id */
  id: string;
  /** Name */
  name: string;
  /** Human Readable Name */
  human_readable_name: string | null;
  /** Description */
  description: string | null;
  /** Tags */
  tags: string[];
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /**
   * Updated At
   * @format date-time
   */
  updated_at: string;
  /**
   * First Seen
   * @format date-time
   */
  first_seen: string;
  /**
   * Last Seen
   * @format date-time
   */
  last_seen: string;
}

/**
 * TaskRegistryStats
 * Statistics for a specific task
 */
export interface TaskRegistryStats {
  /** Task Name */
  task_name: string;
  /**
   * Total Executions
   * @default 0
   */
  total_executions: number;
  /**
   * Succeeded
   * @default 0
   */
  succeeded: number;
  /**
   * Failed
   * @default 0
   */
  failed: number;
  /**
   * Pending
   * @default 0
   */
  pending: number;
  /**
   * Retried
   * @default 0
   */
  retried: number;
  /** Avg Runtime */
  avg_runtime: number | null;
  /** Runtime P95 */
  runtime_p95: number | null;
  /**
   * Runtime Runs
   * @default 0
   */
  runtime_runs: number;
  /** Last Execution */
  last_execution: string | null;
}

/**
 * TaskRegistryUpdate
 * Task registry update request model
 */
export interface TaskRegistryUpdate {
  /** Human Readable Name */
  human_readable_name?: string | null;
  /** Description */
  description?: string | null;
  /** Tags */
  tags?: string[] | null;
}

/**
 * TaskTimelineResponse
 * Timeline response showing execution frequency over time
 */
export interface TaskTimelineResponse {
  /** Task Name */
  task_name: string;
  /**
   * Start Time
   * @format date-time
   */
  start_time: string;
  /**
   * End Time
   * @format date-time
   */
  end_time: string;
  /** Bucket Size Minutes */
  bucket_size_minutes: number;
  /** Buckets */
  buckets: TimelineBucket[];
}

/**
 * TimelineBucket
 * Single time bucket in timeline
 */
export interface TimelineBucket {
  /**
   * Timestamp
   * @format date-time
   */
  timestamp: string;
  /**
   * Total Executions
   * @default 0
   */
  total_executions: number;
  /**
   * Succeeded
   * @default 0
   */
  succeeded: number;
  /**
   * Failed
   * @default 0
   */
  failed: number;
  /**
   * Retried
   * @default 0
   */
  retried: number;
}

/**
 * TriggerConfig
 * Base trigger configuration.
 */
export interface TriggerConfig {
  /** Type */
  type: string;
  /** Config */
  config?: Record<string, any>;
}

/**
 * UserInfo
 * Authenticated user information returned to clients.
 */
export interface UserInfo {
  /** Id */
  id: string;
  /** Email */
  email: string;
  /** Provider */
  provider: string;
  /** Name */
  name: string | null;
  /** Avatar Url */
  avatar_url: string | null;
}

/**
 * UserSessionResponse
 * User session API response model
 */
export interface UserSessionResponse {
  /** Session Id */
  session_id: string;
  /** Active Environment Id */
  active_environment_id: string | null;
  /** Preferences */
  preferences: Record<string, any>;
  /**
   * Created At
   * @format date-time
   */
  created_at: string;
  /**
   * Last Active
   * @format date-time
   */
  last_active: string;
}

/**
 * UserSessionUpdate
 * User session update request model
 */
export interface UserSessionUpdate {
  /** Active Environment Id */
  active_environment_id?: string | null;
  /** Preferences */
  preferences?: Record<string, any> | null;
}

/**
 * UsualRange
 * Where a measurement was in the same window on each earlier day Kanchi has.
 */
export interface UsualRange {
  /** Low */
  low: number;
  /** High */
  high: number;
  /** Median */
  median: number;
}

/** ValidationError */
export interface ValidationError {
  /** Location */
  loc: (string | number)[];
  /** Message */
  msg: string;
  /** Error Type */
  type: string;
  /** Input */
  input?: any;
  /** Context */
  ctx?: object;
}

/**
 * WorkerInfo
 * Worker information model
 */
export interface WorkerInfo {
  /** Hostname */
  hostname: string;
  /** Status */
  status: string;
  /**
   * Timestamp
   * @format date-time
   */
  timestamp: string;
  /**
   * Active Tasks
   * @default 0
   */
  active_tasks: number;
  /**
   * Processed Tasks
   * @default 0
   */
  processed_tasks: number;
  /** Sw Ident */
  sw_ident: string | null;
  /** Sw Ver */
  sw_ver: string | null;
  /** Sw Sys */
  sw_sys: string | null;
  /** Loadavg */
  loadavg: number[] | null;
  /** Freq */
  freq: number | null;
  /** Queues */
  queues: string[] | null;
  /** Tasks Per Minute */
  tasks_per_minute: number | null;
  /** Online Since */
  online_since: string | null;
  /** Offline Since */
  offline_since: string | null;
  /** Offline Reason */
  offline_reason: "shut_down" | "silent" | null;
  /**
   * Heartbeat Interval Seconds
   * @default 2
   */
  heartbeat_interval_seconds: number;
  /**
   * Late After Seconds
   * @default 15
   */
  late_after_seconds: number;
  /**
   * Offline After Seconds
   * @default 30
   */
  offline_after_seconds: number;
  /** Heartbeat Late */
  heartbeat_late: boolean | null;
}

/**
 * WorkflowCreateRequest
 * Request model for creating a workflow.
 */
export interface WorkflowCreateRequest {
  /** Name */
  name: string;
  /** Description */
  description?: string | null;
  /**
   * Enabled
   * @default true
   */
  enabled?: boolean;
  /** Base trigger configuration. */
  trigger: TriggerConfig;
  conditions?: ConditionGroup | null;
  /** Actions */
  actions: ActionConfig[];
  /**
   * Priority
   * @default 100
   */
  priority?: number;
  /** Max Executions Per Hour */
  max_executions_per_hour?: number | null;
  /**
   * Cooldown Seconds
   * @default 0
   */
  cooldown_seconds?: number;
  circuit_breaker?: CircuitBreakerConfig | null;
}

/**
 * WorkflowDefinition
 * Complete workflow definition.
 */
export interface WorkflowDefinition {
  /** Id */
  id: string | null;
  /** Name */
  name: string;
  /** Description */
  description: string | null;
  /**
   * Enabled
   * @default true
   */
  enabled: boolean;
  /** Base trigger configuration. */
  trigger: TriggerConfig;
  conditions: ConditionGroup | null;
  /** Actions */
  actions: ActionConfig[];
  /**
   * Priority
   * @default 100
   */
  priority: number;
  /** Max Executions Per Hour */
  max_executions_per_hour: number | null;
  /**
   * Cooldown Seconds
   * @default 0
   */
  cooldown_seconds: number;
  circuit_breaker: CircuitBreakerConfig | null;
  /** Created At */
  created_at: string | null;
  /** Updated At */
  updated_at: string | null;
  /** Created By */
  created_by: string | null;
  /**
   * Execution Count
   * @default 0
   */
  execution_count: number;
  /** Last Executed At */
  last_executed_at: string | null;
  /**
   * Success Count
   * @default 0
   */
  success_count: number;
  /**
   * Failure Count
   * @default 0
   */
  failure_count: number;
}

/**
 * WorkflowExecutionRecord
 * Execution history record.
 */
export interface WorkflowExecutionRecord {
  /** Id */
  id: number;
  /** Workflow Id */
  workflow_id: string;
  /**
   * Triggered At
   * @format date-time
   */
  triggered_at: string;
  /** Trigger Type */
  trigger_type: string;
  /** Trigger Event */
  trigger_event: Record<string, any>;
  /** Status */
  status:
    | "pending"
    | "running"
    | "completed"
    | "failed"
    | "rate_limited"
    | "circuit_open";
  /** Actions Executed */
  actions_executed: Record<string, any>[] | null;
  /** Error Message */
  error_message: string | null;
  /** Stack Trace */
  stack_trace: string | null;
  /** Started At */
  started_at: string | null;
  /** Completed At */
  completed_at: string | null;
  /** Duration Ms */
  duration_ms: number | null;
  /** Workflow Snapshot */
  workflow_snapshot: Record<string, any> | null;
  /** Circuit Breaker Key */
  circuit_breaker_key: string | null;
}

/**
 * WorkflowListItem
 * A workflow in the list, with its latest runs (newest first, at most 16).
 */
export interface WorkflowListItem {
  /** Id */
  id: string | null;
  /** Name */
  name: string;
  /** Description */
  description: string | null;
  /**
   * Enabled
   * @default true
   */
  enabled: boolean;
  /** Base trigger configuration. */
  trigger: TriggerConfig;
  conditions: ConditionGroup | null;
  /** Actions */
  actions: ActionConfig[];
  /**
   * Priority
   * @default 100
   */
  priority: number;
  /** Max Executions Per Hour */
  max_executions_per_hour: number | null;
  /**
   * Cooldown Seconds
   * @default 0
   */
  cooldown_seconds: number;
  circuit_breaker: CircuitBreakerConfig | null;
  /** Created At */
  created_at: string | null;
  /** Updated At */
  updated_at: string | null;
  /** Created By */
  created_by: string | null;
  /**
   * Execution Count
   * @default 0
   */
  execution_count: number;
  /** Last Executed At */
  last_executed_at: string | null;
  /**
   * Success Count
   * @default 0
   */
  success_count: number;
  /**
   * Failure Count
   * @default 0
   */
  failure_count: number;
  /** Recent Runs */
  recent_runs: WorkflowRunMark[];
}

/**
 * WorkflowRunMark
 * One of a workflow's latest runs, as the workflow list draws it.
 */
export interface WorkflowRunMark {
  /** Id */
  id: number;
  /** Status */
  status:
    | "pending"
    | "running"
    | "completed"
    | "failed"
    | "rate_limited"
    | "circuit_open";
  /**
   * Triggered At
   * @format date-time
   */
  triggered_at: string;
  /** Error Message */
  error_message: string | null;
}

/**
 * WorkflowUpdateRequest
 * Request model for updating a workflow.
 */
export interface WorkflowUpdateRequest {
  /** Name */
  name?: string | null;
  /** Description */
  description?: string | null;
  /** Enabled */
  enabled?: boolean | null;
  trigger?: TriggerConfig | null;
  conditions?: ConditionGroup | null;
  /** Actions */
  actions?: ActionConfig[] | null;
  /** Priority */
  priority?: number | null;
  /** Max Executions Per Hour */
  max_executions_per_hour?: number | null;
  /** Cooldown Seconds */
  cooldown_seconds?: number | null;
  circuit_breaker?: CircuitBreakerConfig | null;
}

import type {
  AxiosInstance,
  AxiosRequestConfig,
  AxiosResponse,
  HeadersDefaults,
  ResponseType,
} from "axios";
import axios from "axios";

export type QueryParamsType = Record<string | number, any>;

export interface FullRequestParams
  extends Omit<AxiosRequestConfig, "data" | "params" | "url" | "responseType"> {
  /** set parameter to `true` for call `securityWorker` for this request */
  secure?: boolean;
  /** request path */
  path: string;
  /** content type of request body */
  type?: ContentType;
  /** query params */
  query?: QueryParamsType;
  /** format of response (i.e. response.json() -> format: "json") */
  format?: ResponseType;
  /** request body */
  body?: unknown;
}

export type RequestParams = Omit<
  FullRequestParams,
  "body" | "method" | "query" | "path"
>;

export interface ApiConfig<SecurityDataType = unknown>
  extends Omit<AxiosRequestConfig, "data" | "cancelToken"> {
  securityWorker?: (
    securityData: SecurityDataType | null,
  ) => Promise<AxiosRequestConfig | void> | AxiosRequestConfig | void;
  secure?: boolean;
  format?: ResponseType;
}

export type ContentType =
  | "application/json"
  | "application/vnd.api+json"
  | "multipart/form-data"
  | "application/x-www-form-urlencoded"
  | "text/plain";

export class HttpClient<SecurityDataType = unknown> {
  public instance: AxiosInstance;
  private securityData: SecurityDataType | null = null;
  private securityWorker?: ApiConfig<SecurityDataType>["securityWorker"];
  private secure?: boolean;
  private format?: ResponseType;

  constructor({
    securityWorker,
    secure,
    format,
    ...axiosConfig
  }: ApiConfig<SecurityDataType> = {}) {
    this.instance = axios.create({
      ...axiosConfig,
      baseURL: axiosConfig.baseURL || "",
    });
    this.secure = secure;
    this.format = format;
    this.securityWorker = securityWorker;
  }

  public setSecurityData = (data: SecurityDataType | null) => {
    this.securityData = data;
  };

  protected mergeRequestParams(
    params1: AxiosRequestConfig,
    params2?: AxiosRequestConfig,
  ): AxiosRequestConfig {
    const method = params1.method || (params2 && params2.method);

    return {
      ...this.instance.defaults,
      ...params1,
      ...(params2 || {}),
      headers: {
        ...((method &&
          this.instance.defaults.headers[
            method.toLowerCase() as keyof HeadersDefaults
          ]) ||
          {}),
        ...(params1.headers || {}),
        ...((params2 && params2.headers) || {}),
      },
    };
  }

  protected stringifyFormItem(formItem: unknown) {
    if (typeof formItem === "object" && formItem !== null) {
      return JSON.stringify(formItem);
    } else {
      return `${formItem}`;
    }
  }

  protected createFormData(input: Record<string, unknown>): FormData {
    if (input instanceof FormData) {
      return input;
    }
    return Object.keys(input || {}).reduce((formData, key) => {
      const property = input[key];
      const propertyContent: any[] =
        property instanceof Array ? property : [property];

      for (const formItem of propertyContent) {
        const isFileType = formItem instanceof Blob || formItem instanceof File;
        formData.append(
          key,
          isFileType ? formItem : this.stringifyFormItem(formItem),
        );
      }

      return formData;
    }, new FormData());
  }

  public request = async <T = any, _E = any>({
    secure,
    path,
    type,
    query,
    format,
    body,
    ...params
  }: FullRequestParams): Promise<AxiosResponse<T>> => {
    const secureParams =
      ((typeof secure === "boolean" ? secure : this.secure) &&
        this.securityWorker &&
        (await this.securityWorker(this.securityData))) ||
      {};
    const requestParams = this.mergeRequestParams(params, secureParams);
    const responseFormat = format || this.format || undefined;

    if (
      type === "multipart/form-data" &&
      body &&
      body !== null &&
      typeof body === "object"
    ) {
      body = this.createFormData(body as Record<string, unknown>);
    }

    if (
      type === "text/plain" &&
      body &&
      body !== null &&
      typeof body !== "string"
    ) {
      body = JSON.stringify(body);
    }

    return this.instance.request({
      ...requestParams,
      headers: {
        ...(requestParams.headers || {}),
        ...(type ? { "Content-Type": type } : {}),
      },
      params: query,
      responseType: responseFormat,
      data: body,
      url: path,
    });
  };
}

/**
 * @title Celery Event Monitor
 * @version 0.1.0
 *
 * Real-time monitoring of Celery task events with WebSocket broadcasting
 */
export class Api<
  SecurityDataType extends unknown,
> extends HttpClient<SecurityDataType> {
  api = {
    /**
     * @description Get recent task events with filtering and pagination.
     *
     * @tags tasks
     * @name GetRecentEventsApiEventsRecentGet
     * @summary Get Recent Events
     * @request GET:/api/events/recent
     */
    getRecentEventsApiEventsRecentGet: (
      query?: {
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Page
         * @default 0
         */
        page?: number;
        /**
         * Aggregate
         * @default true
         */
        aggregate?: boolean;
        /** Sort By */
        sort_by?: string | null;
        /**
         * Sort Order
         * @default "desc"
         */
        sort_order?: string;
        /** Search */
        search?: string | null;
        /** Filters */
        filters?: string | null;
        /** Start Time */
        start_time?: string | null;
        /** End Time */
        end_time?: string | null;
        /** Filter State */
        filter_state?: string | null;
        /** Filter Worker */
        filter_worker?: string | null;
        /** Filter Task */
        filter_task?: string | null;
        /** Filter Queue */
        filter_queue?: string | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskListResponse, HTTPValidationError>({
        path: `/api/events/recent`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get all events for a specific task.
     *
     * @tags tasks
     * @name GetTaskEventsApiEventsTaskIdGet
     * @summary Get Task Events
     * @request GET:/api/events/{task_id}
     */
    getTaskEventsApiEventsTaskIdGet: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskEvent[], HTTPValidationError>({
        path: `/api/events/${taskId}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get latest progress, steps, and recent history for a task.
     *
     * @tags tasks
     * @name GetTaskProgressApiTasksTaskIdProgressGet
     * @summary Get Task Progress
     * @request GET:/api/tasks/{task_id}/progress
     */
    getTaskProgressApiTasksTaskIdProgressGet: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskProgressSnapshot, HTTPValidationError>({
        path: `/api/tasks/${taskId}/progress`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get currently active tasks, newest first (at most ``limit``, capped at 1000).
     *
     * @tags tasks
     * @name GetActiveTasksApiTasksActiveGet
     * @summary Get Active Tasks
     * @request GET:/api/tasks/active
     */
    getActiveTasksApiTasksActiveGet: (
      query?: {
        /**
         * Limit
         * @default 1000
         */
        limit?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskEvent[], HTTPValidationError>({
        path: `/api/tasks/active`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get tasks that have been marked as orphaned and NOT yet retried.
     *
     * @tags tasks
     * @name GetOrphanedTasksApiTasksOrphanedGet
     * @summary Get Orphaned Tasks
     * @request GET:/api/tasks/orphaned
     */
    getOrphanedTasksApiTasksOrphanedGet: (params: RequestParams = {}) =>
      this.request<TaskEvent[], HTTPValidationError>({
        path: `/api/tasks/orphaned`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Runs that succeeded and failed, runtime p95 and failing tasks, bucket by bucket, each beside where it was in the same window on the last 7 days.
     *
     * @tags tasks
     * @name GetTaskOverviewApiTasksOverviewGet
     * @summary Get Task Overview
     * @request GET:/api/tasks/overview
     */
    getTaskOverviewApiTasksOverviewGet: (
      query?: {
        /**
         * Range
         * Time range: 1h, 6h, 24h, 7d or 30d (in days)
         * @default "24h"
         */
        range?: "1h" | "6h" | "24h" | "7d" | "30d";
        /**
         * Tz
         * IANA time zone whose clock the buckets follow, e.g. Europe/Berlin; UTC when missing or unknown
         */
        tz?: string | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<DashboardOverview, HTTPValidationError>({
        path: `/api/tasks/overview`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get failed tasks within the last ``hours`` window.
     *
     * @tags tasks
     * @name GetRecentFailedTasksApiTasksFailedRecentGet
     * @summary Get Recent Failed Tasks
     * @request GET:/api/tasks/failed/recent
     */
    getRecentFailedTasksApiTasksFailedRecentGet: (
      query?: {
        /**
         * Hours
         * Lookback window in hours (defaults to configured value)
         */
        hours?: number | null;
        /**
         * Limit
         * @default 50
         */
        limit?: number;
        /**
         * Include Retried
         * @default false
         */
        include_retried?: boolean;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskEvent[], HTTPValidationError>({
        path: `/api/tasks/failed/recent`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Manually mark a task as resolved without altering its state.
     *
     * @tags tasks
     * @name ResolveTaskApiTasksTaskIdResolvePost
     * @summary Resolve Task
     * @request POST:/api/tasks/{task_id}/resolve
     */
    resolveTaskApiTasksTaskIdResolvePost: (
      taskId: string,
      data: ResolveTaskRequest | null,
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/tasks/${taskId}/resolve`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Remove manual resolution mark from a task.
     *
     * @tags tasks
     * @name ClearTaskResolutionApiTasksTaskIdResolveDelete
     * @summary Clear Task Resolution
     * @request DELETE:/api/tasks/{task_id}/resolve
     */
    clearTaskResolutionApiTasksTaskIdResolveDelete: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/tasks/${taskId}/resolve`,
        method: "DELETE",
        format: "json",
        ...params,
      }),

    /**
     * @description Deprecated: rerun one task with its captured inputs. Use POST /api/tasks/{task_id}/rerun, which returns the whole task action. This route takes the same path and records the same task action; it answers in its old shape.
     *
     * @tags tasks
     * @name RetryTaskApiTasksTaskIdRetryPost
     * @summary Retry Task
     * @request POST:/api/tasks/{task_id}/retry
     * @deprecated
     */
    retryTaskApiTasksTaskIdRetryPost: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<LegacyTaskRetryResponse, HTTPValidationError>({
        path: `/api/tasks/${taskId}/retry`,
        method: "POST",
        format: "json",
        ...params,
      }),

    /**
     * @description Check whether the selected tasks can be rerun, and with which inputs and queue.
     *
     * @tags task-actions
     * @name PreflightRerunReviewApiTaskActionsRerunPreflightPost
     * @summary Preflight Rerun Review
     * @request POST:/api/task-actions/rerun/preflight
     */
    preflightRerunReviewApiTaskActionsRerunPreflightPost: (
      data: RerunPreflightRequest,
      params: RequestParams = {},
    ) =>
      this.request<RerunPreflightResponse, HTTPValidationError>({
        path: `/api/task-actions/rerun/preflight`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Deprecated: the same as POST /api/task-actions/rerun/preflight.
     *
     * @tags task-actions
     * @name PreflightTaskActionApiTaskActionsPreflightPost
     * @summary Preflight Task Action
     * @request POST:/api/task-actions/preflight
     * @deprecated
     */
    preflightTaskActionApiTaskActionsPreflightPost: (
      data: RerunPreflightRequest,
      params: RequestParams = {},
    ) =>
      this.request<RerunPreflightResponse, HTTPValidationError>({
        path: `/api/task-actions/preflight`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name SubmitRerunReviewApiTaskActionsRerunPost
     * @summary Submit Rerun Review
     * @request POST:/api/task-actions/rerun
     */
    submitRerunReviewApiTaskActionsRerunPost: (
      data: RerunSubmitRequest,
      params: RequestParams = {},
    ) =>
      this.request<TaskActionDetail, HTTPValidationError>({
        path: `/api/task-actions/rerun`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name CreateTaskActionApiTaskActionsPost
     * @summary Create Task Action
     * @request POST:/api/task-actions
     */
    createTaskActionApiTaskActionsPost: (
      data: TaskActionCreateRequest,
      params: RequestParams = {},
    ) =>
      this.request<TaskActionDetail, HTTPValidationError>({
        path: `/api/task-actions`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name ListTaskActionsApiTaskActionsGet
     * @summary List Task Actions
     * @request GET:/api/task-actions
     */
    listTaskActionsApiTaskActionsGet: (
      query?: {
        /**
         * Limit
         * @min 1
         * @max 100
         * @default 20
         */
        limit?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskActionListResponse, HTTPValidationError>({
        path: `/api/task-actions`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name GetTaskActionConfigApiTaskActionsConfigGet
     * @summary Get Task Action Config
     * @request GET:/api/task-actions/config
     */
    getTaskActionConfigApiTaskActionsConfigGet: (params: RequestParams = {}) =>
      this.request<TaskActionConfigResponse, any>({
        path: `/api/task-actions/config`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name GetTaskActionApiTaskActionsActionIdGet
     * @summary Get Task Action
     * @request GET:/api/task-actions/{action_id}
     */
    getTaskActionApiTaskActionsActionIdGet: (
      actionId: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskActionDetail, HTTPValidationError>({
        path: `/api/task-actions/${actionId}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name PreflightSingleRerunApiTasksTaskIdRerunPreflightPost
     * @summary Preflight Single Rerun
     * @request POST:/api/tasks/{task_id}/rerun/preflight
     */
    preflightSingleRerunApiTasksTaskIdRerunPreflightPost: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<RerunPreflightResponse, HTTPValidationError>({
        path: `/api/tasks/${taskId}/rerun/preflight`,
        method: "POST",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags task-actions
     * @name RerunSingleTaskApiTasksTaskIdRerunPost
     * @summary Rerun Single Task
     * @request POST:/api/tasks/{task_id}/rerun
     */
    rerunSingleTaskApiTasksTaskIdRerunPost: (
      taskId: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskActionDetail, HTTPValidationError>({
        path: `/api/tasks/${taskId}/rerun`,
        method: "POST",
        format: "json",
        ...params,
      }),

    /**
     * @description Every worker Kanchi heard from (offline ones for an hour), with the queues it consumes and its throughput when this process knows them.
     *
     * @tags workers
     * @name GetWorkersApiWorkersGet
     * @summary Get Workers
     * @request GET:/api/workers
     */
    getWorkersApiWorkersGet: (params: RequestParams = {}) =>
      this.request<WorkerInfo[], any>({
        path: `/api/workers`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get information about a specific worker.
     *
     * @tags workers
     * @name GetWorkerApiWorkersHostnameGet
     * @summary Get Worker
     * @request GET:/api/workers/{hostname}
     */
    getWorkerApiWorkersHostnameGet: (
      hostname: string,
      params: RequestParams = {},
    ) =>
      this.request<WorkerInfo, HTTPValidationError>({
        path: `/api/workers/${hostname}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get recent worker events.
     *
     * @tags workers
     * @name GetRecentWorkerEventsApiWorkersEventsRecentGet
     * @summary Get Recent Worker Events
     * @request GET:/api/workers/events/recent
     */
    getRecentWorkerEventsApiWorkersEventsRecentGet: (
      query?: {
        /**
         * Limit
         * @default 50
         */
        limit?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/workers/events/recent`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Every queue Kanchi knows, with its depth as last read from the broker. With an active environment, the queues whose name its queue patterns select.
     *
     * @tags queues
     * @name ListQueuesApiQueuesGet
     * @summary List Queues
     * @request GET:/api/queues
     */
    listQueuesApiQueuesGet: (params: RequestParams = {}) =>
      this.request<QueueListResponse, HTTPValidationError>({
        path: `/api/queues`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description One queue: depth, history (a sample per poll), consumers and recent task names.
     *
     * @tags queues
     * @name GetQueueApiQueuesNameGet
     * @summary Get Queue
     * @request GET:/api/queues/{name}
     */
    getQueueApiQueuesNameGet: (name: string, params: RequestParams = {}) =>
      this.request<QueueDetail, HTTPValidationError>({
        path: `/api/queues/${name}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get schema information for WebSocket message types.
     *
     * @tags websocket
     * @name GetWebsocketMessageTypesApiWebsocketMessageTypesGet
     * @summary Get Websocket Message Types
     * @request GET:/api/websocket/message-types
     */
    getWebsocketMessageTypesApiWebsocketMessageTypesGet: (
      params: RequestParams = {},
    ) =>
      this.request<any, any>({
        path: `/api/websocket/message-types`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Receive log messages from frontend and write to unified log file (only in development mode).
     *
     * @tags logs
     * @name LogFrontendMessageApiLogsFrontendPost
     * @summary Log Frontend Message
     * @request POST:/api/logs/frontend
     */
    logFrontendMessageApiLogsFrontendPost: (
      data: LogEntry,
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/logs/frontend`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description List all registered tasks with optional filters. Args: tag: Filter by tag (case-insensitive partial match) name: Filter by task name (case-insensitive partial match)
     *
     * @tags registry
     * @name ListTasksApiRegistryTasksGet
     * @summary List Tasks
     * @request GET:/api/registry/tasks
     */
    listTasksApiRegistryTasksGet: (
      query?: {
        /** Tag */
        tag?: string | null;
        /** Name */
        name?: string | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskRegistryResponse[], HTTPValidationError>({
        path: `/api/registry/tasks`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get details about a specific task. Args: task_name: The name of the task to retrieve
     *
     * @tags registry
     * @name GetTaskApiRegistryTasksTaskNameGet
     * @summary Get Task
     * @request GET:/api/registry/tasks/{task_name}
     */
    getTaskApiRegistryTasksTaskNameGet: (
      taskName: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskRegistryResponse, HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Update task metadata (human_readable_name, description, tags). Args: task_name: The name of the task to update update_data: The fields to update
     *
     * @tags registry
     * @name UpdateTaskApiRegistryTasksTaskNamePut
     * @summary Update Task
     * @request PUT:/api/registry/tasks/{task_name}
     */
    updateTaskApiRegistryTasksTaskNamePut: (
      taskName: string,
      data: TaskRegistryUpdate,
      params: RequestParams = {},
    ) =>
      this.request<TaskRegistryResponse, HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}`,
        method: "PUT",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Get statistics for a specific task. Args: task_name: The name of the task hours: Number of hours to look back (default: 24)
     *
     * @tags registry
     * @name GetTaskStatsApiRegistryTasksTaskNameStatsGet
     * @summary Get Task Stats
     * @request GET:/api/registry/tasks/{task_name}/stats
     */
    getTaskStatsApiRegistryTasksTaskNameStatsGet: (
      taskName: string,
      query?: {
        /**
         * Hours
         * @default 24
         */
        hours?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskRegistryStats, HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}/stats`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get execution timeline for visualizing task frequency over time. Args: task_name: The name of the task hours: Number of hours to look back (default: 24) bucket_size_minutes: Size of each time bucket in minutes (default: 60)
     *
     * @tags registry
     * @name GetTaskTimelineApiRegistryTasksTaskNameTimelineGet
     * @summary Get Task Timeline
     * @request GET:/api/registry/tasks/{task_name}/timeline
     */
    getTaskTimelineApiRegistryTasksTaskNameTimelineGet: (
      taskName: string,
      query?: {
        /**
         * Hours
         * Number of hours to look back
         * @default 24
         */
        hours?: number;
        /**
         * Bucket Size Minutes
         * Bucket size in minutes (e.g., 60 for 1-hour buckets)
         * @default 60
         */
        bucket_size_minutes?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskTimelineResponse, HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}/timeline`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get all unique tags across all tasks.
     *
     * @tags registry
     * @name GetAllTagsApiRegistryTagsGet
     * @summary Get All Tags
     * @request GET:/api/registry/tags
     */
    getAllTagsApiRegistryTagsGet: (params: RequestParams = {}) =>
      this.request<string[], HTTPValidationError>({
        path: `/api/registry/tags`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get daily statistics for a task. Args: task_name: The name of the task start_date: Optional start date end_date: Optional end date days: Number of days to look back (default: 30, used if no dates specified)
     *
     * @tags registry
     * @name GetTaskDailyStatsApiRegistryTasksTaskNameDailyStatsGet
     * @summary Get Task Daily Stats
     * @request GET:/api/registry/tasks/{task_name}/daily-stats
     */
    getTaskDailyStatsApiRegistryTasksTaskNameDailyStatsGet: (
      taskName: string,
      query?: {
        /**
         * Start Date
         * Start date (YYYY-MM-DD)
         */
        start_date?: string | null;
        /**
         * End Date
         * End date (YYYY-MM-DD)
         */
        end_date?: string | null;
        /**
         * Days
         * Number of days to look back (if no dates specified)
         * @default 30
         */
        days?: number | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<TaskDailyStatsResponse[], HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}/daily-stats`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get trend summary for a task over the last N days. Returns: Summary with success rates, failure rates, and average runtime
     *
     * @tags registry
     * @name GetTaskTrendApiRegistryTasksTaskNameTrendGet
     * @summary Get Task Trend
     * @request GET:/api/registry/tasks/{task_name}/trend
     */
    getTaskTrendApiRegistryTasksTaskNameTrendGet: (
      taskName: string,
      query?: {
        /**
         * Days
         * Number of days to analyze
         * @default 7
         */
        days?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<Record<string, any>, HTTPValidationError>({
        path: `/api/registry/tasks/${taskName}/trend`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get statistics for all tasks on a specific date. Args: target_date: The date to get stats for (YYYY-MM-DD)
     *
     * @tags registry
     * @name GetAllTasksStatsForDateApiRegistryDailyStatsTargetDateGet
     * @summary Get All Tasks Stats For Date
     * @request GET:/api/registry/daily-stats/{target_date}
     */
    getAllTasksStatsForDateApiRegistryDailyStatsTargetDateGet: (
      targetDate: string,
      params: RequestParams = {},
    ) =>
      this.request<TaskDailyStatsResponse[], HTTPValidationError>({
        path: `/api/registry/daily-stats/${targetDate}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description List all environments.
     *
     * @tags environments
     * @name ListEnvironmentsApiEnvironmentsGet
     * @summary List Environments
     * @request GET:/api/environments
     */
    listEnvironmentsApiEnvironmentsGet: (params: RequestParams = {}) =>
      this.request<EnvironmentResponse[], any>({
        path: `/api/environments`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Create a new environment.
     *
     * @tags environments
     * @name CreateEnvironmentApiEnvironmentsPost
     * @summary Create Environment
     * @request POST:/api/environments
     */
    createEnvironmentApiEnvironmentsPost: (
      data: EnvironmentCreate,
      params: RequestParams = {},
    ) =>
      this.request<EnvironmentResponse, HTTPValidationError>({
        path: `/api/environments`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Get environment by ID.
     *
     * @tags environments
     * @name GetEnvironmentApiEnvironmentsEnvIdGet
     * @summary Get Environment
     * @request GET:/api/environments/{env_id}
     */
    getEnvironmentApiEnvironmentsEnvIdGet: (
      envId: string,
      params: RequestParams = {},
    ) =>
      this.request<EnvironmentResponse, HTTPValidationError>({
        path: `/api/environments/${envId}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Update an environment.
     *
     * @tags environments
     * @name UpdateEnvironmentApiEnvironmentsEnvIdPatch
     * @summary Update Environment
     * @request PATCH:/api/environments/{env_id}
     */
    updateEnvironmentApiEnvironmentsEnvIdPatch: (
      envId: string,
      data: EnvironmentUpdate,
      params: RequestParams = {},
    ) =>
      this.request<EnvironmentResponse, HTTPValidationError>({
        path: `/api/environments/${envId}`,
        method: "PATCH",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Delete an environment.
     *
     * @tags environments
     * @name DeleteEnvironmentApiEnvironmentsEnvIdDelete
     * @summary Delete Environment
     * @request DELETE:/api/environments/{env_id}
     */
    deleteEnvironmentApiEnvironmentsEnvIdDelete: (
      envId: string,
      params: RequestParams = {},
    ) =>
      this.request<void, HTTPValidationError>({
        path: `/api/environments/${envId}`,
        method: "DELETE",
        ...params,
      }),

    /**
     * @description Initialize or retrieve a session. If session_id is provided in header, retrieves existing or creates new.
     *
     * @tags sessions
     * @name InitializeSessionApiSessionsInitPost
     * @summary Initialize Session
     * @request POST:/api/sessions/init
     */
    initializeSessionApiSessionsInitPost: (params: RequestParams = {}) =>
      this.request<UserSessionResponse, HTTPValidationError>({
        path: `/api/sessions/init`,
        method: "POST",
        format: "json",
        ...params,
      }),

    /**
     * @description Get current session info.
     *
     * @tags sessions
     * @name GetCurrentSessionApiSessionsMeGet
     * @summary Get Current Session
     * @request GET:/api/sessions/me
     */
    getCurrentSessionApiSessionsMeGet: (params: RequestParams = {}) =>
      this.request<UserSessionResponse, HTTPValidationError>({
        path: `/api/sessions/me`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Update current session preferences.
     *
     * @tags sessions
     * @name UpdateCurrentSessionApiSessionsMePatch
     * @summary Update Current Session
     * @request PATCH:/api/sessions/me
     */
    updateCurrentSessionApiSessionsMePatch: (
      data: UserSessionUpdate,
      params: RequestParams = {},
    ) =>
      this.request<UserSessionResponse, HTTPValidationError>({
        path: `/api/sessions/me`,
        method: "PATCH",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Set active environment for current session.
     *
     * @tags sessions
     * @name SetSessionEnvironmentApiSessionsMeEnvironmentEnvironmentIdPost
     * @summary Set Session Environment
     * @request POST:/api/sessions/me/environment/{environment_id}
     */
    setSessionEnvironmentApiSessionsMeEnvironmentEnvironmentIdPost: (
      environmentId: string,
      params: RequestParams = {},
    ) =>
      this.request<UserSessionResponse, HTTPValidationError>({
        path: `/api/sessions/me/environment/${environmentId}`,
        method: "POST",
        format: "json",
        ...params,
      }),

    /**
     * @description Clear active environment for current session (show all).
     *
     * @tags sessions
     * @name ClearSessionEnvironmentApiSessionsMeEnvironmentDelete
     * @summary Clear Session Environment
     * @request DELETE:/api/sessions/me/environment
     */
    clearSessionEnvironmentApiSessionsMeEnvironmentDelete: (
      params: RequestParams = {},
    ) =>
      this.request<UserSessionResponse, HTTPValidationError>({
        path: `/api/sessions/me/environment`,
        method: "DELETE",
        format: "json",
        ...params,
      }),

    /**
     * @description Supported triggers, actions (with their parameters) and condition fields. Each condition field lists the triggers that provide it and its type; the operators that apply to each type are in ``operators``.
     *
     * @tags workflows
     * @name GetWorkflowMetadataApiWorkflowsMetadataGet
     * @summary Get Workflow Metadata
     * @request GET:/api/workflows/metadata
     */
    getWorkflowMetadataApiWorkflowsMetadataGet: (params: RequestParams = {}) =>
      this.request<any, any>({
        path: `/api/workflows/metadata`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Send a notification action once with a sample event, to check its destination. Nothing is saved and no guard applies. Only notification actions can be tested.
     *
     * @tags workflows
     * @name TestActionApiWorkflowsActionsTestPost
     * @summary Test Action
     * @request POST:/api/workflows/actions/test
     */
    testActionApiWorkflowsActionsTestPost: (
      data: ActionTestRequest,
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/workflows/actions/test`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Create a new workflow.
     *
     * @tags workflows
     * @name CreateWorkflowApiWorkflowsPost
     * @summary Create Workflow
     * @request POST:/api/workflows
     */
    createWorkflowApiWorkflowsPost: (
      data: WorkflowCreateRequest,
      params: RequestParams = {},
    ) =>
      this.request<WorkflowDefinition, HTTPValidationError>({
        path: `/api/workflows`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description List all workflows with optional filtering.
     *
     * @tags workflows
     * @name ListWorkflowsApiWorkflowsGet
     * @summary List Workflows
     * @request GET:/api/workflows
     */
    listWorkflowsApiWorkflowsGet: (
      query?: {
        /**
         * Enabled Only
         * @default false
         */
        enabled_only?: boolean;
        /** Trigger Type */
        trigger_type?: string | null;
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<WorkflowListItem[], HTTPValidationError>({
        path: `/api/workflows`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get a specific workflow by ID.
     *
     * @tags workflows
     * @name GetWorkflowApiWorkflowsWorkflowIdGet
     * @summary Get Workflow
     * @request GET:/api/workflows/{workflow_id}
     */
    getWorkflowApiWorkflowsWorkflowIdGet: (
      workflowId: string,
      params: RequestParams = {},
    ) =>
      this.request<WorkflowDefinition, HTTPValidationError>({
        path: `/api/workflows/${workflowId}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Update an existing workflow.
     *
     * @tags workflows
     * @name UpdateWorkflowApiWorkflowsWorkflowIdPut
     * @summary Update Workflow
     * @request PUT:/api/workflows/{workflow_id}
     */
    updateWorkflowApiWorkflowsWorkflowIdPut: (
      workflowId: string,
      data: WorkflowUpdateRequest,
      params: RequestParams = {},
    ) =>
      this.request<WorkflowDefinition, HTTPValidationError>({
        path: `/api/workflows/${workflowId}`,
        method: "PUT",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Delete a workflow.
     *
     * @tags workflows
     * @name DeleteWorkflowApiWorkflowsWorkflowIdDelete
     * @summary Delete Workflow
     * @request DELETE:/api/workflows/{workflow_id}
     */
    deleteWorkflowApiWorkflowsWorkflowIdDelete: (
      workflowId: string,
      params: RequestParams = {},
    ) =>
      this.request<void, HTTPValidationError>({
        path: `/api/workflows/${workflowId}`,
        method: "DELETE",
        ...params,
      }),

    /**
     * @description Get execution history for a workflow.
     *
     * @tags workflows
     * @name GetWorkflowExecutionsApiWorkflowsWorkflowIdExecutionsGet
     * @summary Get Workflow Executions
     * @request GET:/api/workflows/{workflow_id}/executions
     */
    getWorkflowExecutionsApiWorkflowsWorkflowIdExecutionsGet: (
      workflowId: string,
      query?: {
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<WorkflowExecutionRecord[], HTTPValidationError>({
        path: `/api/workflows/${workflowId}/executions`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get recent workflow executions across all workflows.
     *
     * @tags workflows
     * @name GetRecentExecutionsApiWorkflowsExecutionsRecentGet
     * @summary Get Recent Executions
     * @request GET:/api/workflows/executions/recent
     */
    getRecentExecutionsApiWorkflowsExecutionsRecentGet: (
      query?: {
        /** Status */
        status?: string | null;
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<WorkflowExecutionRecord[], HTTPValidationError>({
        path: `/api/workflows/executions/recent`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Evaluate the workflow's conditions against a sample event. The body is the event context, e.g. ``{"task_name": "tasks.pay", "exception": "TimeoutError()"}``; fields left out are filled with sample values for the workflow's trigger. With ``run_actions=true`` the actions also run once when the conditions match. Test runs skip the guards and are not stored as executions.
     *
     * @tags workflows
     * @name TestWorkflowApiWorkflowsWorkflowIdTestPost
     * @summary Test Workflow
     * @request POST:/api/workflows/{workflow_id}/test
     */
    testWorkflowApiWorkflowsWorkflowIdTestPost: (
      workflowId: string,
      data: Record<string, any>,
      query?: {
        /**
         * Run Actions
         * @default false
         */
        run_actions?: boolean;
      },
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/workflows/${workflowId}/test`,
        method: "POST",
        query: query,
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Create a new action configuration (e.g., Slack webhook). Responses never contain a stored webhook URL: `config.webhook_url` is masked and `config.webhook_url_set` says whether one is stored.
     *
     * @tags action-configs
     * @name CreateActionConfigApiActionConfigsPost
     * @summary Create Action Config
     * @request POST:/api/action-configs
     */
    createActionConfigApiActionConfigsPost: (
      data: ActionConfigCreateRequest,
      params: RequestParams = {},
    ) =>
      this.request<ActionConfigDefinition, HTTPValidationError>({
        path: `/api/action-configs`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description List all action configurations.
     *
     * @tags action-configs
     * @name ListActionConfigsApiActionConfigsGet
     * @summary List Action Configs
     * @request GET:/api/action-configs
     */
    listActionConfigsApiActionConfigsGet: (
      query?: {
        /** Action Type */
        action_type?: string | null;
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
      },
      params: RequestParams = {},
    ) =>
      this.request<ActionConfigDefinition[], HTTPValidationError>({
        path: `/api/action-configs`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Send a fixed test message to a Slack webhook before saving it. `webhook_url` tests a new or changed URL; `config_id` tests a stored webhook. Nothing is saved and the webhook's usage count is not changed.
     *
     * @tags action-configs
     * @name TestSlackWebhookApiActionConfigsTestPost
     * @summary Test Slack Webhook
     * @request POST:/api/action-configs/test
     */
    testSlackWebhookApiActionConfigsTestPost: (
      data: SlackWebhookTestRequest,
      params: RequestParams = {},
    ) =>
      this.request<ActionResult, HTTPValidationError>({
        path: `/api/action-configs/test`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Get a specific action configuration.
     *
     * @tags action-configs
     * @name GetActionConfigApiActionConfigsConfigIdGet
     * @summary Get Action Config
     * @request GET:/api/action-configs/{config_id}
     */
    getActionConfigApiActionConfigsConfigIdGet: (
      configId: string,
      params: RequestParams = {},
    ) =>
      this.request<ActionConfigDefinition, HTTPValidationError>({
        path: `/api/action-configs/${configId}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Update an action configuration. A missing, empty or masked `config.webhook_url` keeps the stored one.
     *
     * @tags action-configs
     * @name UpdateActionConfigApiActionConfigsConfigIdPut
     * @summary Update Action Config
     * @request PUT:/api/action-configs/{config_id}
     */
    updateActionConfigApiActionConfigsConfigIdPut: (
      configId: string,
      data: ActionConfigUpdateRequest,
      params: RequestParams = {},
    ) =>
      this.request<ActionConfigDefinition, HTTPValidationError>({
        path: `/api/action-configs/${configId}`,
        method: "PUT",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Delete an action configuration.
     *
     * @tags action-configs
     * @name DeleteActionConfigApiActionConfigsConfigIdDelete
     * @summary Delete Action Config
     * @request DELETE:/api/action-configs/{config_id}
     */
    deleteActionConfigApiActionConfigsConfigIdDelete: (
      configId: string,
      params: RequestParams = {},
    ) =>
      this.request<void, HTTPValidationError>({
        path: `/api/action-configs/${configId}`,
        method: "DELETE",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name FetchAuthConfigApiAuthConfigGet
     * @summary Fetch Auth Config
     * @request GET:/api/auth/config
     */
    fetchAuthConfigApiAuthConfigGet: (params: RequestParams = {}) =>
      this.request<AuthConfigResponse, any>({
        path: `/api/auth/config`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name BasicLoginApiAuthBasicLoginPost
     * @summary Basic Login
     * @request POST:/api/auth/basic/login
     */
    basicLoginApiAuthBasicLoginPost: (
      data: BasicLoginRequest,
      params: RequestParams = {},
    ) =>
      this.request<LoginResponse, HTTPValidationError>({
        path: `/api/auth/basic/login`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name RefreshTokensApiAuthRefreshPost
     * @summary Refresh Tokens
     * @request POST:/api/auth/refresh
     */
    refreshTokensApiAuthRefreshPost: (
      data: RefreshRequest,
      params: RequestParams = {},
    ) =>
      this.request<LoginResponse, HTTPValidationError>({
        path: `/api/auth/refresh`,
        method: "POST",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description End the caller's own session, the one its access token belongs to. `session_id` in the body is accepted for old clients and ignored: taking it from the body let anyone end anyone's session.
     *
     * @tags auth
     * @name LogoutApiAuthLogoutPost
     * @summary Logout
     * @request POST:/api/auth/logout
     */
    logoutApiAuthLogoutPost: (
      data: LogoutRequest | null,
      params: RequestParams = {},
    ) =>
      this.request<void, HTTPValidationError>({
        path: `/api/auth/logout`,
        method: "POST",
        body: data,
        type: "application/json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name GetCurrentUserApiAuthMeGet
     * @summary Get Current User
     * @request GET:/api/auth/me
     */
    getCurrentUserApiAuthMeGet: (params: RequestParams = {}) =>
      this.request<UserInfo, any>({
        path: `/api/auth/me`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name OauthAuthorizeApiAuthOauthProviderAuthorizeGet
     * @summary Oauth Authorize
     * @request GET:/api/auth/oauth/{provider}/authorize
     */
    oauthAuthorizeApiAuthOauthProviderAuthorizeGet: (
      provider: string,
      query?: {
        /** Redirect To */
        redirect_to?: string | null;
        /** Session Id */
        session_id?: string | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/auth/oauth/${provider}/authorize`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * No description
     *
     * @tags auth
     * @name OauthCallbackApiAuthOauthProviderCallbackGet
     * @summary Oauth Callback
     * @request GET:/api/auth/oauth/{provider}/callback
     */
    oauthCallbackApiAuthOauthProviderCallbackGet: (
      provider: string,
      query?: {
        /** Code */
        code?: string | null;
        /** State */
        state?: string | null;
        /** Error */
        error?: string | null;
      },
      params: RequestParams = {},
    ) =>
      this.request<any, HTTPValidationError>({
        path: `/api/auth/oauth/${provider}/callback`,
        method: "GET",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Get grouped application configuration with defaults applied.
     *
     * @tags config
     * @name GetConfigSnapshotApiConfigGet
     * @summary Get Config Snapshot
     * @request GET:/api/config
     */
    getConfigSnapshotApiConfigGet: (params: RequestParams = {}) =>
      this.request<AppConfigSnapshot, any>({
        path: `/api/config`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description List the application settings (not Kanchi's own `system.*` keys).
     *
     * @tags config
     * @name ListSettingsApiConfigSettingsGet
     * @summary List Settings
     * @request GET:/api/config/settings
     */
    listSettingsApiConfigSettingsGet: (params: RequestParams = {}) =>
      this.request<AppSetting[], any>({
        path: `/api/config/settings`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Get a single application setting. `system.*` keys are not settings: 404.
     *
     * @tags config
     * @name GetSettingApiConfigSettingsKeyGet
     * @summary Get Setting
     * @request GET:/api/config/settings/{key}
     */
    getSettingApiConfigSettingsKeyGet: (
      key: string,
      params: RequestParams = {},
    ) =>
      this.request<AppSetting, HTTPValidationError>({
        path: `/api/config/settings/${key}`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Create or update an application setting. `system.*` keys answer 403.
     *
     * @tags config
     * @name UpsertSettingApiConfigSettingsKeyPut
     * @summary Upsert Setting
     * @request PUT:/api/config/settings/{key}
     */
    upsertSettingApiConfigSettingsKeyPut: (
      key: string,
      data: AppSettingUpdate,
      params: RequestParams = {},
    ) =>
      this.request<AppSetting, HTTPValidationError>({
        path: `/api/config/settings/${key}`,
        method: "PUT",
        body: data,
        type: "application/json",
        format: "json",
        ...params,
      }),

    /**
     * @description Delete a setting (falls back to default). `system.*` keys answer 403.
     *
     * @tags config
     * @name DeleteSettingApiConfigSettingsKeyDelete
     * @summary Delete Setting
     * @request DELETE:/api/config/settings/{key}
     */
    deleteSettingApiConfigSettingsKeyDelete: (
      key: string,
      params: RequestParams = {},
    ) =>
      this.request<void, HTTPValidationError>({
        path: `/api/config/settings/${key}`,
        method: "DELETE",
        ...params,
      }),

    /**
     * @description Get normalized data retention policy values.
     *
     * @tags config
     * @name GetRetentionPolicyApiConfigRetentionGet
     * @summary Get Retention Policy
     * @request GET:/api/config/retention
     */
    getRetentionPolicyApiConfigRetentionGet: (params: RequestParams = {}) =>
      this.request<DataRetentionConfig, any>({
        path: `/api/config/retention`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Run retention cleanup, optionally as a dry-run preview.
     *
     * @tags config
     * @name RunRetentionCleanupApiConfigRetentionCleanupPost
     * @summary Run Retention Cleanup
     * @request POST:/api/config/retention/cleanup
     */
    runRetentionCleanupApiConfigRetentionCleanupPost: (
      query?: {
        /**
         * Dry Run
         * @default true
         */
        dry_run?: boolean;
      },
      params: RequestParams = {},
    ) =>
      this.request<RetentionCleanupResponse, HTTPValidationError>({
        path: `/api/config/retention/cleanup`,
        method: "POST",
        query: query,
        format: "json",
        ...params,
      }),

    /**
     * @description Public health endpoint: consumer state only, no URLs or platform details.
     *
     * @name HealthCheckApiHealthGet
     * @summary Health Check
     * @request GET:/api/health
     */
    healthCheckApiHealthGet: (params: RequestParams = {}) =>
      this.request<any, any>({
        path: `/api/health`,
        method: "GET",
        format: "json",
        ...params,
      }),

    /**
     * @description Detailed health information (authentication required when enabled). A sync handler: FastAPI runs it in the thread pool, so its database queries do not block the event loop (and with it the WebSocket broadcaster).
     *
     * @name HealthDetailsApiHealthDetailsGet
     * @summary Health Details
     * @request GET:/api/health/details
     */
    healthDetailsApiHealthDetailsGet: (params: RequestParams = {}) =>
      this.request<any, any>({
        path: `/api/health/details`,
        method: "GET",
        format: "json",
        ...params,
      }),
  };
  metrics = {
    /**
     * No description
     *
     * @name MetricsMetricsGet
     * @summary Metrics
     * @request GET:/metrics
     */
    metricsMetricsGet: (params: RequestParams = {}) =>
      this.request<any, any>({
        path: `/metrics`,
        method: "GET",
        format: "json",
        ...params,
      }),
  };
}
