"""teacher_absences (요일별 결근)

Revision ID: a7d2c4e8b951
Revises: e5a1c9d3f726
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "a7d2c4e8b951"
down_revision = "e5a1c9d3f726"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "teacher_absences" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "teacher_absences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("from_period_no", sa.Integer(), nullable=True),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_absence_weekday"),
        sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("teacher_id", "weekday", name="uq_absence_teacher_weekday"),
    )


def downgrade() -> None:
    op.drop_table("teacher_absences")
