"""The installation ID names Kanchi's RabbitMQ event queue (install_identity.py)."""

import os

import pytest

from database import Base, DatabaseManager, create_database_engine
from ingest_pipeline import IngestSettings
from ingest_supervisor import mysql_lock_name
from install_identity import INSTALL_ID_KEY, ensure_install_id, event_queue_identity
from monitor import CeleryEventMonitor

RABBIT = "amqp://guest:guest@rabbit:5672//"


def queue_name(engine, url, settings=None):
    monitor = CeleryEventMonitor(
        broker_url=RABBIT,
        settings=settings or IngestSettings(),
        queue_identity=event_queue_identity(engine, url),
    )
    return monitor.stable_queue_name()


def sqlite_engine(directory):
    engine = create_database_engine(f"sqlite:///{directory}/kanchi.db")
    Base.metadata.create_all(engine)
    return engine


def test_installs_with_the_same_database_url_get_their_own_queue(tmp_path, monkeypatch):
    # Every container defaults to sqlite:///kanchi.db; two installs on one broker (staging
    # and production, or a laptop next to production) used to share the queue and split
    # the events between them.
    names = []
    for install in ("staging", "production"):
        (tmp_path / install).mkdir()
        monkeypatch.chdir(tmp_path / install)
        engine = create_database_engine("sqlite:///kanchi.db")
        Base.metadata.create_all(engine)
        names.append(queue_name(engine, "sqlite:///kanchi.db"))
        engine.dispose()
    assert names[0] and names[1]
    assert names[0] != names[1]


def test_processes_sharing_a_database_share_the_queue(tmp_path):
    first, second = sqlite_engine(tmp_path), sqlite_engine(tmp_path)
    url = f"sqlite:///{tmp_path}/kanchi.db"
    assert queue_name(first, url) == queue_name(second, url) == queue_name(first, url)


def test_the_id_is_made_once_and_stored(tmp_path):
    engine = sqlite_engine(tmp_path)
    install_id = ensure_install_id(engine)
    assert len(install_id) == 32
    assert ensure_install_id(engine) == install_id
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM app_settings WHERE key = ?", (INSTALL_ID_KEY,)
        ).scalar()
    assert rows == 1


def test_a_copy_reached_by_another_url_gets_its_own_queue(tmp_path):
    # A restored backup carries the ID; its different URL still separates the queues.
    engine = sqlite_engine(tmp_path)
    assert queue_name(engine, "postgresql://kanchi@prod-db/kanchi") != queue_name(
        engine, "postgresql://kanchi@staging-db/kanchi"
    )


def test_the_queue_name_can_be_set(tmp_path):
    engine = sqlite_engine(tmp_path)
    settings = IngestSettings(event_queue_name="kanchi-staging")
    assert queue_name(engine, "sqlite:///kanchi.db", settings) == "celeryev.kanchi-staging"


def test_the_queue_name_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("KANCHI_EVENT_QUEUE_NAME", " kanchi-staging ")
    assert IngestSettings.from_env().event_queue_name == "kanchi-staging"
    monkeypatch.setenv("KANCHI_EVENT_QUEUE_NAME", "")
    assert IngestSettings.from_env().event_queue_name is None


def test_mysql_lock_names_belong_to_one_database():
    assert mysql_lock_name("kanchi_staging") != mysql_lock_name("kanchi_production")
    assert mysql_lock_name("kanchi") == mysql_lock_name("kanchi")
    assert len(mysql_lock_name("x" * 200)) <= 64


@pytest.mark.skipif(
    not os.getenv("KANCHI_TEST_DATABASE_URL", "").startswith(("postgresql", "mysql")),
    reason="needs KANCHI_TEST_DATABASE_URL pointing at PostgreSQL or MySQL",
)
def test_concurrent_first_starts_agree_on_one_id():
    url = os.environ["KANCHI_TEST_DATABASE_URL"]
    first, second = DatabaseManager(url), DatabaseManager(url)
    Base.metadata.create_all(first.engine)
    try:
        assert ensure_install_id(first.engine) == ensure_install_id(second.engine)
    finally:
        Base.metadata.drop_all(first.engine)
        first.engine.dispose()
        second.engine.dispose()
