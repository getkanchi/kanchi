"""API routes for task-related endpoints."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from config import Config
from database import TaskEventDB, ensure_utc_isoformat
from models import TaskEvent, TaskProgressSnapshot
from security.auth import AuthenticatedUser
from security.dependencies import get_auth_dependency
from services import (
    AppConfigService,
    EnvironmentService,
    ProgressService,
    SessionService,
    TaskService,
)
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

    @router.get("/events/recent", response_model=dict[str, Any])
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

    @router.get("/tasks/failed/recent", response_model=list[TaskEvent])
    def get_recent_failed_tasks(
        hours: int | None = Query(
            default=None,
            ge=1,
            le=168,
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

    @router.post("/tasks/{task_id}/retry")
    def retry_task(task_id: str, session: Session = Depends(get_db)):
        """Retry a failed task by creating a new task with the same parameters."""
        if not app_state.monitor_instance:
            raise HTTPException(status_code=500, detail="Monitor not initialized")

        task_service = TaskService(session)

        # Find the original task
        task_events = task_service.get_task_events(task_id)
        if not task_events:
            raise HTTPException(status_code=404, detail="Task not found")

        original_task = task_events[-1]

        orphaned_task = (
            session.query(TaskEventDB).filter_by(task_id=task_id, is_orphan=True).first()
        )

        args = tuple(original_task.args) if original_task.args else ()
        kwargs = original_task.kwargs if original_task.kwargs else {}

        queue_name = original_task.queue if original_task.queue else "default"

        new_task_id = str(uuid.uuid4())

        task_service.create_retry_relationship(task_id, new_task_id)
        session.commit()

        app_state.monitor_instance.app.send_task(
            original_task.task_name,
            args=args,
            kwargs=kwargs,
            queue=queue_name,
            task_id=new_task_id,  # Use our pre-generated ID
        )

        return {
            "status": "success",
            "message": "Task retried successfully",
            "original_task_id": task_id,
            "new_task_id": new_task_id,
            "task_name": original_task.task_name,
            "was_orphaned": orphaned_task is not None,
            "timestamp": datetime.now(UTC).isoformat(),
        }

    return router
