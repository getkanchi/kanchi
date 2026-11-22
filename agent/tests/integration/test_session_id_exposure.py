"""Other users' session IDs are never returned or broadcast; clients learn only "is it mine"."""

import asyncio
import json
from datetime import UTC, datetime

from connection_manager import ConnectionManager
from database import TaskActionDB
from models import TaskActionStatus, TaskActionType, TaskActionWebSocketEvent

SESSION = "4b0c2c6e-0000-4000-8000-00000000beef"


def test_task_action_list_does_not_return_session_ids(make_client):
    from app import app_state

    client = make_client()
    with app_state.db_manager.get_session() as session:
        session.add(
            TaskActionDB(
                id="action-1",
                action_type="rerun",
                status="completed",
                initiated_by="someone",
                initiated_session_id=SESSION,
                created_at=datetime.now(UTC),
                original_task_ids=["t1"],
            )
        )
        session.commit()

    response = client.get("/api/task-actions")

    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["id"] == "action-1"
    assert SESSION not in response.text
    assert "initiated_session_id" not in response.json()["data"][0]


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))


def test_broadcast_tells_each_client_only_whether_the_action_is_its_own():
    own, other, anonymous = FakeSocket(), FakeSocket(), FakeSocket()
    event = TaskActionWebSocketEvent(
        id="action-1",
        action_type=TaskActionType.RERUN,
        status=TaskActionStatus.COMPLETED,
        initiated_session_id=SESSION,
        created_at=datetime.now(UTC),
    )

    async def scenario():
        manager = ConnectionManager()
        manager.register(own, session_id=SESSION)
        manager.register(other, session_id="another-session")
        manager.register(anonymous)
        manager.queue_task_action_broadcast(event)
        for _ in range(200):
            if all(socket.sent for socket in (own, other, anonymous)):
                break
            await asyncio.sleep(0.01)
        await manager.stop_background_broadcaster()

    asyncio.run(scenario())

    assert own.sent[0]["initiated_by_current_session"] is True
    assert other.sent[0]["initiated_by_current_session"] is False
    assert anonymous.sent[0]["initiated_by_current_session"] is False
    for socket in (own, other, anonymous):
        assert SESSION not in json.dumps(socket.sent)
