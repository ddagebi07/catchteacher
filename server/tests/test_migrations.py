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


def test_do_not_disturb_is_reset_to_free(tmp_path):
    """방해 금지였던 교사는 Free로 돌아오고, 쓰지 않는 호출 설정 행은 지워진다. 두 번 돌려도 같다."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _cfg(url)
    command.upgrade(cfg, "e5a1c9d3f726")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("INSERT INTO offices (id, name, active) VALUES (1, '교무실A', 1)"))
        c.execute(text("INSERT INTO teachers (id, office_id, name, auto_approve, unresponsive, missed_streak, active)"
                       " VALUES (1, 1, '홍길동', 0, 0, 0, 1)"))
        c.execute(text("INSERT INTO presence (teacher_id, status, source, call_mode, call_mode_source, changed_at)"
                       " VALUES (1, 'PRESENT', 'manual', 'DND', 'instant', '2026-12-01 00:00:00')"))
        c.execute(text("INSERT INTO call_overrides (teacher_id, mode, set_at, expires_at, set_by_device_id)"
                       " VALUES (1, 'DND', '2026-12-01 00:00:00', '2026-12-01 01:00:00', NULL)"))
    eng.dispose()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "e5a1c9d3f726")
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT status, call_mode, call_mode_source FROM presence")).all() == [("PRESENT", "FREE", "default")]
        assert c.execute(text("SELECT count(*) FROM call_overrides")).scalar() == 0
