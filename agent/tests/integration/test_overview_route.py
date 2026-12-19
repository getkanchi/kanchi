"""GET /api/tasks/overview through create_app(): the ranges it accepts and the time zone."""

import pytest


@pytest.fixture
def client(make_client):
    return make_client()


def test_thirty_days_in_local_days(client):
    response = client.get("/api/tasks/overview", params={"range": "30d", "tz": "Europe/Berlin"})

    assert response.status_code == 200
    body = response.json()
    assert body["range"] == "30d"
    assert body["timezone"] == "Europe/Berlin"
    assert body["bucket_minutes"] == 1440
    assert len(body["succeeded"]) == 30
    assert len(body["bucket_dates"]) == 30
    assert body["failed"]["history_days"] == 0
    assert body["failed"]["band"] is None
    assert body["tasks"] == []
    assert body["tasks_total"] == 0


def test_shorter_ranges_have_no_dates_and_an_unknown_zone_is_utc(client):
    response = client.get("/api/tasks/overview", params={"range": "6h", "tz": "Nowhere/Else"})

    assert response.status_code == 200
    body = response.json()
    assert body["timezone"] == "UTC"
    assert body["bucket_dates"] is None
    assert len(body["succeeded"]) == 72


@pytest.mark.parametrize(
    "params", [{"range": "90d"}, {"range": "30d", "tz": "x" * 65}], ids=["range", "tz"]
)
def test_rejects_what_it_cannot_count(client, params):
    assert client.get("/api/tasks/overview", params=params).status_code == 422
