"""Action executor that routes to the handler registered for each action type."""

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session

from models import ActionResult
from services.actions.registry import action_catalog, get_action_spec, supported_action_types

logger = logging.getLogger(__name__)

# No action may hold the workflow worker longer than this.
ACTION_TIMEOUT_SECONDS = 60.0


class ActionExecutor:
    """Executes workflow actions by routing to specific handlers."""

    def __init__(
        self,
        session: Session,
        db_manager,
        monitor_instance=None,
        *,
        timeout: float = ACTION_TIMEOUT_SECONDS,
    ):
        self.session = session
        self.db_manager = db_manager
        self.monitor_instance = monitor_instance
        self.timeout = timeout

    async def execute(
        self,
        action_type: str,
        context: dict[str, Any],
        params: dict[str, Any],
        *,
        test_delivery: bool = False,
    ) -> ActionResult:
        """Run one action and return its result. Never raises, except on cancellation.

        ``test_delivery`` marks a request sent from the builder's test button; the
        handler gets it as its ``test_delivery`` attribute.
        """
        spec = get_action_spec(action_type)
        if spec is None:
            logger.error("Unknown action type: %s", action_type)
            return ActionResult(
                action_type=action_type,
                status="failed",
                error_message=f"Unknown action type: {action_type}",
                duration_ms=0,
            )

        handler = spec.handler(
            session=self.session, db_manager=self.db_manager, monitor_instance=self.monitor_instance
        )
        if test_delivery:
            handler.test_delivery = True  # type: ignore[attr-defined]

        try:
            return await asyncio.wait_for(handler.execute(context, params or {}), self.timeout)
        except TimeoutError:
            logger.warning("Action %s timed out after %ss", action_type, self.timeout)
            return ActionResult(
                action_type=action_type,
                status="failed",
                error_message=f"Action timed out after {self.timeout:g} s",
                duration_ms=int(self.timeout * 1000),
            )
        except Exception as e:
            logger.error(f"Action execution failed: {action_type} - {e}", exc_info=True)
            return ActionResult(
                action_type=action_type, status="failed", error_message=str(e), duration_ms=0
            )

    @classmethod
    def get_supported_actions(cls) -> list[str]:
        """Get list of supported action types."""
        return supported_action_types()

    @classmethod
    def get_action_catalog(cls) -> list[dict[str, Any]]:
        """Return metadata, including parameters, for supported actions."""
        return action_catalog()
