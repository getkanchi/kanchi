"""Service for managing environment filters."""

import fnmatch
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import desc
from sqlalchemy.orm import Session

from database import EnvironmentDB
from models import EnvironmentCreate, EnvironmentResponse, EnvironmentUpdate
from services.name_conflict import commit_unique_name

logger = logging.getLogger(__name__)


def default_environment_id(session: Session) -> str | None:
    """The environment a new browser session starts in: the one marked default, if any.

    Only a session's first visit uses it. Choosing "All environments" later is kept, so the
    default never overrides a choice someone made.
    """
    row = session.query(EnvironmentDB.id).filter(EnvironmentDB.is_default.is_(True)).first()
    return row[0] if row else None


class EnvironmentService:
    """Service for environment filter operations."""

    def __init__(self, session: Session):
        self.session = session

    def create_environment(self, env_create: EnvironmentCreate) -> EnvironmentResponse:
        """Create a new environment."""
        env_id = str(uuid.uuid4())

        if env_create.is_default:
            self._unset_all_defaults()

        env_db = EnvironmentDB(
            id=env_id,
            name=env_create.name,
            description=env_create.description,
            queue_patterns=env_create.queue_patterns,
            worker_patterns=env_create.worker_patterns,
            is_default=env_create.is_default,
            is_active=False,  # Deprecated: kept for database compatibility only
        )

        self.session.add(env_db)
        commit_unique_name(self.session, "An environment", env_create.name)
        self.session.refresh(env_db)

        logger.info(f"Created environment: {env_create.name}")
        return EnvironmentResponse.model_validate(env_db)

    def list_environments(self) -> list[EnvironmentResponse]:
        """List all environments."""
        envs = (
            self.session.query(EnvironmentDB)
            .order_by(desc(EnvironmentDB.is_default), EnvironmentDB.name)
            .all()
        )
        return [EnvironmentResponse.model_validate(env) for env in envs]

    def get_environment(self, env_id: str) -> EnvironmentResponse | None:
        """Get environment by ID."""
        env = self.session.query(EnvironmentDB).filter(EnvironmentDB.id == env_id).first()
        if env:
            return EnvironmentResponse.model_validate(env)
        return None

    def update_environment(
        self, env_id: str, env_update: EnvironmentUpdate
    ) -> EnvironmentResponse | None:
        """Update an environment."""
        env = self.session.query(EnvironmentDB).filter(EnvironmentDB.id == env_id).first()
        if not env:
            return None

        if env_update.is_default is True:
            self._unset_all_defaults()

        if env_update.name is not None:
            env.name = env_update.name
        if env_update.description is not None:
            env.description = env_update.description
        if env_update.queue_patterns is not None:
            env.queue_patterns = env_update.queue_patterns
        if env_update.worker_patterns is not None:
            env.worker_patterns = env_update.worker_patterns
        if env_update.is_default is not None:
            env.is_default = env_update.is_default

        env.updated_at = datetime.now(UTC)

        commit_unique_name(self.session, "An environment", env.name)
        self.session.refresh(env)

        logger.info(f"Updated environment: {env.name}")
        return EnvironmentResponse.model_validate(env)

    def delete_environment(self, env_id: str) -> bool:
        """Delete an environment."""
        env = self.session.query(EnvironmentDB).filter(EnvironmentDB.id == env_id).first()
        if not env:
            return False

        self.session.delete(env)
        self.session.commit()

        logger.info(f"Deleted environment: {env.name}")
        return True

    def _unset_all_defaults(self):
        """Unset default flag on all environments."""
        self.session.query(EnvironmentDB).update({EnvironmentDB.is_default: False})

    @staticmethod
    def matches_patterns(value: str, patterns: list[str]) -> bool:
        """
        Check if a value matches any of the wildcard patterns.

        Args:
            value: The value to check (e.g., queue name or worker hostname)
            patterns: List of wildcard patterns (e.g., ["prod-*", "staging-?"])

        Returns:
            True if value matches any pattern, False otherwise
        """
        if not patterns:
            return True  # Empty patterns = match all

        for pattern in patterns:
            if fnmatch.fnmatch(value, pattern):
                return True
        return False

    def should_include_event(
        self,
        queue_name: str | None = None,
        worker_hostname: str | None = None,
        env: EnvironmentResponse | None = None,
    ) -> bool:
        """
        Check if an event should be included based on environment filters.

        Args:
            queue_name: The queue name from the task event
            worker_hostname: The worker hostname from the task event
            env: Environment to check against (must be provided)

        Returns:
            True if the event should be included, False if it should be filtered out
        """
        if not env:
            return True

        if queue_name and env.queue_patterns:
            if not self.matches_patterns(queue_name, env.queue_patterns):
                return False

        if worker_hostname and env.worker_patterns:
            if not self.matches_patterns(worker_hostname, env.worker_patterns):
                return False

        return True
