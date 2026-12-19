"""A new browser session starts in the default environment; a choice made later is kept."""

from models import EnvironmentCreate
from services.environment_service import EnvironmentService, default_environment_id
from services.session_service import SessionService
from tests.base import DatabaseTestCase


class TestDefaultEnvironment(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.environments = EnvironmentService(self.session)
        self.sessions = SessionService(self.session)

    def test_without_a_default_a_new_session_shows_everything(self):
        self.environments.create_environment(EnvironmentCreate(name="Staging"))

        self.assertIsNone(default_environment_id(self.session))
        created = self.sessions.get_or_create_session("browser-1")
        self.assertIsNone(created.active_environment_id)

    def test_a_new_session_starts_in_the_default(self):
        self.environments.create_environment(EnvironmentCreate(name="Staging"))
        production = self.environments.create_environment(
            EnvironmentCreate(name="Production", queue_patterns=["prod-*"], is_default=True)
        )

        created = self.sessions.get_or_create_session("browser-1")
        self.assertEqual(created.active_environment_id, production.id)

    def test_an_existing_session_keeps_all_environments(self):
        production = self.environments.create_environment(
            EnvironmentCreate(name="Production", is_default=True)
        )
        created = self.sessions.get_or_create_session("browser-1")
        self.assertEqual(created.active_environment_id, production.id)
        # Someone picks "All environments".
        self.sessions.set_active_environment("browser-1", None)

        again = self.sessions.get_or_create_session("browser-1")
        self.assertIsNone(again.active_environment_id)
