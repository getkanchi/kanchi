"""The health monitor must not blame workers for an outage of Kanchi's own event consumer."""

from datetime import UTC, datetime, timedelta
from unittest.mock import ANY, Mock

from worker_health_monitor import WorkerHealthMonitor


def _health(consuming: bool):
    monitor = Mock()
    monitor.prune_offline_workers.return_value = []
    monitor.is_consuming.return_value = consuming
    stale = datetime.now(UTC) - timedelta(seconds=300)
    monitor.get_workers_info.return_value = {"w1": {"status": "online", "timestamp": stale}}
    handler = Mock()
    return WorkerHealthMonitor(monitor, Mock(), handler), monitor, handler


def test_silent_workers_are_not_marked_offline_while_kanchi_is_not_consuming():
    health, monitor, handler = _health(consuming=False)

    health._check_worker_health()

    monitor.mark_worker_offline.assert_not_called()
    handler.handle_worker_lost.assert_not_called()


def test_workers_get_one_timeout_to_be_heard_after_consumption_resumes():
    health, monitor, handler = _health(consuming=False)
    health._check_worker_health()

    monitor.is_consuming.return_value = True
    health._check_worker_health()
    monitor.mark_worker_offline.assert_not_called()

    health._judge_after = datetime.now(UTC) - timedelta(seconds=1)
    health._check_worker_health()
    monitor.mark_worker_offline.assert_called_once_with("w1", ANY)
    handler.handle_worker_lost.assert_called_once()


def test_silent_worker_is_marked_offline_while_consuming():
    health, monitor, handler = _health(consuming=True)

    health._check_worker_health()

    monitor.mark_worker_offline.assert_called_once_with("w1", ANY)


def test_silent_workers_are_not_marked_offline_while_the_receiver_waits_for_room():
    # Backpressure: Kanchi is attached to the broker but not reading, so heartbeats wait
    # on the broker.
    health, monitor, handler = _health(consuming=True)
    monitor.is_receiving.return_value = False

    health._check_worker_health()

    monitor.mark_worker_offline.assert_not_called()
    handler.handle_worker_lost.assert_not_called()


def test_stop_does_not_wait_for_the_check_interval():
    import time

    health, monitor, _ = _health(consuming=False)
    health.check_interval = 60
    health.start()
    started = time.monotonic()
    health.stop()
    assert time.monotonic() - started < 1
    assert not health.thread.is_alive()
