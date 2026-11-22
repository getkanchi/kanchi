"""Tests for CeleryEventMonitor reconnect / backoff behaviour."""

from unittest.mock import MagicMock, patch

from monitor import (
    _BROKER_HEARTBEAT_SECONDS,
    _RECONNECT_BASE_DELAY,
    _RECONNECT_MAX_DELAY,
    CeleryEventMonitor,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_monitor(broker_url: str = "redis://localhost/0") -> CeleryEventMonitor:
    """Return a monitor with a fully mocked Celery app."""
    with patch("monitor.Celery") as mock_celery_cls:
        mock_celery_cls.return_value = MagicMock()
        monitor = CeleryEventMonitor(broker_url=broker_url)
    return monitor


# ---------------------------------------------------------------------------
# stop() flag
# ---------------------------------------------------------------------------


class TestStopFlag:
    def test_stop_sets_flag(self):
        monitor = _make_monitor()
        assert not monitor._stop
        monitor.stop()
        assert monitor._stop

    def test_start_monitoring_exits_immediately_when_already_stopped(self):
        monitor = _make_monitor()
        monitor.stop()

        run_once_calls = []

        def fake_run_once():
            run_once_calls.append(1)

        monitor._run_once = fake_run_once
        monitor.start_monitoring()

        assert run_once_calls == [], "_run_once should never be called after stop()"


# ---------------------------------------------------------------------------
# Reconnect on error
# ---------------------------------------------------------------------------


class TestReconnectOnError:
    def test_reconnects_after_broker_error(self):
        """A connection error should not kill the loop; it should retry."""
        monitor = _make_monitor()

        call_count = {"n": 0}

        def fake_run_once():
            call_count["n"] += 1
            if call_count["n"] < 3:
                raise OSError("Connection closed by server.")
            monitor.stop()  # clean exit after 3rd attempt

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep"):  # don't actually sleep
            monitor.start_monitoring()

        assert call_count["n"] == 3

    def test_stop_during_sleep_exits_loop(self):
        """Calling stop() while sleeping between retries should cause an exit."""
        monitor = _make_monitor()
        call_count = {"n": 0}

        def fake_run_once():
            call_count["n"] += 1
            raise OSError("boom")

        def fake_sleep(delay):
            monitor.stop()  # simulate stop() being called from another thread

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep", side_effect=fake_sleep):
            monitor.start_monitoring()

        assert call_count["n"] == 1


# ---------------------------------------------------------------------------
# Exponential backoff
# ---------------------------------------------------------------------------


class TestExponentialBackoff:
    def test_backoff_increases_on_repeated_errors(self):
        monitor = _make_monitor()
        sleeps = []
        call_count = {"n": 0}

        def fake_run_once():
            call_count["n"] += 1
            if call_count["n"] >= 5:
                monitor.stop()
                return
            raise OSError("error")

        def fake_sleep(delay):
            sleeps.append(delay)

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep", side_effect=fake_sleep):
            monitor.start_monitoring()

        # Delays should be non-decreasing and follow the multiplier
        for i in range(1, len(sleeps)):
            assert sleeps[i] >= sleeps[i - 1], "Backoff should not decrease"
        assert sleeps[-1] <= _RECONNECT_MAX_DELAY, "Delay must not exceed the cap"

    def test_backoff_capped_at_max(self):
        monitor = _make_monitor()
        sleeps = []
        call_count = {"n": 0}

        # Force enough failures to hit the cap
        iterations = 20

        def fake_run_once():
            call_count["n"] += 1
            if call_count["n"] > iterations:
                monitor.stop()
                return
            raise OSError("error")

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep", side_effect=lambda d: sleeps.append(d)):
            monitor.start_monitoring()

        assert all(d <= _RECONNECT_MAX_DELAY for d in sleeps)

    def test_backoff_resets_after_clean_close(self):
        """After a clean connection close, the next sleep uses the base delay."""
        monitor = _make_monitor()
        sleeps = []
        call_count = {"n": 0}

        def fake_run_once():
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise OSError("error")  # triggers backoff increase
            if call_count["n"] == 2:
                raise OSError("error")  # triggers more backoff
            if call_count["n"] == 3:
                return  # clean close → resets backoff
            monitor.stop()

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep", side_effect=lambda d: sleeps.append(d)):
            monitor.start_monitoring()

        # The clean close on attempt 3 triggers the else-branch which resets
        # delay to base and sleeps once before looping.  That sleep (the last
        # entry in sleeps[]) should be the base delay, not the backed-off value
        # accumulated from attempts 1 and 2.
        assert sleeps[-1] == _RECONNECT_BASE_DELAY


# ---------------------------------------------------------------------------
# State reset on reconnect
# ---------------------------------------------------------------------------


class TestStateReset:
    def test_state_is_reset_on_each_reconnect(self):
        """self.state must be a fresh Events.State on every connection attempt."""
        monitor = _make_monitor()
        states_seen = []
        call_count = {"n": 0}

        def fake_run_once():
            states_seen.append(monitor.state)
            call_count["n"] += 1
            if call_count["n"] >= 3:
                monitor.stop()
                return
            raise OSError("disconnected")

        monitor._run_once = fake_run_once
        monitor.app.events.State = MagicMock(side_effect=lambda: object())

        with patch("monitor.time.sleep"):
            monitor.start_monitoring()

        assert len(states_seen) == 3
        # Each attempt should have gotten a distinct State instance
        assert len({id(s) for s in states_seen}) == 3, (
            "state should be reset to a new object on each reconnect"
        )


# ---------------------------------------------------------------------------
# KeyboardInterrupt exits cleanly
# ---------------------------------------------------------------------------


class TestKeyboardInterrupt:
    def test_keyboard_interrupt_exits_without_reconnect(self):
        monitor = _make_monitor()
        call_count = {"n": 0}

        def fake_run_once():
            call_count["n"] += 1
            raise KeyboardInterrupt

        monitor._run_once = fake_run_once

        with patch("monitor.time.sleep") as mock_sleep:
            monitor.start_monitoring()

        assert call_count["n"] == 1
        mock_sleep.assert_not_called()


# ---------------------------------------------------------------------------
# Broker heartbeats
# ---------------------------------------------------------------------------


class TestBrokerHeartbeat:
    def test_event_connection_sets_a_heartbeat(self):
        monitor = _make_monitor("amqp://guest@localhost//")
        monitor._run_once()

        kwargs = monitor.app.connection.call_args.kwargs
        assert kwargs["heartbeat"] == _BROKER_HEARTBEAT_SECONDS > 0

    def test_heartbeats_are_checked_while_events_keep_arriving(self):
        monitor = _make_monitor("amqp://guest@localhost//")
        receiver = monitor.app.events.Receiver.return_value
        connection = MagicMock()

        def capture(**_kwargs):
            # What kombu's consume loop does: on_consume_ready once, then on_iteration
            # before every drain_events call, which here never times out.
            receiver.on_consume_ready(connection, MagicMock(), [])
            for _ in range(5):
                receiver.on_iteration()

        receiver.capture.side_effect = capture
        clock = iter([100.0, 100.2, 101.3, 101.4, 102.5])
        with patch("monitor.time.monotonic", lambda: next(clock)):
            monitor._run_once()

        assert connection.heartbeat_check.call_count == 3


class TestConsumingState:
    def test_consuming_only_between_consume_ready_and_disconnect(self):
        monitor = _make_monitor()
        receiver = monitor.app.events.Receiver.return_value
        seen = {}

        def capture(**_kwargs):
            seen["before_ready"] = monitor.is_consuming()
            receiver.on_consume_ready(MagicMock(), MagicMock(), [])
            seen["while_consuming"] = monitor.is_consuming()
            raise OSError("connection reset")

        receiver.capture.side_effect = capture
        try:
            monitor._run_once()
        except OSError:
            pass

        assert seen == {"before_ready": False, "while_consuming": True}
        assert monitor.is_consuming() is False

    def test_every_event_stamps_last_event_at(self):
        monitor = _make_monitor()
        assert monitor.last_event_at is None
        monitor._handle_worker_event({"hostname": "w"}, "worker-heartbeat")
        assert monitor.last_event_at is not None
