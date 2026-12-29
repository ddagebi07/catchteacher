from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

SERVER = Path(__file__).resolve().parents[1]


def _cfg(url: str) -> Config:
    cfg = Config(str(SERVER / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_head_matches_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    command.check(cfg)  # 모델과 마이그레이션 사이에 차이가 있으면 예외


def test_partial_unique_indexes_and_pragmas(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(_cfg(url), "head")
    eng = create_engine(url)
    with eng.connect() as c:
        sql = dict(c.execute(text("SELECT name, sql FROM sqlite_master WHERE type='index'")).all())
    assert "WHERE status = 'PENDING'" in sql["uq_calls_pending_student"]
    assert "WHERE status IN ('REQUESTED', 'APPROVED')" in sql["uq_appointments_active_slot"]


def test_connection_pragmas(engine):
    with engine.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert c.execute(text("PRAGMA busy_timeout")).scalar() == 5000


def test_upgrade_with_existing_rows_referencing_teachers(tmp_path):
    """운영 DB처럼 teachers를 가리키는 행이 있어도 올라가야 한다(2026-12-01 배포 실패 재현).

    처음 배포한 is_admin 마이그레이션은 표를 다시 만들다 외래 키로 실패하고 임시 표를 남겼다.
    """
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "d41a9e2b7c10")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO offices (id, name, active) VALUES (1, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, office_id, name, auto_approve, unresponsive, missed_streak, active)"
                       " VALUES (1, 1, '홍길동', 0, 0, 0, 1)"))
        c.execute(text("INSERT INTO presence (teacher_id, status, source, call_mode, call_mode_source, changed_at)"
                       " VALUES (1, 'PRESENT', 'manual', 'FREE', 'default', '2026-12-01 00:00:00')"))
        c.execute(text("CREATE TABLE _alembic_tmp_teachers (id INTEGER)"))  # 실패한 첫 배포가 남긴 표
    eng.dispose()
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT name, is_admin FROM teachers")).all() == [("홍길동", 0)]
        assert c.execute(text("SELECT count(*) FROM presence")).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM sqlite_master WHERE name = '_alembic_tmp_teachers'")).scalar() == 0


def test_old_desks_shrink_around_their_center(tmp_path):
    """저장돼 있던 큰 책상은 가운데를 지키며 새 크기로 줄고, 이름표 상자는 그대로다."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "c6a2f8e3d915")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO offices (id, name, active) VALUES (1, '교무실A', 1)"))
        for i in (1, 2):
            c.execute(text("INSERT INTO teachers (id, office_id, name, auto_approve, unresponsive, missed_streak, active)"
                           f" VALUES ({i}, 1, '교사{i}', 0, 0, 0, 1)"))
        ins = "INSERT INTO seats (office_id, teacher_id, label, x, y, w, h, rot) VALUES (1, :t, :l, :x, :y, :w, :h, :r)"
        c.execute(text(ins), {"t": 1, "l": "", "x": 100, "y": 100, "w": 160, "h": 192, "r": 0})
        c.execute(text(ins), {"t": 2, "l": "", "x": 880, "y": 744, "w": 120, "h": 256, "r": 90})
        c.execute(text(ins), {"t": None, "l": "출입문", "x": 0, "y": 0, "w": 150, "h": 120, "r": 0})
    eng.dispose()
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        rows = c.execute(text("SELECT x, y, w, h, rot FROM seats ORDER BY id")).all()
    assert rows == [(130, 148, 100, 96, 0), (910, 792, 60, 160, 90), (0, 0, 150, 120, 0)]


def test_teacher_absences_table_created_once(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "e5a1c9d3f726")
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM teacher_absences")).scalar() == 0


def test_classroom_migration_with_rows_referencing_devices(tmp_path):
    """전자칠판 마이그레이션은 devices 표를 다시 만든다. 운영처럼 devices를 가리키는 행(calls 등)이 있어도 올라가야 한다."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "a7d2c4e8b951")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        c.execute(text("INSERT INTO offices (id, name, active) VALUES (1, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, office_id, name, auto_approve, unresponsive, missed_streak, active, is_admin)"
                       " VALUES (1, 1, '홍길동', 0, 0, 0, 1, 0)"))
        c.execute(text("INSERT INTO students (student_id, blocked, created_at) VALUES ('10203', 0, '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO devices (id, kind, token_hash, office_id, label, shared, created_at)"
                       " VALUES (7, 'kiosk', 'h', 1, '', 0, '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO calls (id, student_id, teacher_id, category, status, auth_method, created_at, expires_at,"
                       " level, announce_count, origin_device_id) VALUES ('c1', '10203', 1, 'question', 'EXPIRED', 'manual',"
                       " '2026-12-01 00:00:00', '2026-12-01 00:02:00', 0, 0, 7)"))
    eng.dispose()
    command.upgrade(cfg, "f3b8e2d6a419")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        assert c.execute(text("SELECT id, kind, classroom_id FROM devices")).all() == [(7, "kiosk", None)]
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
        c.execute(text("INSERT INTO classrooms (id, school_id, grade, class_no, label, active) VALUES (1, 1, 1, 2, '1-2', 1)"))
        c.execute(text("INSERT INTO devices (kind, token_hash, classroom_id, label, shared, created_at)"
                       " VALUES ('classroom', 'h2', 1, '', 0, '2026-12-01 00:00:00')"))
    command.downgrade(cfg, "a7d2c4e8b951")
    command.upgrade(cfg, "f3b8e2d6a419")


def test_multi_school_migration_keeps_rows_in_first_school(tmp_path):
    """T1: 기존 자료는 첫 학교로 들어가고, 학교 안에서만 겹치면 안 되는 값이 학교별로 바뀐다. 운영처럼 서로 가리키는 행이 있어도 올라간다."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "f3b8e2d6a419")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        c.execute(text("INSERT INTO offices (id, name, active) VALUES (1, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, office_id, name, auto_approve, unresponsive, missed_streak, active, is_admin,"
                       " timetable_name) VALUES (1, 1, '홍길동', 0, 0, 0, 1, 1, '홍')"))
        c.execute(text("INSERT INTO students (student_id, blocked, created_at) VALUES ('10203', 1, '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO students (student_id, blocked, created_at) VALUES ('10204', 0, '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO devices (id, kind, token_hash, teacher_id, label, shared, created_at)"
                       " VALUES (7, 'teacher_web', 'h', 1, '', 0, '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO pairing_codes (id, code_hash, kind, office_id, expires_at) VALUES (1, 'x', 'kiosk', 1,"
                       " '2026-12-02 00:00:00')"))
        c.execute(text("INSERT INTO periods (id, weekday, period_no, kind, label, start_time, end_time)"
                       " VALUES (1, 1, 1, 'class', '1교시', '09:00:00', '09:50:00')"))
        c.execute(text("INSERT INTO call_rules (teacher_id, period_id, mode) VALUES (1, 1, 'DND')"))
        c.execute(text("INSERT INTO calendar_days (date, type) VALUES ('2027-05-05', 'holiday')"))
        c.execute(text("INSERT INTO duties (id, category, name, sort) VALUES (1, '교무', '시간표', 0)"))
        c.execute(text("INSERT INTO calls (id, student_id, teacher_id, category, status, auth_method, created_at, expires_at,"
                       " level, announce_count, origin_device_id) VALUES ('c1', '10204', 1, 'question', 'EXPIRED', 'manual',"
                       " '2026-12-01 00:00:00', '2026-12-01 00:02:00', 0, 0, 7)"))
    eng.dispose()
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
        for t in ("offices", "teachers", "devices", "pairing_codes", "periods", "calendar_days", "duties", "calls"):
            assert c.execute(text(f"SELECT DISTINCT school_id FROM {t}")).all() == [(1,)], t
        assert c.execute(text("SELECT school_id, student_id FROM student_blocks")).all() == [(1, "10203")]
        assert c.execute(text("SELECT operator FROM devices")).all() == [(0,)]
        # 두 번째 학교는 같은 교무실 이름·교시·날짜·시간표 이름을 쓸 수 있다
        c.execute(text("INSERT INTO schools (id, name, active) VALUES (2, '', 1)"))
        c.execute(text("INSERT INTO offices (id, school_id, name, active) VALUES (2, 2, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, school_id, office_id, name, auto_approve, unresponsive, missed_streak, active,"
                       " is_admin, timetable_name) VALUES (2, 2, 2, '홍길동', 0, 0, 0, 1, 0, '홍')"))
        c.execute(text("INSERT INTO periods (school_id, weekday, period_no, kind, label, start_time, end_time)"
                       " VALUES (2, 1, 1, 'class', '1교시', '09:00:00', '09:50:00')"))
        c.execute(text("INSERT INTO calendar_days (school_id, date, type) VALUES (2, '2027-05-05', 'holiday')"))
    eng.dispose()
    # 학교가 둘이면 되돌리지 않는다
    import pytest

    with pytest.raises(Exception, match="되돌릴 수 없습니다"):
        command.downgrade(cfg, "f3b8e2d6a419")


def test_multi_school_downgrade_with_one_school(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "f3b8e2d6a419")
    command.upgrade(cfg, "head")
    command.check(cfg)


def test_waitlist_phone_numbers_are_erased(tmp_path):
    """전화번호 열을 지우고(사용자 승인 2026-12-29) 줄선 학생은 남긴다. DB 파일에도 번호가 남지 않아야 한다."""
    path = tmp_path / "m.db"
    url = f"sqlite:///{path}"
    cfg = _cfg(url)
    command.upgrade(cfg, "b4e9c1a7d362")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO offices (id, school_id, name, active) VALUES (1, 1, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, school_id, office_id, name, auto_approve, unresponsive, missed_streak, active,"
                       " is_admin) VALUES (1, 1, 1, '홍길동', 0, 0, 0, 1, 0)"))
        c.execute(text("INSERT INTO waitlist (teacher_id, student_id, phone, created_at)"
                       " VALUES (1, '10203', '01055556666', '2026-12-29 00:00:00')"))
    eng.dispose()
    assert b"01055556666" in path.read_bytes()
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT teacher_id, student_id FROM waitlist")).all() == [(1, "10203")]
        assert "phone" not in {r[1] for r in c.execute(text("PRAGMA table_info(waitlist)"))}
    eng.dispose()
    assert b"01055556666" not in path.read_bytes()
    command.downgrade(cfg, "b4e9c1a7d362")
    command.upgrade(cfg, "head")
    command.check(cfg)
