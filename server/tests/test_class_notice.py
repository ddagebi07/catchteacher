"""다음 교시 수업 알림: 시작 CLASS_NOTICE_LEAD_MIN분 전에 그 교시 수업이 있는 교사 PC 앱에만 한 번."""

from datetime import datetime, timedelta

import pytest

from app import clock
from app.services import class_notice, events


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(class_notice, "queue_event", lambda _db, typ, data, target: out.append((typ, data, target)))
    class_notice._sent.clear()
    return out


def _timetable(client, w, content):
    r = client.post("/api/admin/csv/timetable", json={"content": content, "dry_run": False}, headers=w["admin"])
    assert r.status_code == 200, r.text


def _periods(db):
    """시간표 CSV의 N교시 → 월요일 N번째 수업 교시(쉬는 시간·점심 칸은 건너뛴다)."""
    from app.models import Period

    rows = db.query(Period).filter(Period.weekday == 1, Period.kind == "class").order_by(Period.start_time).all()
    return {i + 1: p for i, p in enumerate(rows)}


def test_notice_before_class_with_place(world, bare_client, settings, sent):
    w, db = world, world["db"]
    _timetable(bare_client, w, "선생님,월,화,수,목,금\n예시교사1,2(2-3),,,,\n")
    start = _periods(db)[2].start_time
    # 시작 5분 전: 아직 이르다
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ).replace(second=0) - timedelta(minutes=5))
    assert class_notice.notify_due(db, settings) == 0
    # 시작 2분 전
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ) - timedelta(minutes=2))
    assert class_notice.notify_due(db, settings) == 1
    typ, data, target = sent[0]
    assert typ == "class.upcoming"
    assert data["teacher_id"] == w["t1"].id and data["period_no"] == _periods(db)[2].period_no and data["place"] == "2-3"
    assert data["minutes"] == 2 and data["start"] == start.strftime("%H:%M")
    # 같은 교시는 다시 보내지 않는다
    assert class_notice.notify_due(db, settings) == 0 and len(sent) == 1
    # 그 교사의 PC 앱에만 간다
    agent = events.Subscriber(w["agent_dev"].id, "teacher_agent", w["t1"].id, None, None)
    other = events.Subscriber(99, "teacher_agent", w["t1"].id + 1, None, None)
    web = events.Subscriber(98, "kiosk", None, None, None)
    assert target(agent) and not target(other) and not target(web)


def test_no_place_still_notifies(world, bare_client, settings, sent):
    w, db = world, world["db"]
    _timetable(bare_client, w, "선생님,월,화,수,목,금\n예시교사1,3,,,,\n")
    start = _periods(db)[3].start_time
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ) - timedelta(minutes=1))
    assert class_notice.notify_due(db, settings) == 1
    assert sent[0][1]["place"] is None and sent[0][1]["minutes"] == 1


def test_only_teachers_with_class_and_not_after_start(world, bare_client, settings, sent):
    w, db = world, world["db"]
    _timetable(bare_client, w, "선생님,월,화,수,목,금\n예시교사1,2,,,,\n")
    start = _periods(db)[2].start_time
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ) + timedelta(seconds=1))
    assert class_notice.notify_due(db, settings) == 0  # 이미 시작
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ) - timedelta(minutes=2))
    assert class_notice.notify_due(db, settings) == 1  # 교사1만(시간표가 있는 교사)
    assert {d["teacher_id"] for _, d, _ in sent} == {w["t1"].id}


def test_off_and_non_workday(world, bare_client, settings, sent, monkeypatch):
    w, db = world, world["db"]
    _timetable(bare_client, w, "선생님,월,화,수,목,금\n예시교사1,2,,,,\n")
    start = _periods(db)[2].start_time
    clock.set_now(datetime(2027, 3, 8, start.hour, start.minute, tzinfo=clock.TZ) - timedelta(minutes=2))
    monkeypatch.setattr(settings, "CLASS_NOTICE_LEAD_MIN", 0)
    assert class_notice.notify_due(db, settings) == 0
    monkeypatch.setattr(settings, "CLASS_NOTICE_LEAD_MIN", 3)
    clock.set_now(datetime(2027, 3, 7, start.hour, start.minute, tzinfo=clock.TZ) - timedelta(minutes=2))  # 일요일
    assert class_notice.notify_due(db, settings) == 0
