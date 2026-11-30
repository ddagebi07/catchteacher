"""teacher admin flag

Revision ID: e7b3c9a1f205
Revises: d41a9e2b7c10
Create Date: 2026-12-01

- teachers.is_admin: 관리자 권한을 받은 선생님(웹·앱 기기로 관리 화면 사용).

teachers는 다른 표(devices, presence, seats, calls …)가 가리키므로 batch(표 다시 만들기)를 쓰면
외래 키 때문에 DROP TABLE이 실패한다. SQLite의 ALTER TABLE ADD COLUMN으로 붙인다.
처음 배포한 batch 버전이 실패하며 남긴 임시 표(_alembic_tmp_teachers)가 있으면 지운다(원래 표는 그대로다).
"""

from alembic import op
import sqlalchemy as sa

revision = "e7b3c9a1f205"
down_revision = "d41a9e2b7c10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS _alembic_tmp_teachers")
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("teachers")}
    if "is_admin" not in cols:
        op.add_column("teachers", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("teachers", "is_admin")  # SQLite 3.35 이상
