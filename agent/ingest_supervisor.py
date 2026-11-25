"""Starts, stops and supervises ingest: the leader lock, the receiver thread, the writer.

Two Kanchi processes against one broker and one database would each receive every
event, store it twice, count statistics twice and run workflows twice. Until events get
an idempotency key in the schema, only one process ingests: the one holding a database
lock (a session advisory lock on PostgreSQL, ``GET_LOCK`` on MySQL). The others serve
the API and retry the lock every ``check_interval`` seconds, so one takes over when the
leader goes away. SQLite has no such lock, and two processes on one SQLite file are not
supported anyway: there the process always ingests.

Shutdown order: stop the receiver (the capture loop ends within a second), write what is
queued, release the lock.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from typing import Any

from sqlalchemy import text

from metrics import ingest_metrics

logger = logging.getLogger(__name__)

LOCK_NAME = "kanchi_ingest"
# PostgreSQL advisory locks take a bigint key. They belong to one database, so separate
# Kanchi databases on one server never meet.
_PG_LOCK_KEY = int.from_bytes(hashlib.sha256(LOCK_NAME.encode()).digest()[:8], "big", signed=True)


def mysql_lock_name(database: str | None) -> str:
    """The ``GET_LOCK`` name for one database.

    MySQL's named locks belong to the whole server, so the name carries the database:
    two installations with their own databases on one server must not wait for each
    other. At most 64 characters.
    """
    digest = hashlib.sha256((database or "").encode()).hexdigest()[:16]
    return f"{LOCK_NAME}:{digest}"


class IngestLeadership:
    """The database lock that makes one process the ingester."""

    def __init__(self, engine):
        self.engine = engine
        self.dialect = engine.dialect.name
        self.lock_name = (
            mysql_lock_name(engine.url.database)
            if self.dialect in ("mysql", "mariadb")
            else LOCK_NAME
        )
        self._connection = None

    @property
    def supported(self) -> bool:
        return self.dialect in ("postgresql", "mysql", "mariadb")

    @property
    def held(self) -> bool:
        return self._connection is not None or not self.supported

    def try_acquire(self) -> bool:
        if not self.supported:
            return True
        if self._connection is not None:
            return True
        connection = self.engine.connect()
        try:
            if self.dialect == "postgresql":
                acquired = connection.execute(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": _PG_LOCK_KEY}
                ).scalar()
            else:
                acquired = connection.execute(
                    text("SELECT GET_LOCK(:name, 0)"), {"name": self.lock_name}
                ).scalar()
            # End the implicit transaction; a session lock outlives it.
            connection.commit()
        except Exception:
            connection.close()
            raise
        if acquired:
            self._connection = connection
            return True
        connection.close()
        return False

    def still_held(self) -> bool:
        """False when the connection holding the lock is gone (and with it the lock)."""
        if not self.supported:
            return True
        if self._connection is None:
            return False
        try:
            # Ask whether this session holds the lock: SQLAlchemy reconnects silently
            # after a dropped connection, and the new session holds nothing.
            if self.dialect == "postgresql":
                unsigned = _PG_LOCK_KEY & 0xFFFFFFFFFFFFFFFF
                held = self._connection.execute(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' "
                        "AND pid = pg_backend_pid() AND granted AND classid = :high "
                        "AND objid = :low AND objsubid = 1)"
                    ),
                    {"high": unsigned >> 32, "low": unsigned & 0xFFFFFFFF},
                ).scalar()
            else:
                held = self._connection.execute(
                    text("SELECT IS_USED_LOCK(:name) = CONNECTION_ID()"), {"name": self.lock_name}
                ).scalar()
            self._connection.commit()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Lost the connection holding the ingest lock: %s", exc)
            self._discard()
            return False
        if not held:
            logger.error("The ingest lock is no longer held by this process")
            self._discard()
            return False
        return True

    def release(self) -> None:
        if self._connection is None:
            return
        try:
            if self.dialect == "postgresql":
                self._connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": _PG_LOCK_KEY}
                )
            else:
                self._connection.execute(
                    text("SELECT RELEASE_LOCK(:name)"), {"name": self.lock_name}
                )
            self._connection.commit()
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("Could not release the ingest lock cleanly: %s", exc)
        self._discard()

    def _discard(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.invalidate()
            except Exception:  # pylint: disable=broad-except
                pass
            try:
                connection.close()
            except Exception:  # pylint: disable=broad-except
                pass


class IngestSupervisor:
    """Owns the receiver thread and the writer for the life of the process."""

    ROLE_LEADER = "leader"
    ROLE_STANDBY = "standby"
    ROLE_STOPPED = "stopped"

    def __init__(self, monitor, pipeline, leadership: IngestLeadership, check_interval=15.0):
        self.monitor = monitor
        self.pipeline = pipeline
        self.leadership = leadership
        self.check_interval = check_interval
        self.role = self.ROLE_STOPPED
        self.monitor_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._watch: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self.pipeline.start()
        self._stop.clear()
        self._try_to_lead()
        if self.leadership.supported:
            self._watch = threading.Thread(
                target=self._watch_leadership, name="kanchi-ingest-leadership", daemon=True
            )
            self._watch.start()

    def stop(self, timeout: float = 15.0) -> bool:
        """Stop receiving, write what is queued, release the lock. True if nothing was lost."""
        started = time.monotonic()
        self._stop.set()
        self._stop_receiver(timeout=5.0)
        flushed = self.pipeline.stop(timeout=max(1.0, timeout - (time.monotonic() - started)))
        if self._watch is not None:
            self._watch.join(2.0)
        self.leadership.release()
        self.role = self.ROLE_STOPPED
        ingest_metrics.leader.set(0)
        logger.info("Ingest stopped in %.1fs", time.monotonic() - started)
        return bool(flushed)

    # ------------------------------------------------------------------ leadership

    def _try_to_lead(self) -> None:
        try:
            acquired = self.leadership.try_acquire()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Could not take the ingest lock: %s", exc)
            acquired = False
        if acquired:
            self._start_receiver()
            self.role = self.ROLE_LEADER
            ingest_metrics.leader.set(1)
            if self.leadership.supported:
                logger.info("This process holds the ingest lock and consumes broker events")
        else:
            if self.role != self.ROLE_STANDBY:
                logger.warning(
                    "Another Kanchi process holds the ingest lock (%s): this one serves "
                    "the API without consuming events, and takes over if that one stops",
                    self.leadership.dialect,
                )
            self.role = self.ROLE_STANDBY
            ingest_metrics.leader.set(0)

    def _watch_leadership(self) -> None:
        while not self._stop.wait(self.check_interval):
            if self.role == self.ROLE_LEADER:
                if not self.leadership.still_held():
                    logger.error("Ingest lock lost; stopping event consumption")
                    self._stop_receiver(timeout=5.0)
                    self.role = self.ROLE_STANDBY
                    ingest_metrics.leader.set(0)
            elif not self._stop.is_set():
                self._try_to_lead()

    # ------------------------------------------------------------------ receiver

    def _start_receiver(self) -> None:
        with self._lock:
            if self.monitor_thread is not None and self.monitor_thread.is_alive():
                return
            self.monitor.rearm()
            self.monitor_thread = threading.Thread(
                target=self.monitor.start_monitoring, name="kanchi-event-receiver", daemon=True
            )
            self.monitor_thread.start()

    def _stop_receiver(self, timeout: float) -> None:
        with self._lock:
            self.monitor.stop()
            thread = self.monitor_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                logger.warning("Event receiver did not stop within %.0fs", timeout)

    # ------------------------------------------------------------------ status

    def receiver_running(self) -> bool:
        return bool(self.monitor_thread and self.monitor_thread.is_alive())

    def status(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "leader_lock": self.leadership.dialect if self.leadership.supported else None,
            # None: a new auto-delete queue per connection (every transport but RabbitMQ).
            "event_queue": self.monitor.stable_queue_name(),
            "receiver_reconnects": getattr(self.monitor, "reconnects", 0),
            **self.pipeline.status(),
        }
