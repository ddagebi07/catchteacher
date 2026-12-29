"""학교 등록 코드 표, 미리 줄서기의 전화번호 열 삭제(사용자 승인 2026-12-29)

저장돼 있던 전화번호는 열과 함께 지워진다. 되돌려도 번호는 돌아오지 않는다.

Revision ID: a1c4e7f29b30
Revises: b4e9c1a7d362
Create Date: 2026-12-29
"""

from alembic import op
import sqlalchemy as sa

from app.db import UTCDateTime

revision = "a1c4e7f29b30"
down_revision = "b4e9c1a7d362"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "school_join_codes" not in insp.get_table_names():
        op.create_table(
            "school_join_codes",
            sa.Column("school_id", sa.Integer(), nullable=False),
            sa.Column("code_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
            sa.PrimaryKeyConstraint("school_id"),
            sa.UniqueConstraint("code_hash"),
        )
    if "phone" in {c["name"] for c in insp.get_columns("waitlist")}:
        # 지운 값이 DB 파일의 빈 쪽에 남지 않게 0으로 덮는다
        op.execute("PRAGMA secure_delete=ON")
        op.drop_column("waitlist", "phone")


def downgrade() -> None:
    op.add_column("waitlist", sa.Column("phone", sa.String(length=20), nullable=False, server_default=""))
    op.drop_table("school_join_codes")
