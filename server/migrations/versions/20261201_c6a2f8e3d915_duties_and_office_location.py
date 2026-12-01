"""duties (업무로 찾기) and office location

Revision ID: c6a2f8e3d915
Revises: b9d4e1f7c2a8
Create Date: 2026-12-01

offices는 teachers가 가리키므로 batch를 쓰지 않고 add_column으로 붙인다.
"""

from alembic import op
import sqlalchemy as sa

revision = "c6a2f8e3d915"
down_revision = "b9d4e1f7c2a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "location" not in {c["name"] for c in insp.get_columns("offices")}:
        op.add_column("offices", sa.Column("location", sa.String(length=50), nullable=True))
    tables = set(insp.get_table_names())
    if "duties" not in tables:
        op.create_table(
            "duties",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("category", sa.String(length=50), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("sort", sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if "duty_teachers" not in tables:
        op.create_table(
            "duty_teachers",
            sa.Column("duty_id", sa.Integer(), nullable=False),
            sa.Column("teacher_id", sa.Integer(), nullable=False),
            sa.Column("sort", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["duty_id"], ["duties.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"]),
            sa.PrimaryKeyConstraint("duty_id", "teacher_id"),
        )


def downgrade() -> None:
    op.drop_table("duty_teachers")
    op.drop_table("duties")
    op.drop_column("offices", "location")
