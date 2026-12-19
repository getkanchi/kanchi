"""How a worker went offline, and when its heartbeat counts as late."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from monitor import CeleryEventMonitor
from worker_health_monitor import heartbeat_late, late_after_seconds


def _monitor() -> CeleryEventMonitor:
    with patch("monitor.Celery") as celery:
        celery.return_value = MagicMock()
        return CeleryEventMonitor(broker_url="redis://localhost/0")


def test_a_worker_that_says_goodbye_shut_down():
    monitor = _monitor()
    monitor._handle_worker_event({"hostname": "w1"}, "worker-online")
    came_online = monitor.get_workers_info()["w1"]["online_since"]
    monitor._handle_worker_event({"hostname": "w1"}, "worker-heartbeat")
    assert monitor.get_workers_info()["w1"]["online_since"] == came_online
    monitor._handle_worker_event({"hostname": "w1"}, "worker-offline")

    worker = monitor.get_workers_info()["w1"]
    assert worker["status"] == "offline"
    assert worker["offline_reason"] == "shut_down"
    assert worker["offline_since"] == worker["timestamp"]
    assert worker["online_since"] is None


def test_a_worker_whose_heartbeats_stop_went_silent_and_keeps_its_last_heard_time():
    monitor = _monitor()
    monitor._handle_worker_event({"hostname": "w1"}, "worker-heartbeat")
    # Kanchi started after the worker: it does not know since when the worker is online.
    assert monitor.get_workers_info()["w1"].get("online_since") is None
    last_heard = monitor.get_workers_info()["w1"]["timestamp"]
    detected = last_heard + timedelta(seconds=31)

    monitor.mark_worker_offline("w1", detected)

    worker = monitor.get_workers_info()["w1"]
    assert (worker["status"], worker["offline_reason"]) == ("offline", "silent")
    assert worker["offline_since"] == detected
    assert worker["timestamp"] == last_heard

    monitor._handle_worker_event({"hostname": "w1"}, "worker-heartbeat")
    worker = monitor.get_workers_info()["w1"]
    assert (worker["status"], worker["offline_since"], worker["offline_reason"]) == (
        "online",
        None,
        None,
    )
    # Back after Kanchi gave up on it: online since that heartbeat.
    assert worker["online_since"] == worker["timestamp"]


def test_a_heartbeat_is_late_after_three_missed_and_never_before_fifteen_seconds():
    now = datetime.now(UTC)
    assert late_after_seconds(None) == 15.0
    assert late_after_seconds(10) == 30.0
    online = {"status": "online", "timestamp": now - timedelta(seconds=16)}
    assert heartbeat_late(online, now, receiving=True) is True
    assert heartbeat_late({**online, "freq": 10}, now, receiving=True) is False
    # Kanchi cannot tell while it does not receive events, nor for an offline worker.
    assert heartbeat_late(online, now, receiving=False) is None
    assert heartbeat_late({**online, "status": "offline"}, now, receiving=True) is None
