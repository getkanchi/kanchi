"""HTTP requests through the real app factory, routers and services, on a migrated database.

The TestClient is used without a `with` block, so the lifespan does not run: no Celery
monitor, health monitor or retention scheduler starts, and no broker is needed. The test
supplies what the lifespan would have put on `app_state`: the config and the database.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

import app as app_module
from config import Config
from database import DatabaseManager
from models import TaskEvent
from services import TaskService


@pytest.fixture
def client(monkeypatch, tmp_path, migrated_database_url):
    # Explicit values, so the developer's environment (AUTH_ENABLED, ALLOWED_HOSTS, ...)
    # cannot change what is tested. Config freezes most environment values at import.
    config = Config(
        database_url=migrated_database_url,
        auth_enabled=False,
        allowed_hosts=[],
        allowed_origins=[],
        frontend_dist_dir=str(tmp_path / "no-ui"),
    )
    db_manager = DatabaseManager(migrated_database_url)

    class FixedConfig:
        @staticmethod
        def from_env():
            return config

    monkeypatch.setattr(app_module, "Config", FixedConfig)
    monkeypatch.setattr(app_module.app_state, "config", config)
    monkeypatch.setattr(app_module.app_state, "db_manager", db_manager)

    yield TestClient(app_module.create_app())

    db_manager.engine.dispose()


def test_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    # No monitor runs in this test, so no events can arrive.
    assert body["status"] == "degraded"
    assert body["monitor_running"] is False


def test_task_list_returns_saved_task(client):
    response = client.get("/api/events/recent")
    assert response.status_code == 200
    assert response.json()["pagination"]["total"] == 0

    with app_module.app_state.db_manager.get_session() as session:
        TaskService(session).save_task_event(
            TaskEvent(
                task_id="smoke-task-1",
                task_name="tasks.smoke",
                event_type="task-succeeded",
                timestamp=datetime.now(UTC),
                hostname="worker-1",
            )
        )

    response = client.get("/api/events/recent", params={"limit": 10})

    assert response.status_code == 200
    body = response.json()
    assert body["pagination"]["total"] == 1
    assert [event["task_id"] for event in body["data"]] == ["smoke-task-1"]
    assert body["data"][0]["event_type"] == "task-succeeded"
