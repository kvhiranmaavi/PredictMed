"""Persist organization imports, assessments, staff capacity and operations."""
from alembic import op
import sqlalchemy as sa

revision = "0004_admin_operations"
down_revision = "0003_orchestration_tracking"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("full_name", sa.String(128)))
    op.add_column("users", sa.Column("created_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("updated_at", sa.DateTime(timezone=True)))

    op.create_table(
        "import_jobs",
        sa.Column("job_id", sa.String(36), primary_key=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(16), nullable=False),
        sa.Column("data_source", sa.String(128), nullable=False),
        sa.Column("uploaded_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("raw_file", sa.LargeBinary(), nullable=False),
        sa.Column("detected_columns", sa.JSON(), nullable=False),
        sa.Column("mapping", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("invalid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unique_members_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column("created_member_ids", sa.JSON(), nullable=False),
        sa.Column("processing_started_at", sa.DateTime(timezone=True)),
        sa.Column("processing_completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float()),
    )
    op.create_index("ix_import_jobs_uploaded_at", "import_jobs", ["uploaded_at"])

    op.create_table(
        "organization_members",
        sa.Column("member_id", sa.String(36), primary_key=True),
        sa.Column("external_member_id", sa.String(128), nullable=False, unique=True),
        sa.Column("demographics", sa.JSON(), nullable=False),
        sa.Column("insurance", sa.JSON(), nullable=False),
        sa.Column("medical_history", sa.JSON(), nullable=False),
        sa.Column("medication_info", sa.JSON(), nullable=False),
        sa.Column("provider_name", sa.String(128)),
        sa.Column("source_name", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_org_members_updated", "organization_members", ["updated_at"])
    op.create_table(
        "import_records",
        sa.Column("import_record_id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("import_jobs.job_id", ondelete="CASCADE"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.String(36), sa.ForeignKey("organization_members.member_id", ondelete="SET NULL")),
        sa.Column("record_fingerprint", sa.String(64), nullable=False, unique=True),
        sa.Column("mapped_data", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_details", sa.JSON(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_import_records_job_row", "import_records", ["job_id", "row_number"])
    op.create_table(
        "organization_clinical_records",
        sa.Column("record_id", sa.String(36), primary_key=True),
        sa.Column("member_id", sa.String(36), sa.ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False),
        sa.Column("import_job_id", sa.String(36), sa.ForeignKey("import_jobs.job_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("field_name", sa.String(64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("unit", sa.String(64)),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("source_column", sa.String(128), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("record_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("record_fingerprint", name="uq_org_record_fingerprint"),
    )
    op.create_index("ix_org_records_member_observed", "organization_clinical_records", ["member_id", "observed_at"])

    op.create_table(
        "member_assessments",
        sa.Column("assessment_id", sa.String(36), primary_key=True),
        sa.Column("member_id", sa.String(36), sa.ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False),
        sa.Column("next_action", sa.String(512), nullable=False),
        sa.Column("provider_name", sa.String(128)),
        sa.Column("reviewer_username", sa.String(64), sa.ForeignKey("users.username", ondelete="SET NULL")),
        sa.Column("last_assessed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assessments_status_updated", "member_assessments", ["status", "updated_at"])
    op.create_table(
        "assessment_history",
        sa.Column("history_id", sa.String(36), primary_key=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("member_assessments.assessment_id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_username", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("old_status", sa.String(40)),
        sa.Column("new_status", sa.String(40), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assessment_history_assessment_time", "assessment_history", ["assessment_id", "changed_at"])

    op.create_table(
        "nurse_capacity",
        sa.Column("username", sa.String(64), sa.ForeignKey("users.username", ondelete="CASCADE"), primary_key=True),
        sa.Column("daily_capacity", sa.Integer(), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "patient_assignments",
        sa.Column("assignment_id", sa.String(36), primary_key=True),
        sa.Column("member_id", sa.String(36), sa.ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False),
        sa.Column("nurse_username", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("assignment_note", sa.String(512), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_assignments_nurse_status", "patient_assignments", ["nurse_username", "status"])
    op.create_index("ix_assignments_member_time", "patient_assignments", ["member_id", "assigned_at"])
    op.create_table(
        "care_follow_ups",
        sa.Column("follow_up_id", sa.String(36), primary_key=True),
        sa.Column("member_id", sa.String(36), sa.ForeignKey("organization_members.member_id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_nurse", sa.String(64), sa.ForeignKey("users.username", ondelete="SET NULL")),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("completed_by", sa.String(64), sa.ForeignKey("users.username", ondelete="SET NULL")),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_followups_status_due", "care_follow_ups", ["status", "due_at"])

    op.create_table(
        "operational_analytics_settings",
        sa.Column("setting_id", sa.Integer(), primary_key=True),
        sa.Column("nurse_hourly_cost", sa.Float(), nullable=False),
        sa.Column("manual_review_minutes", sa.Float(), nullable=False),
        sa.Column("minutes_saved_per_case", sa.Float(), nullable=False),
        sa.Column("updated_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "data_sources",
        sa.Column("source_id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("base_url", sa.String(2048), nullable=False),
        sa.Column("encrypted_credentials", sa.LargeBinary()),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(32), nullable=False),
        sa.Column("last_error", sa.String(512)),
        sa.Column("created_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "sync_schedules",
        sa.Column("schedule_id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False),
        sa.Column("frequency", sa.String(16), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_started_at", sa.DateTime(timezone=True)),
        sa.Column("last_finished_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(24), nullable=False),
        sa.Column("last_error", sa.String(512)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(64), sa.ForeignKey("users.username", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "sync_executions",
        sa.Column("execution_id", sa.String(36), primary_key=True),
        sa.Column("schedule_id", sa.String(36), sa.ForeignKey("sync_schedules.schedule_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("data_sources.source_id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("records_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(512)),
    )
    op.create_index("ix_sync_executions_schedule_started", "sync_executions", ["schedule_id", "started_at"])


def downgrade():
    op.drop_index("ix_sync_executions_schedule_started", table_name="sync_executions")
    op.drop_table("sync_executions")
    op.drop_table("sync_schedules")
    op.drop_table("data_sources")
    op.drop_table("operational_analytics_settings")
    op.drop_index("ix_followups_status_due", table_name="care_follow_ups")
    op.drop_table("care_follow_ups")
    op.drop_index("ix_assignments_member_time", table_name="patient_assignments")
    op.drop_index("ix_assignments_nurse_status", table_name="patient_assignments")
    op.drop_table("patient_assignments")
    op.drop_table("nurse_capacity")
    op.drop_index("ix_import_records_job_row", table_name="import_records")
    op.drop_table("import_records")
    op.drop_index("ix_assessment_history_assessment_time", table_name="assessment_history")
    op.drop_table("assessment_history")
    op.drop_index("ix_assessments_status_updated", table_name="member_assessments")
    op.drop_table("member_assessments")
    op.drop_index("ix_org_records_member_observed", table_name="organization_clinical_records")
    op.drop_table("organization_clinical_records")
    op.drop_index("ix_org_members_updated", table_name="organization_members")
    op.drop_table("organization_members")
    op.drop_index("ix_import_jobs_uploaded_at", table_name="import_jobs")
    op.drop_table("import_jobs")
    op.drop_column("users", "updated_at")
    op.drop_column("users", "created_at")
    op.drop_column("users", "full_name")
    op.drop_column("users", "is_active")
