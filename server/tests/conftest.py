from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import clock, db as dbmod
from app.config import Settings, get_settings
from app.db import Base
from app.main import create_app
from app.services.ratelimit import limiter

DOMAIN = "call.test"
ORIGIN = f"https://{DOMAIN}"
TEMPLATES = Path(__file__).resolve().parents[2] / "data-templates"


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("TC_DOMAIN", DOMAIN)
    monkeypatch.setenv("TC_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TC_APP_ORIGINS", '["https://localhost"]')
    get_settings.cache_clear()
    s = get_settings()
    yield s
    get_settings.cache_clear()


@pytest.fixture
def engine(settings):
    eng = dbmod.init_engine(settings.database_url)
    from app import models  # noqa: F401

    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()
    dbmod._engine = None
    dbmod._SessionLocal = None


@pytest.fixture(autouse=True)
def _reset_state():
    limiter.clear()
    clock.set_now(datetime(2027, 3, 2, 0, 30, tzinfo=UTC))  # 서울 2027-03-02(화) 09:30
    yield
    clock.reset()
    limiter.clear()


@pytest.fixture
def db(engine):
    s = dbmod.session_factory()()
    yield s
    s.rollback()
    s.close()


@pytest.fixture
def app(settings, engine):
    return create_app(settings)


@pytest.fixture
def client(app):
    # __Host- 쿠키는 Secure라서 https 주소로 보내야 다시 전송된다.
    with TestClient(app, base_url=f"https://{DOMAIN}", headers={"Origin": ORIGIN}) as c:
        yield c


@pytest.fixture
def bare_client(app):
    """Origin 머리글 없는 클라이언트(트레이 앱·모니터처럼)."""
    with TestClient(app, base_url=f"https://{DOMAIN}") as c:
        yield c


@pytest.fixture
def seeded(db):
    """예시 CSV를 모두 가져온 상태."""
    from app.importer import run_import

    for kind in ("offices", "teachers", "periods", "timetable", "calendar"):
        run_import(db, kind, TEMPLATES / f"{kind}.csv", dry_run=False)
    db.commit()
    return db
