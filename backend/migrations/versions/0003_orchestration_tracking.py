"""Persist orchestration runs, component executions, and audit events."""

from alembic import op
import sqlalchemy as sa

revision = "0003_orchestration_tracking"
down_revision = "0002_users"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "orchestration_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("requesting_user", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("task_type", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_components", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("error_summary", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed')",
            name="ck_orchestration_runs_status",
        ),
    )
    op.create_index(
        "ix_orchestration_runs_requester_created",
        "orchestration_runs",
        ["requesting_user", "created_at"],
    )

    op.create_table(
        "agent_executions",
        sa.Column("execution_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("orchestration_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("component_name", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("output_summary", sa.JSON()),
        sa.Column("error_summary", sa.String(128)),
        sa.CheckConstraint(
            "status IN ('running', 'success', 'failed', 'skipped')",
            name="ck_agent_executions_status",
        ),
        sa.UniqueConstraint("run_id", "component_name", name="uq_agent_execution_component_per_run"),
    )
    op.create_index("ix_agent_executions_run_started", "agent_executions", ["run_id", "started_at"])

    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("actor", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("orchestration_runs.run_id", ondelete="SET NULL")),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_metadata", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
    )
    op.create_index("ix_audit_events_run_time", "audit_events", ["run_id", "event_at"])
    op.create_index("ix_audit_events_actor_time", "audit_events", ["actor", "event_at"])


def downgrade():
    op.drop_index("ix_audit_events_actor_time", table_name="audit_events")
    op.drop_index("ix_audit_events_run_time", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_agent_executions_run_started", table_name="agent_executions")
    op.drop_table("agent_executions")
    op.drop_index("ix_orchestration_runs_requester_created", table_name="orchestration_runs")
    op.drop_table("orchestration_runs")
