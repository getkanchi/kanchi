"""/api/health tells the truth about the event consumer and leaks no credentials."""

import time
from datetime import datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import app as app_module
from config import Config
from database import DatabaseManager

FAILOVER_BROKER = "amqp://kanchi:first-secret@rabbit1//;amqp://kanchi:second-secret@rabbit2//"


@pytest.fixture
def client(monkeypatch, tmp_path, migrated_database_url):
    config = Config(
        database_url=migrated_database_url,
        broker_url=FAILOVER_BROKER,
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


def attach_monitor(monkeypatch, *, thread_alive=True, consuming=True, last_event_at=None):
    monitor = Mock()
    monitor.broker_url = FAILOVER_BROKER
    monitor.is_consuming.return_value = consuming
    monitor.last_event_at = last_event_at
    monitor.get_workers_info.return_value = {
        "celery@a": {"status": "online"},
        "celery@b": {"status": "offline"},
        "celery@c": {"status": "online"},
    }
    thread = Mock()
    thread.is_alive.return_value = thread_alive
    monkeypatch.setattr(app_module.app_state, "monitor_instance", monitor)
    monkeypatch.setattr(app_module.app_state, "monitor_thread", thread)


def test_public_health_contract_while_consuming(client, monkeypatch):
    received = time.time() - 5
    attach_monitor(monkeypatch, last_event_at=received)

    body = client.get("/api/health").json()

    assert body["status"] == "healthy"
    assert body["monitor_running"] is True
    assert body["broker_connected"] is True
    assert body["workers_online"] == 2
    parsed = datetime.fromisoformat(body["last_event_at"])
    assert parsed.utcoffset().total_seconds() == 0
    assert abs(parsed.timestamp() - received) < 0.001


def test_public_health_leaks_no_broker_url_or_platform(client, monkeypatch):
    attach_monitor(monkeypatch)
    body = client.get("/api/health").json()

    for field in ("broker_url", "database_url", "platform", "system", "python_version"):
        assert field not in body
    assert "secret" not in str(body)


def test_live_thread_that_is_not_consuming_is_degraded(client, monkeypatch):
    # Before, monitor_running was true whenever the thread object was alive, even while
    # it was failing to reach the broker.
    attach_monitor(monkeypatch, consuming=False)
    body = client.get("/api/health").json()

    assert body["status"] == "degraded"
    assert body["monitor_running"] is False
    assert body["broker_connected"] is False
    assert body["last_event_at"] is None


def test_details_mask_every_failover_password(client, monkeypatch):
    attach_monitor(monkeypatch)
    body = client.get("/api/health/details").json()

    assert body["broker_url"] == ("amqp://kanchi:******@rabbit1//;amqp://kanchi:******@rabbit2//")
    assert "secret" not in str(body)
    assert body["total_tasks_processed"] == 0
    assert body["first_task_at"] is None


def attach_ingest(monkeypatch, *, falling_behind=None):
    from ingest_pipeline import IngestPipeline, IngestSettings
    from ingest_supervisor import IngestLeadership, IngestSupervisor

    monitor = app_module.app_state.monitor_instance
    monitor.stable_queue_name.return_value = None
    monitor.reconnects = 2
    pipeline = IngestPipeline(lambda batch: len(batch), IngestSettings(queue_size=50))
    pipeline.falling_behind = lambda: falling_behind
    leadership = IngestLeadership(Mock(dialect=Mock(name="sqlite")))
    leadership.dialect = "sqlite"
    supervisor = IngestSupervisor(monitor, pipeline, leadership)
    supervisor.role = IngestSupervisor.ROLE_LEADER
    supervisor.monitor_thread = app_module.app_state.monitor_thread
    monkeypatch.setattr(app_module.app_state, "ingest", supervisor)
    return supervisor


def test_health_is_degraded_while_ingest_falls_behind(client, monkeypatch):
    attach_monitor(monkeypatch)
    attach_ingest(monkeypatch, falling_behind="queue_full")

    body = client.get("/api/health").json()

    assert body["status"] == "degraded"
    # The consumer itself is attached: these keep their meaning.
    assert body["monitor_running"] is True
    assert body["broker_connected"] is True


def test_health_is_healthy_while_ingest_keeps_up(client, monkeypatch):
    attach_monitor(monkeypatch)
    attach_ingest(monkeypatch)
    assert client.get("/api/health").json()["status"] == "healthy"


def test_health_details_report_the_pipeline(client, monkeypatch):
    attach_monitor(monkeypatch)
    attach_ingest(monkeypatch)

    ingest = client.get("/api/health/details").json()["ingest"]

    assert ingest["role"] == "leader"
    assert ingest["queue_depth"] == 0
    assert ingest["queue_capacity"] == 50
    assert ingest["receiver_reconnects"] == 2
    assert ingest["events_dropped"] == {}
    assert ingest["event_queue"] is None
    assert {"lag_seconds", "oldest_wait_seconds", "last_commit_at", "falling_behind"} <= set(ingest)


def metric(client, name):
    for line in client.get("/metrics").text.splitlines():
        if line.startswith(f"{name} "):
            return float(line.split()[1])
    raise AssertionError(f"{name} not exposed")


@pytest.mark.parametrize(
    ("thread_alive", "consuming", "expected"),
    [(True, True, 1.0), (True, False, 0.0), (False, True, 0.0)],
)
def test_metrics_say_whether_the_broker_is_connected_as_health_does(
    client, monkeypatch, thread_alive, consuming, expected
):
    attach_monitor(monkeypatch, thread_alive=thread_alive, consuming=consuming)

    assert metric(client, "kanchi_broker_connected") == expected
    assert client.get("/api/health").json()["broker_connected"] is bool(expected)


def test_metrics_show_how_long_the_oldest_event_has_waited(client, monkeypatch):
    attach_monitor(monkeypatch)
    supervisor = attach_ingest(monkeypatch)
    assert metric(client, "kanchi_ingest_oldest_wait_seconds") == 0.0

    # The writer is not running, so a submitted event waits; the gauge grows with it.
    from services.ingest_service import Envelope

    supervisor.pipeline.submit(
        Envelope(item={"type": "task-received"}, received_at=time.time() - 90)
    )
    waited = metric(client, "kanchi_ingest_oldest_wait_seconds")
    assert 89 < waited < 120
    assert metric(client, "kanchi_ingest_leader") in (0.0, 1.0)
