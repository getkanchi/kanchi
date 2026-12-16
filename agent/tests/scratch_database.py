"""A scratch database for tests that exercise SQL: SQLite by default.

Set KANCHI_TEST_DATABASE_URL to run them on PostgreSQL or MySQL; the tables are dropped
and created again for every test.
"""

import os

from database import Base, DatabaseManager


def scratch_database(tmp_path, name: str = "scratch") -> DatabaseManager:
    url = os.getenv("KANCHI_TEST_DATABASE_URL")
    db = DatabaseManager(url or f"sqlite:///{tmp_path / f'{name}.db'}")
    if url:
        Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    return db
