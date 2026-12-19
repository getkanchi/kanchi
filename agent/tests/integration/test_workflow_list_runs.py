"""The workflow list carries each workflow's latest runs, for the marks and the opening sentence."""

from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture
def client(make_client):
    return make_client()


def create(client, name):
    body = {
        "name": name,
        "trigger": {"type": "task.failed"},
        "actions": [{"type": "task.retry", "params": {}}],
    }
    response = client.post("/api/workflows", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_list_has_the_latest_sixteen_runs_newest_first(client):
    import app as app_module
    from database import WorkflowExecutionDB

    busy = create(client, "busy")
    idle = create(client, "idle")
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    with app_module.app_state.db_manager.get_session() as session:
        for minute in range(20):
            failed = minute == 19
            session.add(
                WorkflowExecutionDB(
                    workflow_id=busy,
                    trigger_type="task.failed",
                    trigger_event={},
                    status="failed" if failed else "completed",
                    error_message=("x" * 400) if failed else None,
                    triggered_at=now - timedelta(minutes=20 - minute),
                )
            )
        session.commit()

    listed = {w["name"]: w for w in client.get("/api/workflows").json()}

    runs = listed["busy"]["recent_runs"]
    assert len(runs) == 16
    assert runs[0]["status"] == "failed"
    assert len(runs[0]["error_message"]) == 300
    assert all(run["status"] == "completed" for run in runs[1:])
    stamps = [run["triggered_at"] for run in runs]
    assert stamps == sorted(stamps, reverse=True)
    assert listed["idle"]["recent_runs"] == []
    # A single workflow is read without them.
    assert "recent_runs" not in client.get(f"/api/workflows/{idle}").json()
