"""API routes for task-related endpoints."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from config import Config
from database import TaskEventDB, ensure_utc_isoformat
from models import (
    TASK_ISSUE_LOOKBACK_MAX_HOURS,
    DashboardOverview,
    LegacyTaskRetryResponse,
    OverviewRange,
    RerunUnavailableReason,
    TaskActionItemOutcome,
    TaskActionType,
    TaskEvent,
    TaskListResponse,
    TaskProgressSnapshot,
)
from security.auth import AuthenticatedUser
from security.dependencies import get_auth_dependency
from services import (
    AppConfigService,
    EnvironmentService,
    ProgressService,
    SessionService,
    TaskService,
)
from services.overview_service import OverviewService
from services.task_action_service import TaskActionService, TaskActionValidationError
from services.task_dispatcher import get_task_dispatcher
from services.task_service import SORTABLE_TASK_COLUMNS

logger = logging.getLogger(__name__)


# Largest page any list endpoint returns; larger requested limits are capped to it.
MAX_PAGE_SIZE = 1000


def cap_limit(limit: int) -> int:
    return max(1, min(limit, MAX_PAGE_SIZE))


class ResolveTaskRequest(BaseModel):
    resolved_by: str | None = None


def create_router(app_state) -> APIRouter:
    """Create task router with dependency injection."""
    router = APIRouter(prefix="/api", tags=["tasks"])

    config = app_state.config or Config.from_env()
    require_user_dep = get_auth_dependency(app_state, require=True)
    optional_user_dep = get_auth_dependency(app_state, require=False)

    if config.auth_enabled:
        router.dependencies.append(Depends(require_user_dep))

    def get_db() -> Session:
        """FastAPI dependency for database sessions."""
        if not app_state.db_manager:
            raise HTTPException(status_code=500, detail="Database not initialized")
        with app_state.db_manager.get_session() as session:
            yield session

    def get_active_env(
        session: Session = Depends(get_db),
        x_session_id: str | None = Header(None),
        current_user: AuthenticatedUser | None = Depends(optional_user_dep),
    ):
        """Dependency to get active environment from session."""
        if not x_session_id:
            return None

        session_service = SessionService(session)
        user_id = current_user.id if isinstance(current_user, AuthenticatedUser) else None
        try:
            env_id = session_service.get_active_environment_id(x_session_id, user_id=user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        if not env_id:
            return None

        env_service = EnvironmentService(session)
        return env_service.get_environment(env_id)

    @router.get("/events/recent", response_model=TaskListResponse)
    def get_recent_events(
        limit: int = 100,
        page: int = 0,
        aggregate: bool = True,
        sort_by: str | None = None,
        sort_order: str = "desc",
        search: str | None = None,
        filters: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        filter_state: str | None = None,
        filter_worker: str | None = None,
        filter_task: str | None = None,
        filter_queue: str | None = None,
        session: Session = Depends(get_db),
        active_env=Depends(get_active_env),
    ):
        """Get recent task events with filtering and pagination."""
        logger.info(
            f"API /events/recent called with session env={active_env.name if active_env else 'None'}"
        )

        if sort_by and sort_by not in SORTABLE_TASK_COLUMNS:
            raise HTTPException(
                status_code=400,
                detail=f"sort_by must be one of: {', '.join(sorted(SORTABLE_TASK_COLUMNS))}",
            )

        task_service = TaskService(session, active_env=active_env)
        return task_service.get_recent_events(
            limit=cap_limit(limit),
            page=max(page, 0),
            aggregate=aggregate,
            sort_by=sort_by,
            sort_order=sort_order,
            search=search,
            filters=filters,
            start_time=start_time,
            end_time=end_time,
            filter_state=filter_state,
            filter_worker=filter_worker,
            filter_task=filter_task,
            filter_queue=filter_queue,
        )

    @router.get("/events/{task_id}", response_model=list[TaskEvent])
    def get_task_events(task_id: str, session: Session = Depends(get_db)):
        """Get all events for a specific task."""
        task_service = TaskService(session)
        task_events = task_service.get_task_events(task_id)

        if not task_events:
            raise HTTPException(status_code=404, detail="Task not found")

        return task_events

    @router.get("/tasks/{task_id}/progress", response_model=TaskProgressSnapshot)
    def get_task_progress(task_id: str, session: Session = Depends(get_db)):
        """Get latest progress, steps, and recent history for a task."""
        progress_service = ProgressService(session)
        latest = progress_service.get_latest_progress(task_id)
        steps = progress_service.get_steps(task_id)
        history = progress_service.get_progress_history(task_id)

        return TaskProgressSnapshot(
            task_id=task_id,
            latest=latest,
            steps=steps,
            history=history,
        )

    @router.get("/tasks/active", response_model=list[TaskEvent])
    def get_active_tasks(
        limit: int = MAX_PAGE_SIZE,
        session: Session = Depends(get_db),
        active_env=Depends(get_active_env),
    ):
        """Get currently active tasks, newest first (at most ``limit``, capped at 1000)."""
        task_service = TaskService(session, active_env=active_env)
        active_events = task_service.get_active_tasks(limit=cap_limit(limit))
        return active_events

    @router.get("/tasks/orphaned", response_model=list[TaskEvent])
    def get_orphaned_tasks(session: Session = Depends(get_db), active_env=Depends(get_active_env)):
        """Get tasks that have been marked as orphaned and NOT yet retried."""
        task_service = TaskService(session, active_env=active_env)
        return task_service.get_unretried_orphaned_tasks()

    @router.get("/tasks/overview", response_model=DashboardOverview)
    def get_task_overview(
        range: OverviewRange = Query(
            default="24h", description="Time range: 1h, 6h, 24h, 7d or 30d (in days)"
        ),
        tz: str | None = Query(
            default=None,
            max_length=64,
            description="IANA time zone whose clock the buckets follow, e.g. Europe/Berlin; "
            "UTC when missing or unknown",
        ),
        session: Session = Depends(get_db),
        active_env=Depends(get_active_env),
    ):
        """Runs that succeeded and failed, runtime p95 and failing tasks, bucket by bucket,
        each beside where it was in the same window on the last 7 days."""
        return OverviewService(session, active_env=active_env).overview(range, tz=tz)

    @router.get("/tasks/failed/recent", response_model=list[TaskEvent])
    def get_recent_failed_tasks(
        hours: int | None = Query(
            default=None,
            ge=1,
            le=TASK_ISSUE_LOOKBACK_MAX_HOURS,
            description="Lookback window in hours (defaults to configured value)",
        ),
        limit: int = 50,
        include_retried: bool = False,
        session: Session = Depends(get_db),
        active_env=Depends(get_active_env),
    ):
        """Get failed tasks within the last ``hours`` window."""
        task_service = TaskService(session, active_env=active_env)
        config_service = AppConfigService(session)
        lookback_hours = (
            hours if hours is not None else config_service.get_task_issue_lookback_hours()
        )
        failed_tasks = task_service.get_recent_failed_tasks(
            hours=lookback_hours, limit=cap_limit(limit), exclude_retried=not include_retried
        )
        return failed_tasks

    @router.post("/tasks/{task_id}/resolve")
    def resolve_task(
        task_id: str,
        payload: ResolveTaskRequest | None = None,
        session: Session = Depends(get_db),
        current_user: AuthenticatedUser | None = Depends(optional_user_dep),
    ):
        """Manually mark a task as resolved without altering its state."""
        task_service = TaskService(session)
        task_events = task_service.get_task_events(task_id)
        if not task_events:
            raise HTTPException(status_code=404, detail="Task not found")

        # A signed-in user is recorded as themselves; the body cannot name someone else.
        # Without authentication there is no identity, so the body's free text is kept.
        resolved_by: str | None
        if isinstance(current_user, AuthenticatedUser):
            resolved_by = current_user.email or current_user.name or current_user.id
        else:
            resolved_by = payload.resolved_by if payload else None

        resolution = task_service.set_task_resolution(task_id, resolved_by)
        return {
            "task_id": task_id,
            "resolved": True,
            "resolved_by": resolution.resolved_by,
            "resolved_at": ensure_utc_isoformat(resolution.resolved_at)
            if resolution.resolved_at
            else None,
        }

    @router.delete("/tasks/{task_id}/resolve")
    def clear_task_resolution(
        task_id: str,
        session: Session = Depends(get_db),
    ):
        """Remove manual resolution mark from a task."""
        task_service = TaskService(session)
        task_events = task_service.get_task_events(task_id)
        if not task_events:
            raise HTTPException(status_code=404, detail="Task not found")

        task_service.clear_task_resolution(task_id)
        return {
            "task_id": task_id,
            "resolved": False,
            "resolved_by": None,
            "resolved_at": None,
        }

    @router.post(
        "/tasks/{task_id}/retry",
        response_model=LegacyTaskRetryResponse,
        deprecated=True,
    )
    def retry_task(
        task_id: str,
        session: Session = Depends(get_db),
        x_session_id: str | None = Header(None),
        current_user: AuthenticatedUser | None = Depends(optional_user_dep),
    ):
        """Deprecated: rerun one task with its captured inputs.

        Use POST /api/tasks/{task_id}/rerun, which returns the whole task action. This route
        takes the same path and records the same task action; it answers in its old shape.
        """
        dispatcher = get_task_dispatcher()
        if dispatcher is None or not dispatcher.available:
            raise HTTPException(status_code=500, detail="Monitor not initialized")

        service = TaskActionService(
            session,
            dispatcher=dispatcher,
            connection_manager=app_state.connection_manager,
            max_selection_size=config.task_action_max_selection,
        )
        preflight = service.preflight_rerun([task_id]).items[0]
        if preflight.reason_code == RerunUnavailableReason.TASK_NOT_FOUND.value:
            raise HTTPException(status_code=404, detail="Task not found")
        if not preflight.ready:
            raise HTTPException(status_code=422, detail=preflight.reason)

        was_orphaned = (
            session.query(TaskEventDB.id).filter_by(task_id=task_id, is_orphan=True).first()
            is not None
        )
        if isinstance(current_user, AuthenticatedUser):
            initiated_by = current_user.email or current_user.name or "anonymous"
            user_id: str | None = current_user.id
        else:
            initiated_by, user_id = "anonymous", None
        try:
            action = service.create_action(
                action_type=TaskActionType.RERUN,
                task_ids=[task_id],
                initiated_by=initiated_by,
                initiated_by_user_id=user_id,
                initiated_session_id=x_session_id,
            )
        except TaskActionValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        item = action.items[0]
        if item.outcome != TaskActionItemOutcome.CREATED or not item.rerun_task_id:
            raise HTTPException(
                status_code=502, detail=item.reason or "Kanchi could not send the task."
            )
        return LegacyTaskRetryResponse(
            message="Task retried successfully",
            original_task_id=task_id,
            new_task_id=item.rerun_task_id,
            task_name=item.rerun_task_name or preflight.task_name or "",
            was_orphaned=was_orphaned,
            timestamp=datetime.now(UTC).isoformat(),
            action_id=action.id,
        )

    return router
