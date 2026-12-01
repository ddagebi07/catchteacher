"""timetable place and teacher timetable name

Revision ID: a3c8d2e6f417
Revises: e7b3c9a1f205
Create Date: 2026-12-01

- timetable.place: 수업하는 곳(학급).
- teachers.timetable_name: 시간표 파일에 적힌 이름(명단 이름과 다를 때). 겹치면 안 된다.

teachers는 다른 표가 가리키므로 batch(표 다시 만들기)를 쓰지 않는다(e7b3c9a1f205 참고).
"""

from alembic import op
import sqlalchemy as sa

revision = "a3c8d2e6f417"
down_revision = "e7b3c9a1f205"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "place" not in _cols("timetable"):
        op.add_column("timetable", sa.Column("place", sa.String(length=50), nullable=True))
    if "timetable_name" not in _cols("teachers"):
        op.add_column("teachers", sa.Column("timetable_name", sa.String(length=50), nullable=True))
        op.create_index("uq_teachers_timetable_name", "teachers", ["timetable_name"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_teachers_timetable_name", table_name="teachers")
    op.drop_column("teachers", "timetable_name")
    op.drop_column("timetable", "place")
