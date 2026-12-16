"""Stored task data reads back the same on SQLite, PostgreSQL and MySQL.

Run on PostgreSQL or MySQL with KANCHI_TEST_DATABASE_URL (see tests/base.py). Each test
pins a difference that was found on a real server.
"""

from database import TaskEventDB, TaskRegistryDB
from services.task_registry_service import TaskRegistryService
from services.task_service import TaskService
from tests.base import DatabaseTestCase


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

    # MySQL's default collation compares case- and accent-insensitively; identifier
    # columns get a binary collation there (database.exact_string).
    def test_task_names_differing_only_in_case_are_two_tasks(self):
        registry = TaskRegistryService(self.session)
        registry.record_seen_tasks({"app.tasks.SendEmail"}, set())
        self.session.commit()
        registry.record_seen_tasks({"app.tasks.sendemail"}, set())
        self.session.commit()

        names = {row[0] for row in self.session.query(TaskRegistryDB.name)}
        self.assertEqual(names, {"app.tasks.SendEmail", "app.tasks.sendemail"})

    def test_task_names_differing_only_in_accent_are_two_tasks(self):
        registry = TaskRegistryService(self.session)
        registry.record_seen_tasks({"geo.Zürich", "geo.Zurich"}, set())
        self.session.commit()

        names = {row[0] for row in self.session.query(TaskRegistryDB.name)}
        self.assertEqual(names, {"geo.Zürich", "geo.Zurich"})

    def test_task_filter_matches_the_exact_name(self):
        self.save(task_id="upper", task_name="app.tasks.SendEmail")
        self.save(task_id="lower", task_name="app.tasks.sendemail")
        self.save(task_id="accent", task_name="app.tasks.sendémail")

        service = TaskService(self.session)
        for name, task_id in (
            ("app.tasks.SendEmail", "upper"),
            ("app.tasks.sendemail", "lower"),
            ("app.tasks.sendémail", "accent"),
        ):
            page = service.get_recent_events(filters=f"task:is:{name}")
            self.assertEqual([event.task_id for event in page["data"]], [task_id], name)
        # "contains" searches, and searches stay case-insensitive.
        page = service.get_recent_events(filters="task:contains:SENDEMAIL")
        self.assertEqual({event.task_id for event in page["data"]}, {"upper", "lower"})

    def test_worker_filter_matches_the_exact_host(self):
        self.save(task_id="upper", hostname="celery@Worker-1")
        self.save(task_id="lower", hostname="celery@worker-1")

        service = TaskService(self.session)
        for host, task_id in (("celery@Worker-1", "upper"), ("celery@worker-1", "lower")):
            page = service.get_recent_events(filters=f"worker:is:{host}")
            self.assertEqual([event.task_id for event in page["data"]], [task_id], host)
            page = service.get_recent_events(filters=f"worker:in:{host}")
            self.assertEqual([event.task_id for event in page["data"]], [task_id], host)
