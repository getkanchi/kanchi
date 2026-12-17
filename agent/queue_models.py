"""Response models of the queue API (api/queue_routes.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

QueueSource = Literal["config", "worker", "task_sent", "broker"]


class QueueBrokerStatus(BaseModel):
    """Whether this process reads queue depth, and from what."""

    role: Literal["leader", "standby", "stopped"] = Field(
        description="leader: this process polls the broker; standby: another Kanchi process "
        "ingests and polls, so this one does not know; stopped: not running."
    )
    transport: str | None = Field(
        default=None, description="kombu driver type: redis, amqp, or another (unsupported) one."
    )
    available: bool = Field(description="True while depth is read from the broker.")
    reason: str | None = Field(default=None, description="Why depth is not available.")
    polled_at: datetime | None = None
    poll_interval_seconds: float
    unacked_total: int | None = Field(
        default=None,
        description="Redis: messages delivered to workers and not yet acknowledged, all queues.",
    )
    depth_meaning: str = Field(description="What depth counts on this broker, in one sentence.")


class QueueAttention(BaseModel):
    """Kanchi's verdict on a queue (services/queue_health.py)."""

    level: Literal["bad", "warn", "unknown", "ok", "quiet"]
    label: str = Field(description="One or two words for a status column.")
    detail: str = Field(description="A sentence that says why.")
    needs_attention: bool = Field(description="True for bad and warn.")


class QueueSummary(BaseModel):
    name: str
    sources: list[QueueSource] = Field(description="How Kanchi knows this queue.")
    exists: bool | None = Field(
        default=None, description="False: the broker has no queue of this name (RabbitMQ)."
    )
    depth: int | None = Field(
        default=None, description="Messages waiting, not yet delivered to a worker. null: unknown."
    )
    unacked: int | None = Field(
        default=None,
        description="Redis: messages of this queue delivered to a worker and not acknowledged "
        "(prefetched, waiting for their ETA, or running with acks_late). null: unknown.",
    )
    consumers: int | None = Field(default=None, description="null: unknown.")
    consumers_from: Literal["broker", "workers"] | None = Field(
        default=None,
        description="broker: the broker's own count (RabbitMQ); workers: online workers that "
        "said they consume this queue (Redis).",
    )
    workers: list[str] = Field(description="Online workers that consume this queue.")
    depth_change: int | None = Field(
        default=None, description="Change in depth over the last change_window_seconds."
    )
    change_window_seconds: float | None = None
    oldest_task_id: str | None = Field(
        default=None, description="Redis: the task of the oldest waiting message."
    )
    oldest_age_seconds: float | None = Field(
        default=None,
        description="Redis: how long the oldest message waits, when Kanchi saw it sent.",
    )
    by_priority: dict[str, int] = Field(
        default_factory=dict,
        description="Redis: waiting messages per priority list ('' is the queue's own list).",
    )
    sent_per_minute: float | None = Field(
        default=None, description="task-sent events naming this queue, per minute (last 5 minutes)."
    )
    finished_per_minute: float | None = Field(
        default=None, description="Tasks of this queue that finished, per minute (last 5 minutes)."
    )
    measured_at: datetime | None = None
    error: str | None = None
    attention: QueueAttention | None = Field(
        default=None, description="Whether the queue needs attention, and why."
    )


class QueueSample(BaseModel):
    at: datetime
    depth: int | None
    unacked: int | None
    consumers: int | None


class QueueTaskName(BaseModel):
    name: str
    count: int = Field(description="Events seen for this name on this queue since start-up.")
    last_seen: datetime


class QueueListResponse(BaseModel):
    broker: QueueBrokerStatus
    queues: list[QueueSummary]
    untracked_queues: int = Field(
        default=0, description="Queues seen but not tracked because KANCHI_QUEUE_MAX was reached."
    )


class QueueDetail(QueueSummary):
    history: list[QueueSample] = Field(description="Oldest first, one sample per poll.")
    task_names: list[QueueTaskName] = Field(description="Task names recently seen on it.")
    broker: QueueBrokerStatus
