"""Service for managing action configurations."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from database import ActionConfigDB
from models import ActionConfigCreateRequest, ActionConfigDefinition, ActionConfigUpdateRequest
from services.name_conflict import commit_unique_name

logger = logging.getLogger(__name__)

MASK = "\u2026"  # Marks a masked secret; a value containing it is never stored.


def mask_webhook_url(url: object) -> str | None:
    """Show only the scheme, the host and the last four characters of a webhook URL."""
    if not url or not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
    origin = f"{parts.scheme}://{host}/" if host and parts.scheme else ""
    return f"{origin}{MASK}{url[-4:]}"


class ActionConfigService:
    """Service for action config CRUD operations."""

    def __init__(self, session: Session):
        self.session = session

    def create_config(self, config_data: ActionConfigCreateRequest) -> ActionConfigDefinition:
        """Create a new action configuration."""
        config_id = str(uuid.uuid4())

        sanitized_config = self._sanitize_config(
            config_data.action_type, config_data.config, current=None
        )

        config_db = ActionConfigDB(
            id=config_id,
            name=config_data.name,
            description=config_data.description,
            action_type=config_data.action_type,
            config=sanitized_config,
        )

        self.session.add(config_db)
        commit_unique_name(self.session, "An action configuration", config_data.name)

        logger.info(f"Created action config: {config_data.name} (type={config_data.action_type})")

        return self._db_to_config(config_db)

    def get_config(
        self, config_id: str, *, reveal_secrets: bool = False
    ) -> ActionConfigDefinition | None:
        """Get action config by ID. Secrets are masked unless an action needs them to run."""
        config_db = self.session.query(ActionConfigDB).filter_by(id=config_id).first()
        return self._db_to_config(config_db, reveal_secrets=reveal_secrets) if config_db else None

    def get_config_by_name(self, name: str) -> ActionConfigDefinition | None:
        """Get action config by name."""
        config_db = self.session.query(ActionConfigDB).filter_by(name=name).first()
        return self._db_to_config(config_db) if config_db else None

    def list_configs(
        self, action_type: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[ActionConfigDefinition]:
        """List action configs with filtering."""
        query = self.session.query(ActionConfigDB)

        if action_type:
            query = query.filter(ActionConfigDB.action_type == action_type)

        query = query.order_by(ActionConfigDB.name)
        query = query.limit(limit).offset(offset)

        configs_db = query.all()
        return [self._db_to_config(c) for c in configs_db]

    def update_config(
        self, config_id: str, updates: ActionConfigUpdateRequest
    ) -> ActionConfigDefinition | None:
        """Update an existing action config."""
        config_db = self.session.query(ActionConfigDB).filter_by(id=config_id).first()

        if not config_db:
            return None

        update_dict = updates.dict(exclude_unset=True)

        for field, value in update_dict.items():
            if field == "config" and value is not None:
                value = self._sanitize_config(
                    str(config_db.action_type),
                    value,
                    current=cast(dict[str, Any] | None, config_db.config),
                )
            if hasattr(config_db, field):
                setattr(config_db, field, value)

        config_db.updated_at = datetime.now(UTC)
        commit_unique_name(self.session, "An action configuration", str(config_db.name))

        logger.info(f"Updated action config: {config_id}")

        return self._db_to_config(config_db)

    def delete_config(self, config_id: str) -> bool:
        """Delete an action config."""
        config_db = self.session.query(ActionConfigDB).filter_by(id=config_id).first()

        if not config_db:
            return False

        self.session.delete(config_db)
        self.session.commit()

        logger.info(f"Deleted action config: {config_id}")
        return True

    def increment_usage(self, config_id: str):
        """Increment usage count for an action config."""
        config_db = self.session.query(ActionConfigDB).filter_by(id=config_id).first()

        if config_db:
            config_db.usage_count += 1
            config_db.last_used_at = datetime.now(UTC)
            self.session.commit()

    def _sanitize_config(
        self,
        action_type: str,
        config: dict[str, Any] | None,
        *,
        current: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Restrict config fields to the ones supported by the action type.

        `current` is the stored config on update. A Slack webhook URL that is missing, empty
        or still the masked form the API returned means "keep the current one".
        """
        config = config or {}

        if action_type == "slack.notify":
            webhook_url = config.get("webhook_url")
            if isinstance(webhook_url, str):
                webhook_url = webhook_url.strip()
            if not webhook_url or (isinstance(webhook_url, str) and MASK in webhook_url):
                kept = (current or {}).get("webhook_url")
                return {"webhook_url": kept} if kept else {}
            return {"webhook_url": webhook_url}

        return dict(config)

    def _public_config(self, action_type: str, config: dict[str, Any] | None) -> dict[str, Any]:
        """The config as the API shows it: webhook URLs masked, with a flag that one is set."""
        config = dict(config or {})
        if action_type == "slack.notify":
            webhook_url = config.pop("webhook_url", None)
            config["webhook_url"] = mask_webhook_url(webhook_url)
            config["webhook_url_set"] = bool(webhook_url)
        return config

    def _db_to_config(
        self, config_db: ActionConfigDB, *, reveal_secrets: bool = False
    ) -> ActionConfigDefinition:
        """Convert database model to Pydantic model."""
        config = (
            dict(config_db.config or {})
            if reveal_secrets
            else self._public_config(
                str(config_db.action_type), cast(dict[str, Any] | None, config_db.config)
            )
        )
        return ActionConfigDefinition(
            id=config_db.id,
            name=config_db.name,
            description=config_db.description,
            action_type=config_db.action_type,
            config=config,
            created_at=config_db.created_at,
            updated_at=config_db.updated_at,
            created_by=config_db.created_by,
            usage_count=config_db.usage_count,
            last_used_at=config_db.last_used_at,
        )
