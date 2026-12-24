"""Store pinned model-native inputs and completed synthetic prediction batches."""
from alembic import op
import sqlalchemy as sa

revision = "0005_research_prediction_store"
down_revision = "0004_detection_assessments"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("stage_c_runtime_artifacts",
        sa.Column("manifest_sha256", sa.String(64), sa.ForeignKey("detection_imports.manifest_sha256"), primary_key=True),
        sa.Column("relative_path", sa.String(128), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False))
    op.create_table("research_prediction_runs",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("manifest_sha256", sa.String(64), sa.ForeignKey("detection_imports.manifest_sha256"), nullable=False),
        sa.Column("model_profile", sa.String(64), nullable=False),
        sa.Column("recorded_at", sa.String(40), nullable=False),
        sa.Column("summary_sha256", sa.String(64), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("reassessments_sha256", sa.String(64), nullable=False),
        sa.Column("reassessments", sa.JSON(), nullable=False))
    op.create_table("research_prediction_records",
        sa.Column("run_id", sa.String(64), sa.ForeignKey("research_prediction_runs.run_id"), primary_key=True),
        sa.Column("member_key", sa.String(64), primary_key=True),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("assessment_id", sa.String(64), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("bundle_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("risk_12m", sa.Float(), nullable=True),
        sa.Column("detail_sha256", sa.String(64), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["manifest_sha256", "member_key"],
                                ["detection_patient_bundles.manifest_sha256", "detection_patient_bundles.member_key"]))
    op.create_index("ix_research_prediction_member", "research_prediction_records", ["member_key", "run_id"])


def downgrade():
    op.drop_index("ix_research_prediction_member", table_name="research_prediction_records")
    op.drop_table("research_prediction_records")
    op.drop_table("research_prediction_runs")
    op.drop_table("stage_c_runtime_artifacts")
