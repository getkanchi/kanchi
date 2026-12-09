"""A fixed sequence of broadcasts and the frames each kind of version 1 client receives.

The golden file next to this module was captured from the ConnectionManager before the
per-client queues replaced it (git 5ee79c1); test_ws_v1_compat.py replays the scenario
against the current code and compares frame for frame.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from models import (
    StepDefinition,
    TaskActionStatus,
    TaskActionType,
    TaskActionWebSocketEvent,
    TaskEvent,
    TaskProgressEvent,
    TaskStepsEvent,
    WorkerEvent,
)

GOLDEN = Path(__file__).parent / "fixtures" / "ws_v1_frames.json"
SESSION = "11111111-0000-4000-8000-000000000001"
T0 = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)


def events() -> list[tuple[str, object]]:
    """(queue method name, event) in the order they are queued."""
    received = TaskEvent(
        task_id="t-1",
        task_name="app.tasks.add",
        event_type="task-received",
        timestamp=T0,
        args=[1, 2],
        kwargs={"z": 3},
        hostname="celery@prod-1",
        queue="prod-q",
        routing_key="prod-q",
    )
    succeeded = received.model_copy(
        update={
            "event_type": "task-succeeded",
            "timestamp": T0 + timedelta(seconds=1),
            "result": {"sum": 3},
            "runtime": 0.25,
        }
    )
    orphan = TaskEvent(
        task_id="t-2",
        task_name="app.tasks.slow",
        event_type="task-started",
        timestamp=T0 + timedelta(seconds=2),
        hostname="celery@dev-1",
        routing_key="dev-q",
        is_orphan=True,
        orphaned_at=T0 + timedelta(seconds=2),
    )
    heartbeat = WorkerEvent(
        hostname="celery@prod-1",
        event_type="worker-heartbeat",
        timestamp=datetime(2026, 11, 30, 12, 0, 3),  # naive on purpose
        active=2,
        processed=10,
        loadavg=[0.1, 0.2, 0.3],
        freq=2.0,
        sw_ident="py-celery",
        sw_ver="5.4.0",
        sw_sys="Linux",
    )
    offline = WorkerEvent(
        hostname="celery@prod-1", event_type="worker-offline", timestamp=T0 + timedelta(seconds=4)
    )
    steps = TaskStepsEvent(
        task_id="t-1",
        task_name="app.tasks.add",
        steps=[StepDefinition(key="a", label="A", total=2, order=1)],
        timestamp=T0 + timedelta(seconds=5),
    )
    progress = TaskProgressEvent(
        task_id="t-1",
        task_name="app.tasks.add",
        progress=50.0,
        timestamp=T0 + timedelta(seconds=6),
        step_key="a",
        message="half",
        meta={"k": "v"},
    )
    action = TaskActionWebSocketEvent(
        id="action-1",
        action_type=TaskActionType.RERUN,
        status=TaskActionStatus.COMPLETED,
        initiated_by="admin",
        initiated_session_id=SESSION,
        created_at=T0 + timedelta(seconds=7),
        original_task_ids=["t-1"],
        selection_size=1,
    )
    return [
        ("queue_broadcast", received),
        ("queue_worker_broadcast", heartbeat),
        ("queue_broadcast", succeeded),
        ("queue_progress_broadcast", steps),
        ("queue_progress_broadcast", progress),
        ("queue_task_action_broadcast", action),
        ("queue_broadcast", orphan),
        ("queue_worker_broadcast", offline),
    ]


class FakeSocket:
    def __init__(self):
        self.sent: list[str] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(text)


CLIENTS = {
    # name: (session id, filters set with set_client_filters, mode)
    "own_session": (SESSION, None, None),
    "other_session": ("22222222-0000-4000-8000-000000000002", None, None),
    "no_session": (None, None, None),
    "filtered": (None, {"event_types": ["task-succeeded", "kanchi-task-progress"]}, None),
    "by_task_name": (None, {"task_names": ["app.tasks.slow"]}, None),
    "static": (None, None, "static"),
}

# Frames each client expects: every event except where filters or static mode drop them.
EXPECTED_COUNTS = {
    "own_session": 8,
    "other_session": 8,
    "no_session": 8,
    "filtered": 5,  # succeeded, progress, the action and both worker events
    "by_task_name": 4,  # the orphan, the action and both worker events
    "static": 0,
}


async def capture(manager_factory) -> dict[str, list[str]]:
    manager = manager_factory()
    sockets = {name: FakeSocket() for name in CLIENTS}
    for name, (session_id, filters, mode) in CLIENTS.items():
        manager.register(sockets[name], session_id=session_id)
        if filters is not None:
            manager.set_client_filters(sockets[name], filters)
        if mode is not None:
            manager.set_client_mode(sockets[name], mode)

    def produce():
        # From another thread, the way the Celery monitor thread calls it.
        for method, event in events():
            getattr(manager, method)(event)

    await asyncio.to_thread(produce)
    deadline = asyncio.get_running_loop().time() + 5
    while asyncio.get_running_loop().time() < deadline:
        if all(len(sockets[n].sent) >= c for n, c in EXPECTED_COUNTS.items()):
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.2)  # nothing more may arrive
    await manager.stop_background_broadcaster()
    return {name: socket.sent for name, socket in sockets.items()}


def write_golden() -> None:
    from connection_manager import ConnectionManager

    frames = asyncio.run(capture(ConnectionManager))
    GOLDEN.write_text(json.dumps(frames, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    write_golden()
