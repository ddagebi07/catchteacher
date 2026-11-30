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
