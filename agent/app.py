"""Main FastAPI application for Celery Event Monitor."""

import asyncio
import json
import logging
import platform
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse

from config import Config, mask_sensitive_url, removed_settings_in_use
from connection_manager import ConnectionManager
from database import DatabaseManager, UnsupportedDatabaseURL, check_database_url
from event_handler import EventHandler
from ingest_pipeline import IngestPipeline, IngestSettings
from ingest_supervisor import IngestLeadership, IngestSupervisor
from metrics import ingest_metrics
from monitor import CeleryEventMonitor
from security.auth import AuthManager
from security.dependencies import build_auth_dependencies, get_auth_dependency
from security.docs import install_protected_docs
from security.exposure import enforce_exposure_policy, warn_about_oauth_policy
from security.headers import install_security_headers
from security.rate_limit import LoginRateLimiter
from services.task_dispatcher import TaskDispatcher, configure_task_dispatcher
from worker_health_monitor import WorkerHealthMonitor

logger = logging.getLogger(__name__)

# Track application start time for uptime calculation
APP_START_TIME = datetime.now(UTC)


def normalize_url_prefix(prefix: str) -> str:
    """Normalize a public URL prefix such as /kanchi."""
    normalized = prefix.strip()
    if not normalized:
        return ""
    normalized = "/" + normalized.strip("/")
    return "" if normalized == "/" else normalized


class ApplicationState:
    """Container for application state and dependencies."""

    def __init__(self):
        self.db_manager: DatabaseManager | None = None
        self.connection_manager: ConnectionManager | None = None
        self.event_handler: EventHandler | None = None
        self.monitor_instance: CeleryEventMonitor | None = None
        self.monitor_thread: threading.Thread | None = None
        # Receiver thread, writer and leader lock; None until started.
        self.ingest: IngestSupervisor | None = None
        self.health_monitor: WorkerHealthMonitor | None = None
        self.workflow_engine = None
        self.config: Config | None = None
        self.auth_manager = None
        self.auth_dependencies = None
        self.retention_scheduler = None
        self.login_limiter = None
        # Queue depth and the queues each worker consumes (queue_monitor.py).
        self.queue_monitor = None


app_state = ApplicationState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    await initialize_application()
    yield
    # Shutdown: stop judging workers, stop receiving, write what is queued, then stop
    # broadcasting (the last batch's broadcasts are queued before the broadcaster ends).
    started = time.monotonic()
    if app_state.health_monitor:
        app_state.health_monitor.stop()
    if app_state.retention_scheduler:
        app_state.retention_scheduler.stop()
    if app_state.queue_monitor:
        await asyncio.to_thread(app_state.queue_monitor.stop)
    if app_state.ingest:
        await asyncio.to_thread(app_state.ingest.stop)
    elif app_state.monitor_instance:
        app_state.monitor_instance.stop()
    # After ingest: the last batch's events are already queued for workflows.
    if app_state.workflow_engine:
        await asyncio.to_thread(app_state.workflow_engine.stop)
    if app_state.connection_manager:
        await app_state.connection_manager.stop_background_broadcaster()
    logger.info("Shutdown finished in %.1fs", time.monotonic() - started)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    config = Config.from_env()
    app_state.config = config

    def prefixed_ui_path(prefix: str) -> str:
        return f"{normalize_url_prefix(prefix)}/ui/"

    def prefix_frontend_html_assets(html: str, prefix: str) -> str:
        public_ui_path = f"{normalize_url_prefix(prefix)}/ui"
        return html.replace('"/ui', f'"{public_ui_path}').replace("'/ui", f"'{public_ui_path}")

    def inject_frontend_runtime_config(html: str, prefix: str) -> str:
        env = {
            "apiUrl": config.frontend_api_url,
            "wsUrl": config.frontend_ws_url,
            "frontendUrl": config.frontend_url,
            "urlPrefix": prefix,
        }
        payload = json.dumps(env, separators=(",", ":")).replace("</script>", "<\\/script>")
        script = f"<script>window.__KANCHI_BACKEND_URLS__={payload};</script>"
        if "</head>" in html:
            return html.replace("</head>", f"{script}</head>", 1)
        return f"{script}{html}"

    def is_frontend_html_response(request: Request, response) -> bool:
        content_type = response.headers.get("content-type", "")
        root_path = normalize_url_prefix(request.scope.get("root_path", ""))
        path = request.scope.get("path", request.url.path)
        local_path = path[len(root_path) :] if root_path and path.startswith(root_path) else path
        return local_path.startswith("/ui") and "text/html" in content_type

    root_path = normalize_url_prefix(config.asgi_root_path)

    # With authentication on, the API docs are served by install_protected_docs below.
    public_docs = not config.auth_enabled
    app = FastAPI(
        title="Celery Event Monitor",
        description="Real-time monitoring of Celery task events with WebSocket broadcasting",
        version="0.1.0",
        lifespan=lifespan,
        root_path=root_path,
        docs_url="/docs" if public_docs else None,
        redoc_url="/redoc" if public_docs else None,
        openapi_url="/openapi.json" if public_docs else None,
    )
    # One limiter for every password check (sign-in and the protected API docs).
    app_state.login_limiter = LoginRateLimiter()

    allowed_origins = config.allowed_origins or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=config.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if config.allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.allowed_hosts)

    frontend_url_prefix = normalize_url_prefix(config.frontend_url_prefix)
    public_url_prefix = frontend_url_prefix or root_path

    @app.middleware("http")
    async def frontend_prefix_assets(request: Request, call_next):
        response = await call_next(request)
        request_prefix = public_url_prefix or normalize_url_prefix(
            request.scope.get("root_path", "")
        )
        if not is_frontend_html_response(request, response):
            return response

        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)
        body = b"".join(chunks)

        headers = dict(response.headers)
        headers.pop("content-length", None)
        headers.pop("content-type", None)
        html = body.decode("utf-8")
        if request_prefix:
            html = prefix_frontend_html_assets(html, request_prefix)
        return HTMLResponse(
            inject_frontend_runtime_config(html, request_prefix),
            status_code=response.status_code,
            headers=headers,
        )

    # Registered after the HTML rewriting above, so it wraps it and hashes the final page.
    install_security_headers(app, connect_urls=[config.frontend_api_url, config.frontend_ws_url])

    from api.action_config_routes import create_router as create_action_config_router
    from api.auth_routes import create_router as create_auth_router
    from api.config_routes import create_router as create_config_router
    from api.environment_routes import create_router as create_environment_router
    from api.log_routes import create_router as create_log_router
    from api.metrics_routes import create_router as create_metrics_router
    from api.queue_routes import create_router as create_queue_router
    from api.registry_routes import create_router as create_registry_router
    from api.session_routes import create_router as create_session_router
    from api.task_action_routes import create_router as create_task_action_router
    from api.task_routes import create_router as create_task_router
    from api.websocket_routes import create_router as create_websocket_router
    from api.worker_routes import create_router as create_worker_router
    from api.workflow_routes import create_router as create_workflow_router

    app.include_router(create_task_router(app_state))
    app.include_router(create_task_action_router(app_state))
    app.include_router(create_worker_router(app_state))
    app.include_router(create_queue_router(app_state))
    app.include_router(create_websocket_router(app_state))
    app.include_router(create_log_router(app_state))
    app.include_router(create_registry_router(app_state))
    app.include_router(create_environment_router(app_state))
    app.include_router(create_session_router(app_state))
    app.include_router(create_workflow_router(app_state))
    app.include_router(create_action_config_router(app_state))
    app.include_router(create_auth_router(app_state))
    app.include_router(create_metrics_router(app_state))
    app.include_router(create_config_router(app_state))

    if not public_docs:
        install_protected_docs(app, app_state)

    require_user_dep = get_auth_dependency(app_state, require=True)

    def mask_broker_url(broker_url_full: str | None) -> str | None:
        """Mask credentials in every URL of a (failover) broker URL."""
        return mask_sensitive_url(broker_url_full)

    def consumer_attached() -> bool:
        """The event receiver thread runs and is attached to the broker."""
        monitor = app_state.monitor_instance
        ingest = app_state.ingest
        thread = ingest.monitor_thread if ingest else app_state.monitor_thread
        thread_alive = bool(thread and thread.is_alive())
        return bool(monitor and thread_alive and monitor.is_consuming())

    # /metrics reads the same rule as /api/health, at scrape time.
    ingest_metrics.broker_connected.set_function(lambda: 1 if consumer_attached() else 0)

    def monitor_status() -> dict[str, Any]:
        """What the event consumer is doing now; cheap, no database access."""
        monitor = app_state.monitor_instance
        ingest = app_state.ingest
        consuming = consumer_attached()
        falling_behind = ingest.pipeline.falling_behind() if ingest else None
        workers = monitor.get_workers_info() if monitor else {}
        last_event_at = monitor.last_event_at if monitor else None
        return {
            # "degraded" while no events can arrive (the consumer thread is not running,
            # or is not attached to the broker: connecting, reconnecting, broker down,
            # or another process holds the ingest lock) and while events wait too long
            # to be written (see ingest.falling_behind in /api/health/details).
            "status": "healthy" if consuming and not falling_behind else "degraded",
            "monitor_running": consuming,
            "broker_connected": consuming,
            "last_event_at": (
                datetime.fromtimestamp(last_event_at, tz=UTC).isoformat()
                if last_event_at is not None
                else None
            ),
            "workers_online": sum(
                1 for worker in workers.values() if worker.get("status") == "online"
            ),
            "workers": len(workers),
            "connections": len(app_state.connection_manager.active_connections)
            if app_state.connection_manager
            else 0,
            "uptime_seconds": int((datetime.now(UTC) - APP_START_TIME).total_seconds()),
            "api_version": app.version,
        }

    # total_tasks_processed counts task_latest rows; cache it so polling stays cheap.
    task_stats_cache: dict[str, Any] = {"expires": 0.0, "value": None}

    def task_statistics() -> dict[str, Any]:
        now = time.monotonic()
        cached: dict[str, Any] | None = task_stats_cache["value"]
        if cached is not None and now < task_stats_cache["expires"]:
            return cached
        db_manager = app_state.db_manager
        if db_manager is None:
            return {"total_tasks_processed": 0, "first_task_at": None}

        from sqlalchemy import func

        from constants import COMPLETED_EVENT_TYPES
        from database import TaskEventDB, TaskLatestDB

        total_tasks = 0
        first_task_at = None
        try:
            with db_manager.get_session() as session:
                # One row per task, read through idx_task_latest_event_type_ts, instead of
                # COUNT(DISTINCT task_id) over every stored event.
                total_tasks = (
                    session.query(func.count(TaskLatestDB.task_id))
                    .filter(TaskLatestDB.event_type.in_([t.value for t in COMPLETED_EVENT_TYPES]))
                    .scalar()
                    or 0
                )
                first = session.query(func.min(TaskEventDB.timestamp)).scalar()
                first_task_at = first.isoformat() if first else None
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Error fetching task statistics: %s", exc)
            return {"total_tasks_processed": 0, "first_task_at": None}

        value = {"total_tasks_processed": total_tasks, "first_task_at": first_task_at}
        task_stats_cache.update(expires=now + 30, value=value)
        return value

    @app.get("/api/health")
    async def health_check():
        """Public health endpoint: consumer state only, no URLs or platform details."""
        return monitor_status()

    @app.get("/api/health/details")
    def health_details(current_user=Depends(require_user_dep)):
        """Detailed health information (authentication required when enabled).

        A sync handler: FastAPI runs it in the thread pool, so its database queries do
        not block the event loop (and with it the WebSocket broadcaster).
        """
        config_ref = app_state.config or Config.from_env()
        monitor = app_state.monitor_instance
        broker_url = (monitor.broker_url if monitor else None) or config_ref.broker_url
        details = monitor_status()
        details.update(
            {
                "python_version": sys.version.split()[0],
                "system": platform.system(),
                "platform": platform.platform(),
                "development_mode": config_ref.development_mode,
                "log_level": config_ref.log_level,
                "broker_url": mask_broker_url(broker_url),
            }
        )
        if app_state.db_manager:
            details["database_url"] = mask_sensitive_url(app_state.db_manager.database_url)
            details.update(task_statistics())
        if app_state.ingest:
            details["ingest"] = app_state.ingest.status()
        return details

    @app.get("/", include_in_schema=False)
    async def frontend_root(request: Request):
        root_path = request.scope.get("root_path", "")
        return RedirectResponse(url=prefixed_ui_path(public_url_prefix or root_path))

    frontend_dist_dir = Path(config.frontend_dist_dir)
    if frontend_dist_dir.is_dir():
        app.frontend(
            "/ui",
            directory=frontend_dist_dir,
            fallback="index.html",
        )
    else:
        logger.info("Frontend build directory not found at %s", frontend_dist_dir)

    return app


async def initialize_application():
    """Initialize all application components."""
    config = Config.from_env()
    app_state.config = config

    # Set up unified logging to file (only in development mode)
    if config.development_mode:
        # Clean the log file on startup
        with open(config.log_file, "w") as f:
            f.write("")

        # Configure root logger
        logging.basicConfig(
            level=getattr(logging, config.log_level),
            format="%(asctime)s [BACKEND] %(levelname)s - %(message)s",
            handlers=[logging.FileHandler(config.log_file), logging.StreamHandler()],
        )

        # Configure frontend logger
        frontend_logger = logging.getLogger("kanchi.frontend")
        frontend_logger.setLevel(getattr(logging, config.log_level))
        # Create file handler with custom format for frontend logs
        fh = logging.FileHandler(config.log_file)
        fh.setFormatter(logging.Formatter("%(asctime)s [FRONTEND] %(levelname)s - %(message)s"))
        frontend_logger.addHandler(fh)
        frontend_logger.propagate = False  # Don't propagate to root logger

        logger.info("Development mode enabled - unified logging active")
    else:
        # Production mode - standard logging without file output
        logging.basicConfig(level=getattr(logging, config.log_level), format=config.log_format)

    enforce_exposure_policy(config)
    for warning in removed_settings_in_use():
        logger.warning(warning)
    warn_about_oauth_policy(config)

    app_state.db_manager = DatabaseManager(config.database_url)
    logger.info(f"Running database migrations for: {mask_sensitive_url(config.database_url)}")
    app_state.db_manager.run_migrations()
    logger.info("Database migrations completed")

    # Seed default configuration entries
    try:
        from services.app_config_service import AppConfigService

        with app_state.db_manager.get_session() as session:
            AppConfigService(session).ensure_defaults()
        logger.info("Default application settings ensured")
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("Failed to ensure default settings: %s", exc, exc_info=True)

    app_state.connection_manager = ConnectionManager()

    # Initialize authentication helpers
    app_state.auth_manager = AuthManager(config)
    app_state.auth_dependencies = build_auth_dependencies(
        config,
        app_state.db_manager,
        app_state.auth_manager,
    )

    # Initialize workflow engine
    from services.workflow_engine import WorkflowEngine

    app_state.workflow_engine = WorkflowEngine(
        db_manager=app_state.db_manager,
        monitor_instance=None,  # Will be set after monitor starts
    )
    # Every run the engine records or changes goes to the browser as it happens.
    app_state.workflow_engine.on_run = app_state.connection_manager.queue_workflow_run_broadcast

    # Pass workflow engine to event handler
    app_state.event_handler = EventHandler(
        app_state.db_manager, app_state.connection_manager, app_state.workflow_engine
    )

    start_monitor(config)
    # Reruns and workflow retries publish through this dispatcher, not the event monitor.
    configure_task_dispatcher(TaskDispatcher.from_broker_url(config.broker_url))

    # Set monitor instance on workflow engine after it's created
    app_state.workflow_engine.monitor_instance = app_state.monitor_instance
    # The worker also reloads the enabled triggers every minute and fails executions that a
    # crashed process left running.
    app_state.workflow_engine.start()

    start_health_monitor()
    start_retention_scheduler()
    start_queue_monitor(config)


def start_monitor(config: Config):
    """Start ingest: the event receiver, the batched writer and the leader lock."""
    if app_state.ingest is not None:
        logger.warning("Monitor already running")
        return

    logger.info(f"Starting Celery monitor with broker: {mask_sensitive_url(config.broker_url)}")
    from install_identity import event_queue_identity

    settings = IngestSettings.from_env().for_broker(config.broker_url)
    monitor = CeleryEventMonitor(
        broker_url=config.broker_url,
        settings=settings,
        queue_identity=event_queue_identity(app_state.db_manager.engine, config.database_url),
    )
    app_state.monitor_instance = monitor

    handler = app_state.event_handler
    pipeline = IngestPipeline(handler.process_batch, settings)
    handler.pipeline = pipeline
    monitor.set_pipeline(pipeline)

    app_state.ingest = IngestSupervisor(
        monitor, pipeline, IngestLeadership(app_state.db_manager.engine)
    )
    app_state.ingest.start()
    app_state.monitor_thread = app_state.ingest.monitor_thread
    logger.info(
        "Ingest: queue %d events, batches of %d or %d ms, when full: %s (at most %.0fs); "
        "event queue %s",
        settings.queue_size,
        settings.batch_size,
        int(settings.batch_wait_seconds * 1000),
        settings.when_full,
        settings.max_block,
        monitor.stable_queue_name() or "auto-delete per connection",
    )


def start_health_monitor():
    """Start the worker health monitor."""
    if app_state.health_monitor:
        logger.warning("Health monitor already running")
        return

    app_state.health_monitor = WorkerHealthMonitor(
        app_state.monitor_instance, app_state.db_manager, app_state.event_handler
    )
    app_state.health_monitor.start()


def start_retention_scheduler():
    """Start the automatic retention cleanup scheduler."""
    if app_state.retention_scheduler:
        logger.warning("Retention scheduler already running")
        return

    from services.retention_scheduler_service import RetentionSchedulerService

    ingest = app_state.ingest

    def is_leader() -> bool:
        # The ingest leader lock: one process cleans up, like one process ingests.
        return ingest is None or ingest.role == IngestSupervisor.ROLE_LEADER

    app_state.retention_scheduler = RetentionSchedulerService(
        app_state.db_manager, is_leader=is_leader
    )
    app_state.retention_scheduler.start()


def start_queue_monitor(config: Config):
    """Poll queue depth and ask workers for their queues, on the ingesting process only."""
    if app_state.queue_monitor:
        logger.warning("Queue monitor already running")
        return

    from queue_monitor import QueueMonitor, QueueSettings
    from services.worker_activity import WorkerActivity

    ingest = app_state.ingest
    monitor = app_state.monitor_instance

    def is_leader() -> bool:
        # The ingest leader lock: one process polls the broker, like one process ingests.
        return ingest is not None and ingest.role == IngestSupervisor.ROLE_LEADER

    queue_monitor = QueueMonitor(
        QueueSettings.from_env(),
        broker_url=config.broker_url,
        monitor=monitor,
        is_leader=is_leader,
        db_manager=app_state.db_manager,
    )
    activity = WorkerActivity(
        queue_of_worker=queue_monitor.queue_of_worker, on_queue_seen=queue_monitor.queue_seen
    )
    queue_monitor.activity = activity
    if monitor is not None:
        monitor.activity = activity
        monitor.worker_listeners.append(queue_monitor.worker_online)
    app_state.queue_monitor = queue_monitor
    queue_monitor.start()


def start_server():
    """Start the FastAPI server."""
    config = Config.from_env()
    try:
        check_database_url(config.database_url)
    except UnsupportedDatabaseURL as exc:
        raise SystemExit(f"Kanchi cannot start: {exc}") from None
    app = create_app()

    uvicorn.run(
        app,
        host=config.ws_host,
        port=config.ws_port,
        # No root_path here: create_app() gives it to FastAPI, which serves paths with and
        # without the prefix. Uvicorn would prepend it to every path, so a proxy that keeps
        # the prefix would reach /prefix/prefix/... and get 404.
        log_level=config.log_level.lower(),
        reload=False,
        proxy_headers=True,
        forwarded_allow_ips=config.forwarded_allow_ips,
    )


app = create_app()


if __name__ == "__main__":
    start_server()
