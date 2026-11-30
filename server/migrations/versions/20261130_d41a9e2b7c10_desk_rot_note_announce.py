"""desk rotation, teacher status note, board announce

Revision ID: d41a9e2b7c10
Revises: c5317a76562e
Create Date: 2026-11-30

- seats.rot: 교사 책상 방향(0/90/180/270). 기존 교사 책상은 고정 크기(가로 160×192)로 맞춘다.
- presence.note, note_until: 교사 상태 메시지.
- calls.next_announce_at, announce_count: 교무실 공용 화면 음성 안내.
"""

from alembic import op
import sqlalchemy as sa

from app.db import UTCDateTime

revision = "d41a9e2b7c10"
down_revision = "c5317a76562e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("seats") as b:
        b.add_column(sa.Column("rot", sa.Integer(), nullable=False, server_default="0"))
        b.create_check_constraint("ck_seats_rot", "rot IN (0, 90, 180, 270)")
    # 기존 교사 책상을 고정 크기로(배치도 안에 머물도록 x, y를 당긴다)
    op.execute(
        "UPDATE seats SET w = 160, h = 192, "
        "x = MIN(x, 1000 - 160), y = MIN(y, 1000 - 192) WHERE teacher_id IS NOT NULL"
    )
    with op.batch_alter_table("presence") as b:
        b.add_column(sa.Column("note", sa.String(length=30), nullable=False, server_default=""))
        b.add_column(sa.Column("note_until", UTCDateTime(), nullable=True))
    with op.batch_alter_table("calls") as b:
        b.add_column(sa.Column("next_announce_at", UTCDateTime(), nullable=True))
        b.add_column(sa.Column("announce_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("calls") as b:
        b.drop_column("announce_count")
        b.drop_column("next_announce_at")
    with op.batch_alter_table("presence") as b:
        b.drop_column("note_until")
        b.drop_column("note")
    with op.batch_alter_table("seats") as b:
        b.drop_constraint("ck_seats_rot", type_="check")
        b.drop_column("rot")
