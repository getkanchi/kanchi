"""WebSocket routes and related endpoints."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from config import Config
from connection_manager import v1_filters_allow
from models import (
    ConnectionInfo,
    GetStoredMessage,
    ModeChangedResponse,
    PingMessage,
    PongResponse,
    SetModeMessage,
    StoredEventsResponse,
    SubscribeMessage,
    SubscriptionResponse,
    TaskEvent,
)
from security.auth import AuthenticatedUser, AuthError
from security.tokens import TokenError
from services.auth_service import AuthService
from ws_protocol import (
    PROTOCOL_V1,
    SUPPORTED_PROTOCOLS,
    EnvironmentMatcher,
    InvalidEnvironment,
    error_message,
    negotiate,
    pong_message,
)

logger = logging.getLogger(__name__)


WS_AUTH_TIMEOUT_SECONDS = 5.0
# How often an authenticated socket checks that its session is still signed in (logout from
# this process closes it at once; this catches other processes, expiry and disabled users).
WS_SESSION_CHECK_SECONDS = 60.0
MAX_STORED_EVENTS = 1000


def stored_events_limit(value: Any) -> int:
    """The client-supplied get_stored limit, between 1 and MAX_STORED_EVENTS."""
    try:
        limit = int(value) if value is not None else MAX_STORED_EVENTS
    except (TypeError, ValueError):
        limit = MAX_STORED_EVENTS
    return max(1, min(limit, MAX_STORED_EVENTS))


def _bearer(websocket: WebSocket) -> str | None:
    auth_header = websocket.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[len("Bearer ") :].strip() or None
    return None


async def _receive_auth_token(websocket: WebSocket) -> str | None:
    """Wait for {"type": "auth", "token": ...} as the first message; None if it is not."""
    try:
        data = await asyncio.wait_for(websocket.receive_text(), timeout=WS_AUTH_TIMEOUT_SECONDS)
    except (TimeoutError, WebSocketDisconnect, RuntimeError, KeyError):
        return None
    try:
        message = json.loads(data)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(message, dict) or message.get("type") != "auth":
        return None
    token = message.get("token")
    return token if isinstance(token, str) and token else None


def create_router(app_state) -> APIRouter:
    """Create websocket router with dependency injection."""
    router = APIRouter(tags=["websocket"])

    config = app_state.config or Config.from_env()

    @router.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        """WebSocket endpoint for real-time event streaming."""
        if not app_state.connection_manager:
            await websocket.close(code=1011, reason="Server not initialized")
            return

        manager = app_state.connection_manager
        session_watch: asyncio.Task | None = None
        if len(manager.active_connections) >= max(1, config.max_clients):
            await websocket.accept()
            logger.warning("WebSocket refused: MAX_WS_CLIENTS (%d) reached", config.max_clients)
            await websocket.close(code=1013, reason="Too many connections")
            return

        if config.auth_enabled:
            if not app_state.auth_manager or not app_state.db_manager:
                await websocket.close(code=1011, reason="Authentication not initialized")
                return

            await websocket.accept()
            # Old clients put the token in the URL (which servers and proxies log); new ones
            # send {"type": "auth", "token": ...} as their first message.
            token = websocket.query_params.get("token") or _bearer(websocket)
            expects_auth_message = not token
            if expects_auth_message:
                token = await _receive_auth_token(websocket)
            auth_user = await authenticate(token) if token else None
            if auth_user is None:
                logger.warning("WebSocket authentication failed")
                try:
                    await websocket.close(code=4401, reason="Unauthorized")
                except RuntimeError:
                    pass  # the client already went away
                return
            websocket.scope["auth_user"] = auth_user  # type: ignore[assignment]
            if expects_auth_message:
                await websocket.send_text(json.dumps({"type": "auth_ok"}))
            manager.register(websocket, session_id=auth_user.session_id)
            session_watch = asyncio.create_task(watch_session(websocket, auth_user.session_id))
        else:
            await manager.connect(websocket)

        welcome = ConnectionInfo(
            status="connected",
            timestamp=datetime.now(UTC),
            message="Connected to Celery Event Monitor",
            total_connections=len(manager.active_connections),
        )
        manager.send_control(websocket, welcome.model_dump_json())

        try:
            while True:
                data = await websocket.receive_text()
                try:
                    message = json.loads(data)
                except json.JSONDecodeError:
                    logger.error(f"Invalid JSON received: {data[:200]!r}")
                    continue
                if not isinstance(message, dict):
                    continue
                client = manager.client(websocket)
                if client is None:
                    break  # closed by the server (too slow)
                if client.protocol == PROTOCOL_V1:
                    await handle_v1_message(websocket, message)
                else:
                    handle_v2_message(websocket, message)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if session_watch is not None:
                session_watch.cancel()
            manager.disconnect(websocket)

    async def handle_v1_message(websocket: WebSocket, message: dict[str, Any]):
        manager = app_state.connection_manager
        message_type = message.get("type")
        if message_type == "ping":
            manager.send_control(
                websocket, PongResponse(timestamp=datetime.now(UTC)).model_dump_json()
            )
        elif message_type == "hello":
            handle_hello(websocket, message)
        elif message_type == "subscribe":
            filters = message.get("filters", {})
            manager.set_client_filters(websocket, filters)
            response = SubscriptionResponse(
                status="acknowledged", filters=filters, timestamp=datetime.now(UTC)
            )
            manager.send_control(websocket, response.model_dump_json())
        elif message_type == "set_mode":
            await handle_set_mode(websocket, message)
        elif message_type == "get_stored":
            await handle_get_stored(websocket, message)
        # Any other type, including a late or unneeded "auth", is ignored.

    def handle_hello(websocket: WebSocket, message: dict[str, Any]):
        manager = app_state.connection_manager
        protocol = negotiate(message.get("protocol"))
        if protocol is None:
            manager.send_control(
                websocket,
                error_message(
                    "unsupported_protocol",
                    "hello.protocol must be an integer of at least 2",
                    supported_protocols=list(SUPPORTED_PROTOCOLS),
                ),
            )
            return
        try:
            environment = EnvironmentMatcher.from_message(message.get("environment"))
        except InvalidEnvironment as exc:
            manager.send_control(websocket, error_message("invalid_environment", str(exc)))
            return
        manager.start_protocol(websocket, protocol, environment)

    def handle_v2_message(websocket: WebSocket, message: dict[str, Any]):
        manager = app_state.connection_manager
        message_type = message.get("type")
        if message_type == "ping":
            manager.send_control(websocket, pong_message())
        elif message_type == "set_environment":
            if "environment" not in message:
                manager.send_control(
                    websocket,
                    error_message("invalid_environment", "set_environment needs environment"),
                )
                return
            try:
                environment = EnvironmentMatcher.from_message(message["environment"])
            except InvalidEnvironment as exc:
                manager.send_control(websocket, error_message("invalid_environment", str(exc)))
                return
            manager.set_environment(websocket, environment)
        elif message_type == "auth":
            pass  # a late or unneeded auth message is ignored, as in version 1
        elif message_type == "hello":
            manager.send_control(
                websocket,
                error_message("already_negotiated", "hello may be sent once per connection"),
            )
        else:
            manager.send_control(
                websocket,
                error_message(
                    "unsupported_message",
                    "not a protocol 2 message",
                    message_type=message_type if isinstance(message_type, str) else None,
                ),
            )

    async def watch_session(websocket: WebSocket, session_id: str) -> None:
        """Close the socket with 4401 once its session is signed out, expired or disabled.

        The token is checked once, at connect; without this an open socket outlived logout,
        token expiry and the session's maximum lifetime. 4401 makes the client refresh its
        token and reconnect, or sign out when the refresh fails.
        """

        def ends_at() -> datetime | None:
            with app_state.db_manager.get_session() as session:
                return AuthService(session, app_state.auth_manager).session_ends_at(session_id)

        while True:
            try:
                deadline = await run_in_threadpool(ends_at)
            except Exception as exc:  # pylint: disable=broad-except
                # The database is unreachable: keep the socket and look again later.
                logger.warning("Could not check a WebSocket's session: %s", exc)
                await asyncio.sleep(WS_SESSION_CHECK_SECONDS)
                continue
            if deadline is None:
                break
            remaining = (deadline - datetime.now(UTC)).total_seconds()
            await asyncio.sleep(max(0.0, min(WS_SESSION_CHECK_SECONDS, remaining)))
        logger.info("Closing a WebSocket whose session has ended")
        await app_state.connection_manager.close_client(websocket, 4401, "Session ended")

    async def authenticate(token: str) -> AuthenticatedUser | None:
        def check() -> AuthenticatedUser:
            with app_state.db_manager.get_session() as session:
                return AuthService(session, app_state.auth_manager).authenticate_access_token(token)

        try:
            return await run_in_threadpool(check)
        except (AuthError, TokenError):
            return None

    def load_recent_events(limit: int) -> list[Any]:
        """Read recent events; synchronous, so callers run it in the thread pool."""
        from services import TaskService

        with app_state.db_manager.get_session() as session:
            # WebSocket connections carry no environment; the frontend filters by
            # environment itself (useEnvironmentMatcher), so all events are sent.
            task_service = TaskService(session, active_env=None)
            return list(task_service.get_recent_events(limit=limit, page=0)["data"])

    async def send_recent_events(websocket: WebSocket, limit: int) -> int:
        manager = app_state.connection_manager
        events = await run_in_threadpool(load_recent_events, limit)
        client = manager.client(websocket)
        filters = client.filters if client is not None else {}
        sent = 0
        for event_data in events:
            # The same filter as live events (it used to compare filter names with event
            # fields, so any filter at all sent nothing).
            if v1_filters_allow(event_data.event_type, event_data.task_name, filters):
                manager.send_event(websocket, event_data.model_dump_json())
                sent += 1
        return sent

    async def handle_set_mode(websocket: WebSocket, message: dict[str, Any]):
        """Handle set_mode WebSocket message."""
        mode = message.get("mode", "live")
        app_state.connection_manager.set_client_mode(websocket, mode)

        events_sent = 0
        if mode == "static" and app_state.db_manager:
            events_sent = await send_recent_events(websocket, 100)

        mode_response = ModeChangedResponse(
            mode=mode,
            timestamp=datetime.now(UTC),
            events_count=events_sent if mode == "static" else None,
        )
        app_state.connection_manager.send_control(websocket, mode_response.model_dump_json())

    async def handle_get_stored(websocket: WebSocket, message: dict[str, Any]):
        """Handle get_stored WebSocket message."""
        limit = stored_events_limit(message.get("limit"))
        events_sent = 0
        if app_state.db_manager:
            events_sent = await send_recent_events(websocket, limit)

        stored_response = StoredEventsResponse(count=events_sent, timestamp=datetime.now(UTC))
        app_state.connection_manager.send_control(websocket, stored_response.model_dump_json())

    @router.get("/api/websocket/message-types")
    async def get_websocket_message_types():
        """Get schema information for WebSocket message types."""
        return {
            "incoming_messages": {
                "ping": PingMessage.model_json_schema(),
                "subscribe": SubscribeMessage.model_json_schema(),
                "set_mode": SetModeMessage.model_json_schema(),
                "get_stored": GetStoredMessage.model_json_schema(),
            },
            "outgoing_messages": {
                "pong": PongResponse.model_json_schema(),
                "subscription_response": SubscriptionResponse.model_json_schema(),
                "mode_changed": ModeChangedResponse.model_json_schema(),
                "stored_events_sent": StoredEventsResponse.model_json_schema(),
                "connection_info": ConnectionInfo.model_json_schema(),
                "task_event": TaskEvent.model_json_schema(),
            },
        }

    return router
