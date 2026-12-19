"""Queue depth: what the queue monitor (queue_monitor.py) holds in memory."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from config import Config
from queue_models import (
    QueueBrokerStatus,
    QueueDetail,
    QueueListResponse,
    QueueSummary,
    QueueTaskName,
)
from security.auth import AuthenticatedUser
from security.dependencies import get_auth_dependency
from services import EnvironmentService, SessionService
from ws_protocol import EnvironmentMatcher

DEPTH_MEANING = {
    "redis": (
        "The messages on Redis that no worker has taken yet, across every priority. A message "
        "a worker prefetched or holds for its ETA is counted as unacked instead."
    ),
    "amqp": (
        "The messages RabbitMQ has not delivered to a consumer yet (its ready count). A message "
        "a worker prefetched is not among them, and RabbitMQ gives no unacked count."
    ),
}
UNKNOWN_MEANING = "Depth is not available for this broker."


def _iso_or_none(value: float | None):
    from datetime import UTC, datetime

    return datetime.fromtimestamp(value, tz=UTC) if value is not None else None


def broker_status(queue_monitor) -> QueueBrokerStatus:
    if queue_monitor is None:
        return QueueBrokerStatus(
            role="stopped",
            available=False,
            reason="The queue monitor is not running in this process.",
            poll_interval_seconds=0,
            depth_meaning=UNKNOWN_MEANING,
        )
    status = queue_monitor.status
    transport = status.transport
    return QueueBrokerStatus(
        role=status.role,
        transport=transport,
        available=status.available,
        reason=status.reason,
        polled_at=_iso_or_none(status.polled_at),
        poll_interval_seconds=queue_monitor.settings.poll_seconds,
        unacked_total=status.unacked_total,
        depth_meaning=DEPTH_MEANING.get(transport or "", UNKNOWN_MEANING),
    )


def queue_belongs(environment, name: str) -> bool:
    """Whether a queue belongs to the session's environment: its name matches one of the
    environment's queue patterns, or there are none. Worker patterns hide no queue: a queue
    nobody in the environment consumes is exactly the one to see."""
    patterns = tuple(environment.queue_patterns or ()) if environment is not None else ()
    if not patterns:
        return True
    return EnvironmentMatcher.of(patterns, ()).matches(name, None)


def create_router(app_state) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["queues"])
    config = app_state.config or Config.from_env()
    optional_user_dep = get_auth_dependency(app_state, require=False)
    if config.auth_enabled:
        router.dependencies.append(Depends(get_auth_dependency(app_state, require=True)))

    def queue_monitor():
        return getattr(app_state, "queue_monitor", None)

    def get_db() -> Iterator[Session]:
        if not app_state.db_manager:
            raise HTTPException(status_code=500, detail="Database not initialized")
        with app_state.db_manager.get_session() as session:
            yield session

    def get_active_env(
        session: Session = Depends(get_db),
        x_session_id: str | None = Header(None),
        current_user: AuthenticatedUser | None = Depends(optional_user_dep),
    ):
        """The session's active environment, as for tasks (api/task_routes.py)."""
        if not x_session_id:
            return None
        user_id = current_user.id if isinstance(current_user, AuthenticatedUser) else None
        try:
            env_id = SessionService(session).get_active_environment_id(
                x_session_id, user_id=user_id
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not env_id:
            return None
        return EnvironmentService(session).get_environment(env_id)

    @router.get("/queues", response_model=QueueListResponse)
    def list_queues(active_env=Depends(get_active_env)) -> Any:
        """Every queue Kanchi knows, with its depth as last read from the broker. With an
        active environment, the queues whose name its queue patterns select."""
        monitor = queue_monitor()
        if monitor is None:
            return QueueListResponse(broker=broker_status(None), queues=[])
        return QueueListResponse(
            broker=broker_status(monitor),
            queues=[
                QueueSummary(**summary)
                for summary in monitor.summaries()
                if queue_belongs(active_env, summary["name"])
            ],
            untracked_queues=len(monitor.registry.rejected),
        )

    @router.get("/queues/{name:path}", response_model=QueueDetail)
    def get_queue(name: str) -> Any:
        """One queue: depth, history (a sample per poll), consumers and recent task names."""
        monitor = queue_monitor()
        summary = monitor.summary(name) if monitor is not None else None
        if summary is None:
            raise HTTPException(status_code=404, detail="Kanchi does not know this queue")
        activity = monitor.activity
        names = activity.queue_task_names(name) if activity is not None else []
        return QueueDetail(
            **summary,
            history=monitor.history(name),
            task_names=[
                QueueTaskName(name=n.name, count=n.count, last_seen=_iso_or_none(n.last_seen))
                for n in names
            ],
            broker=broker_status(monitor),
        )

    return router
