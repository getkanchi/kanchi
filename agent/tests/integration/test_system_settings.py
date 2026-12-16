"""The installation ID (system.install_id) is not a setting the API lists, changes or deletes."""

import pytest
from sqlalchemy import select

from database import AppSettingDB
from install_identity import INSTALL_ID_KEY, ensure_install_id


@pytest.fixture
def client_and_id(make_client):
    from app import app_state

    client = make_client()
    install_id = ensure_install_id(app_state.db_manager.engine)
    return client, install_id


def stored_install_id():
    from app import app_state

    with app_state.db_manager.get_session() as session:
        return session.execute(
            select(AppSettingDB.value).where(AppSettingDB.key == INSTALL_ID_KEY)
        ).scalar_one()


def test_the_installation_id_is_not_listed_or_readable_as_a_setting(client_and_id):
    client, install_id = client_and_id

    listed = client.get("/api/config/settings")
    assert listed.status_code == 200
    keys = [item["key"] for item in listed.json()]
    assert keys, "the ordinary settings are still listed"
    assert not any(key.startswith("system.") for key in keys)
    assert install_id not in listed.text
    assert client.get(f"/api/config/settings/{INSTALL_ID_KEY}").status_code == 404


@pytest.mark.parametrize("key", [INSTALL_ID_KEY, "system.anything"])
def test_system_keys_cannot_be_changed_or_deleted(client_and_id, key):
    client, install_id = client_and_id

    changed = client.put(f"/api/config/settings/{key}", json={"value": "f" * 32})
    deleted = client.delete(f"/api/config/settings/{key}")

    for response in (changed, deleted):
        assert response.status_code == 403
        assert "installation ID" in response.json()["detail"]
    assert stored_install_id() == install_id


def test_ordinary_settings_still_change(client_and_id):
    client, _ = client_and_id
    key = "task_issue_summary.lookback_hours"

    assert client.put(f"/api/config/settings/{key}", json={"value": 12}).status_code == 200
    assert client.get(f"/api/config/settings/{key}").json()["value"] == 12


def test_settings_are_listed_by_category_with_uncategorised_ones_last(client_and_id):
    from app import app_state

    client, _ = client_and_id
    with app_state.db_manager.get_session() as session:
        session.add(AppSettingDB(key="zz.loose", value=1, value_type="number", category=None))
        session.commit()

    keys = [item["key"] for item in client.get("/api/config/settings").json()]

    assert keys[-1] == "zz.loose"
    categories = [item["category"] for item in client.get("/api/config/settings").json()]
    named = [c for c in categories if c is not None]
    assert named == sorted(named)
