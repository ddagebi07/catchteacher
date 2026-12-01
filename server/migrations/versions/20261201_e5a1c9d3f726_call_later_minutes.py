"""calls.later_minutes ('N분 뒤 나가기', 사용자 지시 2026-12-01)

Revision ID: e5a1c9d3f726
Revises: d2f7a5c8b134
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "e5a1c9d3f726"
down_revision = "d2f7a5c8b134"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("calls")}
    if "later_minutes" not in cols:
        op.add_column("calls", sa.Column("later_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    pass
