"""교사 책상을 작게(본교무실처럼 선생님이 수십 명인 곳, 사용자 지시 2026-12-01)

저장된 교사 책상(teacher_id가 있는 자리)을 새 크기로 줄인다. 가운데는 그대로 둔다.
가로로 놓은 책상 160×192 → 100×96, 세로로 놓은 책상 120×256 → 60×160.

Revision ID: d2f7a5c8b134
Revises: c6a2f8e3d915
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "d2f7a5c8b134"
down_revision = "c6a2f8e3d915"
branch_labels = None
depends_on = None

LONG, SHORT, ASPECT = 100, 60, 1.6


def _size(rot: int) -> tuple[int, int]:
    return (LONG, round(SHORT * ASPECT)) if rot in (0, 180) else (SHORT, round(LONG * ASPECT))


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, x, y, w, h, rot FROM seats WHERE teacher_id IS NOT NULL")).all()
    for id_, x, y, w, h, rot in rows:
        nw, nh = _size(rot)
        if (w, h) == (nw, nh):
            continue
        nx = min(max(0, x + (w - nw) // 2), 1000 - nw)
        ny = min(max(0, y + (h - nh) // 2), 1000 - nh)
        bind.execute(sa.text("UPDATE seats SET x=:x, y=:y, w=:w, h=:h WHERE id=:id"), {"x": nx, "y": ny, "w": nw, "h": nh, "id": id_})


def downgrade() -> None:
    pass  # 크기를 되돌리지 않는다(배치는 관리자 화면에서 다시 고칠 수 있다)
