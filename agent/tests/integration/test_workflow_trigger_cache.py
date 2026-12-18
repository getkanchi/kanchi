"""The workflow engine does nothing per event unless an enabled workflow uses the trigger.

It used to start an OS thread and open a database session for every task event and
heartbeat even with no workflow configured (25% of ingest throughput). Now it queues an
event only when an enabled workflow uses its trigger.
"""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import app as app_module
from config import Config
from database import DatabaseManager
from models import TaskEvent
from services.workflow_engine import WorkflowEngine


@pytest.fixture
def setup(monkeypatch, tmp_path, migrated_sqlite_url):
    config = Config(
        database_url=migrated_sqlite_url,
        auth_enabled=False,
        allowed_hosts=[],
        allowed_origins=[],
        frontend_dist_dir=str(tmp_path / "no-ui"),
    )
    db_manager = DatabaseManager(migrated_sqlite_url)
    engine = WorkflowEngine(db_manager)

    class FixedConfig:
        @staticmethod
        def from_env():
            return config

    monkeypatch.setattr(app_module, "Config", FixedConfig)
    monkeypatch.setattr(app_module.app_state, "config", config)
    monkeypatch.setattr(app_module.app_state, "db_manager", db_manager)
    monkeypatch.setattr(app_module.app_state, "workflow_engine", engine)

    yield TestClient(app_module.create_app()), engine

    db_manager.engine.dispose()


def task_event(event_type):
    return TaskEvent(
        task_id="t1", task_name="tasks.x", event_type=event_type, timestamp=datetime.now(UTC)
    )


def threads_started(engine, event_type):
    """How many jobs one event put on the engine's queue (the worker is not started)."""
    before = engine._queue.qsize()
    with patch.object(engine, "_ensure_started"):
        engine.process_event(task_event(event_type))
    return engine._queue.qsize() - before


def test_nothing_queued_and_no_query_without_workflows(setup):
    _, engine = setup
    assert threads_started(engine, "task-failed") == 0

    with patch.object(engine.db_manager, "get_session") as get_session:
        assert threads_started(engine, "task-failed") == 0
        assert threads_started(engine, "task-succeeded") == 0
    get_session.assert_not_called()


def test_cache_follows_create_disable_enable_and_delete(setup):
    client, engine = setup
    assert threads_started(engine, "task-failed") == 0

    response = client.post(
        "/api/workflows",
        json={
            "name": "retry failures",
            "trigger": {"type": "task.failed"},
            "actions": [{"type": "task.retry", "params": {}}],
        },
    )
    assert response.status_code == 201, response.text
    workflow_id = response.json()["id"]
    assert threads_started(engine, "task-failed") == 1
    assert threads_started(engine, "task-succeeded") == 0

    assert client.put(f"/api/workflows/{workflow_id}", json={"enabled": False}).status_code == 200
    assert threads_started(engine, "task-failed") == 0

    assert client.put(f"/api/workflows/{workflow_id}", json={"enabled": True}).status_code == 200
    assert threads_started(engine, "task-failed") == 1

    response = client.put(
        f"/api/workflows/{workflow_id}", json={"trigger": {"type": "task.succeeded"}}
    )
    assert response.status_code == 200
    assert threads_started(engine, "task-failed") == 0
    assert threads_started(engine, "task-succeeded") == 1

    assert client.delete(f"/api/workflows/{workflow_id}").status_code == 204
    assert threads_started(engine, "task-succeeded") == 0
