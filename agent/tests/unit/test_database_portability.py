"""Stored task data reads back the same on SQLite, PostgreSQL and MySQL.

Run on PostgreSQL or MySQL with KANCHI_TEST_DATABASE_URL (see tests/base.py). Each test
pins a difference that was found on a real server.
"""

import os

import pytest

from database import TaskEventDB, TaskRegistryDB
from services.task_registry_service import TaskRegistryService
from services.task_service import TaskService
from tests.base import DatabaseTestCase

ON_MYSQL = os.environ.get("KANCHI_TEST_DATABASE_URL", "").startswith(("mysql", "mariadb"))


class TestDatabasePortability(DatabaseTestCase):
    def save(self, **fields):
        return TaskService(self.session).save_task_event(self.create_task_event(**fields))

    def test_long_traceback_and_exception_are_stored(self):
        # MySQL's TEXT holds 64 KB; a longer traceback made the event fail to save.
        traceback = "Traceback (most recent call last):\n" + "  File x, line 1\n" * 6000
        exception = "ValueError: " + "y" * 70_000
        self.save(
            task_id="long", event_type="task-failed", traceback=traceback, exception=exception
        )

        stored = self.session.query(TaskEventDB).filter_by(task_id="long").one()
        self.assertGreater(len(traceback), 65_535)
        self.assertEqual(stored.traceback, traceback)
        self.assertEqual(stored.exception, exception)

    def test_runtime_keeps_double_precision(self):
        # MySQL's FLOAT is single precision and returned 1234.57.
        self.save(task_id="runtime", event_type="task-succeeded", runtime=1234.56789)

        stored = self.session.query(TaskEventDB).filter_by(task_id="runtime").one()
        self.assertEqual(stored.runtime, 1234.56789)

    def test_search_finds_non_ascii_arguments(self):
        # JSON was written with ensure_ascii, so SQLite and PostgreSQL stored "Z\\u00fcrich"
        # and the search found the task only on MySQL.
        self.save(task_id="unicode", args=["日本"], kwargs={"city": "Zürich"})
        self.save(task_id="ascii", args=[1], kwargs={"city": "Bern"})

        service = TaskService(self.session)
        for term in ("Zürich", "日本"):
            page = service.get_recent_events(search=term)
            self.assertEqual([event.task_id for event in page["data"]], ["unicode"], term)

    @pytest.mark.xfail(
        ON_MYSQL,
        strict=True,
        reason="MySQL's default collation (utf8mb4_0900_ai_ci) compares case- and "
        "accent-insensitively, so task names differing only in case are one task there",
    )
    def test_task_names_differing_only_in_case_are_two_tasks(self):
        registry = TaskRegistryService(self.session)
        registry.record_seen_tasks({"app.tasks.SendEmail"}, set())
        self.session.commit()
        registry.record_seen_tasks({"app.tasks.sendemail"}, set())
        self.session.commit()

        names = {row[0] for row in self.session.query(TaskRegistryDB.name)}
        self.assertEqual(names, {"app.tasks.SendEmail", "app.tasks.sendemail"})
