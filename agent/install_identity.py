"""The installation ID: one random value per Kanchi database, made by the first start.

Processes that share a database (replicas behind one service) share the ID; separate
installations do not, even when their database URLs are spelled the same (every
docker-compose and Kubernetes install defaults to the same SQLite path). Kanchi's
stable RabbitMQ event queue is named after it, so two installations on one broker never
become competing consumers of one queue, each seeing only part of the events.

A copied database carries the ID with it (a restored backup, a staging database cloned
from production). The queue name also covers the database URL, so a copy reached by
another URL gets its own queue; a copy reached by the very same URL on the same broker
(the default SQLite path in a container, the file copied across) needs
``KANCHI_EVENT_QUEUE_NAME`` set on one of them.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.engine import Engine

from database import AppSettingDB, insert_ignoring_duplicates

logger = logging.getLogger(__name__)

INSTALL_ID_KEY = "system.install_id"


def ensure_install_id(engine: Engine) -> str:
    """The stored installation ID, created on first call.

    Two processes starting together on an empty database both try to insert; the
    database keeps one row and both read that one back.
    """
    with engine.begin() as connection:
        connection.execute(
            insert_ignoring_duplicates(AppSettingDB.__table__, engine.dialect.name, ["key"]).values(
                key=INSTALL_ID_KEY,
                value=uuid.uuid4().hex,
                value_type="string",
                label="Installation ID",
                description=(
                    "Identifies this Kanchi installation; names its event queue on RabbitMQ. "
                    "Made on first start. Changing it gives the next start a new queue."
                ),
                category="system",
            )
        )
        value = connection.execute(
            select(AppSettingDB.value).where(AppSettingDB.key == INSTALL_ID_KEY)
        ).scalar_one()
    return str(value)


def event_queue_identity(engine: Engine, database_url: str) -> str:
    """What Kanchi's event queue name is derived from (see CeleryEventMonitor.queue_name)."""
    from config import mask_sensitive_url

    return f"{ensure_install_id(engine)}|{mask_sensitive_url(database_url)}"
