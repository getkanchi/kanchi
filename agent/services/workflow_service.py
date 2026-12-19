"""Service for managing workflows."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from typing import Any, cast

from sqlalchemy import and_
from sqlalchemy.orm import Session

from database import WorkflowDB, WorkflowExecutionDB, ensure_utc_isoformat
from models import (
    ActionConfig,
    CircuitBreakerConfig,
    CircuitBreakerState,
    ConditionGroup,
    TriggerConfig,
    WorkflowCreateRequest,
    WorkflowDefinition,
    WorkflowExecutionRecord,
    WorkflowRunMark,
    WorkflowUpdateRequest,
)
from services.actions.registry import validate_action
from services.workflow_catalog import TRIGGER_METADATA
from services.workflow_conditions import (  # noqa: F401 (re-exported for callers and tests)
    MAX_MATCH_INPUT_LENGTH,
    MAX_MATCH_PATTERN_LENGTH,
    compile_match_pattern,
    validate_condition_group,
)

logger = logging.getLogger(__name__)

# Execution rows that mean the workflow's actions ran (or are running). Rows written for
# skipped events ("circuit_open", "rate_limited") are history only: the hourly limit and the
# circuit breaker never count them, so skipping cannot extend a limit.
COUNTED_STATUSES = ("running", "completed", "failed")
INTERRUPTED_MESSAGE = "Interrupted: Kanchi stopped before this execution finished"


@dataclass(frozen=True)
class GuardDecision:
    """Whether a matching event may run a workflow now.

    ``record_skip`` is true when the skip is written to the execution history (the
    circuit breaker); cooldown and hourly-limit skips are only logged.
    """

    allowed: bool
    reason: str | None = None
    circuit_breaker_key: str | None = None
    record_skip: bool = False


class WorkflowService:
    """Service for workflow CRUD operations."""

    def __init__(
        self,
        session: Session,
        on_run: Callable[[WorkflowExecutionRecord], None] | None = None,
    ):
        self.session = session
        # Told about every run this service records or changes, after it is committed (the
        # workflow engine passes the WebSocket broadcast).
        self.on_run = on_run

    def _announce(self, *executions: WorkflowExecutionDB) -> None:
        if self.on_run is None:
            return
        for execution_db in executions:
            try:
                self.on_run(self._db_to_execution(execution_db))
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Could not announce workflow run %s: %s", execution_db.id, exc)

    @staticmethod
    def _circuit_candidate_fields(
        workflow: WorkflowDefinition, config: CircuitBreakerConfig
    ) -> list[str]:
        """Determine which context fields should be inspected for circuit breaker grouping."""
        candidates: list[str] = []

        if config.context_field:
            candidates.append(config.context_field)

        trigger_type = workflow.trigger.type
        if trigger_type.startswith("task."):
            candidates.extend(["root_id", "task_id"])
        elif trigger_type.startswith("worker."):
            candidates.extend(["hostname", "worker_name"])

        # Always consider task identifiers as fallback for safety
        candidates.extend(["root_id", "task_id"])

        # Deduplicate while preserving order
        seen: set[str] = set()
        ordered = []
        for field in candidates:
            if field and field not in seen:
                seen.add(field)
                ordered.append(field)

        return ordered

    def _json_safe(self, value: Any) -> Any:
        """Convert complex objects (datetimes, UUIDs, Pydantic models) into JSON-safe structures."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return ensure_utc_isoformat(value)

        if isinstance(value, date):
            return value.isoformat()

        if isinstance(value, uuid.UUID):
            return str(value)

        if isinstance(value, Enum):
            return value.value

        if isinstance(value, dict):
            return {key: self._json_safe(val) for key, val in value.items()}

        if isinstance(value, (list, tuple, set)):
            return [self._json_safe(item) for item in value]

        # Support Pydantic v1 (`dict`) and v2 (`model_dump`)
        if hasattr(value, "model_dump"):
            try:
                return self._json_safe(value.model_dump())
            except Exception:
                pass

        if hasattr(value, "dict") and callable(value.dict):
            try:
                return self._json_safe(value.dict())
            except Exception:
                pass

        if hasattr(value, "__dict__"):
            return self._json_safe(vars(value))

        return value

    def resolve_circuit_breaker_key(
        self, workflow: WorkflowDefinition, context: dict[str, Any]
    ) -> tuple[str | None, str | None]:
        """Resolve the circuit breaker grouping key (value, field)."""
        config = workflow.circuit_breaker
        if not config or not config.enabled:
            return None, None

        candidate_fields = self._circuit_candidate_fields(workflow, config)
        for field in candidate_fields:
            value = context.get(field)
            if value is not None:
                value_str = str(value).strip()
                if value_str:
                    return value_str, field

        return None, None

    def is_circuit_breaker_open(
        self, workflow: WorkflowDefinition, context: dict[str, Any]
    ) -> CircuitBreakerState:
        """Check whether the circuit breaker should prevent execution.

        The breaker groups executions by a context value (``context_field``, else root_id
        for task triggers and the hostname for worker triggers). It is **open** for a group
        while that group has ``max_executions`` executions that ran within the last
        ``window_seconds``; matching events are then skipped and recorded as
        ``circuit_open``. Skips are not executions, so they never keep it open. It
        **half-opens** when the oldest of those executions leaves the window: the next
        event runs, and the breaker opens again only if that brings the group back to the
        limit. It is **closed** while the group is below the limit.
        """
        config = workflow.circuit_breaker
        if not config or not config.enabled:
            return CircuitBreakerState(is_open=False)

        key, field = self.resolve_circuit_breaker_key(workflow, context)

        if not key:
            return CircuitBreakerState(is_open=False)

        window_start = datetime.now(UTC) - timedelta(seconds=config.window_seconds)

        recent: Any = self.session.query(WorkflowExecutionDB.triggered_at).filter(
            and_(
                WorkflowExecutionDB.workflow_id == workflow.id,
                WorkflowExecutionDB.circuit_breaker_key == key,
                WorkflowExecutionDB.triggered_at >= window_start,
                WorkflowExecutionDB.status.in_(COUNTED_STATUSES),
            )
        )
        recent_count = recent.count()

        if recent_count >= config.max_executions:
            oldest = recent.order_by(WorkflowExecutionDB.triggered_at.asc()).limit(1).scalar()
            reopens = (
                f"; next run allowed after {ensure_utc_isoformat(oldest + timedelta(seconds=config.window_seconds))}"
                if oldest
                else ""
            )
            reason = (
                f"Circuit breaker open for workflow '{workflow.name}' "
                f"(field={field or 'context'}, key={key}) - "
                f"{recent_count} executions within {config.window_seconds}s "
                f"(limit={config.max_executions}){reopens}"
            )
            return CircuitBreakerState(is_open=True, reason=reason, key=key, field=field)

        return CircuitBreakerState(is_open=False, key=key, field=field)

    def record_circuit_breaker_skip(
        self,
        workflow: WorkflowDefinition,
        trigger_type: str,
        trigger_event: dict[str, Any],
        workflow_snapshot: dict[str, Any],
        circuit_breaker_key: str | None,
        reason: str,
    ) -> None:
        """Persist a workflow execution record for a circuit breaker skip."""
        execution_db = WorkflowExecutionDB(
            workflow_id=workflow.id,
            trigger_type=trigger_type,
            trigger_event=self._json_safe(trigger_event),
            status="circuit_open",
            error_message=reason,
            actions_executed=[],
            circuit_breaker_key=circuit_breaker_key,
            workflow_snapshot=self._json_safe(workflow_snapshot),
        )

        self.session.add(execution_db)
        self.session.commit()
        self._announce(execution_db)

    def _validate_workflow_definition(
        self,
        trigger: TriggerConfig,
        actions: list[ActionConfig],
        conditions: ConditionGroup | None = None,
        *,
        cooldown_seconds: int | None = 0,
        max_executions_per_hour: int | None = None,
    ):
        """Raise ValueError, with a message for the user, if the workflow cannot run."""
        valid_triggers = {meta["type"] for meta in TRIGGER_METADATA}
        if trigger.type not in valid_triggers:
            raise ValueError(f"Unsupported trigger type: {trigger.type}")

        validate_condition_group(conditions, trigger.type)

        for index, action in enumerate(actions, start=1):
            try:
                validate_action(action.type, action.params, self.session)
            except ValueError as exc:
                raise ValueError(f"Action {index}: {exc}") from exc

        if cooldown_seconds is not None and cooldown_seconds < 0:
            raise ValueError("Cooldown cannot be negative")
        if max_executions_per_hour is not None and max_executions_per_hour < 0:
            raise ValueError("Max executions per hour cannot be negative")

    def _coerce_actions(self, actions: list[Any]) -> list[ActionConfig]:
        coerced = []
        for action in actions:
            if isinstance(action, ActionConfig):
                coerced.append(action)
            else:
                coerced.append(ActionConfig(**action))
        return coerced

    # ==================== Workflow CRUD ====================

    def create_workflow(self, workflow_data: WorkflowCreateRequest) -> WorkflowDefinition:
        """Create a new workflow."""
        workflow_id = str(uuid.uuid4())

        actions = self._coerce_actions(workflow_data.actions)
        self._validate_workflow_definition(
            workflow_data.trigger,
            actions,
            workflow_data.conditions,
            cooldown_seconds=workflow_data.cooldown_seconds,
            max_executions_per_hour=workflow_data.max_executions_per_hour,
        )

        workflow_db = WorkflowDB(
            id=workflow_id,
            name=workflow_data.name,
            description=workflow_data.description,
            enabled=workflow_data.enabled,
            trigger_type=workflow_data.trigger.type,
            trigger_config=workflow_data.trigger.config,
            conditions=workflow_data.conditions.dict() if workflow_data.conditions else None,
            actions=[action.dict() for action in actions],
            priority=workflow_data.priority,
            max_executions_per_hour=workflow_data.max_executions_per_hour,
            cooldown_seconds=workflow_data.cooldown_seconds,
            circuit_breaker_config=workflow_data.circuit_breaker.dict()
            if workflow_data.circuit_breaker
            else None,
        )

        self.session.add(workflow_db)
        self.session.commit()

        logger.info(f"Created workflow: {workflow_data.name} (id={workflow_id})")

        return self._db_to_workflow(workflow_db)

    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        """Get workflow by ID."""
        workflow_db = self.session.query(WorkflowDB).filter_by(id=workflow_id).first()
        return self._db_to_workflow(workflow_db) if workflow_db else None

    def list_workflows(
        self,
        enabled_only: bool = False,
        trigger_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[WorkflowDefinition]:
        """List workflows with filtering."""
        query = self.session.query(WorkflowDB)

        if enabled_only:
            query = query.filter(WorkflowDB.enabled == True)  # noqa: E712 (SQL expression)

        if trigger_type:
            query = query.filter(WorkflowDB.trigger_type == trigger_type)

        query = query.order_by(WorkflowDB.priority.desc(), WorkflowDB.created_at.desc())
        query = query.limit(limit).offset(offset)

        workflows_db = query.all()
        return [self._db_to_workflow(w) for w in workflows_db]

    def update_workflow(
        self, workflow_id: str, updates: WorkflowUpdateRequest
    ) -> WorkflowDefinition | None:
        """Update an existing workflow."""
        workflow_db = self.session.query(WorkflowDB).filter_by(id=workflow_id).first()

        if not workflow_db:
            return None

        # Apply updates
        update_dict = updates.dict(exclude_unset=True)

        for field, value in update_dict.items():
            if field == "trigger" and value is not None:
                workflow_db.trigger_type = value["type"]
                workflow_db.trigger_config = value.get("config", {})
            elif field == "conditions":
                workflow_db.conditions = value
            elif field == "actions" and value is not None:
                workflow_db.actions = [
                    action.dict() if hasattr(action, "dict") else action for action in value
                ]
            elif field == "circuit_breaker":
                if value is None:
                    workflow_db.circuit_breaker_config = None
                elif hasattr(value, "dict"):
                    workflow_db.circuit_breaker_config = value.dict()
                else:
                    workflow_db.circuit_breaker_config = value
            elif hasattr(workflow_db, field):
                setattr(workflow_db, field, value)

        trigger = TriggerConfig(
            type=workflow_db.trigger_type, config=workflow_db.trigger_config or {}
        )
        actions_payload = self._coerce_actions(workflow_db.actions or [])
        conditions = ConditionGroup(**workflow_db.conditions) if workflow_db.conditions else None
        self._validate_workflow_definition(
            trigger,
            actions_payload,
            conditions,
            cooldown_seconds=cast(int | None, workflow_db.cooldown_seconds),
            max_executions_per_hour=cast(int | None, workflow_db.max_executions_per_hour),
        )

        workflow_db.updated_at = datetime.now(UTC)
        self.session.commit()

        logger.info(f"Updated workflow: {workflow_id}")

        return self._db_to_workflow(workflow_db)

    def delete_workflow(self, workflow_id: str) -> bool:
        """Delete a workflow."""
        workflow_db = self.session.query(WorkflowDB).filter_by(id=workflow_id).first()

        if not workflow_db:
            return False

        self.session.delete(workflow_db)
        self.session.commit()

        logger.info(f"Deleted workflow: {workflow_id}")
        return True

    # ==================== Workflow Execution Tracking ====================

    def get_active_workflows_for_trigger(self, trigger_type: str) -> list[WorkflowDefinition]:
        """Get all enabled workflows for a specific trigger type."""
        workflows_db = (
            self.session.query(WorkflowDB)
            .filter(
                and_(
                    WorkflowDB.enabled == True,  # noqa: E712 (SQL expression)
                    WorkflowDB.trigger_type == trigger_type,
                )
            )
            .order_by(WorkflowDB.priority.desc())
            .all()
        )

        return [self._db_to_workflow(w) for w in workflows_db]

    def can_execute_workflow(self, workflow_id: str) -> tuple[bool, str | None]:
        """Check the cooldown and the hourly limit.

        - Cooldown: after an execution starts, the workflow does not run again for
          ``cooldown_seconds``.
        - Hourly limit: at most ``max_executions_per_hour`` executions that ran (running,
          completed or failed) in any rolling 60 minutes; 0 or empty means no limit.

        Matching events refused here are skipped without an execution row.

        Returns:
            (can_execute, reason)
        """
        workflow_db = self.session.query(WorkflowDB).filter_by(id=workflow_id).first()

        if not workflow_db:
            return False, "Workflow not found"

        if not workflow_db.enabled:
            return False, "Workflow is disabled"

        now = datetime.now(UTC)

        if workflow_db.cooldown_seconds and workflow_db.last_executed_at:
            cooldown_until = workflow_db.last_executed_at + timedelta(
                seconds=workflow_db.cooldown_seconds
            )
            if now < cooldown_until:
                return False, f"Cooldown active until {cooldown_until.isoformat()}"

        if workflow_db.max_executions_per_hour:
            one_hour_ago = now - timedelta(hours=1)
            recent_executions = (
                self.session.query(WorkflowExecutionDB)
                .filter(
                    and_(
                        WorkflowExecutionDB.workflow_id == workflow_id,
                        WorkflowExecutionDB.triggered_at >= one_hour_ago,
                        WorkflowExecutionDB.status.in_(COUNTED_STATUSES),
                    )
                )
                .count()
            )

            if recent_executions >= workflow_db.max_executions_per_hour:
                return False, f"Rate limit exceeded ({workflow_db.max_executions_per_hour}/hour)"

        return True, None

    def check_guards(self, workflow: WorkflowDefinition, context: dict[str, Any]) -> GuardDecision:
        """Apply cooldown, hourly limit and circuit breaker, in that order.

        The workflow engine runs this and the execution that follows on one worker, so no
        other execution of any workflow can start between the check and the recording.
        """
        allowed, reason = self.can_execute_workflow(str(workflow.id))
        if not allowed:
            return GuardDecision(allowed=False, reason=reason)
        state = self.is_circuit_breaker_open(workflow, context)
        if state.is_open:
            return GuardDecision(
                allowed=False,
                reason=state.reason,
                circuit_breaker_key=state.key,
                record_skip=True,
            )
        return GuardDecision(allowed=True, circuit_breaker_key=state.key)

    def record_workflow_execution_start(
        self,
        workflow_id: str,
        trigger_type: str,
        trigger_event: dict[str, Any],
        workflow_snapshot: dict[str, Any],
        circuit_breaker_key: str | None = None,
    ) -> int:
        """Create workflow execution record."""
        now = datetime.now(UTC)
        execution_db = WorkflowExecutionDB(
            workflow_id=workflow_id,
            trigger_type=trigger_type,
            trigger_event=self._json_safe(trigger_event),
            status="running",
            triggered_at=now,
            started_at=now,
            workflow_snapshot=self._json_safe(workflow_snapshot),
            circuit_breaker_key=circuit_breaker_key,
        )

        self.session.add(execution_db)
        # The cooldown runs from the start of an execution. A run is not a change to the
        # workflow, so `updated_at` keeps its value instead of taking its onupdate default.
        self.session.query(WorkflowDB).filter_by(id=workflow_id).update(
            {WorkflowDB.last_executed_at: now, WorkflowDB.updated_at: WorkflowDB.updated_at},
            synchronize_session=False,
        )
        self.session.commit()
        self._announce(execution_db)

        return execution_db.id

    def update_workflow_execution(
        self,
        execution_id: int,
        status: str,
        actions_executed: list[dict[str, Any]] | None = None,
        error_message: str | None = None,
        stack_trace: str | None = None,
    ):
        """Update workflow execution record."""
        execution_db = self.session.query(WorkflowExecutionDB).filter_by(id=execution_id).first()

        if not execution_db:
            logger.error(f"Workflow execution not found: {execution_id}")
            return

        completed_at = datetime.now(UTC)
        execution_db.status = status
        execution_db.completed_at = completed_at

        # Columns are UTCDateTime, so started_at is aware UTC on every database.
        if execution_db.started_at:
            duration = (completed_at - execution_db.started_at).total_seconds() * 1000
            execution_db.duration_ms = int(duration)

        if actions_executed is not None:
            execution_db.actions_executed = self._json_safe(actions_executed)

        if error_message:
            execution_db.error_message = error_message

        if stack_trace:
            execution_db.stack_trace = stack_trace

        self.session.commit()
        self._announce(execution_db)

    def update_workflow_stats(self, workflow_id: str, success: bool):
        """Count a finished run. Counting is not a change to the workflow: `updated_at` keeps
        its value, and the increments happen in the database."""
        outcome = WorkflowDB.success_count if success else WorkflowDB.failure_count
        self.session.query(WorkflowDB).filter_by(id=workflow_id).update(
            {
                WorkflowDB.execution_count: WorkflowDB.execution_count + 1,
                outcome: outcome + 1,
                WorkflowDB.updated_at: WorkflowDB.updated_at,
            },
            synchronize_session=False,
        )
        self.session.commit()

    def mark_executions_interrupted(
        self,
        execution_ids: list[int] | None = None,
        *,
        started_before: datetime | None = None,
    ) -> int:
        """Mark executions still ``running`` as failed, so none stays running for ever.

        Pass the ids this process left unfinished at shutdown, or ``started_before`` to
        sweep rows a crashed process left behind. Returns the number of rows changed.
        """
        if not execution_ids and started_before is None:
            return 0
        query = self.session.query(WorkflowExecutionDB).filter(
            WorkflowExecutionDB.status.in_(["running"])
        )
        if execution_ids:
            query = query.filter(WorkflowExecutionDB.id.in_(execution_ids))
        if started_before is not None:
            query = query.filter(WorkflowExecutionDB.started_at < started_before)
        ids = [row.id for row in query.with_entities(WorkflowExecutionDB.id)] if self.on_run else []
        now = datetime.now(UTC)
        changed = query.update(
            {
                WorkflowExecutionDB.status: "failed",
                WorkflowExecutionDB.error_message: INTERRUPTED_MESSAGE,
                WorkflowExecutionDB.completed_at: now,
            },
            synchronize_session=False,
        )
        self.session.commit()
        if ids:
            self._announce(
                *self.session.query(WorkflowExecutionDB)
                .filter(WorkflowExecutionDB.id.in_(ids), WorkflowExecutionDB.status == "failed")
                .all()
            )
        return changed

    # ==================== Execution History ====================

    def get_workflow_executions(
        self,
        workflow_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[WorkflowExecutionRecord]:
        """Get workflow execution history."""
        query = self.session.query(WorkflowExecutionDB)

        if workflow_id:
            query = query.filter(WorkflowExecutionDB.workflow_id == workflow_id)

        if status:
            query = query.filter(WorkflowExecutionDB.status == status)

        query = query.order_by(WorkflowExecutionDB.triggered_at.desc())
        query = query.limit(limit).offset(offset)

        executions_db = query.all()
        return [self._db_to_execution(e) for e in executions_db]

    def recent_runs(
        self, workflow_ids: list[str], per_workflow: int = 16
    ) -> dict[str, list[WorkflowRunMark]]:
        """Each workflow's latest runs, newest first: one query per workflow, each answered by
        the (workflow_id, triggered_at) index, so a busy history costs no more than an idle one.
        """
        runs: dict[str, list[WorkflowRunMark]] = {}
        for workflow_id in workflow_ids:
            rows = (
                self.session.query(
                    WorkflowExecutionDB.id,
                    WorkflowExecutionDB.status,
                    WorkflowExecutionDB.triggered_at,
                    WorkflowExecutionDB.error_message,
                )
                .filter(WorkflowExecutionDB.workflow_id == workflow_id)
                .order_by(WorkflowExecutionDB.triggered_at.desc(), WorkflowExecutionDB.id.desc())
                .limit(per_workflow)
                .all()
            )
            runs[workflow_id] = [
                WorkflowRunMark(
                    id=row.id,
                    status=row.status,
                    triggered_at=row.triggered_at,
                    error_message=(row.error_message or "")[:300] or None,
                )
                for row in rows
            ]
        return runs

    # ==================== Helper Methods ====================

    def _db_to_workflow(self, workflow_db: WorkflowDB) -> WorkflowDefinition:
        """Convert database model to Pydantic model."""
        trigger = TriggerConfig(
            type=workflow_db.trigger_type, config=workflow_db.trigger_config or {}
        )

        conditions = None
        if workflow_db.conditions:
            conditions = ConditionGroup(**workflow_db.conditions)

        actions = [ActionConfig(**action) for action in workflow_db.actions]

        circuit_breaker = None
        if workflow_db.circuit_breaker_config:
            circuit_breaker = CircuitBreakerConfig(**workflow_db.circuit_breaker_config)

        return WorkflowDefinition(
            id=workflow_db.id,
            name=workflow_db.name,
            description=workflow_db.description,
            enabled=workflow_db.enabled,
            trigger=trigger,
            conditions=conditions,
            actions=actions,
            priority=workflow_db.priority,
            max_executions_per_hour=workflow_db.max_executions_per_hour,
            cooldown_seconds=workflow_db.cooldown_seconds,
            circuit_breaker=circuit_breaker,
            created_at=workflow_db.created_at,
            updated_at=workflow_db.updated_at,
            created_by=workflow_db.created_by,
            execution_count=workflow_db.execution_count,
            last_executed_at=workflow_db.last_executed_at,
            success_count=workflow_db.success_count,
            failure_count=workflow_db.failure_count,
        )

    def _db_to_execution(self, execution_db: WorkflowExecutionDB) -> WorkflowExecutionRecord:
        """Convert database execution to Pydantic model."""
        return WorkflowExecutionRecord(
            id=execution_db.id,
            workflow_id=execution_db.workflow_id,
            triggered_at=execution_db.triggered_at,
            trigger_type=execution_db.trigger_type,
            trigger_event=execution_db.trigger_event,
            status=execution_db.status,
            actions_executed=execution_db.actions_executed,
            error_message=execution_db.error_message,
            stack_trace=execution_db.stack_trace,
            started_at=execution_db.started_at,
            completed_at=execution_db.completed_at,
            duration_ms=execution_db.duration_ms,
            workflow_snapshot=execution_db.workflow_snapshot,
            circuit_breaker_key=execution_db.circuit_breaker_key,
        )
