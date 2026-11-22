"""Every task-action route, the deprecated ones and the task list, through create_app().

The dispatcher's Celery producer is a mock; nothing reaches a broker.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app as app_module
from config import Config
from database import DatabaseManager, TaskEventDB, TaskRerunRelationshipDB
from models import TaskEvent
from services import TaskService
from services.task_dispatcher import configure_task_dispatcher
from tests.dispatch import fake_dispatcher

BASE = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def db_manager(migrated_sqlite_url):
    manager = DatabaseManager(migrated_sqlite_url)
    with manager.get_session() as session:
        # Each test module gets one database; start every test from no tasks.
        for table in (
            "task_action_items",
            "task_actions",
            "task_rerun_relationships",
            "retry_relationships",
            "task_latest",
            "task_events",
        ):
            session.execute(text(f"DELETE FROM {table}"))
        session.commit()
        service = TaskService(session)

        def save(**fields):
            service.save_task_event(TaskEvent(hostname="w1", **fields))

        save(
            task_id="t-ok",
            task_name="tasks.ok",
            event_type="task-received",
            timestamp=BASE,
            args="(1, 'a')",
            kwargs="{'x': 1}",
        )
        save(
            task_id="t-ok",
            task_name="tasks.ok",
            event_type="task-failed",
            timestamp=BASE + timedelta(seconds=1),
        )
        save(
            task_id="t-q",
            task_name="tasks.q",
            event_type="task-sent",
            timestamp=BASE,
            args="[2]",
            kwargs="{}",
            queue="critical",
            routing_key="critical",
        )
        save(
            task_id="t-q",
            task_name="tasks.q",
            event_type="task-failed",
            timestamp=BASE + timedelta(seconds=2),
            is_orphan=True,
        )
        save(
            task_id="t-trunc",
            task_name="tasks.t",
            event_type="task-received",
            timestamp=BASE,
            args="(1, ...)",
            kwargs="{}",
        )
        # The health monitor marks orphans; saving an event does not.
        session.query(TaskEventDB).filter_by(task_id="t-q").update({"is_orphan": True})
        session.commit()
    yield manager
    manager.engine.dispose()


@pytest.fixture
def client(monkeypatch, tmp_path, migrated_sqlite_url, db_manager):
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
    return TestClient(app_module.create_app())


@pytest.fixture
def send_task():
    dispatcher, send = fake_dispatcher()
    previous = configure_task_dispatcher(dispatcher)
    yield send
    configure_task_dispatcher(previous)


def preflight(client, ids, path="/api/task-actions/rerun/preflight"):
    response = client.post(path, json={"task_ids": ids})
    assert response.status_code == 200
    return {item["task_id"]: item for item in response.json()["items"]}


def test_preflight_reports_inputs_and_queue(client, send_task):
    items = preflight(client, ["t-ok", "t-q", "t-trunc", "missing"])

    assert items["t-ok"]["review_state"] == "replayable"
    assert items["t-ok"]["baseline"]["args"] == [1, "a"]
    assert items["t-ok"]["target"]["queue"] is None
    assert items["t-ok"]["target"]["queue_source"] == "unknown"
    assert items["t-q"]["target"]["queue"] == "critical"
    assert items["t-q"]["target"]["queue_source"] == "task_sent_event"
    assert items["t-trunc"]["review_state"] == "repairable"
    assert items["t-trunc"]["required_replacements"][0]["path"] == "$.args[1]"
    assert items["missing"]["reason_code"] == "task_not_found"


def test_deprecated_preflight_answers_like_the_new_one(client, send_task):
    old = preflight(client, ["t-ok"], "/api/task-actions/preflight")
    new = preflight(client, ["t-ok"])

    assert old == new


def test_preflight_without_a_dispatcher_blocks(client):
    previous = configure_task_dispatcher(None)
    try:
        items = preflight(client, ["t-ok"])
    finally:
        configure_task_dispatcher(previous)

    assert items["t-ok"]["reason_code"] == "monitor_unavailable"


def test_submit_review_sends_and_records(client, send_task):
    items = preflight(client, ["t-ok", "t-trunc"])

    response = client.post(
        "/api/task-actions/rerun",
        json={
            "items": [
                {
                    "task_id": "t-ok",
                    "decision": "submit",
                    "fingerprint": items["t-ok"]["fingerprint"],
                    "args": [1, "b"],
                    "kwargs": {"x": 1},
                },
                {
                    "task_id": "t-trunc",
                    "decision": "user_skip",
                    "fingerprint": items["t-trunc"]["fingerprint"],
                },
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["item_created"] == 1 and body["item_skipped"] == 1
    created = next(item for item in body["items"] if item["outcome"] == "created")
    assert created["rerun_kind"] == "edited_override"
    _, sent = send_task.call_args
    assert sent["args"] == [1, "b"]
    assert sent["headers"]["kanchi_action_id"] == body["id"]

    stale = client.post(
        "/api/task-actions/rerun",
        json={
            "items": [
                {
                    "task_id": "t-ok",
                    "decision": "submit",
                    "fingerprint": "old",
                    "args": [1],
                    "kwargs": {},
                }
            ]
        },
    )
    assert stale.status_code == 422


def test_create_list_get_and_config(client, send_task):
    created = client.post("/api/task-actions", json={"action_type": "rerun", "task_ids": ["t-q"]})
    assert created.status_code == 200
    action = created.json()
    _, sent = send_task.call_args
    assert sent["queue"] == "critical"

    resolved = client.post(
        "/api/task-actions", json={"action_type": "resolve", "task_ids": ["t-ok"]}
    )
    assert resolved.json()["item_changed"] == 1

    listing = client.get("/api/task-actions").json()
    assert [entry["id"] for entry in listing["data"]][-1] == action["id"]
    assert listing["max_selection_size"] == 100
    assert client.get(f"/api/task-actions/{action['id']}").json()["id"] == action["id"]
    assert client.get("/api/task-actions/nope").status_code == 404
    assert client.get("/api/task-actions/config").json() == {"max_selection_size": 100}
    assert "initiated_session_id" not in listing["data"][0]


def test_single_task_routes(client, send_task):
    items = client.post("/api/tasks/t-ok/rerun/preflight").json()["items"]
    assert items[0]["ready"] is True

    rerun = client.post("/api/tasks/t-ok/rerun")
    assert rerun.status_code == 200
    assert rerun.json()["item_created"] == 1


def test_deprecated_retry_route_is_a_rerun_with_its_old_answer(client, send_task, db_manager):
    response = client.post("/api/tasks/t-q/retry")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["original_task_id"] == "t-q"
    assert body["task_name"] == "tasks.q"
    assert body["was_orphaned"] is True
    _, sent = send_task.call_args
    assert sent["queue"] == "critical"
    assert sent["task_id"] == body["new_task_id"]
    with db_manager.get_session() as session:
        rel = session.query(TaskRerunRelationshipDB).one()
        assert (rel.original_task_id, rel.rerun_task_id, rel.action_id) == (
            "t-q",
            body["new_task_id"],
            body["action_id"],
        )


def test_deprecated_retry_route_errors(client, send_task):
    assert client.post("/api/tasks/nope/retry").status_code == 404
    refused = client.post("/api/tasks/t-trunc/retry")
    assert refused.status_code == 422
    send_task.assert_not_called()

    previous = configure_task_dispatcher(None)
    try:
        assert client.post("/api/tasks/t-ok/retry").status_code == 500
    finally:
        configure_task_dispatcher(previous)


def test_task_list_shape(client):
    body = client.get("/api/events/recent", params={"limit": 2}).json()

    assert set(body) == {"data", "pagination"}
    assert body["pagination"] == {
        "page": 0,
        "limit": 2,
        "total": 3,
        "total_pages": 2,
        "has_next": True,
        "has_prev": False,
    }
    assert {"task_id", "args", "kwargs", "retry_of", "rerun_of"} <= set(body["data"][0])


def test_schema_types_the_task_action_routes(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]

    for path, method in [
        ("/api/task-actions/rerun/preflight", "post"),
        ("/api/task-actions/rerun", "post"),
        ("/api/task-actions", "post"),
        ("/api/task-actions", "get"),
        ("/api/task-actions/config", "get"),
        ("/api/task-actions/{action_id}", "get"),
        ("/api/tasks/{task_id}/rerun/preflight", "post"),
        ("/api/tasks/{task_id}/rerun", "post"),
    ]:
        operation = paths[path][method]
        assert "$ref" in operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert not operation.get("deprecated")
    assert paths["/api/task-actions/preflight"]["post"]["deprecated"] is True
    assert paths["/api/tasks/{task_id}/retry"]["post"]["deprecated"] is True
    recent = paths["/api/events/recent"]["get"]["responses"]["200"]["content"]
    assert recent["application/json"]["schema"]["$ref"].endswith("/TaskListResponse")
