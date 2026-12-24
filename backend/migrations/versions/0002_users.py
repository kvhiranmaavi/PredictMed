"""Add persistent authentication users."""
from alembic import op
import sqlalchemy as sa

revision = "0002_users"
down_revision = "0001_patient_tables"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("username", sa.String(64), primary_key=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="analyst"),
    )


def downgrade():
    op.drop_table("users")
