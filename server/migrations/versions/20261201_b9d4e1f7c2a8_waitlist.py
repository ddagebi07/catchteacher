"""waitlist (미리 줄서기)

Revision ID: b9d4e1f7c2a8
Revises: a3c8d2e6f417
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

from app.db import UTCDateTime

revision = "b9d4e1f7c2a8"
down_revision = "a3c8d2e6f417"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "waitlist" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "waitlist",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.String(length=20), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("origin_device_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["origin_device_id"], ["devices.id"]),
        sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("teacher_id", "student_id", name="uq_waitlist_teacher_student"),
    )


def downgrade() -> None:
    op.drop_table("waitlist")
