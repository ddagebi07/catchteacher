"""classroom e-board (학급 전자칠판)

Revision ID: f3b8e2d6a419
Revises: a7d2c4e8b951
Create Date: 2026-12-01

docs/EBOARD_PLAN.md 3장.
- classrooms, classroom_states, student_calls, student_call_deliveries, announcements, neis_cache 표
- devices.classroom_id, pairing_codes.classroom_id
- 기기·코드 종류 CHECK에 classroom 추가
- timetable.subject(과목명), lesson_places(학급·요일·교시별 수업 장소)
- schools(한 서버에 여러 학교, 사용자 결정 2026-12-01)와 첫 학교(id 1), site_settings(학교마다 다른 정보), call_places(학생 호출 장소)

devices는 다른 표(calls, deliveries, push_subscriptions …)가 가리킨다. CHECK를 바꾸려면 표를 다시 만들어야 하는데,
외래 키가 켜진 채로 DROP TABLE을 하면 가리키는 행 때문에 실패한다(2026-12-01 teachers 교훈).
migrations/env.py가 마이그레이션 동안 외래 키 검사를 끄고, 끝난 뒤 foreign_key_check로 깨진 참조가 없는지 확인한다
(SQLite 문서의 표 고치기 절차). defer_foreign_keys는 SQLite가 위반 개수만 세고 다시 검사하지 않아 쓸 수 없다.
"""

from alembic import op
import sqlalchemy as sa

import app.db

revision = "f3b8e2d6a419"
down_revision = "a7d2c4e8b951"
branch_labels = None
depends_on = None

OLD_DEVICE = ("teacher_agent", "teacher_web", "teacher_app", "student_web", "office_monitor", "kiosk", "board", "admin")
OLD_PAIRING = ("teacher", "teacher_phone", "office_monitor", "kiosk", "board", "admin")


def _q(values: tuple[str, ...]) -> str:
    return ", ".join(repr(v) for v in values)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    op.create_table(
        "schools",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    # 지금까지의 자료는 모두 한 학교의 것이다. 첫 학교를 만들어 둔다(이름은 관리 화면에서 정한다).
    op.execute("INSERT INTO schools (id, name, active) VALUES (1, '', 1)")
    if "classrooms" not in tables:
        op.create_table(
            "classrooms",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("school_id", sa.Integer(), nullable=False),
            sa.Column("grade", sa.Integer(), nullable=False),
            sa.Column("class_no", sa.Integer(), nullable=False),
            sa.Column("label", sa.String(length=10), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("homeroom_teacher_id", sa.Integer(), nullable=True),
            sa.CheckConstraint("grade BETWEEN 1 AND 9 AND class_no BETWEEN 1 AND 99", name="ck_classrooms_range"),
            sa.ForeignKeyConstraint(["homeroom_teacher_id"], ["teachers.id"]),
            sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("school_id", "grade", "class_no", name="uq_classrooms_school_grade_class"),
        )

    op.execute("DROP TABLE IF EXISTS _alembic_tmp_devices")
    with op.batch_alter_table("devices", recreate="always") as b:
        b.add_column(sa.Column("classroom_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_devices_classroom_id", "classrooms", ["classroom_id"], ["id"])
        b.drop_constraint("ck_devices_kind", type_="check")
        b.create_check_constraint("ck_devices_kind", f"kind IN ({_q(OLD_DEVICE + ('classroom',))})")
    # pairing_codes는 다른 표가 가리키지 않는다.
    with op.batch_alter_table("pairing_codes", recreate="always") as b:
        b.add_column(sa.Column("classroom_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_pairing_codes_classroom_id", "classrooms", ["classroom_id"], ["id"])
        b.drop_constraint("ck_pairing_kind", type_="check")
        b.create_check_constraint("ck_pairing_kind", f"kind IN ({_q(OLD_PAIRING + ('classroom',))})")

    cols = {c["name"] for c in sa.inspect(bind).get_columns("timetable")}
    if "subject" not in cols:
        op.add_column("timetable", sa.Column("subject", sa.String(length=30), nullable=True))
    op.create_table(
        "site_settings",
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("school_id", "key"),
    )
    op.create_table(
        "call_places",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "lesson_places",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("classroom_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("period_no", sa.Integer(), nullable=False),
        sa.Column("place", sa.String(length=50), nullable=False),
        sa.ForeignKeyConstraint(["classroom_id"], ["classrooms.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("classroom_id", "weekday", "period_no", name="uq_lesson_places_slot"),
    )
    op.create_table(
        "classroom_states",
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("overlay_ok", sa.Boolean(), nullable=False),
        sa.Column("app_version", sa.String(length=30), nullable=False),
        sa.Column("screen", sa.String(length=30), nullable=False),
        sa.Column("reported_at", app.db.UTCDateTime(), nullable=False),
        sa.CheckConstraint("mode IN ('ticker', 'full', 'off')", name="ck_classroom_states_mode"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"]),
        sa.PrimaryKeyConstraint("device_id"),
    )
    op.create_table(
        "student_calls",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("student_id", sa.String(length=20), nullable=False),
        sa.Column("classroom_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("place_kind", sa.String(length=10), nullable=False),
        sa.Column("office_id", sa.Integer(), nullable=True),
        sa.Column("place_id", sa.Integer(), nullable=True),
        sa.Column("place_label", sa.String(length=60), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=True),
        sa.Column("caller_name", sa.String(length=50), nullable=False),
        sa.Column("origin_device_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("created_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("expires_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("next_escalation_at", app.db.UTCDateTime(), nullable=True),
        sa.Column("responded_at", app.db.UTCDateTime(), nullable=True),
        sa.Column("responded_via", sa.String(length=10), nullable=True),
        sa.Column("closed_at", app.db.UTCDateTime(), nullable=True),
        sa.CheckConstraint("level BETWEEN 0 AND 2", name="ck_student_calls_level"),
        sa.CheckConstraint("place_kind IN ('office', 'place')", name="ck_student_calls_place"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'COMING', 'DONE', 'CANCELLED', 'EXPIRED')", name="ck_student_calls_status"
        ),
        sa.ForeignKeyConstraint(["classroom_id"], ["classrooms.id"]),
        sa.ForeignKeyConstraint(["office_id"], ["offices.id"]),
        sa.ForeignKeyConstraint(["place_id"], ["call_places.id"]),
        sa.ForeignKeyConstraint(["origin_device_id"], ["devices.id"]),
        sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_student_calls_classroom_status", "student_calls", ["classroom_id", "status"])
    op.create_index("ix_student_calls_next_escalation", "student_calls", ["next_escalation_at"])
    op.create_index(
        "uq_student_calls_open_student", "student_calls", ["student_id"], unique=True,
        sqlite_where=sa.text("status IN ('PENDING', 'COMING')"),
    )
    op.create_table(
        "student_call_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("call_id", sa.String(length=36), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("result", sa.String(length=10), nullable=False),
        sa.Column("at", app.db.UTCDateTime(), nullable=False),
        sa.Column("detail", sa.String(length=200), nullable=False),
        sa.CheckConstraint("channel IN ('student', 'board')", name="ck_scd_channel"),
        sa.CheckConstraint("result IN ('sent', 'skipped')", name="ck_scd_result"),
        sa.ForeignKeyConstraint(["call_id"], ["student_calls.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "announcements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=60), nullable=False),
        sa.Column("body", sa.String(length=1000), nullable=False),
        sa.Column("author_teacher_id", sa.Integer(), nullable=True),
        sa.Column("author_device_id", sa.Integer(), nullable=True),
        sa.Column("author_name", sa.String(length=50), nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("grade", sa.Integer(), nullable=True),
        sa.Column("class_no", sa.Integer(), nullable=True),
        sa.Column("starts_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("ends_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("created_at", app.db.UTCDateTime(), nullable=False),
        sa.Column("deleted_at", app.db.UTCDateTime(), nullable=True),
        sa.CheckConstraint("scope IN ('school', 'grade', 'class')", name="ck_announcements_scope"),
        sa.CheckConstraint("starts_at < ends_at", name="ck_announcements_period"),
        sa.ForeignKeyConstraint(["author_device_id"], ["devices.id"]),
        sa.ForeignKeyConstraint(["author_teacher_id"], ["teachers.id"]),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_announcements_ends_at", "announcements", ["ends_at"])
    op.create_table(
        "neis_cache",
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("fetched_at", app.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"]),
        sa.PrimaryKeyConstraint("school_id", "kind", "key"),
    )


def downgrade() -> None:
    op.drop_table("neis_cache")
    op.drop_index("ix_announcements_ends_at", table_name="announcements")
    op.drop_table("announcements")
    op.drop_table("student_call_deliveries")
    op.drop_index("uq_student_calls_open_student", table_name="student_calls")
    op.drop_index("ix_student_calls_next_escalation", table_name="student_calls")
    op.drop_index("ix_student_calls_classroom_status", table_name="student_calls")
    op.drop_table("student_calls")
    op.drop_table("classroom_states")
    op.drop_table("lesson_places")
    op.drop_table("call_places")
    op.drop_table("site_settings")
    op.drop_column("timetable", "subject")
    op.execute("DELETE FROM devices WHERE kind = 'classroom'")
    op.execute("DELETE FROM pairing_codes WHERE kind = 'classroom'")
    with op.batch_alter_table("pairing_codes", recreate="always") as b:
        b.drop_constraint("fk_pairing_codes_classroom_id", type_="foreignkey")
        b.drop_column("classroom_id")
        b.drop_constraint("ck_pairing_kind", type_="check")
        b.create_check_constraint("ck_pairing_kind", f"kind IN ({_q(OLD_PAIRING)})")
    with op.batch_alter_table("devices", recreate="always") as b:
        b.drop_constraint("fk_devices_classroom_id", type_="foreignkey")
        b.drop_column("classroom_id")
        b.drop_constraint("ck_devices_kind", type_="check")
        b.create_check_constraint("ck_devices_kind", f"kind IN ({_q(OLD_DEVICE)})")
    op.drop_table("classrooms")
    op.drop_table("schools")
