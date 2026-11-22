"""Drop indexes that duplicate another index or are a left prefix of one.

Revision ID: 7e3b9c1d4f20
Revises: c8a4e7d9b123
Create Date: 2026-12-01 00:00:00.000000

Every index dropped here has another index on the same table that starts with the same
columns in the same order, so each query that could use the dropped index can use the
remaining one. The event table carried 19 indexes; at two million events they took
about 1.8 GB next to 510 MB of data, and every insert maintained all of them.

No dropped index is on a foreign-key column (MySQL refuses to drop an index a foreign
key needs), and none enforces uniqueness. An index that is already missing is skipped,
so databases whose history differs from these migrations still upgrade.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7e3b9c1d4f20"
down_revision: str | None = "c8a4e7d9b123"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (index, table, columns); the comment names the index that keeps serving its queries.
REDUNDANT_INDEXES: list[tuple[str, str, list[str]]] = [
    # task_events
    ("idx_active_tasks", "task_events", ["event_type", "timestamp"]),  # = idx_event_type_timestamp
    ("idx_task_timestamp", "task_events", ["task_id", "timestamp"]),  # idx_task_latest_lookup
    ("ix_task_events_task_id", "task_events", ["task_id"]),  # idx_task_latest_lookup
    ("ix_task_events_event_type", "task_events", ["event_type"]),  # idx_event_type_timestamp
    ("ix_task_events_timestamp", "task_events", ["timestamp"]),  # idx_recent_events_optimized
    ("ix_task_events_task_name", "task_events", ["task_name"]),  # idx_task_name_search
    ("ix_task_events_is_orphan", "task_events", ["is_orphan"]),  # idx_orphan_lookup
    # worker_events
    ("ix_worker_events_hostname", "worker_events", ["hostname"]),  # idx_worker_heartbeat
    # task_daily_stats
    ("idx_task_name_date_range", "task_daily_stats", ["task_name", "date"]),  # idx_unique_task_date
    ("ix_task_daily_stats_task_name", "task_daily_stats", ["task_name"]),  # idx_unique_task_date
    ("idx_date_lookup", "task_daily_stats", ["date"]),  # = ix_task_daily_stats_date
    # task_registry
    ("idx_task_name_lookup", "task_registry", ["name"]),  # = unique ix_task_registry_name
    # action_configs
    ("idx_action_configs_name", "action_configs", ["name"]),  # = unique constraint on name
    # task_rerun_relationships
    (
        "ix_task_rerun_relationships_rerun_task_id",  # = unique constraint on rerun_task_id
        "task_rerun_relationships",
        ["rerun_task_id"],
    ),
    (
        "ix_task_rerun_relationships_original_task_id",  # idx_task_rerun_original_created
        "task_rerun_relationships",
        ["original_task_id"],
    ),
    # task_actions
    ("ix_task_actions_action_type", "task_actions", ["action_type"]),  # ..._type_created
    ("ix_task_actions_status", "task_actions", ["status"]),  # idx_task_actions_status_created
    (
        "ix_task_actions_initiated_session_id",  # idx_task_actions_session_created
        "task_actions",
        ["initiated_session_id"],
    ),
    # workflows
    ("idx_workflows_enabled", "workflows", ["enabled"]),  # idx_workflows_enabled_trigger
    # workflow_executions
    ("idx_workflow_exec_workflow_id", "workflow_executions", ["workflow_id"]),  # ..._workflow_time
]


def _existing_indexes(table: str) -> set[str | None]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    for table in dict.fromkeys(table for _, table, _ in REDUNDANT_INDEXES):
        existing = _existing_indexes(table)
        for name, index_table, _ in REDUNDANT_INDEXES:
            if index_table == table and name in existing:
                op.drop_index(name, table_name=table)


def downgrade() -> None:
    for table in dict.fromkeys(table for _, table, _ in REDUNDANT_INDEXES):
        existing = _existing_indexes(table)
        for name, index_table, columns in REDUNDANT_INDEXES:
            if index_table == table and name not in existing:
                op.create_index(name, table, columns, unique=False)
