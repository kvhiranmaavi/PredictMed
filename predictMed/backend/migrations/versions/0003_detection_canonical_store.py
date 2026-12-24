"""Add separate immutable canonical research import and patient bundle tables."""
from alembic import op
import sqlalchemy as sa

revision = "0003_detection_canonical_store"
down_revision = "0002_users"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "detection_imports",
        sa.Column("manifest_sha256", sa.String(64), primary_key=True),
        sa.Column("canonical_sha256", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("patient_count", sa.Integer(), nullable=False),
        sa.Column("event_count", sa.Integer(), nullable=False),
    )
    op.create_table(
        "detection_patient_bundles",
        sa.Column("manifest_sha256", sa.String(64),
                  sa.ForeignKey("detection_imports.manifest_sha256"), primary_key=True),
        sa.Column("member_key", sa.String(64), primary_key=True),
        sa.Column("bundle_sha256", sa.String(64), nullable=False),
        sa.Column("bundle", sa.JSON(), nullable=False),
    )


def downgrade():
    # Explicit downgrade removes this research store, not legacy patient data.
    op.drop_table("detection_patient_bundles")
    op.drop_table("detection_imports")
