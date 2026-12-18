"""resolved_by is the signed-in user, not whatever the request body claims."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

import app as app_module
from config import Config
from database import DatabaseManager
from models import TaskEvent
from security.auth import AuthenticatedUser
from services import TaskService


@pytest.fixture
def make_client(monkeypatch, tmp_path, migrated_sqlite_url):
    db_manager = DatabaseManager(migrated_sqlite_url)
    with db_manager.get_session() as session:
        TaskService(session).save_task_event(
            TaskEvent(
                task_id="t1",
                task_name="tasks.x",
                event_type="task-failed",
                timestamp=datetime.now(UTC),
            )
        )

    def make(user):
        config = Config(
            database_url=migrated_sqlite_url,
            auth_enabled=False,
            allowed_hosts=[],
            allowed_origins=[],
            frontend_dist_dir=str(tmp_path / "no-ui"),
        )

        class FixedConfig:
            @staticmethod
            def from_env():
                return config

        monkeypatch.setattr(app_module, "Config", FixedConfig)
        monkeypatch.setattr(app_module.app_state, "config", config)
        monkeypatch.setattr(app_module.app_state, "db_manager", db_manager)

        async def current_user(request=None):
            return user

        # The task router reads the user through get_auth_dependency.
        import api.task_routes as task_routes

        monkeypatch.setattr(
            task_routes, "get_auth_dependency", lambda app_state, require: current_user
        )
        return TestClient(app_module.create_app())

    yield make
    db_manager.engine.dispose()


def test_signed_in_user_is_recorded_whatever_the_body_says(make_client):
    user = AuthenticatedUser(id="u1", email="alice@example.com", provider="basic", session_id="s1")
    client = make_client(user)

    response = client.post("/api/tasks/t1/resolve", json={"resolved_by": "mallory"})

    assert response.status_code == 200
    assert response.json()["resolved_by"] == "alice@example.com"


def test_without_authentication_the_body_is_kept(make_client):
    client = make_client(None)

    response = client.post("/api/tasks/t1/resolve", json={"resolved_by": "on-call"})

    assert response.json()["resolved_by"] == "on-call"
