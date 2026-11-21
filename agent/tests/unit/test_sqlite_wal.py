"""SQLite runs in write-ahead-log mode so readers do not stall event ingest."""

import threading

from sqlalchemy import text

from database import Base, DatabaseManager, TaskEventDB, utc_now


def test_sqlite_connections_use_wal_and_normal_sync(tmp_path):
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'wal.db'}")
    try:
        with manager.engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
            # 1 = NORMAL
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar() == 1
    finally:
        manager.engine.dispose()


def test_open_read_transaction_does_not_block_a_write(tmp_path):
    manager = DatabaseManager(f"sqlite:///{tmp_path / 'wal.db'}")
    Base.metadata.create_all(manager.engine)
    try:
        reader = manager.engine.connect()
        reader.exec_driver_sql("BEGIN")
        reader.execute(text("SELECT COUNT(*) FROM task_events")).scalar()

        done = threading.Event()

        def write():
            with manager.get_session() as session:
                session.add(TaskEventDB(task_id="t1", event_type="task-sent", timestamp=utc_now()))
            done.set()

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        # In rollback-journal mode the commit waits for the reader's shared lock
        # (up to the 30 s busy timeout); in WAL mode it goes through at once.
        assert done.wait(timeout=5), "write was blocked by an open read transaction"
        reader.exec_driver_sql("ROLLBACK")
        reader.close()
    finally:
        manager.engine.dispose()
