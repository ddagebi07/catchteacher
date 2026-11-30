"""teacher admin flag

Revision ID: e7b3c9a1f205
Revises: d41a9e2b7c10
Create Date: 2026-12-01

- teachers.is_admin: 관리자 권한을 받은 선생님(웹·앱 기기로 관리 화면 사용).
"""

from alembic import op
import sqlalchemy as sa

revision = "e7b3c9a1f205"
down_revision = "d41a9e2b7c10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("teachers") as b:
        b.add_column(sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("teachers") as b:
        b.drop_column("is_admin")
