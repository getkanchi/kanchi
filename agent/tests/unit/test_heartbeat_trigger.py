"""worker.heartbeat ("Worker Heartbeat Missed") fires when heartbeats stop, not when one arrives."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from event_handler import EventHandler
from models import WorkerEvent
from services.workflow_catalog import EVENT_TRIGGER_MAP
from services.workflow_engine import WorkflowEngine
from worker_health_monitor import WorkerHealthMonitor


def test_received_heartbeat_maps_to_no_trigger():
    assert "worker-heartbeat" not in EVENT_TRIGGER_MAP
    assert EVENT_TRIGGER_MAP["worker-heartbeat-missed"] == "worker.heartbeat"


def test_received_heartbeat_starts_no_workflow_evaluation():
    engine = WorkflowEngine(db_manager=Mock())
    engine._enabled_triggers = frozenset({"worker.heartbeat"})
    engine._run_async_workflow_evaluation = Mock()

    engine.process_event(
        WorkerEvent(hostname="w1", event_type="worker-heartbeat", timestamp=datetime.now(UTC))
    )

    engine.db_manager.get_session.assert_not_called()
    engine._run_async_workflow_evaluation.assert_not_called()


def test_health_monitor_raises_missed_heartbeat_and_offline_once():
    now = datetime.now(UTC)
    monitor = Mock()
    monitor.prune_offline_workers.return_value = []
    workers = {"w1": {"status": "online", "timestamp": now - timedelta(seconds=60)}}
    monitor.get_workers_info.return_value = workers
    monitor.mark_worker_offline.side_effect = lambda host: workers[host].update(status="offline")
    workflows = Mock()
    connections = Mock()
    handler = EventHandler(Mock(), connections, workflows)
    handler.mark_worker_tasks_orphaned = Mock(return_value=[])

    health = WorkerHealthMonitor(monitor, handler.db_manager, handler)
    health._check_worker_health()
    health._check_worker_health()

    types = [c.args[0].event_type for c in workflows.process_event.call_args_list]
    assert types == ["worker-heartbeat-missed", "worker-offline"]
    broadcast = connections.queue_worker_broadcast.call_args.args[0]
    assert (broadcast.hostname, broadcast.event_type) == ("w1", "worker-offline")
    handler.mark_worker_tasks_orphaned.assert_called_once()
