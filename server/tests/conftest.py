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
    # 배경 스케줄러는 끈다(실행 시점에 따라 결과가 달라지지 않게). 스케줄러 동작은 각 테스트가 직접 부른다.
    return create_app(settings, run_scheduler=False)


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
    from app.services import tenancy

    sid = tenancy.first_school_id(db)
    for kind in ("offices", "teachers", "periods", "timetable", "calendar"):
        run_import(db, kind, TEMPLATES / f"{kind}.csv", dry_run=False, sid=sid)
    db.commit()
    return db


def make_device(db, kind, *, teacher_id=None, office_id=None, student_id=None, school_id=None, **extra):
    """테스트용 기기를 바로 만든다. Bearer 머리글을 돌려준다. 학교는 교사·교무실의 학교, 없으면 첫 학교."""
    from app.models import Device, Office, Teacher
    from app.security import hash_secret, new_token
    from app.services import tenancy

    if school_id is None:
        owner = (db.get(Teacher, teacher_id) if teacher_id else None) or (db.get(Office, office_id) if office_id else None)
        school_id = owner.school_id if owner is not None else tenancy.first_school_id(db)
    token = new_token()
    d = Device(school_id=school_id, kind=kind, token_hash=hash_secret(token), teacher_id=teacher_id, office_id=office_id, **extra,
               student_id=student_id, label="test", created_at=clock.now())
    db.add(d)
    db.commit()
    return {"Authorization": f"Bearer {token}"}, d


@pytest.fixture
def world(seeded):
    """교무실A, 예시교사1·2, 복도·공용 화면·교사 기기."""
    from sqlalchemy import select

    from app.models import Office, Teacher

    db = seeded
    a = db.scalar(select(Office).where(Office.name == "교무실A"))
    t1 = db.scalar(select(Teacher).where(Teacher.name == "예시교사1"))
    t2 = db.scalar(select(Teacher).where(Teacher.name == "예시교사2"))
    kiosk, kiosk_dev = make_device(db, "kiosk", office_id=a.id)
    board, board_dev = make_device(db, "board", office_id=a.id)
    teacher1, _ = make_device(db, "teacher_web", teacher_id=t1.id)
    teacher1b, agent_dev = make_device(db, "teacher_agent", teacher_id=t1.id)
    teacher2, _ = make_device(db, "teacher_web", teacher_id=t2.id)
    admin, _ = make_device(db, "admin")
    return dict(db=db, office=a, t1=t1, t2=t2, kiosk=kiosk, kiosk_dev=kiosk_dev, board=board,
                board_dev=board_dev, agent_dev=agent_dev, teacher1=teacher1, teacher1b=teacher1b, teacher2=teacher2, admin=admin)
