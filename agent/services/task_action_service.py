"""Service for persisted user-initiated task actions."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from database import (
    TaskActionDB,
    TaskActionItemDB,
    TaskEventDB,
    TaskLatestDB,
    TaskResolutionDB,
)
from models import (
    RerunInputBaseline,
    RerunInputIssue,
    RerunKind,
    RerunPreflightItem,
    RerunPreflightResponse,
    RerunReviewState,
    RerunSubmissionTarget,
    RerunSubmitDecision,
    RerunSubmitItem,
    RerunUnavailableReason,
    TaskActionDetail,
    TaskActionItem,
    TaskActionItemOutcome,
    TaskActionStatus,
    TaskActionSummary,
    TaskActionType,
    TaskActionWebSocketEvent,
    TaskEvent,
)
from services.task_dispatcher import RerunSource, RerunSourceReader, TaskDispatcher
from services.task_lineage import LineageKind
from services.task_service import TaskService
from services.utils import EnvironmentFilter
from utils.task_payload import (
    REASON_TRUNCATED,
    PayloadError,
    PayloadIssue,
    decode_args,
    decode_kwargs,
    find_issues,
    to_call_values,
)

logger = logging.getLogger(__name__)

TRUNCATED_INPUT_MESSAGE = (
    "Replace the truncated value, or set it to JSON null if that is intentional."
)


@dataclass
class _PlannedItem:
    """One task of a rerun action: either send it with these inputs, or record a skip."""

    task_id: str
    preflight: RerunPreflightItem
    args: list[Any] | None = None
    kwargs: dict[str, Any] | None = None
    rerun_kind: RerunKind | None = None
    skip_outcome: TaskActionItemOutcome | None = None
    skip_reason_code: str | None = None
    skip_reason: str | None = None
    skip_category: str | None = None
    record_fingerprint: bool = True


def _keep_float_types(value: Any, baseline: Any) -> Any:
    """``value`` with each whole number that equals a float in ``baseline`` at the same place
    turned back into that float.

    JSON in the browser cannot tell 49.0 from 49, so an edited rerun would otherwise send an int
    where the task was called with a float. A value the developer did not change keeps its type.
    """
    if isinstance(baseline, float) and isinstance(value, int) and not isinstance(value, bool):
        return baseline if value == baseline else value
    if isinstance(value, list) and isinstance(baseline, list):
        return [
            _keep_float_types(item, baseline[index]) if index < len(baseline) else item
            for index, item in enumerate(value)
        ]
    if isinstance(value, dict) and isinstance(baseline, dict):
        return {
            key: _keep_float_types(item, baseline[key]) if key in baseline else item
            for key, item in value.items()
        }
    return value


class TaskActionValidationError(ValueError):
    """Raised when a task action request is invalid."""


class TaskActionService:
    """Create, execute, and read persisted task actions."""

    def __init__(
        self,
        session: Session,
        *,
        dispatcher: TaskDispatcher | None = None,
        connection_manager=None,
        max_selection_size: int = 100,
        active_env=None,
    ):
        self.session = session
        self.dispatcher = dispatcher
        self.connection_manager = connection_manager
        self.max_selection_size = max(1, int(max_selection_size or 100))
        self.active_env = active_env
        self.task_service = TaskService(session, active_env=active_env)
        self.sources = RerunSourceReader(session, active_env=active_env)

    def preflight_rerun(self, task_ids: Sequence[str]) -> RerunPreflightResponse:
        ids = self._normalize_task_ids(task_ids)
        self._validate_selection_size(ids)

        items = [self._preflight_rerun_item(task_id) for task_id in ids]
        ready_count = sum(1 for item in items if item.ready)
        replayable_count = sum(
            1 for item in items if item.review_state == RerunReviewState.REPLAYABLE
        )
        repairable_count = sum(
            1 for item in items if item.review_state == RerunReviewState.REPAIRABLE
        )
        blocked_count = sum(1 for item in items if item.review_state == RerunReviewState.BLOCKED)
        return RerunPreflightResponse(
            total=len(items),
            ready_count=ready_count,
            unavailable_count=len(items) - ready_count,
            replayable_count=replayable_count,
            repairable_count=repairable_count,
            blocked_count=blocked_count,
            max_selection_size=self.max_selection_size,
            items=items,
        )

    def submit_rerun_review(
        self,
        *,
        items: Sequence[RerunSubmitItem],
        initiated_by: str | None = None,
        initiated_by_user_id: str | None = None,
        initiated_session_id: str | None = None,
    ) -> TaskActionDetail:
        submit_items = list(items)
        ids = self._normalize_task_ids([item.task_id for item in submit_items])
        self._validate_selection_size(ids)

        if len(ids) != len(submit_items):
            raise TaskActionValidationError("Each rerun review item must reference a unique task.")

        preflight_items = {
            item.task_id: self._preflight_rerun_item(item.task_id) for item in submit_items
        }
        planned: list[_PlannedItem] = []
        submit_count = 0

        for item in submit_items:
            preflight = preflight_items[item.task_id]
            if not preflight.fingerprint or item.fingerprint != preflight.fingerprint:
                raise TaskActionValidationError(
                    f"This review for task {item.task_id} is out of date. Refresh and review again."
                )

            if item.decision == RerunSubmitDecision.BLOCKED_SKIP:
                if preflight.review_state != RerunReviewState.BLOCKED:
                    raise TaskActionValidationError(
                        f"Task {item.task_id} can still be reviewed, so Kanchi cannot "
                        "skip it as unavailable."
                    )
                planned.append(
                    _PlannedItem(
                        task_id=item.task_id,
                        preflight=preflight,
                        skip_outcome=TaskActionItemOutcome.BLOCKED_SKIPPED,
                        skip_reason_code=preflight.reason_code,
                        skip_reason=preflight.reason or "Task is blocked from manual rerun.",
                        skip_category="blocked_skipped",
                    )
                )
                continue

            if item.decision == RerunSubmitDecision.USER_SKIP:
                if len(submit_items) == 1:
                    raise TaskActionValidationError(
                        "A single task that needs input cannot be skipped; cancel the "
                        "review instead."
                    )
                if preflight.review_state != RerunReviewState.REPAIRABLE:
                    raise TaskActionValidationError(
                        f"Only tasks that need input can be skipped by you. Task "
                        f"{item.task_id} does not need input."
                    )
                planned.append(
                    _PlannedItem(
                        task_id=item.task_id,
                        preflight=preflight,
                        skip_outcome=TaskActionItemOutcome.USER_SKIPPED,
                        skip_reason_code="user_skipped",
                        skip_reason="Repairable task was intentionally skipped.",
                        skip_category="user_skipped",
                    )
                )
                continue

            if item.decision != RerunSubmitDecision.SUBMIT:
                raise TaskActionValidationError("This rerun decision is not supported.")

            if preflight.review_state == RerunReviewState.BLOCKED:
                raise TaskActionValidationError(
                    f"Task {item.task_id} cannot be rerun from the captured data."
                )

            args, kwargs = self._validate_rerun_inputs(item)
            args = _keep_float_types(args, preflight.baseline.args)
            kwargs = _keep_float_types(kwargs, preflight.baseline.kwargs)
            planned.append(
                _PlannedItem(
                    task_id=item.task_id,
                    preflight=preflight,
                    args=args,
                    kwargs=kwargs,
                    rerun_kind=self._classify_rerun_kind(preflight, args, kwargs),
                )
            )
            submit_count += 1

        if submit_count == 0:
            raise TaskActionValidationError("No selected tasks are ready to rerun.")

        now = datetime.now(UTC)
        action = TaskActionDB(
            id=str(uuid.uuid4()),
            action_type=TaskActionType.RERUN.value,
            status=TaskActionStatus.RUNNING.value,
            initiated_by_user_id=initiated_by_user_id,
            initiated_by=initiated_by or "anonymous",
            initiated_session_id=initiated_session_id,
            created_at=now,
            started_at=now,
            original_task_ids=ids,
            selection_size=len(ids),
            item_total=len(ids),
            summary={},
        )
        self.session.add(action)
        self.session.flush()

        self._execute_rerun_plan(action, planned, initiated_by=initiated_by)
        self._finalize_action(action)
        self.session.commit()
        detail = self.get_action(action.id)
        self._broadcast(detail)
        return detail

    def create_action(
        self,
        *,
        action_type: TaskActionType,
        task_ids: Sequence[str],
        initiated_by: str | None = None,
        initiated_by_user_id: str | None = None,
        initiated_session_id: str | None = None,
    ) -> TaskActionDetail:
        ids = self._normalize_task_ids(task_ids)
        self._validate_selection_size(ids)

        rerun_plan: list[_PlannedItem] = []
        if action_type == TaskActionType.RERUN:
            preflight = self.preflight_rerun(ids)
            if preflight.ready_count == 0:
                raise TaskActionValidationError("No selected tasks can be rerun.")
            rerun_plan = [self._plan_replay(item) for item in preflight.items]

        now = datetime.now(UTC)
        action = TaskActionDB(
            id=str(uuid.uuid4()),
            action_type=action_type.value,
            status=TaskActionStatus.RUNNING.value,
            initiated_by_user_id=initiated_by_user_id,
            initiated_by=initiated_by or "anonymous",
            initiated_session_id=initiated_session_id,
            created_at=now,
            started_at=now,
            original_task_ids=list(ids),
            selection_size=len(ids),
            item_total=len(ids),
            summary={},
        )
        self.session.add(action)
        self.session.flush()

        if action_type == TaskActionType.RESOLVE:
            self._execute_resolution_action(action, ids, resolve=True, resolved_by=initiated_by)
        elif action_type == TaskActionType.UNRESOLVE:
            self._execute_resolution_action(action, ids, resolve=False, resolved_by=initiated_by)
        elif action_type == TaskActionType.RERUN:
            self._execute_rerun_plan(action, rerun_plan, initiated_by=initiated_by)
        else:
            raise TaskActionValidationError(f"Unsupported task action: {action_type}")

        self._finalize_action(action)
        self.session.commit()
        detail = self.get_action(action.id)
        self._broadcast(detail)
        return detail

    def list_actions(
        self, limit: int = 20, session_id: str | None = None
    ) -> list[TaskActionSummary]:
        rows = (
            self.session.query(TaskActionDB)
            .order_by(TaskActionDB.created_at.desc())
            .limit(max(1, min(limit, 100)))
            .all()
        )
        return [self._action_to_summary(row, session_id) for row in rows]

    def get_action(self, action_id: str, session_id: str | None = None) -> TaskActionDetail:
        action = self.session.query(TaskActionDB).filter(TaskActionDB.id == action_id).one_or_none()
        if not action:
            raise KeyError(action_id)

        items_db = (
            self.session.query(TaskActionItemDB)
            .filter(TaskActionItemDB.action_id == action_id)
            .order_by(TaskActionItemDB.id.asc())
            .all()
        )
        rerun_task_ids = [item.rerun_task_id for item in items_db if item.rerun_task_id]
        rerun_tasks = self._fetch_task_events_by_id(rerun_task_ids)

        items = [
            self._item_to_model(item, rerun_tasks.get(item.rerun_task_id or ""))
            for item in items_db
        ]
        summary = self._action_to_summary(action, session_id)
        return TaskActionDetail(
            **summary.model_dump(),
            items=items,
            rerun_lifecycle_counts=self._rerun_lifecycle_counts(rerun_tasks.values()),
        )

    def _execute_resolution_action(
        self,
        action: TaskActionDB,
        task_ids: Sequence[str],
        *,
        resolve: bool,
        resolved_by: str | None,
    ) -> None:
        for task_id in task_ids:
            latest = self._find_latest_row(task_id)
            if not latest:
                self._add_item(
                    action,
                    original_task_id=task_id,
                    outcome=TaskActionItemOutcome.FAILED,
                    reason_code="task_not_found",
                    reason="Kanchi could not find this task.",
                )
                continue

            task_name = latest.task_name
            existing = (
                self.session.query(TaskResolutionDB)
                .filter(TaskResolutionDB.task_id == task_id)
                .one_or_none()
            )

            if resolve:
                if existing and existing.resolved:
                    self._add_item(
                        action,
                        original_task_id=task_id,
                        original_task_name=task_name,
                        outcome=TaskActionItemOutcome.NOOP,
                        reason="Task was already resolved.",
                    )
                    continue

                now = datetime.now(UTC)
                if existing:
                    existing.resolved = True
                    existing.resolved_at = now
                    existing.resolved_by = resolved_by or existing.resolved_by
                else:
                    self.session.add(
                        TaskResolutionDB(
                            task_id=task_id,
                            resolved=True,
                            resolved_at=now,
                            resolved_by=resolved_by,
                        )
                    )
                self._update_latest_resolution(task_id, True, resolved_by, now)
                self._add_item(
                    action,
                    original_task_id=task_id,
                    original_task_name=task_name,
                    outcome=TaskActionItemOutcome.CHANGED,
                )
                continue

            if existing and existing.resolved:
                self.session.delete(existing)
                self._update_latest_resolution(task_id, False, None, None)
                self._add_item(
                    action,
                    original_task_id=task_id,
                    original_task_name=task_name,
                    outcome=TaskActionItemOutcome.CHANGED,
                )
            else:
                self._update_latest_resolution(task_id, False, None, None)
                self._add_item(
                    action,
                    original_task_id=task_id,
                    original_task_name=task_name,
                    outcome=TaskActionItemOutcome.NOOP,
                    reason="Task was already unresolved.",
                )

    def _plan_replay(self, preflight: RerunPreflightItem) -> _PlannedItem:
        """Plan a rerun with the captured inputs, as the one-click rerun does."""
        if not preflight.ready:
            return _PlannedItem(
                task_id=preflight.task_id,
                preflight=preflight,
                skip_outcome=TaskActionItemOutcome.SKIPPED_UNAVAILABLE,
                skip_reason_code=preflight.reason_code,
                skip_reason=preflight.reason,
                record_fingerprint=False,
            )
        return _PlannedItem(
            task_id=preflight.task_id,
            preflight=preflight,
            args=list(preflight.baseline.args),
            kwargs=dict(preflight.baseline.kwargs),
            rerun_kind=RerunKind.REPLAY,
        )

    def _execute_rerun_plan(
        self,
        action: TaskActionDB,
        planned: Sequence[_PlannedItem],
        *,
        initiated_by: str | None,
    ) -> None:
        for plan in planned:
            preflight = plan.preflight
            fingerprint = preflight.fingerprint if plan.record_fingerprint else None
            if plan.skip_outcome is not None:
                self._add_item(
                    action,
                    original_task_id=plan.task_id,
                    original_task_name=preflight.task_name,
                    outcome=plan.skip_outcome,
                    reason_code=plan.skip_reason_code,
                    reason=plan.skip_reason,
                    skip_category=plan.skip_category,
                    review_fingerprint=fingerprint,
                )
                continue

            args = plan.args or []
            kwargs = plan.kwargs or {}
            source = self.sources.read(plan.task_id)
            if source is None:
                self._add_item(
                    action,
                    original_task_id=plan.task_id,
                    original_task_name=preflight.task_name,
                    outcome=TaskActionItemOutcome.FAILED,
                    reason_code="task_not_found",
                    reason="Kanchi could not find this task before sending the rerun.",
                    submitted_args=args,
                    submitted_kwargs=kwargs,
                    rerun_kind=plan.rerun_kind,
                    review_fingerprint=fingerprint,
                )
                continue

            attempted_task_id = str(uuid.uuid4())
            sent: dict[str, Any] = {
                "original_task_id": plan.task_id,
                "original_task_name": preflight.task_name,
                "attempted_task_id": attempted_task_id,
                "submitted_args": args,
                "submitted_kwargs": kwargs,
                "rerun_kind": plan.rerun_kind,
                "review_fingerprint": fingerprint,
                "target_queue": source.routing.queue,
            }
            try:
                if self.dispatcher is None:
                    raise RuntimeError("Kanchi has no broker connection to send tasks with.")
                result = self.dispatcher.send(
                    self.session,
                    source,
                    args=args,
                    kwargs=kwargs,
                    kind=LineageKind.RERUN,
                    action_id=str(action.id),
                    created_by=initiated_by,
                    task_id=attempted_task_id,
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Failed to rerun task %s: %s", plan.task_id, exc, exc_info=True)
                self._add_item(
                    action,
                    outcome=TaskActionItemOutcome.FAILED,
                    reason_code="send_failed",
                    reason=str(exc),
                    **sent,
                )
                continue
            self._add_item(
                action,
                outcome=TaskActionItemOutcome.CREATED,
                rerun_task_id=result.task_id,
                rerun_task_name=result.task_name,
                **sent,
            )

    def _preflight_rerun_item(self, task_id: str) -> RerunPreflightItem:
        source = self.sources.read(task_id)
        if source is None:
            return self._fingerprinted(
                RerunPreflightItem(
                    task_id=task_id,
                    ready=False,
                    review_state=RerunReviewState.BLOCKED,
                    reason_code=RerunUnavailableReason.TASK_NOT_FOUND.value,
                    reason="Kanchi could not find this task.",
                )
            )

        task = self._row_to_task_event(source.row)
        target = self._build_submission_target(source)
        if not source.task_name or source.task_name == "unknown":
            return self._fingerprinted(
                RerunPreflightItem(
                    task_id=task_id,
                    task_name=source.task_name,
                    ready=False,
                    review_state=RerunReviewState.BLOCKED,
                    reason_code=RerunUnavailableReason.MISSING_TASK_NAME.value,
                    reason="Kanchi does not have the original task name.",
                    task=task,
                    target=target,
                )
            )

        if self.dispatcher is None or not self.dispatcher.available:
            return self._fingerprinted(
                RerunPreflightItem(
                    task_id=task_id,
                    task_name=source.task_name,
                    ready=False,
                    review_state=RerunReviewState.BLOCKED,
                    reason_code=RerunUnavailableReason.MONITOR_UNAVAILABLE.value,
                    reason="Kanchi has no broker connection to send tasks with.",
                    task=task,
                    target=target,
                )
            )

        baseline = self._resolve_rerun_baseline(source)
        required_replacements = [
            self._input_issue(issue)
            for issue in [
                *find_issues(baseline.args, "$.args"),
                *find_issues(baseline.kwargs, "$.kwargs"),
            ]
        ]
        if required_replacements:
            return self._fingerprinted(
                RerunPreflightItem(
                    task_id=task_id,
                    task_name=source.task_name,
                    ready=False,
                    review_state=RerunReviewState.REPAIRABLE,
                    reason_code=required_replacements[0].reason_code,
                    reason=(
                        "Some captured inputs need your review before Kanchi can rerun this task."
                    ),
                    task=task,
                    baseline=baseline,
                    target=target,
                    required_replacements=required_replacements,
                )
            )

        return self._fingerprinted(
            RerunPreflightItem(
                task_id=task_id,
                task_name=source.task_name,
                ready=True,
                review_state=RerunReviewState.REPLAYABLE,
                task=task,
                baseline=baseline,
                target=target,
            )
        )

    def _fingerprinted(self, item: RerunPreflightItem) -> RerunPreflightItem:
        item.fingerprint = self._fingerprint_preflight_item(item)
        return item

    def _input_issue(self, issue: PayloadIssue) -> RerunInputIssue:
        if issue.reason == REASON_TRUNCATED:
            return RerunInputIssue(
                path=issue.path,
                reason_code=RerunUnavailableReason.TRUNCATED_PAYLOAD.value,
                message=TRUNCATED_INPUT_MESSAGE,
            )
        original = issue.original or ""
        if len(original) > 200:
            original = original[:200] + "…"
        return RerunInputIssue(
            path=issue.path,
            reason_code=RerunUnavailableReason.UNPARSEABLE_PAYLOAD.value,
            message=(
                f"Kanchi could not rebuild this value from Celery's text {original!r}. "
                "Enter the value the task should receive."
            ),
        )

    def _build_submission_target(self, source: RerunSource) -> RerunSubmissionTarget:
        routing = source.routing
        return RerunSubmissionTarget(
            task_name=source.task_name,
            queue=routing.queue,
            routing_key=routing.routing_key,
            exchange=routing.exchange,
            queue_source=routing.source,
            note=routing.note,
        )

    def _resolve_rerun_baseline(self, source: RerunSource) -> RerunInputBaseline:
        submitted_item = (
            self.session.query(TaskActionItemDB)
            .filter(
                TaskActionItemDB.rerun_task_id == source.task_id,
                TaskActionItemDB.outcome == TaskActionItemOutcome.CREATED.value,
                TaskActionItemDB.submitted_args.isnot(None),
                TaskActionItemDB.submitted_kwargs.isnot(None),
            )
            .order_by(TaskActionItemDB.created_at.desc(), TaskActionItemDB.id.desc())
            .first()
        )
        if submitted_item:
            return RerunInputBaseline(
                args=decode_args(submitted_item.submitted_args).value,
                kwargs=decode_kwargs(submitted_item.submitted_kwargs).value,
                source="submitted_rerun_inputs",
                source_version=f"task_action_item:{submitted_item.id}:{submitted_item.updated_at}",
            )

        inputs = source.inputs
        unreadable = "unreadable" in (inputs.args.status, inputs.kwargs.status)
        return RerunInputBaseline(
            args=inputs.args.value,
            kwargs=inputs.kwargs.value,
            source="unparseable_observed_task_inputs" if unreadable else "observed_task_inputs",
            source_version=self._row_source_version(source.row),
        )

    def _row_source_version(self, row) -> str:
        row_id = getattr(row, "event_id", None) or getattr(row, "id", None) or ""
        timestamp = getattr(row, "timestamp", None)
        return f"{row.__class__.__name__}:{row_id}:{timestamp}"

    def _fingerprint_preflight_item(self, item: RerunPreflightItem) -> str:
        payload = {
            "task_id": item.task_id,
            "task_name": item.task_name,
            "review_state": item.review_state.value,
            "target": item.target.model_dump(),
            "baseline": item.baseline.model_dump(),
            "required_replacements": [issue.model_dump() for issue in item.required_replacements],
        }
        encoded = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _validate_rerun_inputs(self, item: RerunSubmitItem) -> tuple[list[Any], dict[str, Any]]:
        if item.args is None or item.kwargs is None:
            raise TaskActionValidationError(
                f"Task {item.task_id} needs both positional and keyword arguments."
            )
        if not isinstance(item.args, list):
            raise TaskActionValidationError(
                f"Task {item.task_id} positional arguments must be a JSON array."
            )
        if not isinstance(item.kwargs, dict):
            raise TaskActionValidationError(
                f"Task {item.task_id} keyword arguments must be a JSON object."
            )

        args = self._json_round_trip(
            item.args,
            f"Task {item.task_id} positional arguments",
        )
        kwargs = self._json_round_trip(
            item.kwargs,
            f"Task {item.task_id} keyword arguments",
        )
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            raise TaskActionValidationError(
                f"Task {item.task_id} needs positional arguments as an array and "
                "keyword arguments as an object."
            )
        try:
            to_call_values(args, "$.args")
            to_call_values(kwargs, "$.kwargs")
        except PayloadError as exc:
            raise TaskActionValidationError(
                f"Task {item.task_id} cannot be sent: {exc.path} {exc.message}."
            ) from exc
        return args, kwargs

    def _json_round_trip(self, value: Any, label: str) -> Any:
        try:
            return json.loads(json.dumps(value, allow_nan=False))
        except (TypeError, ValueError) as exc:
            raise TaskActionValidationError(f"{label} must be JSON-compatible.") from exc

    def _classify_rerun_kind(
        self,
        preflight: RerunPreflightItem,
        args: list[Any],
        kwargs: dict[str, Any],
    ) -> RerunKind:
        if preflight.review_state == RerunReviewState.REPAIRABLE:
            return RerunKind.REPAIRED_OVERRIDE

        baseline_args = self._json_round_trip(preflight.baseline.args, "Baseline args")
        baseline_kwargs = self._json_round_trip(preflight.baseline.kwargs, "Baseline kwargs")
        if baseline_args == args and baseline_kwargs == kwargs:
            return RerunKind.REPLAY
        return RerunKind.EDITED_OVERRIDE

    def _normalize_task_ids(self, task_ids: Sequence[str]) -> list[str]:
        normalized: list[str] = []
        seen = set()
        for task_id in task_ids:
            value = str(task_id or "").strip()
            if not value or value in seen:
                continue
            normalized.append(value)
            seen.add(value)
        if not normalized:
            raise TaskActionValidationError("At least one task id is required.")
        return normalized

    def _validate_selection_size(self, task_ids: Sequence[str]) -> None:
        if len(task_ids) > self.max_selection_size:
            raise TaskActionValidationError(
                f"Select at most {self.max_selection_size} tasks for one action."
            )

    def _find_latest_row(self, task_id: str):
        return self.sources.latest_row(task_id)

    def _row_to_task_event(self, row) -> TaskEvent | None:
        if not row:
            return None
        return self.task_service.to_task_events([row])[0]

    def _fetch_task_events_by_id(self, task_ids: Iterable[str]) -> dict[str, TaskEvent]:
        ids = [task_id for task_id in task_ids if task_id]
        if not ids:
            return {}
        latest_query = self.session.query(TaskLatestDB).filter(TaskLatestDB.task_id.in_(ids))
        latest_query = EnvironmentFilter.apply(latest_query, self.active_env, model=TaskLatestDB)
        rows: list[Any] = list(latest_query.all())
        found = {row.task_id for row in rows}
        missing = [task_id for task_id in ids if task_id not in found]
        if missing:
            latest_subquery = (
                self.session.query(
                    TaskEventDB.task_id,
                    func.max(TaskEventDB.timestamp).label("max_timestamp"),
                )
                .filter(TaskEventDB.task_id.in_(missing))
                .group_by(TaskEventDB.task_id)
                .subquery()
            )
            event_query = self.session.query(TaskEventDB).join(
                latest_subquery,
                (TaskEventDB.task_id == latest_subquery.c.task_id)
                & (TaskEventDB.timestamp == latest_subquery.c.max_timestamp),
            )
            event_query = EnvironmentFilter.apply(event_query, self.active_env)
            rows.extend(event_query.all())
        return {event.task_id: event for event in self.task_service.to_task_events(rows)}

    def _update_latest_resolution(
        self,
        task_id: str,
        resolved: bool,
        resolved_by: str | None,
        resolved_at: datetime | None,
    ) -> None:
        latest = (
            self.session.query(TaskLatestDB).filter(TaskLatestDB.task_id == task_id).one_or_none()
        )
        if latest:
            latest.resolved = resolved
            latest.resolved_by = resolved_by
            latest.resolved_at = resolved_at

    def _add_item(
        self,
        action: TaskActionDB,
        *,
        original_task_id: str,
        outcome: TaskActionItemOutcome,
        original_task_name: str | None = None,
        reason_code: str | None = None,
        reason: str | None = None,
        rerun_task_id: str | None = None,
        rerun_task_name: str | None = None,
        attempted_task_id: str | None = None,
        submitted_args: list[Any] | None = None,
        submitted_kwargs: dict[str, Any] | None = None,
        rerun_kind: RerunKind | None = None,
        skip_category: str | None = None,
        review_fingerprint: str | None = None,
        target_queue: str | None = None,
    ) -> TaskActionItemDB:
        item = TaskActionItemDB(
            action_id=action.id,
            original_task_id=original_task_id,
            original_task_name=original_task_name,
            outcome=outcome.value,
            reason_code=reason_code,
            reason=reason,
            rerun_task_id=rerun_task_id,
            rerun_task_name=rerun_task_name,
            attempted_task_id=attempted_task_id,
            submitted_args=submitted_args,
            submitted_kwargs=submitted_kwargs,
            rerun_kind=rerun_kind.value if isinstance(rerun_kind, RerunKind) else rerun_kind,
            skip_category=skip_category,
            review_fingerprint=review_fingerprint,
            target_queue=target_queue,
        )
        self.session.add(item)
        self.session.flush()
        return item

    def _finalize_action(self, action: TaskActionDB) -> None:
        items = (
            self.session.query(TaskActionItemDB)
            .filter(TaskActionItemDB.action_id == action.id)
            .all()
        )
        counts = {outcome.value: 0 for outcome in TaskActionItemOutcome}
        for item in items:
            counts[item.outcome] = counts.get(item.outcome, 0) + 1

        failed = counts.get(TaskActionItemOutcome.FAILED.value, 0)
        legacy_skipped = counts.get(TaskActionItemOutcome.SKIPPED_UNAVAILABLE.value, 0)
        user_skipped = counts.get(TaskActionItemOutcome.USER_SKIPPED.value, 0)
        blocked_skipped = counts.get(TaskActionItemOutcome.BLOCKED_SKIPPED.value, 0)
        skipped = legacy_skipped + user_skipped + blocked_skipped
        successful = (
            counts.get(TaskActionItemOutcome.CHANGED.value, 0)
            + counts.get(TaskActionItemOutcome.NOOP.value, 0)
            + counts.get(TaskActionItemOutcome.CREATED.value, 0)
        )
        rerun_kinds: dict[str, int] = {}
        skip_categories: dict[str, int] = {}
        for item in items:
            if item.rerun_kind:
                rerun_kinds[item.rerun_kind] = rerun_kinds.get(item.rerun_kind, 0) + 1
            if item.skip_category:
                skip_categories[item.skip_category] = skip_categories.get(item.skip_category, 0) + 1

        action.item_total = len(items)
        action.item_changed = counts.get(TaskActionItemOutcome.CHANGED.value, 0)
        action.item_noop = counts.get(TaskActionItemOutcome.NOOP.value, 0)
        action.item_created = counts.get(TaskActionItemOutcome.CREATED.value, 0)
        action.item_skipped = skipped
        action.item_failed = failed
        action.completed_at = datetime.now(UTC)
        action.summary = {
            "outcomes": counts,
            "created_reruns": action.item_created,
            "rerun_kinds": rerun_kinds,
            "skip_categories": skip_categories,
            "user_skipped": user_skipped,
            "blocked_skipped": blocked_skipped,
            "send_failed": sum(
                1
                for item in items
                if item.outcome == TaskActionItemOutcome.FAILED.value
                and item.reason_code == "send_failed"
            ),
        }

        if failed == 0 and legacy_skipped == 0 and blocked_skipped == 0:
            action.status = TaskActionStatus.COMPLETED.value
        elif successful > 0:
            action.status = TaskActionStatus.PARTIAL_SUCCESS.value
        else:
            action.status = TaskActionStatus.FAILED.value

    def _action_to_summary(
        self, action: TaskActionDB, session_id: str | None = None
    ) -> TaskActionSummary:
        """The action as a client sees it: whether its own session started it, never whose did."""
        return TaskActionSummary(
            id=action.id,
            action_type=TaskActionType(action.action_type),
            status=TaskActionStatus(action.status),
            initiated_by_user_id=action.initiated_by_user_id,
            initiated_by=action.initiated_by,
            initiated_session_id=action.initiated_session_id,
            initiated_by_current_session=bool(session_id)
            and action.initiated_session_id == session_id,
            created_at=action.created_at,
            started_at=action.started_at,
            completed_at=action.completed_at,
            original_task_ids=action.original_task_ids or [],
            selection_size=action.selection_size or 0,
            item_total=action.item_total or 0,
            item_changed=action.item_changed or 0,
            item_noop=action.item_noop or 0,
            item_created=action.item_created or 0,
            item_skipped=action.item_skipped or 0,
            item_failed=action.item_failed or 0,
            summary=action.summary or {},
        )

    def _item_to_model(
        self,
        item: TaskActionItemDB,
        rerun_task: TaskEvent | None = None,
    ) -> TaskActionItem:
        return TaskActionItem(
            id=item.id,
            action_id=item.action_id,
            original_task_id=item.original_task_id,
            original_task_name=item.original_task_name,
            outcome=TaskActionItemOutcome(item.outcome),
            reason_code=item.reason_code,
            reason=item.reason,
            rerun_task_id=item.rerun_task_id,
            rerun_task_name=item.rerun_task_name,
            rerun_task=rerun_task,
            attempted_task_id=item.attempted_task_id,
            submitted_args=item.submitted_args,
            submitted_kwargs=item.submitted_kwargs,
            rerun_kind=RerunKind(item.rerun_kind) if item.rerun_kind else None,
            skip_category=item.skip_category,
            review_fingerprint=item.review_fingerprint,
            target_queue=item.target_queue,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )

    def _rerun_lifecycle_counts(self, tasks: Iterable[TaskEvent]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for task in tasks:
            event_type = task.event_type or "unknown"
            counts[event_type] = counts.get(event_type, 0) + 1
        return counts

    def _broadcast(self, detail: TaskActionDetail) -> None:
        if not self.connection_manager:
            return
        # Every client gets False here; the connection manager tells the initiator it is its own.
        event = TaskActionWebSocketEvent(
            **detail.model_dump(exclude={"initiated_by_current_session"}),
            initiated_session_id=detail.initiated_session_id,
        )
        queue_method = getattr(self.connection_manager, "queue_task_action_broadcast", None)
        if queue_method:
            queue_method(event)
