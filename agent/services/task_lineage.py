"""Which task was sent again as which: one interface over the three places that record it.

Today a re-send is stored in one of two shapes:

- a **retry** (sent by a workflow's ``task.retry`` action): a ``retry_relationships`` row for
  the new task, the original's row there with the new id appended to ``retry_chain``, and
  ``retried_by``/``has_retries``/``retry_count`` on the original's ``task_events`` and
  ``task_latest`` rows;
- a **rerun** (sent by a person through a task action): a ``task_rerun_relationships`` row
  that names the task action.

Callers read and write lineage only through :class:`TaskLineage`, so the storage can be
merged into one table later without touching them. This class never commits; the caller
owns the transaction.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from sqlalchemy.orm import Session

from database import RetryRelationshipDB, TaskEventDB, TaskLatestDB, TaskRerunRelationshipDB


class LineageKind(str, Enum):
    RETRY = "retry"  # sent again by an automation
    RERUN = "rerun"  # sent again by a person, as part of a task action


@dataclass(frozen=True)
class LineageLink:
    original_task_id: str
    new_task_id: str
    kind: LineageKind
    action_id: str | None = None
    created_by: str | None = None


class TaskLineage:
    """Read and write retry and rerun relationships."""

    # Longest chain walked when following originals; guards against cycles in old data.
    MAX_DEPTH = 100

    def __init__(self, session: Session):
        self.session = session

    def record(self, link: LineageLink) -> None:
        """Store that ``link.new_task_id`` was sent as a new attempt of the original."""
        if link.kind == LineageKind.RERUN:
            self.session.add(
                TaskRerunRelationshipDB(
                    original_task_id=link.original_task_id,
                    rerun_task_id=link.new_task_id,
                    action_id=link.action_id,
                    created_by=link.created_by,
                )
            )
        else:
            self._record_retry(link.original_task_id, link.new_task_id)
        self.session.flush()

    def original_of(self, task_id: str) -> LineageLink | None:
        """The task that ``task_id`` was sent as a new attempt of, if any."""
        rerun = (
            self.session.query(TaskRerunRelationshipDB)
            .filter(TaskRerunRelationshipDB.rerun_task_id == task_id)
            .order_by(TaskRerunRelationshipDB.created_at.desc())
            .first()
        )
        if rerun is not None:
            return LineageLink(
                original_task_id=rerun.original_task_id,
                new_task_id=task_id,
                kind=LineageKind.RERUN,
                action_id=rerun.action_id,
                created_by=rerun.created_by,
            )
        retry = (
            self.session.query(RetryRelationshipDB)
            .filter(
                RetryRelationshipDB.task_id == task_id,
                RetryRelationshipDB.original_id != task_id,
            )
            .first()
        )
        if retry is not None:
            return LineageLink(
                original_task_id=retry.original_id, new_task_id=task_id, kind=LineageKind.RETRY
            )
        return None

    def resent_task_ids(self, task_ids: Iterable[str]) -> set[str]:
        """The tasks among ``task_ids`` that were already retried or rerun."""
        ids = list(dict.fromkeys(task_ids))
        if not ids:
            return set()
        reruns: Any = (
            self.session.query(TaskRerunRelationshipDB.original_task_id)
            .filter(TaskRerunRelationshipDB.original_task_id.in_(ids))
            .distinct()
        )
        retries: Any = (
            self.session.query(RetryRelationshipDB.original_id)
            .filter(
                RetryRelationshipDB.original_id.in_(ids),
                RetryRelationshipDB.task_id != RetryRelationshipDB.original_id,
            )
            .distinct()
        )
        resent: set[str] = {row[0] for row in reruns}
        resent.update(row[0] for row in retries)
        # A task's own row lists its retries in retry_chain (rows from before child rows
        # were written always, and the test fixtures, have only this).
        resent.update(
            rel.task_id
            for rel in self.session.query(RetryRelationshipDB).filter(
                RetryRelationshipDB.task_id.in_(ids)
            )
            if rel.retry_chain
        )
        return resent

    def retry_depth(self, task_id: str) -> int:
        """How many automatic retries lead to ``task_id`` (0 for a task never retried)."""
        depth = 0
        current = task_id
        visited: set[str] = set()
        while current and current not in visited and depth < self.MAX_DEPTH:
            visited.add(current)
            rel = (
                self.session.query(RetryRelationshipDB)
                .filter(RetryRelationshipDB.task_id == current)
                .first()
            )
            if rel is None or rel.task_id == rel.original_id:
                break
            depth += 1
            current = str(rel.original_id)
        return depth

    def _record_retry(self, original_task_id: str, new_task_id: str) -> None:
        self.session.add(
            RetryRelationshipDB(
                task_id=new_task_id,
                original_id=original_task_id,
                retry_chain=[],
                total_retries=0,
            )
        )

        parent_rel: Any = (
            self.session.query(RetryRelationshipDB).filter_by(task_id=original_task_id).first()
        )
        if parent_rel:
            # Assign a new list: retry_chain is a plain JSON column, so SQLAlchemy does not
            # see an in-place append and the UPDATE would never be written.
            parent_rel.retry_chain = [*(parent_rel.retry_chain or []), new_task_id]
            parent_rel.total_retries = (parent_rel.total_retries or 0) + 1
        else:
            self.session.add(
                RetryRelationshipDB(
                    task_id=original_task_id,
                    original_id=original_task_id,
                    retry_chain=[new_task_id],
                    total_retries=1,
                )
            )

        # The task list and the failed-tasks view read these columns.
        rows: list[Any] = list(self.session.query(TaskEventDB).filter_by(task_id=original_task_id))
        latest = (
            self.session.query(TaskLatestDB)
            .filter(TaskLatestDB.task_id == original_task_id)
            .one_or_none()
        )
        if latest is not None:
            rows.append(latest)
        for row in rows:
            retried_by = json.loads(row.retried_by) if row.retried_by else []
            retried_by.append(new_task_id)
            row.retried_by = json.dumps(retried_by)
            row.has_retries = True
            row.retry_count = len(retried_by)
