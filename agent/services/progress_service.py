import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import bindparam, select, update
from sqlalchemy.orm import Session

from database import (
    TaskProgressDB,
    TaskProgressLatestDB,
    TaskStepsDB,
    insert_ignoring_duplicates,
)
from models import StepDefinition, TaskProgressEvent, TaskStepsEvent
from utils.payload_sanitizer import sanitize_payload

logger = logging.getLogger(__name__)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _by_task_id(table, parameters: dict):
    """An UPDATE of the ``v_``-prefixed columns in ``parameters``, keyed by task_id."""
    columns = [key[2:] for key in parameters if key != "v_task_id"]
    return (
        update(table)
        .where(table.c.task_id == bindparam("v_task_id"))
        .values({column: bindparam(f"v_{column}") for column in columns})
    )


class ProgressService:
    """Service for persisting and retrieving task progress and steps."""

    def __init__(self, session: Session):
        self.session = session

    def save_progress_event(self, progress_event: TaskProgressEvent) -> None:
        """Store one progress update. The caller commits."""
        self.save_progress_events([progress_event])

    def save_progress_events(self, progress_events: list[TaskProgressEvent]) -> None:
        """Store progress updates in arrival order and advance each task's latest. No commit.

        The latest progress of a task only moves forward in time: an update whose
        timestamp is not after the stored one is kept in the history but does not
        replace it (the first of equal timestamps wins).
        """
        if not progress_events:
            return
        rows: list[dict[str, Any]] = []
        newest: dict[str, dict[str, Any]] = {}
        for progress_event in progress_events:
            meta, _ = sanitize_payload(progress_event.meta or {})
            row: dict[str, Any] = {
                "task_id": progress_event.task_id,
                "task_name": progress_event.task_name,
                "progress": progress_event.progress,
                "step_key": progress_event.step_key,
                "message": progress_event.message,
                "meta": meta if isinstance(meta, dict) else {},
                "timestamp": _ensure_utc(progress_event.timestamp),
            }
            rows.append(row)
            best = newest.get(row["task_id"])
            if best is None or row["timestamp"] > best["timestamp"]:
                newest[row["task_id"]] = row
        self.session.execute(TaskProgressDB.__table__.insert(), rows)

        table = TaskProgressLatestDB.__table__
        stored = {
            row.task_id: _ensure_utc(row.updated_at)
            for row in self.session.execute(
                select(table.c.task_id, table.c.updated_at).where(table.c.task_id.in_(newest))
            )
        }
        inserts, updates = [], []
        for task_id, row in newest.items():
            latest = {
                "task_id": task_id,
                "task_name": row["task_name"],
                "progress": row["progress"],
                "step_key": row["step_key"],
                "message": row["message"],
                "meta": row["meta"],
                "updated_at": row["timestamp"] or datetime.now(UTC),
            }
            if task_id not in stored:
                inserts.append(latest)
            elif stored[task_id] is None or (
                row["timestamp"] and row["timestamp"] > stored[task_id]
            ):
                updates.append({f"v_{key}": value for key, value in latest.items()})
        if inserts:
            # See IngestService._write_latest: a row the lookup missed must not fail the batch.
            dialect_name = self.session.get_bind().dialect.name
            self.session.execute(
                insert_ignoring_duplicates(table, dialect_name, ["task_id"]), inserts
            )
        if updates:
            self.session.execute(_by_task_id(table, updates[0]), updates)

    def save_steps_event(self, steps_event: TaskStepsEvent) -> None:
        """Store one task's step definitions. The caller commits."""
        self.save_steps_events([steps_event])

    def save_steps_events(self, steps_events: list[TaskStepsEvent]) -> None:
        """Store step definitions; the last definition of a task wins. No commit."""
        if not steps_events:
            return
        last: dict[str, dict] = {}
        for steps_event in steps_events:
            steps_data = [step.model_dump() for step in steps_event.steps]
            meta_steps, _ = sanitize_payload(steps_data)
            last[steps_event.task_id] = {
                "task_id": steps_event.task_id,
                "task_name": steps_event.task_name,
                "steps": meta_steps if isinstance(meta_steps, list) else [],
                "defined_at": _ensure_utc(steps_event.timestamp),
            }
        table = TaskStepsDB.__table__
        stored = set(
            self.session.execute(select(table.c.task_id).where(table.c.task_id.in_(last))).scalars()
        )
        inserts = [row for task_id, row in last.items() if task_id not in stored]
        updates = [
            {f"v_{key}": value for key, value in row.items()}
            for task_id, row in last.items()
            if task_id in stored
        ]
        if inserts:
            # See IngestService._write_latest: a row the lookup missed must not fail the batch.
            dialect_name = self.session.get_bind().dialect.name
            self.session.execute(
                insert_ignoring_duplicates(table, dialect_name, ["task_id"]), inserts
            )
        if updates:
            self.session.execute(_by_task_id(table, updates[0]), updates)

    def get_latest_progress(self, task_id: str) -> TaskProgressEvent | None:
        latest = self.session.query(TaskProgressLatestDB).filter_by(task_id=task_id).one_or_none()
        if not latest:
            return None
        return TaskProgressEvent(
            task_id=latest.task_id,
            task_name=latest.task_name,
            progress=latest.progress,
            step_key=latest.step_key,
            message=latest.message,
            meta=latest.meta or {},
            timestamp=_ensure_utc(latest.updated_at) or datetime.now(UTC),
        )

    def get_progress_history(self, task_id: str, limit: int = 100) -> list[TaskProgressEvent]:
        events = (
            self.session.query(TaskProgressDB)
            .filter_by(task_id=task_id)
            .order_by(TaskProgressDB.timestamp.desc())
            .limit(limit)
            .all()
        )
        return [
            TaskProgressEvent(
                task_id=e.task_id,
                task_name=e.task_name,
                progress=e.progress,
                step_key=e.step_key,
                message=e.message,
                meta=e.meta or {},
                timestamp=_ensure_utc(e.timestamp) or datetime.now(UTC),
            )
            for e in events
        ]

    def get_steps(self, task_id: str) -> list[StepDefinition]:
        record = self.session.query(TaskStepsDB).filter_by(task_id=task_id).one_or_none()
        if not record:
            return []

        try:
            steps_raw = record.steps or []
            # Ensure proper dict/list structure
            if isinstance(steps_raw, str):
                steps_raw = json.loads(steps_raw)
            steps: list[StepDefinition] = []
            for step in steps_raw:
                if not isinstance(step, dict):
                    continue
                key = step.get("key")
                label = step.get("label")
                if not key or not label:
                    continue
                steps.append(
                    StepDefinition(
                        key=key,
                        label=label,
                        description=step.get("description"),
                        total=step.get("total"),
                        order=step.get("order"),
                    )
                )
            return steps
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to parse steps for task %s: %s", task_id, exc)
            return []
