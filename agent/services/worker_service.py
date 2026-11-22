"""Service layer for worker-related operations."""

import logging
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from constants import WORKER_STATUS_MAP
from database import WorkerEventDB
from models import WorkerEvent

logger = logging.getLogger(__name__)


class WorkerService:
    """Service for managing worker events and information."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def save_worker_event(self, worker_event: WorkerEvent) -> None:
        """Store a worker's online or offline transition. The caller commits."""
        self.save_worker_events([worker_event])

    def save_worker_events(self, worker_events: list[WorkerEvent]) -> None:
        """Store worker transitions in order. No commit."""
        if not worker_events:
            return
        self.session.execute(
            WorkerEventDB.__table__.insert(),
            [
                {
                    "hostname": worker_event.hostname,
                    "event_type": worker_event.event_type,
                    "timestamp": worker_event.timestamp,
                    "status": WORKER_STATUS_MAP.get(worker_event.event_type, "unknown"),
                    "active_tasks": worker_event.active,
                    "processed": worker_event.processed,
                }
                for worker_event in worker_events
            ],
        )

    def get_recent_worker_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """
        Get recent worker events.

        Args:
            limit: Maximum number of events to return

        Returns:
            List of worker event dictionaries
        """
        events_db = (
            self.session.query(WorkerEventDB)
            .order_by(desc(WorkerEventDB.timestamp))
            .limit(limit)
            .all()
        )
        return [event.to_dict() for event in events_db]
