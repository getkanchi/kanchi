"""API routes for worker-related endpoints."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.task_routes import cap_limit
from config import Config
from models import WorkerInfo
from security.dependencies import get_auth_dependency
from services import WorkerService
from worker_health_monitor import (
    OFFLINE_AFTER_SECONDS,
    heartbeat_interval,
    heartbeat_late,
    late_after_seconds,
)


def create_router(app_state) -> APIRouter:
    """Create worker router with dependency injection."""
    router = APIRouter(prefix="/api", tags=["workers"])

    config = app_state.config or Config.from_env()
    require_user_dep = get_auth_dependency(app_state, require=True)

    if config.auth_enabled:
        router.dependencies.append(Depends(require_user_dep))

    def get_db() -> Session:
        """FastAPI dependency for database sessions."""
        if not app_state.db_manager:
            raise HTTPException(status_code=500, detail="Database not initialized")
        with app_state.db_manager.get_session() as session:
            yield session

    def worker_info(hostname: str, data: dict) -> WorkerInfo:
        queue_monitor = getattr(app_state, "queue_monitor", None)
        queues = queue_monitor.registry.worker_queues(hostname) if queue_monitor else None
        activity = queue_monitor.activity if queue_monitor else None
        monitor = app_state.monitor_instance
        receiving = bool(monitor is not None and monitor.is_receiving())
        return WorkerInfo(
            hostname=hostname,
            status=data.get("status", "unknown"),
            timestamp=data.get("timestamp", datetime.now(UTC)),
            active_tasks=data.get("active", 0),
            processed_tasks=data.get("processed", 0),
            sw_ident=data.get("sw_ident"),
            sw_ver=data.get("sw_ver"),
            sw_sys=data.get("sw_sys"),
            loadavg=data.get("loadavg"),
            freq=data.get("freq"),
            queues=list(queues) if queues is not None else None,
            # Only the ingesting process counts events (it alone receives them).
            tasks_per_minute=(
                activity.worker_tasks_per_minute(hostname) if activity and receiving else None
            ),
            online_since=data.get("online_since"),
            offline_since=data.get("offline_since"),
            offline_reason=data.get("offline_reason"),
            heartbeat_interval_seconds=heartbeat_interval(data.get("freq")),
            late_after_seconds=late_after_seconds(data.get("freq")),
            offline_after_seconds=OFFLINE_AFTER_SECONDS,
            heartbeat_late=heartbeat_late(data, datetime.now(UTC), receiving),
        )

    @router.get("/workers", response_model=list[WorkerInfo])
    def get_workers():
        """Every worker Kanchi heard from (offline ones for an hour), with the queues it
        consumes and its throughput when this process knows them."""
        if not app_state.monitor_instance:
            return []

        workers_data = app_state.monitor_instance.get_workers_info()
        return [worker_info(hostname, data) for hostname, data in workers_data.items()]

    @router.get("/workers/{hostname}", response_model=WorkerInfo)
    def get_worker(hostname: str):
        """Get information about a specific worker."""
        if not app_state.monitor_instance:
            raise HTTPException(status_code=404, detail="Monitor not initialized")

        workers_data = app_state.monitor_instance.get_workers_info()
        if hostname not in workers_data:
            raise HTTPException(status_code=404, detail="Worker not found")

        return worker_info(hostname, workers_data[hostname])

    @router.get("/workers/events/recent")
    def get_recent_worker_events(limit: int = 50, session: Session = Depends(get_db)):
        """Get recent worker events."""
        worker_service = WorkerService(session)
        return worker_service.get_recent_worker_events(cap_limit(limit))

    return router
