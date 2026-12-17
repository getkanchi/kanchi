"""API routes for workflow management."""

import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.task_routes import cap_limit
from config import Config
from models import (
    WorkflowCreateRequest,
    WorkflowDefinition,
    WorkflowExecutionRecord,
    WorkflowListItem,
    WorkflowUpdateRequest,
)
from security.dependencies import get_auth_dependency
from services.action_executor import ActionExecutor
from services.actions.registry import get_action_spec, validate_action
from services.workflow_catalog import CONDITION_FIELDS, TRIGGER_METADATA
from services.workflow_conditions import NUMBER_OPERATORS, STRING_OPERATORS, evaluate_conditions
from services.workflow_context import EVENT_STATE, exception_type, task_url
from services.workflow_service import WorkflowService

# What a sample event looks like when an action is sent from the builder's test button.
SAMPLE_TASK_ID = "00000000-0000-4000-8000-000000000000"


class ActionTestRequest(BaseModel):
    """Send one action once, with a sample event, without saving anything."""

    type: str
    params: dict[str, Any] = Field(default_factory=dict)
    trigger_type: str = "task.failed"
    context: dict[str, Any] | None = Field(
        default=None, description="Event fields to use instead of the sample ones"
    )


def sample_context(trigger_type: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """An event context like the engine builds, filled with sample values."""
    event_type = trigger_type.replace(".", "-")
    if trigger_type == "worker.heartbeat":
        event_type = "worker-heartbeat-missed"
    context: dict[str, Any] = {
        "trigger_type": trigger_type,
        "event_type": event_type,
        "timestamp": datetime.now(UTC).isoformat(),
        "state": EVENT_STATE.get(event_type),
        "hostname": "celery@worker-1",
        "worker_name": "celery@worker-1",
    }
    if trigger_type.startswith("task."):
        exception = "ValueError('Sample failure sent from the Kanchi workflow builder')"
        context.update(
            {
                "task_id": SAMPLE_TASK_ID,
                "task_name": "tasks.sample",
                "root_id": SAMPLE_TASK_ID,
                "parent_id": None,
                "queue": "default",
                "routing_key": "default",
                "retries": 0,
                "retry_count": 0,
                "runtime": 1.5 if trigger_type == "task.succeeded" else None,
                "exception": exception if trigger_type in ("task.failed", "task.retried") else None,
                "traceback": None,
                "args": [],
                "kwargs": {},
                "result": None,
                "task_url": task_url(SAMPLE_TASK_ID),
            }
        )
        context["exception_type"] = exception_type(context["exception"])
    overrides = overrides or {}
    context.update(overrides)
    # Fields derived from others follow the values the caller gave, unless given too.
    if "task_id" in overrides:
        if "root_id" not in overrides:
            context["root_id"] = overrides["task_id"]
        if "task_url" not in overrides:
            context["task_url"] = task_url(overrides["task_id"])
    if "exception" in overrides and "exception_type" not in overrides:
        context["exception_type"] = exception_type(overrides["exception"])
    if "hostname" in overrides and "worker_name" not in overrides:
        context["worker_name"] = overrides["hostname"]
    return context


def create_router(app_state) -> APIRouter:
    """Create workflow router with dependency injection."""
    router = APIRouter(prefix="/api/workflows", tags=["workflows"])

    config = app_state.config or Config.from_env()
    require_user_dep = get_auth_dependency(app_state, require=True)

    if config.auth_enabled:
        router.dependencies.append(Depends(require_user_dep))

    def refresh_engine_triggers() -> None:
        """Tell the running engine which triggers have enabled workflows now."""
        if app_state.workflow_engine:
            app_state.workflow_engine.refresh_triggers()

    def get_db() -> Session:
        """FastAPI dependency for database sessions."""
        if not app_state.db_manager:
            raise HTTPException(status_code=500, detail="Database not initialized")
        with app_state.db_manager.get_session() as session:
            yield session

    @router.get("/metadata")
    async def get_workflow_metadata():
        """Supported triggers, actions (with their parameters) and condition fields.

        Each condition field lists the triggers that provide it and its type; the operators
        that apply to each type are in ``operators``.
        """
        return {
            "triggers": TRIGGER_METADATA,
            "actions": ActionExecutor.get_action_catalog(),
            "condition_fields": CONDITION_FIELDS,
            "operators": {
                "string": [op.value for op in STRING_OPERATORS],
                "number": [op.value for op in NUMBER_OPERATORS],
            },
        }

    @router.post("/actions/test")
    def test_action(request: ActionTestRequest, session: Session = Depends(get_db)):
        """Send a notification action once with a sample event, to check its destination.

        Nothing is saved and no guard applies. Only notification actions can be tested.
        """
        spec = get_action_spec(request.type)
        if spec is None:
            raise HTTPException(status_code=400, detail=f"Unsupported action type: {request.type}")
        if not spec.testable:
            raise HTTPException(status_code=400, detail=f"{spec.label} cannot be sent as a test")
        try:
            validate_action(request.type, request.params, session)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        context = sample_context(request.trigger_type, request.context)
        context.setdefault("workflow_name", "Test from the workflow builder")
        executor = ActionExecutor(session=session, db_manager=app_state.db_manager)
        return asyncio.run(
            executor.execute(request.type, context, request.params, test_delivery=True)
        )

    # ==================== Workflow CRUD ====================

    @router.post("", response_model=WorkflowDefinition, status_code=201)
    def create_workflow(workflow_data: WorkflowCreateRequest, session: Session = Depends(get_db)):
        """Create a new workflow."""
        workflow_service = WorkflowService(session)
        try:
            workflow = workflow_service.create_workflow(workflow_data)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        refresh_engine_triggers()
        return workflow

    @router.get("", response_model=list[WorkflowListItem])
    def list_workflows(
        enabled_only: bool = False,
        trigger_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
        session: Session = Depends(get_db),
    ):
        """List all workflows with optional filtering."""
        workflow_service = WorkflowService(session)
        workflows = workflow_service.list_workflows(
            enabled_only=enabled_only,
            trigger_type=trigger_type,
            limit=cap_limit(limit),
            offset=offset,
        )
        runs = workflow_service.recent_runs([w.id for w in workflows if w.id])
        return [
            WorkflowListItem(**w.model_dump(), recent_runs=runs.get(w.id or "", []))
            for w in workflows
        ]

    @router.get("/{workflow_id}", response_model=WorkflowDefinition)
    def get_workflow(workflow_id: str, session: Session = Depends(get_db)):
        """Get a specific workflow by ID."""
        workflow_service = WorkflowService(session)
        workflow = workflow_service.get_workflow(workflow_id)

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        return workflow

    @router.put("/{workflow_id}", response_model=WorkflowDefinition)
    def update_workflow(
        workflow_id: str, updates: WorkflowUpdateRequest, session: Session = Depends(get_db)
    ):
        """Update an existing workflow."""
        workflow_service = WorkflowService(session)
        try:
            workflow = workflow_service.update_workflow(workflow_id, updates)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        refresh_engine_triggers()
        return workflow

    @router.delete("/{workflow_id}", status_code=204)
    def delete_workflow(workflow_id: str, session: Session = Depends(get_db)):
        """Delete a workflow."""
        workflow_service = WorkflowService(session)
        success = workflow_service.delete_workflow(workflow_id)

        if not success:
            raise HTTPException(status_code=404, detail="Workflow not found")

        refresh_engine_triggers()

    # ==================== Workflow Executions ====================

    @router.get("/{workflow_id}/executions", response_model=list[WorkflowExecutionRecord])
    def get_workflow_executions(
        workflow_id: str, limit: int = 100, offset: int = 0, session: Session = Depends(get_db)
    ):
        """Get execution history for a workflow."""
        workflow_service = WorkflowService(session)

        # Verify workflow exists
        workflow = workflow_service.get_workflow(workflow_id)
        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        executions = workflow_service.get_workflow_executions(
            workflow_id=workflow_id, limit=cap_limit(limit), offset=offset
        )

        return executions

    @router.get("/executions/recent", response_model=list[WorkflowExecutionRecord])
    def get_recent_executions(
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
        session: Session = Depends(get_db),
    ):
        """Get recent workflow executions across all workflows."""
        workflow_service = WorkflowService(session)
        executions = workflow_service.get_workflow_executions(
            status=status, limit=cap_limit(limit), offset=offset
        )
        return executions

    # ==================== Workflow Testing ====================

    @router.post("/{workflow_id}/test")
    def test_workflow(
        workflow_id: str,
        test_context: dict[str, Any] = Body(...),
        run_actions: bool = False,
        session: Session = Depends(get_db),
    ):
        """Evaluate the workflow's conditions against a sample event.

        The body is the event context, e.g. ``{"task_name": "tasks.pay", "exception":
        "TimeoutError()"}``; fields left out are filled with sample values for the
        workflow's trigger. With ``run_actions=true`` the actions also run once when the
        conditions match. Test runs skip the guards and are not stored as executions.
        """
        workflow_service = WorkflowService(session)
        workflow = workflow_service.get_workflow(workflow_id)

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        context = sample_context(workflow.trigger.type, test_context)
        conditions_met = evaluate_conditions(workflow.conditions, context)
        response: dict[str, Any] = {
            "workflow_id": workflow_id,
            "workflow_name": workflow.name,
            "test_context": test_context,
            "conditions_met": conditions_met,
            "would_execute": conditions_met,
            "actions": [action.type for action in workflow.actions],
        }
        if run_actions and conditions_met:
            context.update({"workflow_id": workflow.id, "workflow_name": workflow.name})
            executor = ActionExecutor(
                session=session,
                db_manager=app_state.db_manager,
                monitor_instance=app_state.monitor_instance,
            )

            async def run_all():
                results = []
                for action in workflow.actions:
                    spec = get_action_spec(action.type)
                    if spec is not None and not spec.testable:
                        results.append(
                            {
                                "action_type": action.type,
                                "status": "skipped",
                                "error_message": f"{spec.label} does not run in a test",
                                "duration_ms": 0,
                            }
                        )
                        continue
                    result = await executor.execute(
                        action.type, context, action.params, test_delivery=True
                    )
                    results.append(result.model_dump())
                return results

            response["action_results"] = asyncio.run(run_all())
        return response

    return router
