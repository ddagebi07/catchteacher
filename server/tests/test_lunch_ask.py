"""점심 호출 허용 확인: 점심에 PC를 연속 5분 쓰면 그 교사 PC 앱에만 점심마다 한 번."""

from datetime import datetime, timedelta

import pytest

from app import clock
from app.models import AgentSignal
from app.services import events, lunch_ask
from app.services import presence as ps


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(lunch_ask, "queue_event", lambda _db, typ, data, target: out.append((typ, data, target)))
    lunch_ask._reset()
    return out


def at(h, m, s=0):
    clock.set_now(datetime(2027, 3, 8, h, m, s, tzinfo=clock.TZ))


def signal(db, teacher_id, *, idle=0, locked=False):
    row = db.get(AgentSignal, teacher_id)
    if row is None:
        row = AgentSignal(teacher_id=teacher_id, locked=False, suspended=False, idle_seconds=0, received_at=clock.now())
        db.add(row)
    row.idle_seconds, row.locked, row.received_at = idle, locked, clock.now()
    db.flush()


def tick(db, settings):
    ps.refresh_all(db, settings)
    return lunch_ask.ask_due(db, settings)


def test_asks_after_five_minutes_once(world, settings, sent):
    db, t1 = world["db"], world["t1"].id
    at(12, 55)
    signal(db, t1)
    assert tick(db, settings) == 0
    at(12, 59, 59)
    signal(db, t1)
    assert tick(db, settings) == 0  # 4분 59초
    at(13, 0)
    signal(db, t1)
    assert tick(db, settings) == 1
    typ, data, target = sent[0]
    assert typ == "lunch.ask" and data == {"teacher_id": t1, "until": "13:40"}
    agent = events.Subscriber(world["agent_dev"].id, "teacher_agent", t1, None, None)
    other = events.Subscriber(99, "teacher_agent", t1 + 1, None, None)
    assert target(agent) and not target(other)
    at(13, 10)
    signal(db, t1)
    assert tick(db, settings) == 0  # 점심마다 한 번


def test_idle_gap_restarts_count(world, settings, sent):
    db, t1 = world["db"], world["t1"].id
    at(12, 55)
    signal(db, t1)
    tick(db, settings)
    at(12, 58)
    signal(db, t1, idle=300)  # 입력이 끊겼다
    tick(db, settings)
    at(13, 2)
    signal(db, t1)
    assert tick(db, settings) == 0  # 다시 시작한 지 얼마 안 됨
    at(13, 7, 1)
    signal(db, t1)
    assert tick(db, settings) == 1


def test_not_asked_when_locked_present_or_outside_lunch(world, settings, sent):
    db, t1 = world["db"], world["t1"].id
    at(12, 51)
    signal(db, t1, locked=True)
    tick(db, settings)
    at(13, 10)
    signal(db, t1, locked=True)
    assert tick(db, settings) == 0
    # 이미 직접 재실을 눌렀다
    ps.set_status(db, world["t1"], "PRESENT", settings)
    db.flush()
    at(13, 20)
    signal(db, t1)
    tick(db, settings)
    at(13, 30)
    signal(db, t1)
    assert tick(db, settings) == 0
    # 점심이 아닌 시각
    at(10, 0)
    signal(db, t1)
    assert tick(db, settings) == 0 and not sent


def test_off_switch(world, settings, sent):
    db, t1 = world["db"], world["t1"].id
    settings.LUNCH_ASK_AFTER_MIN = 0
    at(12, 55)
    signal(db, t1)
    tick(db, settings)
    at(13, 30)
    signal(db, t1)
    assert tick(db, settings) == 0
