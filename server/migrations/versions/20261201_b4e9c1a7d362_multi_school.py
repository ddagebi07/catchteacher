"""multi-school: 기존 표에 school_id (T1)

Revision ID: b4e9c1a7d362
Revises: f3b8e2d6a419
Create Date: 2026-12-01

docs/EBOARD_PLAN.md 10장 T1(사용자 승인 2026-12-01).
- offices, teachers, devices, pairing_codes, periods, calendar_days, duties, calls에 school_id(NOT NULL, schools 참조).
  지금까지의 자료는 모두 첫 학교의 것이다.
- 학교 안에서만 겹치면 안 되는 것: 교무실 이름, 교사의 시간표 이름, (요일, 교시 순번), 학사일정 날짜,
  학생의 대기 호출(학번은 학교마다 겹친다). calls.school_id는 교사의 학교로 채운다.
- student_blocks: 학교별 학번 차단. 예전 students.blocked=1은 첫 학교의 차단으로 옮긴다.
- devices.operator: 서버 운영자 기기(학교 추가).

표를 다시 만드는 동안 외래 키 검사는 migrations/env.py가 끄고, 끝나면 foreign_key_check로 확인한다.
"""

from alembic import op
import sqlalchemy as sa

import app.db

revision = "b4e9c1a7d362"
down_revision = "f3b8e2d6a419"
branch_labels = None
depends_on = None

TABLES = ("offices", "teachers", "devices", "pairing_codes", "periods", "duties")
# 이름 없는 UNIQUE를 지우려면 배치 모드에 이름 규칙을 줘야 한다(Alembic 문서 'Dropping Unnamed or Named Foreign Key Constraints').
NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def _first_school(bind) -> int:
    sid = bind.execute(sa.text("SELECT MIN(id) FROM schools")).scalar()
    if sid is None:
        bind.execute(sa.text("INSERT INTO schools (name, active) VALUES ('', 1)"))
        sid = bind.execute(sa.text("SELECT MIN(id) FROM schools")).scalar()
    return int(sid)


def upgrade() -> None:
    bind = op.get_bind()
    sid = _first_school(bind)
    # 학교 이름은 이제 schools.name에 둔다(관리 화면 '학교 이름'과 학교 추가 화면이 같은 값을 쓴다).
    op.execute("UPDATE schools SET name = COALESCE((SELECT json_extract(value, '$') FROM site_settings "
               "WHERE site_settings.school_id = schools.id AND key = 'school_name'), name) WHERE name = ''")
    op.execute("DELETE FROM site_settings WHERE key = 'school_name'")
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS _alembic_tmp_{t}")
        op.add_column(t, sa.Column("school_id", sa.Integer(), nullable=True))
        op.execute(sa.text(f"UPDATE {t} SET school_id = :sid").bindparams(sid=sid))

    with op.batch_alter_table("offices", recreate="always", naming_convention=NAMING) as b:
        b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_offices_school_id", "schools", ["school_id"], ["id"])
        b.drop_constraint("uq_offices_name", type_="unique")
        b.create_unique_constraint("uq_offices_school_name", ["school_id", "name"])

    op.drop_index("uq_teachers_timetable_name", table_name="teachers")
    with op.batch_alter_table("teachers", recreate="always") as b:
        b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_teachers_school_id", "schools", ["school_id"], ["id"])
    op.create_index("uq_teachers_timetable_name", "teachers", ["school_id", "timetable_name"], unique=True)

    with op.batch_alter_table("devices", recreate="always") as b:
        b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_devices_school_id", "schools", ["school_id"], ["id"])
        b.add_column(sa.Column("operator", sa.Boolean(), server_default="0", nullable=False))

    for t in ("pairing_codes", "duties"):
        with op.batch_alter_table(t, recreate="always") as b:
            b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
            b.create_foreign_key(f"fk_{t}_school_id", "schools", ["school_id"], ["id"])

    op.execute("DROP TABLE IF EXISTS _alembic_tmp_calls")
    op.add_column("calls", sa.Column("school_id", sa.Integer(), nullable=True))
    op.execute("UPDATE calls SET school_id = (SELECT school_id FROM teachers WHERE teachers.id = calls.teacher_id)")
    op.drop_index("uq_calls_pending_student", table_name="calls")
    with op.batch_alter_table("calls", recreate="always") as b:
        b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_calls_school_id", "schools", ["school_id"], ["id"])
    op.create_index("uq_calls_pending_student", "calls", ["school_id", "student_id"], unique=True,
                    sqlite_where=sa.text("status = 'PENDING'"))

    with op.batch_alter_table("periods", recreate="always", naming_convention=NAMING) as b:
        b.alter_column("school_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_periods_school_id", "schools", ["school_id"], ["id"])
        b.drop_constraint("uq_periods_weekday", type_="unique")
        b.create_unique_constraint("uq_periods_school_weekday_no", ["school_id", "weekday", "period_no"])

    # calendar_days: 기본 키가 (school_id, date)로 바뀐다. 가리키는 표가 없어 새로 만들어 옮긴다.
    op.execute("DROP TABLE IF EXISTS _new_calendar_days")
    op.create_table(
        "_new_calendar_days",
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("type", sa.String(length=15), nullable=False),
        sa.Column("use_weekday", sa.Integer(), nullable=True),
        sa.CheckConstraint("type IN ('holiday', 'use_weekday')", name="ck_cal_type"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("school_id", "date"),
    )
    op.execute(sa.text("INSERT INTO _new_calendar_days (school_id, date, type, use_weekday) "
                       "SELECT :sid, date, type, use_weekday FROM calendar_days").bindparams(sid=sid))
    op.drop_table("calendar_days")
    op.rename_table("_new_calendar_days", "calendar_days")

    op.create_table(
        "student_blocks",
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.String(length=20), nullable=False),
        sa.Column("created_at", app.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("school_id", "student_id"),
    )
    op.execute(sa.text("INSERT INTO student_blocks (school_id, student_id, created_at) "
                       "SELECT :sid, student_id, created_at FROM students WHERE blocked = 1").bindparams(sid=sid))


def downgrade() -> None:
    bind = op.get_bind()
    n = bind.execute(sa.text("SELECT COUNT(*) FROM schools")).scalar()
    if n and n > 1:
        raise RuntimeError("학교가 둘 이상이면 되돌릴 수 없습니다(자료가 섞입니다).")
    op.execute("UPDATE students SET blocked = 1 WHERE student_id IN (SELECT student_id FROM student_blocks)")
    op.drop_table("student_blocks")

    op.create_table(
        "_old_calendar_days",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("type", sa.String(length=15), nullable=False),
        sa.Column("use_weekday", sa.Integer(), nullable=True),
        sa.CheckConstraint("type IN ('holiday', 'use_weekday')", name="ck_cal_type"),
        sa.PrimaryKeyConstraint("date"),
    )
    op.execute("INSERT INTO _old_calendar_days (date, type, use_weekday) SELECT date, type, use_weekday FROM calendar_days")
    op.drop_table("calendar_days")
    op.rename_table("_old_calendar_days", "calendar_days")

    with op.batch_alter_table("periods", recreate="always") as b:
        b.drop_constraint("uq_periods_school_weekday_no", type_="unique")
        b.drop_constraint("fk_periods_school_id", type_="foreignkey")
        b.drop_column("school_id")
        b.create_unique_constraint("uq_periods_weekday", ["weekday", "period_no"])
    op.drop_index("uq_calls_pending_student", table_name="calls")
    with op.batch_alter_table("calls", recreate="always") as b:
        b.drop_constraint("fk_calls_school_id", type_="foreignkey")
        b.drop_column("school_id")
    op.create_index("uq_calls_pending_student", "calls", ["student_id"], unique=True,
                    sqlite_where=sa.text("status = 'PENDING'"))
    for t in ("pairing_codes", "duties"):
        with op.batch_alter_table(t, recreate="always") as b:
            b.drop_constraint(f"fk_{t}_school_id", type_="foreignkey")
            b.drop_column("school_id")
    with op.batch_alter_table("devices", recreate="always") as b:
        b.drop_constraint("fk_devices_school_id", type_="foreignkey")
        b.drop_column("school_id")
        b.drop_column("operator")
    op.drop_index("uq_teachers_timetable_name", table_name="teachers")
    with op.batch_alter_table("teachers", recreate="always") as b:
        b.drop_constraint("fk_teachers_school_id", type_="foreignkey")
        b.drop_column("school_id")
    op.create_index("uq_teachers_timetable_name", "teachers", ["timetable_name"], unique=True)
    with op.batch_alter_table("offices", recreate="always") as b:
        b.drop_constraint("uq_offices_school_name", type_="unique")
        b.drop_constraint("fk_offices_school_id", type_="foreignkey")
        b.drop_column("school_id")
        b.create_unique_constraint("uq_offices_name", ["name"])
