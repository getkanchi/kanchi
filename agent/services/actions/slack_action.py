"""Slack notification action handler."""

import logging
from datetime import datetime
from typing import Any

import aiohttp

from models import ActionResult
from services.action_config_service import ActionConfigService, mask_webhook_url

from .base import ActionHandler

logger = logging.getLogger(__name__)


class SlackActionHandler(ActionHandler):
    """Handler for Slack notifications."""

    async def execute(self, context: dict[str, Any], params: dict[str, Any]) -> ActionResult:
        """Send Slack notification."""
        start_time = datetime.now()

        try:
            is_valid, error = self.validate_params(params)
            if not is_valid:
                return ActionResult(
                    action_type="slack.notify", status="failed", error_message=error, duration_ms=0
                )

            config_service = ActionConfigService(self.session)
            config = config_service.get_config(params["config_id"], reveal_secrets=True)

            if not config:
                return ActionResult(
                    action_type="slack.notify",
                    status="failed",
                    error_message=f"Action config not found: {params['config_id']}",
                    duration_ms=0,
                )

            webhook_url = config.config.get("webhook_url")
            if not webhook_url:
                return ActionResult(
                    action_type="slack.notify",
                    status="failed",
                    error_message="Webhook URL not configured",
                    duration_ms=0,
                )

            message = self.render_template(params.get("template", ""), context)

            payload = self._build_slack_payload(
                message=message,
                channel=params.get("channel"),
                username=params.get("username", "Kanchi Alert"),
                icon_emoji=params.get("icon_emoji", ":robot_face:"),
                color=params.get("color", "#36a64f"),
                include_context=params.get("include_context", True),
                context=context if params.get("include_context", True) else None,
            )

            delivered, error = await self._send(webhook_url, payload)
            if not delivered:
                return ActionResult(
                    action_type="slack.notify",
                    status="failed",
                    error_message=error,
                    duration_ms=int((datetime.now() - start_time).total_seconds() * 1000),
                )

            config_service.increment_usage(config.id)

            duration = int((datetime.now() - start_time).total_seconds() * 1000)

            return ActionResult(
                action_type="slack.notify",
                status="success",
                result={
                    "message": message,
                    "webhook_url": mask_webhook_url(webhook_url),
                    "channel": params.get("channel"),
                },
                duration_ms=duration,
            )

        except Exception as e:
            logger.error("Slack notification failed: %s", type(e).__name__)
            duration = int((datetime.now() - start_time).total_seconds() * 1000)
            return ActionResult(
                action_type="slack.notify",
                status="failed",
                error_message=f"Slack request failed ({type(e).__name__})",
                duration_ms=duration,
            )

    async def send_test(self, webhook_url: str) -> ActionResult:
        """Send the fixed test message to a webhook before it is saved."""
        start_time = datetime.now()
        message = "Hello I am Kanchi"
        try:
            payload = self._build_slack_payload(
                message=message,
                username="Kanchi",
                include_context=False,
            )
            delivered, error = await self._send(webhook_url, payload)
        except Exception as e:
            logger.error("Slack webhook test failed: %s", type(e).__name__)
            return ActionResult(
                action_type="slack.notify",
                status="failed",
                error_message=f"Slack request failed ({type(e).__name__})",
                duration_ms=int((datetime.now() - start_time).total_seconds() * 1000),
            )

        duration = int((datetime.now() - start_time).total_seconds() * 1000)
        if not delivered:
            return ActionResult(
                action_type="slack.notify",
                status="failed",
                error_message=error,
                duration_ms=duration,
            )
        return ActionResult(
            action_type="slack.notify",
            status="success",
            result={
                "message": message,
                "webhook_url": mask_webhook_url(webhook_url),
            },
            duration_ms=duration,
        )

    async def _send(self, webhook_url: str, payload: dict[str, Any]) -> tuple[bool, str | None]:
        """Post a payload to Slack; return whether it was delivered and the error."""
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            # The response body is never read into the result, which the API shows.
            async with session.post(webhook_url, json=payload) as response:
                if not 200 <= response.status < 300:
                    return False, f"Slack returned HTTP {response.status}"
        return True, None

    def validate_params(self, params: dict[str, Any]) -> tuple[bool, str]:
        """Validate Slack action parameters."""
        if "config_id" not in params:
            return False, "Missing required parameter: config_id"

        if "template" not in params:
            return False, "Missing required parameter: template"

        return True, ""

    def _build_slack_payload(
        self,
        message: str,
        channel: str = None,
        username: str = "Kanchi",
        icon_emoji: str = ":robot_face:",
        color: str = "#36a64f",
        include_context: bool = True,
        context: dict[str, Any] = None,
    ) -> dict[str, Any]:
        """Build Slack message payload with rich formatting."""
        payload = {"username": username, "icon_emoji": icon_emoji}

        if channel:
            payload["channel"] = channel

        attachment = {
            "color": color,
            "text": message,
            "footer": "Kanchi Workflow Automation",
            "footer_icon": "https://platform.slack-edge.com/img/default_application_icon.png",
            "ts": int(datetime.now().timestamp()),
        }

        if include_context and context:
            fields = []

            if "task_id" in context:
                fields.append(
                    {"title": "Task ID", "value": f"`{context['task_id']}`", "short": True}
                )

            if "task_name" in context:
                fields.append({"title": "Task Name", "value": context["task_name"], "short": True})

            if "event_type" in context:
                fields.append({"title": "Event", "value": context["event_type"], "short": True})

            if "queue" in context:
                fields.append({"title": "Queue", "value": context["queue"], "short": True})

            if "retry_count" in context and context["retry_count"] > 0:
                fields.append(
                    {"title": "Retries", "value": str(context["retry_count"]), "short": True}
                )

            if "exception" in context and context["exception"]:
                fields.append(
                    {
                        "title": "Error",
                        "value": f"```{context['exception'][:200]}```",
                        "short": False,
                    }
                )

            if fields:
                attachment["fields"] = fields

        payload["attachments"] = [attachment]

        return payload
