"""Send a task again: the one path every retry and rerun takes.

Rules (the same for a person's rerun, a workflow retry and the deprecated retry route):

Queue
    Celery reports where a task was published only in ``task-sent`` events (``queue``,
    ``exchange``, ``routing_key``), which producers emit only with
    ``task_send_sent_event = True``. ``task-received`` and every later event, and worker
    heartbeats, carry no queue. So, in order:

    1. ``task_sent_event``: a stored event of the task names its queue (or, without one, a
       real routing key): send there.
    2. ``kanchi_rerun_record``: Kanchi sent this task itself and recorded the queue.
    3. ``original_task``: the task is a retry or rerun of another task whose queue is
       known by rule 1 or 2: send where that one went.
    4. ``unknown``: send without a queue, so Celery's default routing decides (the
       ``celery`` queue unless configured). The preflight says so; Kanchi never guesses a
       queue name. ``routing_key == "default"`` is Kanchi's placeholder for "not reported"
       and never counts as known.

Identity
    The new task gets a new id, the original's ``root_id`` (or the original's id when it had
    none) so it stays in the same tree, and the original's ``parent_id``: it takes the
    original's place; Kanchi is not a task, so it is never anyone's parent.

Headers
    ``kanchi_rerun_of`` (original task id), ``kanchi_rerun_kind`` (``rerun`` or ``retry``)
    and, for a task action, ``kanchi_action_id``. Workers can read them in ``task.request``.

Lineage
    Recorded only after the broker accepted the message: a ``rerun`` link (with the task
    action) for a person's rerun, a ``retry`` link for a workflow retry. See
    :mod:`services.task_lineage`.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import case
from sqlalchemy.orm import Session

from database import TaskActionItemDB, TaskEventDB, TaskLatestDB
from models import RerunQueueSource as QueueSource
from services.task_lineage import LineageKind, LineageLink, TaskLineage
from services.utils import EnvironmentFilter
from utils.task_payload import DecodedPayload, decode_args, decode_kwargs, to_call_values

logger = logging.getLogger(__name__)

# What Kanchi stores as routing_key when Celery did not report one.
UNREPORTED_ROUTING_KEY = "default"

HEADER_RERUN_OF = "kanchi_rerun_of"
HEADER_RERUN_KIND = "kanchi_rerun_kind"
HEADER_ACTION_ID = "kanchi_action_id"


UNKNOWN_QUEUE_NOTE = (
    "Kanchi has not seen which queue this task was sent to: Celery reports the queue only "
    "in task-sent events, which producers send when task_send_sent_event is on. The rerun "
    "is sent without a queue, so Celery's default routing decides (the 'celery' queue "
    "unless configured)."
)


@dataclass(frozen=True)
class Routing:
    """Where a re-sent task goes. ``queue`` None and ``exchange`` None: Celery's default."""

    source: QueueSource
    queue: str | None = None
    exchange: str | None = None
    routing_key: str | None = None
    note: str | None = None

    @property
    def known(self) -> bool:
        return self.source != QueueSource.UNKNOWN

    def send_options(self) -> dict[str, str]:
        if self.queue:
            return {"queue": self.queue}
        if self.routing_key:
            # Published to an exchange without a named queue: repeat exactly that.
            return {"exchange": self.exchange or "", "routing_key": self.routing_key}
        return {}

    def as_inherited(self, original_task_id: str) -> Routing:
        return Routing(
            source=QueueSource.ORIGINAL_TASK,
            queue=self.queue,
            exchange=self.exchange,
            routing_key=self.routing_key,
            note=f"Queue taken from task {original_task_id}, which this task re-sent.",
        )


UNKNOWN_ROUTING = Routing(source=QueueSource.UNKNOWN, note=UNKNOWN_QUEUE_NOTE)


@dataclass(frozen=True)
class CallInputs:
    """What a task was called with, decoded by :mod:`utils.task_payload`."""

    args: DecodedPayload
    kwargs: DecodedPayload

    @property
    def reconstructable(self) -> bool:
        return self.args.reconstructable and self.kwargs.reconstructable


@dataclass(frozen=True)
class RerunSource:
    """Everything Kanchi knows about a task that it needs to send it again."""

    task_id: str
    task_name: str | None
    root_id: str | None
    parent_id: str | None
    routing: Routing
    inputs: CallInputs
    row: Any = field(repr=False, compare=False)  # the TaskLatestDB or TaskEventDB row read


class RerunSourceReader:
    """Read a :class:`RerunSource` from stored events."""

    MAX_LINEAGE_DEPTH = 10

    def __init__(self, session: Session, active_env=None):
        self.session = session
        self.active_env = active_env
        self.lineage = TaskLineage(session)

    def read(self, task_id: str) -> RerunSource | None:
        row = self.latest_row(task_id)
        if row is None:
            return None
        return RerunSource(
            task_id=task_id,
            task_name=row.task_name,
            root_id=row.root_id,
            parent_id=row.parent_id,
            routing=self.routing(task_id),
            inputs=self.observed_inputs(row),
            row=row,
        )

    def latest_row(self, task_id: str):
        latest_query = self.session.query(TaskLatestDB).filter(TaskLatestDB.task_id == task_id)
        latest_query = EnvironmentFilter.apply(latest_query, self.active_env, model=TaskLatestDB)
        latest = latest_query.one_or_none()
        if latest is not None:
            return latest
        event_query = self.session.query(TaskEventDB).filter(TaskEventDB.task_id == task_id)
        event_query = EnvironmentFilter.apply(event_query, self.active_env)
        return event_query.order_by(TaskEventDB.timestamp.desc(), TaskEventDB.id.desc()).first()

    def observed_inputs(self, row) -> CallInputs:
        """The arguments from ``row``; a side that is empty there comes from earlier events.

        Terminal events often carry no args (and only metadata kwargs), so each side is
        taken from the first event that has it, ``task-received`` first.
        """
        args = decode_args(row.args)
        kwargs = decode_kwargs(row.kwargs)
        if args.status != "empty" and kwargs.status != "empty":
            return CallInputs(args, kwargs)

        events = (
            self.session.query(TaskEventDB)
            .filter(TaskEventDB.task_id == row.task_id)
            .order_by(
                case((TaskEventDB.event_type == "task-received", 0), else_=1),
                TaskEventDB.timestamp.asc(),
                TaskEventDB.id.asc(),
            )
            .all()
        )
        for event in events:
            if args.status == "empty":
                candidate = decode_args(event.args)
                if candidate.status != "empty":
                    args = candidate
            if kwargs.status == "empty":
                candidate = decode_kwargs(event.kwargs)
                if candidate.status != "empty":
                    kwargs = candidate
            if args.status != "empty" and kwargs.status != "empty":
                break
        return CallInputs(args, kwargs)

    def routing(self, task_id: str, _depth: int = 0) -> Routing:
        routing = self._reported_routing(task_id) or self._kanchi_routing(task_id)
        if routing is not None:
            return routing
        if _depth < self.MAX_LINEAGE_DEPTH:
            link = self.lineage.original_of(task_id)
            if link is not None and link.original_task_id != task_id:
                inherited = self.routing(link.original_task_id, _depth + 1)
                if inherited.known:
                    return inherited.as_inherited(link.original_task_id)
        return UNKNOWN_ROUTING

    def _reported_routing(self, task_id: str) -> Routing | None:
        rows: list[Any] = (
            self.session.query(TaskEventDB.queue, TaskEventDB.exchange, TaskEventDB.routing_key)
            .filter(TaskEventDB.task_id == task_id)
            .order_by(
                case((TaskEventDB.event_type == "task-sent", 0), else_=1),
                TaskEventDB.timestamp.asc(),
                TaskEventDB.id.asc(),
            )
            .all()
        )
        for queue, exchange, routing_key in rows:
            if queue:
                return Routing(
                    source=QueueSource.TASK_SENT_EVENT,
                    queue=queue,
                    exchange=exchange,
                    routing_key=_reported_key(routing_key),
                )
        for _queue, exchange, routing_key in rows:
            if _reported_key(routing_key):
                return Routing(
                    source=QueueSource.TASK_SENT_EVENT,
                    exchange=exchange or "",
                    routing_key=routing_key,
                )
        return None

    def _kanchi_routing(self, task_id: str) -> Routing | None:
        queue = (
            self.session.query(TaskActionItemDB.target_queue)
            .filter(
                TaskActionItemDB.rerun_task_id == task_id,
                TaskActionItemDB.target_queue.isnot(None),
            )
            .order_by(TaskActionItemDB.created_at.desc())
            .limit(1)
            .scalar()
        )
        if queue:
            return Routing(source=QueueSource.KANCHI_RERUN_RECORD, queue=queue)
        return None


def _reported_key(routing_key: str | None) -> str | None:
    if not routing_key or routing_key == UNREPORTED_ROUTING_KEY:
        return None
    return routing_key


@dataclass(frozen=True)
class DispatchResult:
    task_id: str
    task_name: str
    routing: Routing
    root_id: str
    parent_id: str | None
    headers: dict[str, str]


class DispatcherUnavailable(RuntimeError):
    """Kanchi has no broker producer, so it cannot send tasks."""


class TaskDispatcher:
    """Owns the Celery producer and sends tasks again by the rules in this module."""

    def __init__(
        self,
        producer: Any = None,
        *,
        producer_factory: Callable[[], Any] | None = None,
    ):
        self._producer = producer
        self._producer_factory = producer_factory
        self._lock = threading.Lock()

    @classmethod
    def from_broker_url(cls, broker_url: str) -> TaskDispatcher:
        """A dispatcher with its own Celery app, created on first use."""

        def build():
            from celery import Celery

            app = Celery("kanchi-dispatch", broker=broker_url, set_as_current=False)
            app.conf.update(
                task_serializer="json",
                accept_content=["json"],
                # Kanchi then sees its own reruns' task-sent events, queue included.
                task_send_sent_event=True,
            )
            return app

        return cls(producer_factory=build)

    @property
    def available(self) -> bool:
        return self._producer is not None or self._producer_factory is not None

    @property
    def producer(self) -> Any:
        if self._producer is None:
            if self._producer_factory is None:
                raise DispatcherUnavailable("No broker producer is configured.")
            with self._lock:
                if self._producer is None:
                    self._producer = self._producer_factory()
        return self._producer

    def send(
        self,
        session: Session,
        source: RerunSource,
        *,
        args: list[Any],
        kwargs: dict[str, Any],
        kind: LineageKind,
        action_id: str | None = None,
        created_by: str | None = None,
        countdown: float | None = None,
        task_id: str | None = None,
    ) -> DispatchResult:
        """Publish ``source`` again with ``args``/``kwargs`` and record the lineage.

        ``args`` and ``kwargs`` are JSON values as decoded or reviewed; typed values become
        Python objects again. Raises :class:`utils.task_payload.PayloadError` when a value
        still needs replacing (nothing is sent), and whatever the producer raises when the
        broker refuses the message (nothing is recorded).
        """
        if not source.task_name:
            raise ValueError(f"Task {source.task_id} has no name to send.")
        call_args = to_call_values(args, "$.args")
        call_kwargs = to_call_values(kwargs, "$.kwargs")

        new_task_id = task_id or str(uuid.uuid4())
        root_id = source.root_id or source.task_id
        headers = {HEADER_RERUN_OF: source.task_id, HEADER_RERUN_KIND: kind.value}
        if action_id:
            headers[HEADER_ACTION_ID] = action_id
        options: dict[str, Any] = dict(source.routing.send_options())
        if countdown:
            options["countdown"] = countdown

        self.producer.send_task(
            source.task_name,
            args=call_args,
            kwargs=call_kwargs,
            task_id=new_task_id,
            root_id=root_id,
            parent_id=source.parent_id,
            headers=headers,
            **options,
        )
        TaskLineage(session).record(
            LineageLink(
                original_task_id=source.task_id,
                new_task_id=new_task_id,
                kind=kind,
                action_id=action_id,
                created_by=created_by,
            )
        )
        return DispatchResult(
            task_id=new_task_id,
            task_name=source.task_name,
            routing=source.routing,
            root_id=root_id,
            parent_id=source.parent_id,
            headers=headers,
        )


_current: TaskDispatcher | None = None


def configure_task_dispatcher(dispatcher: TaskDispatcher | None) -> TaskDispatcher | None:
    """Set the process's dispatcher (done at start-up); returns the previous one."""
    global _current
    previous, _current = _current, dispatcher
    return previous


def get_task_dispatcher() -> TaskDispatcher | None:
    return _current
