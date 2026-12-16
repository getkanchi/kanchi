"""The one place where workflow actions are registered.

Each ``ActionSpec`` names the handler that runs the action and describes its parameters.
The description serves three purposes: ``GET /api/workflows/metadata`` returns it so the
builder renders the parameter form, ``validate_action`` checks a workflow's parameters
when it is saved, and the action executor looks the handler up by type.

To add an action: write a handler in this package and add one ``ActionSpec`` to
``ACTION_SPECS``. An action that sends to a stored destination (a Slack or webhook URL)
also needs that destination type in ``action_config_service.CONFIG_TYPES``.
"""

from __future__ import annotations

import builtins
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from services.actions.base import ActionHandler
from services.actions.retry_action import RetryActionHandler
from services.actions.slack_action import SlackActionHandler

ParamKind = Literal["config", "string", "template", "number", "boolean", "select"]


@dataclass(frozen=True)
class ParamSpec:
    """One parameter of an action, as the builder shows it and the API checks it.

    ``config`` parameters hold the id of a stored destination of ``config_type``.
    """

    name: str
    label: str
    kind: ParamKind
    required: bool = False
    default: Any = None
    help: str | None = None
    placeholder: str | None = None
    options: list[dict[str, str]] | None = None
    config_type: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    integer: bool = False
    advanced: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class ActionSpec:
    """An action type: its handler, how the builder presents it and its parameters.

    ``testable`` actions can be sent once from the builder with a sample event; it is
    false for actions with side effects on tasks.
    """

    type: str
    label: str
    description: str
    category: str
    handler: builtins.type[ActionHandler]
    params: tuple[ParamSpec, ...] = field(default_factory=tuple)
    testable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "label": self.label,
            "description": self.description,
            "category": self.category,
            "testable": self.testable,
            "params": [param.to_dict() for param in self.params],
        }


TEMPLATE_HELP = (
    "Variables such as {{task_name}}, {{task_id}}, {{queue}}, {{exception}}, {{hostname}}, "
    "{{state}} and {{task_url}} are replaced with the event's values."
)

ACTION_SPECS: tuple[ActionSpec, ...] = (
    ActionSpec(
        type="slack.notify",
        label="Slack Notification",
        description="Send a templated message to Slack",
        category="notification",
        handler=SlackActionHandler,
        testable=True,
        params=(
            ParamSpec(
                name="config_id",
                label="Slack webhook",
                kind="config",
                config_type="slack.notify",
                required=True,
                help="A stored Slack incoming-webhook URL.",
            ),
            ParamSpec(
                name="template",
                label="Message",
                kind="template",
                required=True,
                placeholder="Task {{task_name}} failed: {{exception}}",
                help=TEMPLATE_HELP,
            ),
            ParamSpec(
                name="channel",
                label="Channel",
                kind="string",
                placeholder="#alerts",
                help="Only for legacy webhooks; app webhooks always post to their own channel.",
                advanced=True,
            ),
            ParamSpec(
                name="color",
                label="Color",
                kind="select",
                options=[
                    {"value": "", "label": "Default"},
                    {"value": "#36a64f", "label": "Green (success)"},
                    {"value": "#ff0000", "label": "Red (error)"},
                    {"value": "#ffa500", "label": "Orange (warning)"},
                    {"value": "#0000ff", "label": "Blue (info)"},
                ],
                advanced=True,
            ),
            ParamSpec(
                name="include_context",
                label="Add task fields",
                kind="boolean",
                default=True,
                help="Attach task ID, name, queue and error to the message.",
                advanced=True,
            ),
        ),
    ),
    ActionSpec(
        type="task.retry",
        label="Retry Task",
        description="Retry the Celery task with optional delay",
        category="task",
        handler=RetryActionHandler,
        testable=False,
        params=(
            ParamSpec(
                name="delay_seconds",
                label="Delay (seconds)",
                kind="number",
                default=0,
                minimum=0,
                help="Wait time before retrying (0 for immediate).",
            ),
            ParamSpec(
                name="max_retries",
                label="Most retries per task chain",
                kind="number",
                default=10,
                minimum=1,
                maximum=100,
                integer=True,
                help="Stops a task that keeps failing from being retried for ever.",
                advanced=True,
            ),
        ),
    ),
)

_BY_TYPE = {spec.type: spec for spec in ACTION_SPECS}


def get_action_spec(action_type: str) -> ActionSpec | None:
    return _BY_TYPE.get(action_type)


def supported_action_types() -> list[str]:
    return list(_BY_TYPE)


def action_catalog() -> list[dict[str, Any]]:
    return [spec.to_dict() for spec in ACTION_SPECS]


def _check_param(spec: ActionSpec, param: ParamSpec, value: Any, session) -> None:
    label = f"{spec.label}: {param.label}"
    if param.kind in ("string", "template", "config"):
        if not isinstance(value, str):
            raise ValueError(f"{label} must be text")
        if param.kind == "config" and session is not None:
            from services.action_config_service import ActionConfigService

            config = ActionConfigService(session).get_config(value)
            if config is None:
                raise ValueError(f"{label}: action config not found: {value}")
            if config.action_type != param.config_type:
                raise ValueError(
                    f"{label}: config {value} is a {config.action_type} config, "
                    f"not {param.config_type}"
                )
    elif param.kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{label} must be a number")
        if param.integer and not float(value).is_integer():
            raise ValueError(f"{label} must be a whole number")
        if param.minimum is not None and value < param.minimum:
            raise ValueError(f"{label} must be at least {param.minimum:g}")
        if param.maximum is not None and value > param.maximum:
            raise ValueError(f"{label} must be at most {param.maximum:g}")
    elif param.kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{label} must be true or false")
    elif param.kind == "select":
        allowed = {option["value"] for option in param.options or []}
        if value not in allowed:
            raise ValueError(f"{label} must be one of {sorted(allowed)}")


def validate_action(action_type: str, params: dict[str, Any] | None, session=None) -> None:
    """Raise ValueError with a message for the user if the action cannot run as configured.

    Checks the declared parameters (required, type, range, that a referenced config exists
    and has the right type), then the handler's own ``validate_params``.
    """
    spec = get_action_spec(action_type)
    if spec is None:
        raise ValueError(f"Unsupported action type: {action_type}")
    params = params or {}
    if not isinstance(params, dict):
        raise ValueError(f"{spec.label}: params must be an object")

    for param in spec.params:
        value = params.get(param.name)
        missing = value is None or (isinstance(value, str) and not value.strip())
        if missing:
            if param.required:
                raise ValueError(f"{spec.label}: {param.label} is required")
            continue
        _check_param(spec, param, value, session)

    handler = spec.handler(session=session, db_manager=None)
    is_valid, error = handler.validate_params(params)
    if not is_valid:
        raise ValueError(f"{spec.label}: {error}")
