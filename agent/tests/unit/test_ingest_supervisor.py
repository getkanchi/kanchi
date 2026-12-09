"""One process ingests; stopping it ends the receiver, flushes the queue, frees the lock."""

import os
import time
from unittest.mock import Mock

import pytest

from database import DatabaseManager
from event_handler import EventHandler
from ingest_pipeline import IngestPipeline, IngestSettings
from ingest_supervisor import IngestLeadership, IngestSupervisor
from monitor import CeleryEventMonitor
from tests.scratch_database import scratch_database


def test_sqlite_always_leads(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 'lead.db'}")
    first, second = IngestLeadership(db.engine), IngestLeadership(db.engine)
    assert not first.supported
    assert first.try_acquire() and second.try_acquire()
    assert first.still_held()


@pytest.mark.skipif(
    not os.getenv("KANCHI_TEST_DATABASE_URL", "").startswith(("postgresql", "mysql")),
    reason="needs KANCHI_TEST_DATABASE_URL pointing at PostgreSQL or MySQL",
)
def test_only_one_process_holds_the_lock(tmp_path):
    # Two engines stand in for two processes.
    first_db = DatabaseManager(os.environ["KANCHI_TEST_DATABASE_URL"])
    second_db = DatabaseManager(os.environ["KANCHI_TEST_DATABASE_URL"])
    first, second = IngestLeadership(first_db.engine), IngestLeadership(second_db.engine)
    try:
        assert first.try_acquire()
        assert first.still_held()
        assert not second.try_acquire()

        first.release()
        assert second.try_acquire()
        assert not first.try_acquire()

        # The holder's connection dies: the lock goes with it.
        second._connection.invalidate()
        assert not second.still_held()
        assert first.try_acquire()
    finally:
        first.release()
        second.release()
        first_db.engine.dispose()
        second_db.engine.dispose()


@pytest.mark.skipif(
    not os.getenv("KANCHI_TEST_DATABASE_URL", "").startswith("mysql"),
    reason="needs KANCHI_TEST_DATABASE_URL pointing at MySQL",
)
def test_installs_with_their_own_mysql_databases_each_lead():
    # MySQL's named locks belong to the server: two installations with separate databases
    # on one server must not make one of them wait for ever.
    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    url = make_url(os.environ["KANCHI_TEST_DATABASE_URL"])
    other_name = f"{url.database}_other_install"
    first_db = DatabaseManager(url.render_as_string(hide_password=False))
    with first_db.engine.begin() as connection:
        connection.execute(text(f"CREATE DATABASE IF NOT EXISTS `{other_name}`"))
    second_db = DatabaseManager(url.set(database=other_name).render_as_string(hide_password=False))
    first, second = IngestLeadership(first_db.engine), IngestLeadership(second_db.engine)
    try:
        assert first.try_acquire()
        assert second.try_acquire()
    finally:
        first.release()
        second.release()
        second_db.engine.dispose()
        with first_db.engine.begin() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS `{other_name}`"))
        first_db.engine.dispose()


def test_standby_takes_over_when_the_leader_lets_go():
    monitor = Mock()
    leadership = Mock(supported=True, dialect="postgresql")
    leadership.try_acquire.side_effect = [False, True]
    leadership.still_held.return_value = True
    pipeline = Mock()
    supervisor = IngestSupervisor(monitor, pipeline, leadership, check_interval=0.05)

    supervisor.start()
    assert supervisor.role == IngestSupervisor.ROLE_STANDBY
    monitor.start_monitoring.assert_not_called()

    deadline = time.monotonic() + 2
    while supervisor.role != IngestSupervisor.ROLE_LEADER and time.monotonic() < deadline:
        time.sleep(0.02)
    assert supervisor.role == IngestSupervisor.ROLE_LEADER
    supervisor.stop()
    monitor.rearm.assert_called_once()
    leadership.release.assert_called_once()


def test_stop_ends_a_live_receiver_and_flushes(tmp_path):
    db = scratch_database(tmp_path, "stop")
    handler = EventHandler(db, Mock(), None)
    settings = IngestSettings(batch_wait_seconds=5)
    monitor = CeleryEventMonitor(broker_url="memory://", settings=settings)
    pipeline = IngestPipeline(handler.process_batch, settings)
    monitor.set_pipeline(pipeline)
    supervisor = IngestSupervisor(monitor, pipeline, IngestLeadership(db.engine))
    supervisor.start()
    deadline = time.monotonic() + 5
    while not monitor.is_consuming() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert monitor.is_consuming()

    now = time.time()
    monitor._handle_task_event(
        {
            "type": "task-received",
            "uuid": "t1",
            "name": "app.x",
            "hostname": "celery@w1",
            "timestamp": now,
            "local_received": now,
            "clock": 1,
        }
    )
    started = time.monotonic()
    assert supervisor.stop()
    assert time.monotonic() - started < 3
    assert not supervisor.receiver_running()
    from database import TaskEventDB

    with db.get_session() as session:
        assert session.query(TaskEventDB).count() == 1
    db.engine.dispose()
