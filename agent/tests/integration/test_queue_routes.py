"""The queue API through create_app(), with the broker faked."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import app as app_module
from queue_monitor import QueueMonitor, QueueSettings
from services.worker_activity import WorkerActivity
from tests.unit.fake_brokers import FakeRedis, celery_message


class Workers:
    def __init__(self, workers):
        self.workers = workers

    def get_workers_info(self):
        return dict(self.workers)

    def is_receiving(self):
        return True


@pytest.fixture
def client(make_client, monkeypatch):
    redis = FakeRedis()
    for i in range(4):
        redis.lpush("reports", celery_message(f"r{i}"))
    redis.lpush("default\x06\x169", celery_message("urgent"))
    workers = Workers(
        {
            "celery@w1": {
                "status": "online",
                "timestamp": datetime.now(UTC),
                "active": 1,
                "processed": 7,
            }
        }
    )

    class Inspector:
        def active_queues(self, destination=None, connection=None):
            return {"celery@w1": ["default"]}

    queue_monitor = QueueMonitor(
        QueueSettings(queues=("reports",)),
        broker_url="redis://fake",
        monitor=workers,
        inspector=Inspector(),
        connection_factory=lambda: SimpleNamespace(
            transport=SimpleNamespace(driver_type="redis"),
            default_channel=SimpleNamespace(client=redis),
            release=lambda: None,
        ),
    )
    queue_monitor.activity = WorkerActivity(queue_of_worker=queue_monitor.queue_of_worker)
    queue_monitor.poll_once()
    monkeypatch.setattr(app_module.app_state, "queue_monitor", queue_monitor)
    monkeypatch.setattr(app_module.app_state, "monitor_instance", workers)
    return make_client()


def test_queue_list(client):
    response = client.get("/api/queues")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["broker"]["role"] == "leader"
    assert body["broker"]["transport"] == "redis"
    assert body["broker"]["available"] is True
    assert "prefetched" in body["broker"]["depth_meaning"]
    queues = {queue["name"]: queue for queue in body["queues"]}
    assert queues["reports"]["depth"] == 4
    assert queues["reports"]["consumers"] == 0
    assert queues["reports"]["sources"] == ["config"]
    assert queues["default"]["depth"] == 1
    assert queues["default"]["by_priority"] == {"\x06\x169": 1}
    assert queues["default"]["workers"] == ["celery@w1"]
    assert queues["default"]["consumers"] == 1
    # Kanchi's verdict comes with each queue (services/queue_health.py).
    assert queues["reports"]["attention"] == {
        "level": "bad",
        "label": "No consumers",
        "detail": "4 messages waiting and no worker consumes this queue, so nothing will drain it.",
        "needs_attention": True,
    }


def test_one_queue_with_history(client):
    response = client.get("/api/queues/reports")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "reports"
    assert [sample["depth"] for sample in body["history"]] == [4]
    assert body["task_names"] == []
    assert body["oldest_task_id"] == "r0"


def test_unknown_queue_is_404(client):
    assert client.get("/api/queues/nope").status_code == 404


def test_workers_carry_their_queues_and_throughput(client):
    [worker] = client.get("/api/workers").json()

    assert worker["queues"] == ["default"]
    assert worker["tasks_per_minute"] == 0.0
    assert worker["active_tasks"] == 1
    assert worker["heartbeat_late"] is False
    assert worker["offline_since"] is None
    assert client.get("/api/workers/celery@w1").json()["queues"] == ["default"]


def test_an_environment_shows_the_queues_its_queue_patterns_select(client):
    environment = client.post(
        "/api/environments",
        json={"name": "Reports", "queue_patterns": ["rep*"], "worker_patterns": ["celery@w9"]},
    ).json()
    headers = {"X-Session-Id": "queues-env"}
    client.post("/api/sessions/init", headers=headers)
    selected = client.post(f"/api/sessions/me/environment/{environment['id']}", headers=headers)
    assert selected.status_code == 200, selected.text

    queues = client.get("/api/queues", headers=headers).json()["queues"]

    # Worker patterns hide no queue; "default" is not selected by "rep*".
    assert [queue["name"] for queue in queues] == ["reports"]


def test_without_a_monitor_the_api_says_it_does_not_know(make_client, monkeypatch):
    monkeypatch.setattr(app_module.app_state, "queue_monitor", None)
    client = make_client()

    queues = client.get("/api/queues").json()
    assert queues["broker"]["available"] is False
    assert queues["broker"]["role"] == "stopped"
    assert queues["queues"] == []
