"""Ask workers over Celery's remote control which queues they consume.

``inspect`` is a broadcast: Kanchi publishes a request and collects the replies that arrive
within ``timeout`` seconds. A worker that is busy, blocked or gone does not answer, and a
broker without workers answers nothing; every method returns ``None`` for "no answer" and
never takes longer than about the timeout. Callers run it on their own thread, never on the
event receiver's, so a slow broadcast cannot hold up ingest.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

logger = logging.getLogger(__name__)


def build_control_app(broker_url: str) -> Any:
    """A Celery app of Kanchi's own for remote control (JSON only)."""
    from celery import Celery

    app = Celery("kanchi-inspect", broker=broker_url, set_as_current=False)
    app.conf.update(
        accept_content=["json"],
        task_serializer="json",
        result_serializer="json",
        # Fail fast while the broker is down; the caller retries on its next round.
        broker_connection_timeout=5,
        broker_connection_retry=False,
        broker_connection_max_retries=0,
    )
    return app


class WorkerInspector:
    def __init__(
        self,
        app: Any | None = None,
        *,
        app_factory: Callable[[], Any] | None = None,
        timeout: float = 2.0,
    ):
        self._app = app
        self._app_factory = app_factory
        self.timeout = timeout

    @property
    def app(self) -> Any:
        if self._app is None:
            if self._app_factory is None:
                raise RuntimeError("No Celery app for remote control")
            self._app = self._app_factory()
        return self._app

    def _inspect(self, destination: Iterable[str] | None, connection: Any = None) -> Any:
        hosts = list(destination) if destination is not None else None
        return self.app.control.inspect(
            timeout=self.timeout, destination=hosts or None, connection=connection
        )

    def active_queues(
        self, destination: Iterable[str] | None = None, connection: Any = None
    ) -> dict[str, list[str]] | None:
        """{hostname: [queue names]} for the workers that answered, or None for no answer."""
        replies = self._inspect(destination, connection).active_queues()
        if not replies:
            return None
        result: dict[str, list[str]] = {}
        for hostname, queues in replies.items():
            if not isinstance(queues, list):
                continue
            result[hostname] = [
                str(queue["name"])
                for queue in queues
                if isinstance(queue, dict) and queue.get("name")
            ]
        return result
