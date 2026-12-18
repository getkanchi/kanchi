"""The task list caps its page size and only sorts by known columns."""

import pytest
from fastapi.testclient import TestClient

import app as app_module
from config import Config
from database import DatabaseManager


@pytest.fixture
def client(monkeypatch, tmp_path, migrated_sqlite_url):
    config = Config(
        database_url=migrated_sqlite_url,
        auth_enabled=False,
        allowed_hosts=[],
        allowed_origins=[],
        frontend_dist_dir=str(tmp_path / "no-ui"),
    )
    db_manager = DatabaseManager(migrated_sqlite_url)

    class FixedConfig:
        @staticmethod
        def from_env():
            return config

    monkeypatch.setattr(app_module, "Config", FixedConfig)
    monkeypatch.setattr(app_module.app_state, "config", config)
    monkeypatch.setattr(app_module.app_state, "db_manager", db_manager)
    yield TestClient(app_module.create_app())
    db_manager.engine.dispose()


def test_limit_is_capped(client):
    response = client.get("/api/events/recent", params={"limit": 1_000_000})

    assert response.status_code == 200
    assert response.json()["pagination"]["limit"] == 1000


@pytest.mark.parametrize("sort_by", ["__class__", "metadata", "registry", "args"])
def test_unknown_sort_column_is_rejected(client, sort_by):
    response = client.get("/api/events/recent", params={"sort_by": sort_by})

    assert response.status_code == 400


def test_known_sort_column_is_accepted(client):
    response = client.get("/api/events/recent", params={"sort_by": "runtime", "sort_order": "asc"})

    assert response.status_code == 200
