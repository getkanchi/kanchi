"""Per-client delivery: queues, coalescing, overflow, batching and environment filtering."""

import asyncio
import itertools
import json
from datetime import UTC, datetime

import pytest

import ws_metrics
from connection_manager import (
    SLOW_CLIENT_CLOSE_CODE,
    ClientConnection,
    ConnectionManager,
    DeliverySettings,
)
from models import (
    TaskActionStatus,
    TaskActionType,
    TaskActionWebSocketEvent,
    TaskEvent,
    TaskProgressEvent,
    WorkerEvent,
    WorkflowExecutionRecord,
)
from ws_protocol import EnvironmentMatcher

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def task(task_id, event_type="task-started", routing_key="default", hostname="w"):
    return TaskEvent(
        task_id=task_id,
        task_name="app.t",
        event_type=event_type,
        timestamp=NOW,
        routing_key=routing_key,
        hostname=hostname,
    )


def worker(hostname, event_type="worker-heartbeat"):
    return WorkerEvent(hostname=hostname, event_type=event_type, timestamp=NOW)


class FakeSocket:
    """Records frames; with gate set, every send waits until the gate opens."""

    def __init__(self, gate: asyncio.Event | None = None):
        self.frames: list[str] = []
        self.gate = gate
        self.closed_with: int | None = None

    async def send_text(self, text):
        if self.gate is not None:
            await self.gate.wait()
        self.frames.append(text)

    async def close(self, code=1000, reason=None):
        self.closed_with = code

    def messages(self):
        """Every message received, batches unpacked, in order."""
        out = []
        for frame in self.frames:
            data = json.loads(frame)
            if data.get("type") == "batch":
                out.extend(data["messages"])
            else:
                out.append(data)
        return out


async def wait_until(predicate, timeout=3.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.005)


def settings(**overrides):
    values = {"batch_interval": 0.02, "queue_size": 50, "send_timeout": 0.3}
    values.update(overrides)
    return DeliverySettings(**values)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def counter(metric, **labels):
    return (metric.labels(**labels) if labels else metric)._value.get()


# --- one slow client does not hold up the others ---------------------------------------------


def test_a_client_that_never_reads_does_not_delay_the_others():
    async def scenario():
        manager = ConnectionManager(settings(queue_size=1000, send_timeout=0.5))
        healthy, stuck = FakeSocket(), FakeSocket(gate=asyncio.Event())
        manager.register(healthy)
        manager.register(stuck)
        closed_before = counter(ws_metrics.ws_slow_clients_closed_total)
        loop = asyncio.get_running_loop()

        started = loop.time()

        def produce():
            for i in range(500):
                manager.queue_broadcast(task(f"t-{i}"))

        await asyncio.to_thread(produce)
        await wait_until(lambda: len(healthy.frames) == 500)
        delivered_after = loop.time() - started

        # The stuck client is closed once its send has waited longer than the timeout.
        await wait_until(lambda: stuck.closed_with is not None)
        assert stuck.closed_with == SLOW_CLIENT_CLOSE_CODE
        assert manager.active_connections == [healthy]
        assert counter(ws_metrics.ws_slow_clients_closed_total) == closed_before + 1
        await manager.stop_background_broadcaster()
        return delivered_after, [json.loads(f)["task_id"] for f in healthy.frames]

    delivered_after, order = run(scenario())

    assert delivered_after < 0.5  # well before the stuck client's send timeout
    assert order == [f"t-{i}" for i in range(500)]


def test_queue_broadcast_never_blocks_the_calling_thread():
    async def scenario():
        manager = ConnectionManager(settings(queue_size=20, send_timeout=60))
        manager.register(FakeSocket(gate=asyncio.Event()))
        loop = asyncio.get_running_loop()

        def produce():
            started = loop.time()
            for i in range(5000):
                manager.queue_broadcast(task(f"t-{i}"))
            return loop.time() - started

        elapsed = await asyncio.to_thread(produce)
        await manager.stop_background_broadcaster()
        return elapsed

    assert run(scenario()) < 2.0


# --- coalescing and overflow on one queue ----------------------------------------------------


def make_client(capacity):
    async def build():
        return ClientConnection(FakeSocket(), None, capacity)

    return asyncio.run(build())


def keys_of(client):
    return [json.loads(text)["id"] for text in client.pending()]


_pushes = itertools.count(1)


def push(client, key):
    """Push a message about `key`; its text records which push it was."""
    client.push(json.dumps({"id": f"{key}#{next(_pushes)}"}), ("task", key))


def test_nothing_is_coalesced_while_the_queue_has_room():
    client = make_client(10)
    for key in "ABAB":
        push(client, key)

    assert [k[0] for k in keys_of(client)] == list("ABAB")


def test_a_full_queue_keeps_the_newest_message_per_task_in_order():
    client = make_client(6)
    for key in "ABACBA":  # full now
        push(client, key)
    before = counter(ws_metrics.ws_messages_coalesced_total)

    push(client, "D")

    kept = keys_of(client)
    # Older A and B messages went; what is left keeps the order it was queued in.
    assert [k[0] for k in kept] == list("CBAD")
    assert kept[0].startswith("C")
    assert counter(ws_metrics.ws_messages_coalesced_total) == before + 3

    # While catching up, a newer message about a queued task replaces it, at the end.
    push(client, "C")
    assert [k[0] for k in keys_of(client)] == list("BADC")
    assert all(text.count("#") == 1 for text in client.pending())


def test_overflow_drops_the_backlog_and_sends_exactly_one_resync():
    client = make_client(5)
    client.push('{"type":"pong"}', droppable=False)
    for key in "ABCD":
        push(client, key)
    overflows = counter(ws_metrics.ws_overflows_total, scope="client")

    push(client, "E")  # full, nothing to coalesce
    for key in "FGHIJKLMN":  # overflows again before the client read anything
        push(client, key)

    pending = [json.loads(text) for text in client.pending()]
    assert pending[0] == {"type": "pong"}  # replies are never dropped
    assert [m.get("type") for m in pending].count("resync") == 1
    assert pending[1]["type"] == "resync" and pending[1]["reason"] == "client_queue_full"
    assert all("id" in m for m in pending[2:])
    assert client.queued() <= 5
    assert counter(ws_metrics.ws_overflows_total, scope="client") >= overflows + 2

    # Once the resync was sent, the next overflow sends a new one.
    while client.pop() is not None:
        pass
    for key in "ABCDEF":
        push(client, key)
    assert [json.loads(t).get("type") for t in client.pending()].count("resync") == 1


def test_steps_and_progress_of_one_task_are_not_coalesced_together():
    async def scenario():
        manager = ConnectionManager(settings(queue_size=10))
        gate = asyncio.Event()
        socket = FakeSocket(gate=gate)
        manager.register(socket)
        steps = {"task_id": "t", "event_type": "kanchi-task-steps"}
        manager.queue_progress_broadcast(
            type("Steps", (), {"model_dump_json": lambda self: json.dumps(steps), **steps})()
        )
        for i in range(12):
            manager.queue_progress_broadcast(
                TaskProgressEvent(task_id="t", task_name="n", progress=i, timestamp=NOW)
            )
        await asyncio.sleep(0.05)
        gate.set()
        await wait_until(lambda: len(socket.frames) == 2)
        await asyncio.sleep(0.05)
        await manager.stop_background_broadcaster()
        return socket.messages()

    messages = run(scenario())

    # The steps message was already being sent; the twelve progress messages became one.
    assert [m["event_type"] for m in messages] == ["kanchi-task-steps", "kanchi-task-progress"]
    assert messages[1]["progress"] == 11


# --- protocol version 2 ----------------------------------------------------------------------


def test_v2_client_gets_hello_ok_then_batches_in_order():
    async def scenario():
        manager = ConnectionManager(settings(batch_interval=0.05))
        socket = FakeSocket()
        manager.register(socket)
        manager.start_protocol(socket, 2, None)
        await wait_until(lambda: socket.frames)
        for i in range(30):
            manager.queue_broadcast(task(f"t-{i}"))
            if i == 9:
                await asyncio.sleep(0.001)  # let the hand-off reach the client's queue
                manager.send_control(socket, '{"type":"pong"}')
        await wait_until(lambda: len(socket.messages()) == 32)
        await manager.stop_background_broadcaster()
        return socket.frames

    frames = run(scenario())

    hello = json.loads(frames[0])
    assert hello == {
        "type": "hello_ok",
        "protocol": 2,
        "environment": None,
        "batch_interval_ms": 50,
        "heartbeat_interval_ms": 15000,
    }
    batches = [json.loads(f) for f in frames[1:]]
    assert all(b["type"] == "batch" for b in batches)
    assert len(batches) <= 3  # 30 events queued at once arrive together, not one by one
    messages = [m for b in batches for m in b["messages"]]
    assert messages[10] == {"type": "pong"}
    assert [m["task_id"] for m in messages if "task_id" in m] == [f"t-{i}" for i in range(30)]


def test_v2_filters_task_and_worker_events_by_environment_only():
    async def scenario():
        manager = ConnectionManager(settings())
        prod, everything, v1 = FakeSocket(), FakeSocket(), FakeSocket()
        for socket in (prod, everything, v1):
            manager.register(socket)
        prod_env = EnvironmentMatcher.from_message(
            {"queue_patterns": ["prod-*"], "worker_patterns": ["prod-w*"]}
        )
        manager.start_protocol(prod, 2, prod_env)
        manager.start_protocol(everything, 2, None)
        action = TaskActionWebSocketEvent(
            id="a-1",
            action_type=TaskActionType.RERUN,
            status=TaskActionStatus.RUNNING,
            created_at=NOW,
        )
        progress = TaskProgressEvent(task_id="t-x", task_name="n", progress=1, timestamp=NOW)
        manager.queue_broadcast(task("t-prod", routing_key="prod-q", hostname="dev-w"))
        manager.queue_broadcast(task("t-dev", routing_key="dev-q", hostname="dev-w"))
        manager.queue_broadcast(task("t-host", routing_key="dev-q", hostname="prod-w1"))
        manager.queue_worker_broadcast(worker("prod-w1"))
        manager.queue_worker_broadcast(worker("dev-w"))
        manager.queue_progress_broadcast(progress)
        manager.queue_task_action_broadcast(action)
        await wait_until(lambda: len(everything.messages()) == 8 and len(v1.frames) == 7)
        await asyncio.sleep(0.1)
        await manager.stop_background_broadcaster()
        return prod.messages(), everything.messages(), v1.messages()

    prod, everything, v1 = run(scenario())

    def ids(messages):
        return [m.get("task_id") or m.get("hostname") or m.get("id") for m in messages[1:]]

    assert ids(prod) == ["t-prod", "t-host", "prod-w1", "t-x", "a-1"]
    assert ids(everything) == ["t-prod", "t-dev", "t-host", "prod-w1", "dev-w", "t-x", "a-1"]
    assert len(v1) == 7  # version 1 is not filtered by environment


def test_set_environment_is_acknowledged_in_order():
    async def scenario():
        manager = ConnectionManager(settings())
        socket = FakeSocket()
        manager.register(socket)
        manager.start_protocol(socket, 2, None)
        manager.queue_broadcast(task("before", routing_key="dev-q"))
        await wait_until(lambda: len(socket.messages()) == 2)
        manager.set_environment(
            socket, EnvironmentMatcher.from_message({"queue_patterns": ["prod-*"]})
        )
        manager.queue_broadcast(task("dropped", routing_key="dev-q"))
        manager.queue_broadcast(task("after", routing_key="prod-q"))
        await wait_until(lambda: len(socket.messages()) == 4)
        await asyncio.sleep(0.05)
        await manager.stop_background_broadcaster()
        return socket.messages()

    messages = run(scenario())

    assert [m.get("type") or m["task_id"] for m in messages] == [
        "hello_ok",
        "before",
        "environment_set",
        "after",
    ]
    assert messages[2]["environment"] == {"queue_patterns": ["prod-*"], "worker_patterns": []}


def test_frames_queued_before_hello_stay_version_1():
    async def scenario():
        manager = ConnectionManager(settings())
        gate = asyncio.Event()
        socket = FakeSocket(gate=gate)
        manager.register(socket)
        manager.send_control(socket, '{"status":"connected"}')
        manager.queue_broadcast(task("early"))
        await asyncio.sleep(0.02)
        manager.start_protocol(socket, 2, None)
        manager.queue_broadcast(task("late"))
        gate.set()
        await wait_until(lambda: len(socket.frames) == 4)
        await manager.stop_background_broadcaster()
        return [json.loads(f) for f in socket.frames]

    frames = run(scenario())

    assert frames[0] == {"status": "connected"}
    assert frames[1]["task_id"] == "early"
    assert frames[2]["type"] == "hello_ok"
    assert frames[3]["type"] == "batch" and frames[3]["messages"][0]["task_id"] == "late"


def test_v2_ignores_static_mode():
    async def scenario():
        manager = ConnectionManager(settings())
        socket = FakeSocket()
        manager.register(socket)
        manager.set_client_mode(socket, "static")
        manager.start_protocol(socket, 2, None)
        manager.queue_worker_broadcast(worker("w"))
        await wait_until(lambda: len(socket.messages()) == 2)
        await manager.stop_background_broadcaster()

    run(scenario())


def test_idle_v2_client_gets_heartbeats():
    async def scenario():
        manager = ConnectionManager(settings(heartbeat_interval=0.1, batch_interval=0.01))
        socket = FakeSocket()
        manager.register(socket)
        manager.start_protocol(socket, 2, None)
        await asyncio.sleep(0.45)
        await manager.stop_background_broadcaster()
        return socket.messages()

    messages = run(scenario())

    heartbeats = [m for m in messages if m.get("type") == "heartbeat"]
    assert 2 <= len(heartbeats) <= 5
    assert all("timestamp" in m for m in heartbeats)


def test_task_action_is_personalised_inside_batches():
    async def scenario():
        manager = ConnectionManager(settings())
        own, other = FakeSocket(), FakeSocket()
        manager.register(own, session_id="s-1")
        manager.register(other, session_id="s-2")
        manager.start_protocol(own, 2, None)
        manager.start_protocol(other, 2, None)
        manager.queue_task_action_broadcast(
            TaskActionWebSocketEvent(
                id="a-1",
                action_type=TaskActionType.RERUN,
                status=TaskActionStatus.RUNNING,
                created_at=NOW,
                initiated_session_id="s-1",
            )
        )
        await wait_until(lambda: len(own.messages()) == 2 and len(other.messages()) == 2)
        await manager.stop_background_broadcaster()
        return own.messages()[1], other.messages()[1], own.frames + other.frames

    mine, theirs, raw = run(scenario())

    assert mine["initiated_by_current_session"] is True
    assert theirs["initiated_by_current_session"] is False
    assert all("s-1" not in frame for frame in raw)


# --- workflow runs -----------------------------------------------------------------------------


def workflow_run(run_id, trigger_type="task.failed", status="running", **trigger):
    # The engine hands over the plain record; the manager adds event_type.
    return WorkflowExecutionRecord(
        id=run_id,
        workflow_id="wf-1",
        triggered_at=NOW,
        trigger_type=trigger_type,
        trigger_event=trigger,
        status=status,
    )


def test_workflow_runs_reach_both_versions_filtered_like_the_event_that_set_them_off():
    async def scenario():
        manager = ConnectionManager(settings())
        prod, everything, v1 = FakeSocket(), FakeSocket(), FakeSocket()
        for socket in (prod, everything, v1):
            manager.register(socket)
        prod_env = EnvironmentMatcher.from_message(
            {"queue_patterns": ["prod-*"], "worker_patterns": ["prod-w*"]}
        )
        manager.start_protocol(prod, 2, prod_env)
        manager.start_protocol(everything, 2, None)
        # Routing key first, then queue, then the worker: as for the task event itself.
        manager.queue_workflow_run_broadcast(workflow_run(1, routing_key="prod-q", queue="dev-q"))
        manager.queue_workflow_run_broadcast(workflow_run(2, routing_key=None, queue="prod-q"))
        manager.queue_workflow_run_broadcast(workflow_run(3, routing_key="dev-q", hostname="dev-w"))
        manager.queue_workflow_run_broadcast(workflow_run(4, queue="dev-q", hostname="prod-w1"))
        # A worker event's run belongs to its worker; a run without either value to no pattern.
        manager.queue_workflow_run_broadcast(
            workflow_run(5, trigger_type="worker.offline", hostname="prod-w2", queue="dev-q")
        )
        manager.queue_workflow_run_broadcast(
            workflow_run(6, trigger_type="worker.offline", hostname="dev-w", queue="prod-q")
        )
        manager.queue_workflow_run_broadcast(workflow_run(7))
        await wait_until(lambda: len(everything.messages()) == 8 and len(v1.frames) == 7)
        await asyncio.sleep(0.1)
        await manager.stop_background_broadcaster()
        return prod.messages(), everything.messages(), v1.messages()

    prod, everything, v1 = run(scenario())

    assert [m["id"] for m in prod[1:]] == [1, 2, 4, 5]
    assert [m["id"] for m in everything[1:]] == [1, 2, 3, 4, 5, 6, 7]
    assert {m["event_type"] for m in everything[1:]} == {"kanchi-workflow-run"}
    assert [m["id"] for m in v1] == [1, 2, 3, 4, 5, 6, 7]  # version 1: not filtered
    assert everything[1]["workflow_id"] == "wf-1" and everything[1]["status"] == "running"


def test_a_full_queue_keeps_the_newest_state_of_each_workflow_run():
    async def scenario():
        gate = asyncio.Event()
        manager = ConnectionManager(settings(queue_size=4))
        socket = FakeSocket(gate)
        manager.register(socket)
        manager.queue_workflow_run_broadcast(workflow_run(1, status="running"))
        manager.queue_workflow_run_broadcast(workflow_run(2, status="running"))
        manager.queue_workflow_run_broadcast(workflow_run(1, status="completed"))
        manager.queue_workflow_run_broadcast(workflow_run(2, status="failed"))
        manager.queue_workflow_run_broadcast(workflow_run(3, status="running"))
        await asyncio.sleep(0.1)
        gate.set()
        await wait_until(lambda: any(m.get("id") == 3 for m in socket.messages()))
        await manager.stop_background_broadcaster()
        return socket.messages()

    messages = run(scenario())

    runs = [
        (m["id"], m["status"]) for m in messages if m.get("event_type") == "kanchi-workflow-run"
    ]
    assert runs == [(1, "completed"), (2, "failed"), (3, "running")]


# --- the hand-off from other threads ---------------------------------------------------------


def test_a_full_hand_off_drops_its_backlog_and_resyncs_every_client():
    async def scenario():
        manager = ConnectionManager(settings(queue_size=1000, inbox_size=100))
        v1, v2 = FakeSocket(), FakeSocket()
        manager.register(v1)
        manager.register(v2)
        manager.start_protocol(v2, 2, None)
        await wait_until(lambda: v2.frames)
        before = counter(ws_metrics.ws_overflows_total, scope="server")
        # On the loop without yielding: the drain cannot run, as when the loop is stalled.
        for i in range(150):
            manager.queue_broadcast(task(f"t-{i}"))
        await wait_until(lambda: len(v1.frames) == 51 and len(v2.messages()) == 52)
        await manager.stop_background_broadcaster()
        return (
            v1.messages(),
            v2.messages()[1:],
            counter(ws_metrics.ws_overflows_total, scope="server") - before,
        )

    v1, v2, overflows = run(scenario())

    assert overflows == 1
    for messages in (v1, v2):
        assert messages[0]["type"] == "resync" and messages[0]["reason"] == "server_backlog"
        assert [m["task_id"] for m in messages[1:]] == [f"t-{i}" for i in range(100, 150)]


def test_nothing_is_queued_without_clients():
    manager = ConnectionManager(settings())
    manager.queue_broadcast(task("t"))  # no loop, no clients: a no-op, as before

    assert manager.active_connections == []


@pytest.mark.parametrize("protocol", [1, 2])
def test_client_gauge_follows_connections(protocol):
    async def scenario():
        manager = ConnectionManager(settings())
        before = counter(ws_metrics.ws_clients, protocol=str(protocol))
        socket = FakeSocket()
        manager.register(socket)
        if protocol == 2:
            manager.start_protocol(socket, 2, None)
        during = counter(ws_metrics.ws_clients, protocol=str(protocol))
        manager.disconnect(socket)
        after = counter(ws_metrics.ws_clients, protocol=str(protocol))
        await manager.stop_background_broadcaster()
        return before, during, after

    before, during, after = run(scenario())

    assert (during - before, after - before) == (1, 0)
