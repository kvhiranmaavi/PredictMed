"""Create patient baseline and history tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001_patient_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "patients",
        sa.Column("member_key", sa.String(64), primary_key=True),
        sa.Column("gender", sa.Integer(), nullable=False), sa.Column("age", sa.Integer(), nullable=False),
        sa.Column("SBP", sa.Float()), sa.Column("BMI", sa.Float()), sa.Column("Hb", sa.Float()),
        sa.Column("Alb", sa.Float()), sa.Column("Cr", sa.Float(), nullable=False), sa.Column("UPCR", sa.Float()),
        sa.Column("hypertension", sa.Integer(), nullable=False), sa.Column("prevalence of CVD", sa.Integer(), nullable=False),
        sa.Column("diabetes", sa.Integer(), nullable=False), sa.Column("use of RAASi", sa.Integer(), nullable=False),
        sa.Column("use of CCB", sa.Integer(), nullable=False), sa.Column("use of diuretics", sa.Integer(), nullable=False),
        sa.Column("urinary occult blood", sa.Float()),
    )
    op.create_table(
        "patient_history", sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("member_key", sa.String(64), sa.ForeignKey("patients.member_key", ondelete="CASCADE"), nullable=False),
        sa.Column("visit_month", sa.Integer(), nullable=False), sa.Column("egfr", sa.Float(), nullable=False),
        sa.Column("equation_evidence", sa.String(255), nullable=False),
        sa.UniqueConstraint("member_key", "visit_month", name="uq_patient_history_month"),
    )
    op.create_index("ix_patient_history_member_key", "patient_history", ["member_key"])


def downgrade():
    op.drop_index("ix_patient_history_member_key", table_name="patient_history")
    op.drop_table("patient_history")
    op.drop_table("patients")
