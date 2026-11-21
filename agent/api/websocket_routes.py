"""WebSocket routes and related endpoints."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from config import Config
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

logger = logging.getLogger(__name__)


def _matches_filters(event_data: Any, filters: dict[str, Any]) -> bool:
    """Check if event data matches the given filters."""
    if not filters:
        return True

    # Convert event data to dict if it's a Pydantic model
    if hasattr(event_data, "model_dump"):
        event_dict = event_data.model_dump()
    elif hasattr(event_data, "dict"):
        event_dict = event_data.dict()
    else:
        event_dict = event_data if isinstance(event_data, dict) else {}

    # Apply filters
    for filter_key, filter_value in filters.items():
        if filter_key in event_dict:
            event_value = event_dict[filter_key]
            # Support both exact match and contains for string fields
            if isinstance(filter_value, str) and isinstance(event_value, str):
                if filter_value.lower() not in event_value.lower():
                    return False
            elif event_value != filter_value:
                return False
        else:
            # If filter key doesn't exist in event, filter doesn't match
            return False

    return True


WS_AUTH_TIMEOUT_SECONDS = 5.0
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
        else:
            await manager.connect(websocket)

        welcome = ConnectionInfo(
            status="connected",
            timestamp=datetime.now(UTC),
            message="Connected to Celery Event Monitor",
            total_connections=len(app_state.connection_manager.active_connections),
        )
        await app_state.connection_manager.send_personal_message(
            welcome.model_dump_json(), websocket
        )

        try:
            while True:
                data = await websocket.receive_text()

                try:
                    message = json.loads(data)

                    if message.get("type") == "ping":
                        pong_response = PongResponse(timestamp=datetime.now(UTC))
                        await app_state.connection_manager.send_personal_message(
                            pong_response.model_dump_json(), websocket
                        )

                    elif message.get("type") == "subscribe":
                        filters = message.get("filters", {})
                        app_state.connection_manager.set_client_filters(websocket, filters)

                        response = SubscriptionResponse(
                            status="acknowledged", filters=filters, timestamp=datetime.now(UTC)
                        )
                        await app_state.connection_manager.send_personal_message(
                            response.model_dump_json(), websocket
                        )

                    elif message.get("type") == "set_mode":
                        await handle_set_mode(websocket, message)

                    elif message.get("type") == "get_stored":
                        await handle_get_stored(websocket, message)

                    # Any other type, including a late or unneeded "auth", is ignored.

                except json.JSONDecodeError:
                    logger.error(f"Invalid JSON received: {data}")

        except WebSocketDisconnect:
            app_state.connection_manager.disconnect(websocket)

    async def authenticate(token: str) -> AuthenticatedUser | None:
        def check() -> AuthenticatedUser:
            with app_state.db_manager.get_session() as session:
                return AuthService(session, app_state.auth_manager).authenticate_access_token(token)

        try:
            return await run_in_threadpool(check)
        except (AuthError, TokenError):
            return None

    async def handle_set_mode(websocket: WebSocket, message: dict[str, Any]):
        """Handle set_mode WebSocket message."""
        mode = message.get("mode", "live")
        app_state.connection_manager.set_client_mode(websocket, mode)

        events_sent = 0
        if mode == "static" and app_state.db_manager:
            from services import TaskService

            with app_state.db_manager.get_session() as session:
                # NOTE: WebSocket connections don't have session ID in the handshake
                # Environment filtering is handled on the client side via useEnvironmentMatcher
                # The backend sends all events and the frontend filters them
                task_service = TaskService(session, active_env=None)
                recent_data = task_service.get_recent_events(limit=100, page=0)
                for event_data in recent_data["data"]:
                    filters = app_state.connection_manager.client_filters.get(websocket, {})
                    # Apply client filters
                    if _matches_filters(event_data, filters):
                        await app_state.connection_manager.send_personal_message(
                            event_data.model_dump_json(), websocket
                        )
                        events_sent += 1

        mode_response = ModeChangedResponse(
            mode=mode,
            timestamp=datetime.now(UTC),
            events_count=events_sent if mode == "static" else None,
        )
        await app_state.connection_manager.send_personal_message(
            mode_response.model_dump_json(), websocket
        )

    async def handle_get_stored(websocket: WebSocket, message: dict[str, Any]):
        """Handle get_stored WebSocket message."""
        limit = stored_events_limit(message.get("limit"))
        events_sent = 0

        if app_state.db_manager:
            from services import TaskService

            with app_state.db_manager.get_session() as session:
                # NOTE: WebSocket connections don't have session ID in the handshake
                # Environment filtering is handled on the client side via useEnvironmentMatcher
                # The backend sends all events and the frontend filters them
                task_service = TaskService(session, active_env=None)
                recent_data = task_service.get_recent_events(limit=limit, page=0)
                for event_data in recent_data["data"]:
                    filters = app_state.connection_manager.client_filters.get(websocket, {})
                    # Apply client filters
                    if _matches_filters(event_data, filters):
                        await app_state.connection_manager.send_personal_message(
                            event_data.model_dump_json(), websocket
                        )
                        events_sent += 1

        stored_response = StoredEventsResponse(count=events_sent, timestamp=datetime.now(UTC))
        await app_state.connection_manager.send_personal_message(
            stored_response.model_dump_json(), websocket
        )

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
