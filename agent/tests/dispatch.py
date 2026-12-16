"""A task dispatcher whose Celery producer is a mock, for tests that send tasks."""

from types import SimpleNamespace
from unittest.mock import Mock

from services.task_dispatcher import TaskDispatcher, configure_task_dispatcher


def fake_dispatcher() -> tuple[TaskDispatcher, Mock]:
    """A dispatcher and the ``send_task`` mock of its producer."""
    send_task = Mock()
    return TaskDispatcher(producer=SimpleNamespace(send_task=send_task)), send_task


def install_fake_dispatcher(testcase) -> Mock:
    """Make a fake dispatcher the process's dispatcher for one unittest test."""
    dispatcher, send_task = fake_dispatcher()
    previous = configure_task_dispatcher(dispatcher)
    testcase.addCleanup(configure_task_dispatcher, previous)
    return send_task
