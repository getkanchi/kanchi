"""API routes for action configuration management."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from config import Config
from models import (
    ActionConfigCreateRequest,
    ActionConfigDefinition,
    ActionConfigUpdateRequest,
    ActionResult,
    SlackWebhookTestRequest,
)
from security.dependencies import get_auth_dependency
from services.action_config_service import MASK, ActionConfigService
from services.actions.slack_action import SlackActionHandler
from services.name_conflict import DuplicateNameError


def create_router(app_state) -> APIRouter:
    """Create action config router with dependency injection."""
    router = APIRouter(prefix="/api/action-configs", tags=["action-configs"])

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

    @router.post("", response_model=ActionConfigDefinition, status_code=201)
    def create_action_config(
        config_data: ActionConfigCreateRequest, session: Session = Depends(get_db)
    ):
        """Create a new action configuration (e.g., Slack webhook).

        Responses never contain a stored webhook URL: `config.webhook_url` is masked and
        `config.webhook_url_set` says whether one is stored.
        """
        config_service = ActionConfigService(session)
        try:
            return config_service.create_config(config_data)
        except DuplicateNameError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("", response_model=list[ActionConfigDefinition])
    def list_action_configs(
        action_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
        session: Session = Depends(get_db),
    ):
        """List all action configurations."""
        config_service = ActionConfigService(session)
        configs = config_service.list_configs(action_type=action_type, limit=limit, offset=offset)
        return configs

    @router.post("/test", response_model=ActionResult)
    def test_slack_webhook(request: SlackWebhookTestRequest, session: Session = Depends(get_db)):
        """Send a fixed test message to a Slack webhook before saving it.

        `webhook_url` tests a new or changed URL; `config_id` tests a stored webhook.
        Nothing is saved and the webhook's usage count is not changed.
        """
        webhook_url = (request.webhook_url or "").strip()
        if not webhook_url and request.config_id:
            config = ActionConfigService(session).get_config(request.config_id, reveal_secrets=True)
            if not config:
                raise HTTPException(status_code=404, detail="Action config not found")
            if config.action_type != "slack.notify":
                raise HTTPException(status_code=400, detail="Action config is not a Slack webhook")
            webhook_url = str(config.config.get("webhook_url") or "").strip()

        if not webhook_url:
            raise HTTPException(status_code=400, detail="Webhook URL is required")
        if MASK in webhook_url:
            raise HTTPException(status_code=400, detail="Enter the full webhook URL to test it")

        handler = SlackActionHandler(session=session, db_manager=app_state.db_manager)
        return asyncio.run(handler.send_test(webhook_url))

    @router.get("/{config_id}", response_model=ActionConfigDefinition)
    def get_action_config(config_id: str, session: Session = Depends(get_db)):
        """Get a specific action configuration."""
        config_service = ActionConfigService(session)
        config = config_service.get_config(config_id)

        if not config:
            raise HTTPException(status_code=404, detail="Action config not found")

        return config

    @router.put("/{config_id}", response_model=ActionConfigDefinition)
    def update_action_config(
        config_id: str, updates: ActionConfigUpdateRequest, session: Session = Depends(get_db)
    ):
        """Update an action configuration.

        A missing, empty or masked `config.webhook_url` keeps the stored one.
        """
        config_service = ActionConfigService(session)
        try:
            config = config_service.update_config(config_id, updates)
        except DuplicateNameError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if not config:
            raise HTTPException(status_code=404, detail="Action config not found")

        return config

    @router.delete("/{config_id}", status_code=204)
    def delete_action_config(config_id: str, session: Session = Depends(get_db)):
        """Delete an action configuration."""
        config_service = ActionConfigService(session)
        success = config_service.delete_config(config_id)

        if not success:
            raise HTTPException(status_code=404, detail="Action config not found")

    return router
