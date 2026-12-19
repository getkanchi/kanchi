"""Fan-out of task, worker, progress and task-action events to WebSocket clients.

docs/websocket-protocol.md is the specification of what clients receive. How it is delivered:

- Callers on any thread (the Celery monitor thread, the health monitor, request threads) call
  queue_broadcast() and its siblings. The event is serialised on the calling thread and put in
  a bounded inbox; one callback per burst is scheduled on the event loop to drain it. If the
  inbox is full (the event loop is not keeping up at all), its contents are dropped and every
  client is told to resynchronise.
- Draining fans each event out to every client's own bounded queue. That never waits for a
  client: it filters (version 1 mode and filters, version 2 environment) and appends.
- Each client has its own sender task. Version 1 clients get one frame per message, as before.
  Version 2 clients get {"type": "batch", "messages": [...]} frames, at most one per batch
  interval, and a heartbeat when nothing was sent for a while.
- A send that takes longer than the send timeout closes that client with code 4408.
- A full client queue first coalesces: older queued messages about the same task, worker or
  task action are removed and the newest one is kept where it was queued. If that does not
  free space, every queued event is dropped and a single resync message is queued instead.
  Replies to the client's own messages (pong, acknowledgements) are never dropped.

One process serves every socket; fan-out across processes would need a shared bus (Redis
pub/sub or PostgreSQL LISTEN/NOTIFY) feeding each process's inbox.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import threading
from collections.abc import Hashable
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

import ws_metrics
from config import Config
from models import TaskEvent, WorkerEvent, WorkflowExecutionRecord, WorkflowRunWebSocketEvent
from ws_protocol import (
    PROTOCOL_V1,
    RESYNC_CLIENT_QUEUE_FULL,
    RESYNC_SERVER_BACKLOG,
    EnvironmentMatcher,
    batch_frame,
    environment_set_message,
    heartbeat_message,
    hello_ok_message,
    resync_message,
)

logger = logging.getLogger(__name__)

SLOW_CLIENT_CLOSE_CODE = 4408
HEARTBEAT_INTERVAL_SECONDS = 15.0
# Events waiting to be fanned out; more than this means the event loop is stalled.
INBOX_SIZE = 20_000
# Events fanned out per event-loop callback, so a large backlog does not block the loop.
DRAIN_CHUNK = 200
# A version 2 frame is closed once its messages reach this many characters.
MAX_FRAME_CHARS = 1 << 20
CLOSE_TIMEOUT_SECONDS = 2.0

_TASK = "task"
_WORKER = "worker"
_PROGRESS = "progress"
_TASK_ACTION = "task_action"
_WORKFLOW_RUN = "workflow_run"


@dataclass(frozen=True)
class DeliverySettings:
    batch_interval: float = 0.1
    queue_size: int = 2000
    send_timeout: float = 10.0
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS
    inbox_size: int = INBOX_SIZE

    @classmethod
    def from_config(cls, config: Config) -> DeliverySettings:
        return cls(
            batch_interval=max(0, config.ws_batch_interval_ms) / 1000,
            queue_size=max(10, config.ws_client_queue_size),
            send_timeout=max(0.1, config.ws_send_timeout_seconds),
        )


def v1_filters_allow(event_type: str | None, task_name: str | None, filters: Any) -> bool:
    """The filters a version 1 client set with "subscribe"; used for live and stored events."""
    if not filters or not isinstance(filters, dict):
        return True
    event_types = filters.get("event_types", [])
    if event_types and event_type not in event_types:
        return False
    task_names = filters.get("task_names", [])
    if task_names and task_name not in task_names:
        return False
    return True


@dataclass(slots=True)
class _Prepared:
    """An event serialised once, with what the fan-out needs to route it."""

    text: str
    key: Hashable | None = None
    # (routing_key ?? queue, hostname) for environment filtering; None: not filtered.
    env_target: tuple[str | None, str | None] | None = None
    # Version 1 "subscribe" filters apply (task and progress events, as before).
    v1_filtered: bool = False
    event_type: str | None = None
    task_name: str | None = None
    own_text: str | None = None
    initiator: str | None = None


def _prepare(kind: str, event: Any) -> _Prepared:
    prepared = _Prepared(
        text=event.model_dump_json(),
        event_type=getattr(event, "event_type", None),
        task_name=getattr(event, "task_name", None),
    )
    if kind == _TASK:
        routing_key = event.routing_key
        prepared.key = (_TASK, event.task_id)
        prepared.env_target = (
            routing_key if routing_key is not None else event.queue,
            event.hostname,
        )
        prepared.v1_filtered = True
    elif kind == _WORKER:
        prepared.key = (_WORKER, event.hostname)
        prepared.env_target = (None, event.hostname)
    elif kind == _PROGRESS:
        # Steps and progress messages of a task are kept apart: both are needed.
        prepared.key = (prepared.event_type or _PROGRESS, getattr(event, "task_id", None))
        prepared.v1_filtered = True
    elif kind == _WORKFLOW_RUN:
        # A run belongs where the event that set it off belongs: a task event's queue
        # (routing key first) and worker, or a worker event's worker.
        prepared.key = (_WORKFLOW_RUN, event.id)
        trigger = event.trigger_event or {}
        hostname = trigger.get("hostname")
        if str(event.trigger_type).startswith("worker"):
            prepared.env_target = (None, hostname)
        else:
            routing_key = trigger.get("routing_key")
            prepared.env_target = (
                routing_key if routing_key is not None else trigger.get("queue"),
                hostname,
            )
    elif kind == _TASK_ACTION:
        action_id = getattr(event, "id", None)
        prepared.key = (_TASK_ACTION, action_id) if action_id else None
        # Each client learns whether the action is its own, never whose session started it.
        initiator = getattr(event, "initiated_session_id", None)
        if initiator:
            prepared.initiator = initiator
            prepared.own_text = event.model_copy(
                update={"initiated_by_current_session": True}
            ).model_dump_json()
    return prepared


class _Item:
    __slots__ = ("text", "key", "droppable", "alive", "switch_to")

    def __init__(self, text: str, key: Hashable | None, droppable: bool, switch_to: int | None):
        self.text = text
        self.key = key
        self.droppable = droppable
        self.alive = True
        self.switch_to = switch_to


class _SlowClient(Exception):
    pass


class ClientConnection:
    """One WebSocket client: its settings and its bounded outbound queue."""

    def __init__(self, websocket: WebSocket, session_id: str | None, capacity: int):
        self.websocket = websocket
        self.session_id = session_id
        # The protocol the fan-out filters for; changes when a hello is handled.
        self.protocol = PROTOCOL_V1
        # The protocol the sender frames with; changes when hello_ok is sent.
        self.wire_protocol = PROTOCOL_V1
        self.mode = "live"
        self.filters: dict = {}
        self.environment: EnvironmentMatcher | None = None
        self.capacity = capacity
        self.wakeup = asyncio.Event()
        self.sender: asyncio.Task | None = None
        self.closed = False
        self.overloaded = False
        self.last_send = 0.0
        self._queue: collections.deque[_Item] = collections.deque()
        self._latest: dict[Hashable, _Item] = {}
        self._dead = 0
        self._coalescing = False
        self._resync: _Item | None = None

    def queued(self) -> int:
        """Messages waiting to be sent."""
        return len(self._queue) - self._dead

    def pending(self) -> list[str]:
        """The texts waiting to be sent, in order (for tests and debugging)."""
        return [item.text for item in self._queue if item.alive]

    def push(
        self,
        text: str,
        key: Hashable | None = None,
        droppable: bool = True,
        switch_to: int | None = None,
    ) -> None:
        if self.closed:
            return
        if self.queued() >= self.capacity and not self._coalescing:
            # Full: from now until the queue is half empty again, a message about a task,
            # worker or action replaces the one still queued for it.
            self._coalescing = True
            self._compact()
        if self._coalescing and key is not None:
            older = self._latest.get(key)
            if older is not None and older.alive:
                older.alive = False
                self._dead += 1
                ws_metrics.ws_messages_coalesced_total.inc()
        if droppable and self.queued() >= self.capacity:
            self._overflow(RESYNC_CLIENT_QUEUE_FULL)
        item = _Item(text, key, droppable, switch_to)
        self._queue.append(item)
        if key is not None:
            self._latest[key] = item
        if len(self._queue) >= 2 * self.capacity:
            self._compact()
            if len(self._queue) >= 2 * self.capacity:
                # Only replies to the client's own messages are left: it asks faster than
                # it reads.
                self.overloaded = True
        self.wakeup.set()

    def request_resync(self, reason: str) -> None:
        """Queue a resync after what is already queued, unless one is waiting already."""
        if self.closed or (self._resync is not None and self._resync.alive):
            return
        self._resync = _Item(resync_message(reason), None, False, None)
        self._queue.append(self._resync)
        self.wakeup.set()

    def pop(self) -> _Item | None:
        while self._queue:
            item = self._queue.popleft()
            if not item.alive:
                self._dead -= 1
                continue
            if item.key is not None and self._latest.get(item.key) is item:
                del self._latest[item.key]
            if item is self._resync:
                self._resync = None
            if self._coalescing and self.queued() <= self.capacity // 2:
                self._coalescing = False
            return item
        return None

    def _compact(self) -> None:
        """Drop removed entries and all but the newest queued message per key."""
        seen: set[Hashable] = set()
        kept: list[_Item] = []
        for item in reversed(self._queue):
            if not item.alive:
                continue
            if item.key is not None:
                if item.key in seen:
                    item.alive = False
                    ws_metrics.ws_messages_coalesced_total.inc()
                    continue
                seen.add(item.key)
            kept.append(item)
        kept.reverse()
        self._queue = collections.deque(kept)
        self._dead = 0
        self._latest = {item.key: item for item in kept if item.key is not None}

    def _overflow(self, reason: str) -> None:
        """Drop every queued event; keep replies; queue one resync."""
        for item in self._queue:
            if item.droppable:
                item.alive = False
        self._queue = collections.deque(item for item in self._queue if item.alive)
        self._dead = 0
        self._latest = {}
        self._coalescing = False
        ws_metrics.ws_overflows_total.labels(scope="client").inc()
        logger.warning("WebSocket client fell behind; queued events dropped, resync sent")
        self.request_resync(reason)


class ConnectionManager:
    def __init__(self, settings: DeliverySettings | None = None):
        self.settings = settings or DeliverySettings.from_config(Config.from_env())
        self._clients: dict[WebSocket, ClientConnection] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._inbox: collections.deque[_Prepared] = collections.deque()
        self._inbox_lock = threading.Lock()
        self._drain_scheduled = False
        self._inbox_overflowed = False

    # --- clients -----------------------------------------------------------------------------

    @property
    def active_connections(self) -> list[WebSocket]:
        return list(self._clients)

    def client(self, websocket: WebSocket) -> ClientConnection | None:
        return self._clients.get(websocket)

    async def connect(self, websocket: WebSocket, session_id: str | None = None):
        await websocket.accept()
        self.register(websocket, session_id)

    def register(self, websocket: WebSocket, session_id: str | None = None) -> ClientConnection:
        """Start delivering to an accepted WebSocket. Must run on the event loop."""
        loop = asyncio.get_running_loop()
        if not self._clients:
            self._loop = loop
            with self._inbox_lock:
                self._inbox.clear()
                self._drain_scheduled = False
                self._inbox_overflowed = False
        client = ClientConnection(websocket, session_id, self.settings.queue_size)
        client.last_send = loop.time()
        self._clients[websocket] = client
        client.sender = loop.create_task(self._run_sender(client))
        ws_metrics.ws_clients.labels(protocol=str(client.protocol)).inc()
        logger.info(f"Client connected. Total connections: {len(self._clients)}")
        return client

    def disconnect(self, websocket: WebSocket):
        client = self._clients.get(websocket)
        if client is not None:
            self._drop(client)
            logger.info(f"Client disconnected. Total connections: {len(self._clients)}")

    def _drop(self, client: ClientConnection) -> None:
        if self._clients.get(client.websocket) is client:
            del self._clients[client.websocket]
        if client.closed:
            return
        client.closed = True
        ws_metrics.ws_clients.labels(protocol=str(client.protocol)).dec()
        sender = client.sender
        if sender is not None and sender is not asyncio.current_task():
            sender.cancel()

    async def stop_background_broadcaster(self):
        """Stop every sender task and forget every client (application shutdown)."""
        clients = list(self._clients.values())
        for client in clients:
            self._drop(client)
        senders = [c.sender for c in clients if c.sender is not None]
        if senders:
            await asyncio.gather(*senders, return_exceptions=True)

    # --- what the WebSocket route changes per client -----------------------------------------

    def set_client_filters(self, websocket: WebSocket, filters: dict):
        client = self._clients.get(websocket)
        if client is not None:
            client.filters = filters

    def set_client_mode(self, websocket: WebSocket, mode: str):
        client = self._clients.get(websocket)
        if client is not None and mode in ("live", "static"):
            client.mode = mode
            logger.info(f"Client mode set to: {mode}")

    def start_protocol(
        self, websocket: WebSocket, protocol: int, environment: EnvironmentMatcher | None
    ) -> None:
        """Switch a client to a negotiated protocol (2 or later) and queue hello_ok.

        Every event queued after this call is filtered for the new protocol and reaches the
        client after hello_ok; frames queued before it still go out in version 1 format.
        """
        client = self._clients.get(websocket)
        if client is None:
            return
        if client.protocol != protocol:
            ws_metrics.ws_clients.labels(protocol=str(client.protocol)).dec()
            ws_metrics.ws_clients.labels(protocol=str(protocol)).inc()
        client.protocol = protocol
        client.mode = "live"
        client.filters = {}
        client.environment = environment
        client.push(
            hello_ok_message(
                protocol,
                environment,
                self.settings.batch_interval,
                self.settings.heartbeat_interval,
            ),
            droppable=False,
            switch_to=protocol,
        )

    def set_environment(self, websocket: WebSocket, environment: EnvironmentMatcher | None):
        """Filter a version 2 client by a new environment; acknowledged in order."""
        client = self._clients.get(websocket)
        if client is None:
            return
        client.environment = environment
        client.push(environment_set_message(environment), droppable=False)

    def send_control(self, websocket: WebSocket, text: str) -> None:
        """Queue a reply to the client; replies are never coalesced or dropped."""
        client = self._clients.get(websocket)
        if client is not None:
            client.push(text, droppable=False)

    def send_event(self, websocket: WebSocket, text: str) -> None:
        """Queue an event for one client; dropped with the backlog if the client falls behind."""
        client = self._clients.get(websocket)
        if client is not None:
            client.push(text)

    async def send_personal_message(self, message: str, websocket: WebSocket):
        self.send_control(websocket, message)

    # --- hand-off from any thread ------------------------------------------------------------

    def queue_broadcast(self, task_event: TaskEvent):
        self._queue_event(_TASK, task_event)

    def queue_worker_broadcast(self, worker_event: WorkerEvent):
        self._queue_event(_WORKER, worker_event)

    def queue_progress_broadcast(self, progress_event):
        self._queue_event(_PROGRESS, progress_event)

    def queue_task_action_broadcast(self, action_event):
        self._queue_event(_TASK_ACTION, action_event)

    def queue_workflow_run_broadcast(self, run: WorkflowExecutionRecord):
        """Send a workflow run's current state; the workflow engine calls this from its thread."""
        if not self._clients:
            return
        if not isinstance(run, WorkflowRunWebSocketEvent):
            run = WorkflowRunWebSocketEvent.model_validate(run.model_dump())
        self._queue_event(_WORKFLOW_RUN, run)

    def _queue_event(self, kind: str, event: Any) -> None:
        loop = self._loop
        if not self._clients or loop is None:
            return
        try:
            prepared = _prepare(kind, event)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(f"Error queuing {kind} event: {exc}", exc_info=True)
            return
        schedule = False
        with self._inbox_lock:
            if len(self._inbox) >= self.settings.inbox_size:
                self._inbox.clear()
                self._inbox_overflowed = True
                ws_metrics.ws_overflows_total.labels(scope="server").inc()
                logger.warning(
                    "WebSocket hand-off full (%d events); dropped them, clients will resync",
                    self.settings.inbox_size,
                )
            self._inbox.append(prepared)
            if not self._drain_scheduled:
                self._drain_scheduled = schedule = True
        if schedule:
            try:
                loop.call_soon_threadsafe(self._drain_inbox)
            except RuntimeError:  # the loop has closed
                with self._inbox_lock:
                    self._drain_scheduled = False

    # --- on the event loop -------------------------------------------------------------------

    def _drain_inbox(self) -> None:
        with self._inbox_lock:
            count = min(len(self._inbox), DRAIN_CHUNK)
            chunk = [self._inbox.popleft() for _ in range(count)]
            overflowed = self._inbox_overflowed
            self._inbox_overflowed = False
            more = bool(self._inbox)
            if not more:
                self._drain_scheduled = False
        try:
            if overflowed:
                for client in list(self._clients.values()):
                    client.request_resync(RESYNC_SERVER_BACKLOG)
            for prepared in chunk:
                try:
                    self._fan_out(prepared)
                except Exception as exc:  # pylint: disable=broad-except
                    logger.error(f"Error broadcasting event: {exc}", exc_info=True)
        finally:
            if more and self._loop is not None:
                self._loop.call_soon(self._drain_inbox)

    def _fan_out(self, prepared: _Prepared) -> None:
        verdicts: dict[int, bool] = {}
        for client in list(self._clients.values()):
            if client.protocol == PROTOCOL_V1:
                if client.mode != "live":
                    continue
                if prepared.v1_filtered and not v1_filters_allow(
                    prepared.event_type, prepared.task_name, client.filters
                ):
                    continue
            elif prepared.env_target is not None and client.environment is not None:
                environment = client.environment
                allowed = verdicts.get(id(environment))
                if allowed is None:
                    allowed = environment.matches(*prepared.env_target)
                    verdicts[id(environment)] = allowed
                if not allowed:
                    continue
            text = prepared.text
            if prepared.own_text is not None and client.session_id == prepared.initiator:
                text = prepared.own_text
            client.push(text, prepared.key)

    async def _run_sender(self, client: ClientConnection) -> None:
        loop = asyncio.get_running_loop()
        try:
            while not client.closed:
                if client.wire_protocol == PROTOCOL_V1:
                    await client.wakeup.wait()
                    client.wakeup.clear()
                    await self._flush(client)
                    continue
                if not client.wakeup.is_set():
                    idle = client.last_send + self.settings.heartbeat_interval - loop.time()
                    if idle > 0:
                        try:
                            await asyncio.wait_for(client.wakeup.wait(), idle)
                        except TimeoutError:
                            pass
                    if not client.wakeup.is_set():
                        client.push(heartbeat_message(), droppable=False)
                client.wakeup.clear()
                if self.settings.batch_interval > 0:
                    await asyncio.sleep(self.settings.batch_interval)
                await self._flush(client)
        except asyncio.CancelledError:
            raise
        except _SlowClient:
            await self._close_slow(client)
        except Exception as exc:  # pylint: disable=broad-except
            # The socket went away under us; the route notices the disconnect too.
            logger.debug(f"WebSocket send failed: {exc}")
            self._drop(client)

    async def _flush(self, client: ClientConnection) -> None:
        while not client.closed:
            if client.overloaded:
                raise _SlowClient
            if client.wire_protocol == PROTOCOL_V1:
                item = client.pop()
                if item is None:
                    return
                await self._send(client, item.text, 1)
                if item.switch_to is not None:
                    client.wire_protocol = item.switch_to
                continue
            texts: list[str] = []
            size = 0
            while size < MAX_FRAME_CHARS:
                item = client.pop()
                if item is None:
                    break
                texts.append(item.text)
                size += len(item.text) + 1
            if not texts:
                return
            await self._send(client, batch_frame(texts), len(texts))

    async def _send(self, client: ClientConnection, text: str, messages: int) -> None:
        try:
            await asyncio.wait_for(client.websocket.send_text(text), self.settings.send_timeout)
        except TimeoutError:
            raise _SlowClient from None
        client.last_send = asyncio.get_running_loop().time()
        protocol = str(client.wire_protocol)
        ws_metrics.ws_frames_sent_total.labels(protocol=protocol).inc()
        ws_metrics.ws_messages_sent_total.labels(protocol=protocol).inc(messages)

    def close_session(self, session_id: str, code: int, reason: str) -> None:
        """Close every WebSocket of one signed-in session. Safe to call from any thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def close() -> None:
            for client in list(self._clients.values()):
                if client.session_id == session_id:
                    loop.create_task(self.close_client(client.websocket, code, reason))

        loop.call_soon_threadsafe(close)

    async def close_client(self, websocket: WebSocket, code: int, reason: str) -> None:
        """Stop delivering to a WebSocket and close it with this code."""
        client = self._clients.get(websocket)
        if client is not None:
            self._drop(client)
        try:
            await asyncio.wait_for(websocket.close(code=code, reason=reason), CLOSE_TIMEOUT_SECONDS)
        except Exception:  # pylint: disable=broad-except
            pass  # already closed, or the transport is gone

    async def _close_slow(self, client: ClientConnection) -> None:
        logger.warning(
            "Closing a WebSocket client that did not keep up (send timeout %ss)",
            self.settings.send_timeout,
        )
        ws_metrics.ws_slow_clients_closed_total.inc()
        self._drop(client)
        try:
            await asyncio.wait_for(
                client.websocket.close(code=SLOW_CLIENT_CLOSE_CODE, reason="Client too slow"),
                CLOSE_TIMEOUT_SECONDS,
            )
        except Exception:  # pylint: disable=broad-except
            pass  # the transport is stuck or gone; uvicorn's ping timeout ends it
