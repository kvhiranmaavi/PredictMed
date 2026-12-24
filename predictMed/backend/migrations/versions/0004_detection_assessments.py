"""Persist append-only research assessment requests and Detection responses."""
from alembic import op
import sqlalchemy as sa

revision = "0004_detection_assessments"
down_revision = "0003_detection_canonical_store"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "detection_assessments",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("member_key", sa.String(64), nullable=False),
        sa.Column("requested_by", sa.String(64), sa.ForeignKey("users.username"), nullable=False),
        sa.Column("request_id", sa.String(100), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("bundle_sha256", sa.String(64), nullable=False),
        sa.Column("assessment_id", sa.String(64), nullable=False),
        sa.Column("as_of_utc", sa.String(40), nullable=False),
        sa.Column("recorded_at", sa.String(40), nullable=False),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("trigger_event_id", sa.String(255)),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("rule_version", sa.String(128), nullable=False),
        sa.Column("response_sha256", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["manifest_sha256", "member_key"],
                                ["detection_patient_bundles.manifest_sha256",
                                 "detection_patient_bundles.member_key"]),
        sa.UniqueConstraint("requested_by", "request_id", name="uq_detection_actor_request"),
    )
    op.create_index("ix_detection_patient_cutoff", "detection_assessments",
                    ["manifest_sha256", "member_key", "as_of_utc", "recorded_at"])


def downgrade():
    op.drop_index("ix_detection_patient_cutoff", table_name="detection_assessments")
    op.drop_table("detection_assessments")
