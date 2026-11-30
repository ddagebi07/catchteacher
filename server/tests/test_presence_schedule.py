"""재실 자동 판정(PLAN 3.1, 13장 '재실'). 사용자 지시 2026-12-01: 시간표에 맞춰 재실·수업 중·부재 자동 전환.

예시 CSV: 월·화 1교시 09:00~09:50, 2교시 10:00~10:50. 예시교사1은 월 1·2교시 수업.
근무 시간 기본값 08:00~17:00. 2027-03-01(월) 휴일, 2027-05-08(토)은 월요일 시간표로 근무.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app import clock
from app.models import PresenceOverride
from app.services import presence as ps
from app.services import schedule

KST = clock.TZ


def at(y, mo, d, h, mi, s=0):
    clock.set_now(datetime(y, mo, d, h, mi, s, tzinfo=KST))


def status(world, settings, who="t1"):
    db = world["db"]
    ps.refresh_all(db, settings)
    db.commit()
    st = ps.get(db, world[who].id)
    return st.status, st.source


@pytest.mark.parametrize(
    ("hms", "expected"),
    [
        ((7, 59, 59), ("AWAY", "hours")),
        ((8, 0, 0), ("PRESENT", "schedule")),
        ((8, 59, 59), ("PRESENT", "schedule")),
        ((9, 0, 0), ("IN_CLASS", "schedule")),  # 시작 포함
        ((9, 49, 59), ("IN_CLASS", "schedule")),
        ((9, 50, 0), ("PRESENT", "schedule")),  # 종료 제외
        ((10, 0, 0), ("IN_CLASS", "schedule")),
        ((16, 59, 59), ("PRESENT", "schedule")),
        ((17, 0, 0), ("AWAY", "hours")),
        ((0, 0, 0), ("AWAY", "hours")),  # 자정
    ],
)
def test_period_and_hours_boundaries(world, settings, hms, expected):
    at(2027, 3, 8, *hms)  # 월
    assert status(world, settings) == expected


def test_other_teacher_without_class_is_present(world, settings):
    at(2027, 3, 9, 9, 10)  # 화 1교시: 예시교사1은 수업 없음
    assert status(world, settings) == ("PRESENT", "schedule")
    at(2027, 3, 9, 13, 40)  # 화 5교시: 예시교사2 수업
    assert status(world, settings, "t2") == ("IN_CLASS", "schedule")


def test_weekend_holiday_and_substitute_day(world, settings):
    at(2027, 3, 6, 10, 0)  # 토
    assert status(world, settings) == ("AWAY", "hours")
    at(2027, 3, 1, 9, 10)  # 월이지만 휴일
    assert status(world, settings) == ("AWAY", "hours")
    at(2027, 5, 8, 9, 10)  # 토지만 월요일 시간표로 근무
    assert status(world, settings) == ("IN_CLASS", "schedule")


def test_manual_override_until_next_boundary(world, settings, bare_client):
    w = world
    at(2027, 3, 8, 9, 10)  # 월 1교시 수업 중에 재실로 직접 바꿈
    r = bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=w["teacher1"])
    body = r.json()
    assert body["status"] == "PRESENT" and body["source"] == "manual" and body["callable"] is True
    assert body["presence_expires_at"].startswith("2027-03-08T00:50:00")  # 09:50 서울
    at(2027, 3, 8, 9, 49, 59)
    assert status(w, settings) == ("PRESENT", "manual")
    at(2027, 3, 8, 9, 50, 0)  # 경계에서 끝나고 자동으로
    assert status(w, settings) == ("PRESENT", "schedule")
    assert w["db"].get(PresenceOverride, w["t1"].id) is None
    at(2027, 3, 8, 10, 0)
    assert status(w, settings) == ("IN_CLASS", "schedule")


def test_away_override_then_auto(world, settings, bare_client):
    w = world
    at(2027, 3, 8, 11, 0)  # 3교시(수업 없음)
    r = bare_client.put("/api/teacher/presence", json={"status": "AWAY"}, headers=w["teacher1"])
    assert (r.json()["status"], r.json()["source"]) == ("AWAY", "manual")
    r = bare_client.put("/api/teacher/presence", json={"status": "AUTO"}, headers=w["teacher1"])
    assert (r.json()["status"], r.json()["source"]) == ("PRESENT", "schedule")
    assert r.json()["presence_expires_at"] is None


def test_override_after_last_boundary_lasts_until_midnight(world, settings, bare_client):
    w = world
    at(2027, 3, 8, 18, 0)
    r = bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=w["teacher1"])
    assert r.json()["presence_expires_at"].startswith("2027-03-08T14:59:59")  # 23:59:59 서울
    at(2027, 3, 8, 23, 59, 58)
    assert status(w, settings) == ("PRESENT", "manual")
    at(2027, 3, 9, 0, 0, 0)
    assert status(w, settings) == ("AWAY", "hours")


def test_refresh_only_reports_changes(world, settings):
    db = world["db"]
    at(2027, 3, 8, 8, 30)
    assert ps.refresh_all(db, settings) >= 2  # 처음에는 모두 새로 계산
    assert ps.refresh_all(db, settings) == 0
    at(2027, 3, 8, 9, 0)
    assert ps.refresh_all(db, settings) == 2  # 예시교사1·2 수업 시작


def test_next_boundary_includes_work_hours(world, settings):
    db = world["db"]
    at(2027, 3, 8, 7, 0)
    assert schedule.next_boundary(db, clock.now(), "08:00", "17:00") == datetime(2027, 3, 7, 23, 0, tzinfo=UTC)
    at(2027, 3, 6, 10, 0)  # 토: 근무일 아님 → 그날 끝
    assert schedule.next_boundary(db, clock.now(), "08:00", "17:00") == datetime(2027, 3, 6, 14, 59, 59, tzinfo=UTC)


def _ctx(in_hours=True):
    return schedule.Context(in_hours=in_hours, weekday=1, period=None)


@pytest.mark.parametrize(
    ("age", "idle", "expected"),
    [
        (90, 0, "PRESENT"),  # 90초는 초과일 때 AWAY
        (91, 0, "AWAY"),
        (10, 899, "PRESENT"),
        (10, 900, "AWAY"),  # 900초는 이상일 때 AWAY
    ],
)
def test_agent_signal_thresholds(settings, age, idle, expected):
    now = datetime(2027, 3, 8, 2, 0, tzinfo=UTC)
    sig = SimpleNamespace(received_at=now - timedelta(seconds=age), locked=False, suspended=False, idle_seconds=idle)
    assert ps.evaluate(now, None, _ctx(), False, sig, settings)[0] == expected


def test_evaluate_priority(settings):
    now = datetime(2027, 3, 8, 2, 0, tzinfo=UTC)
    ov = SimpleNamespace(status="PRESENT", expires_at=now + timedelta(minutes=5))
    assert ps.evaluate(now, ov, _ctx(in_hours=False), True, None, settings) == ("PRESENT", "manual")
    expired = SimpleNamespace(status="PRESENT", expires_at=now)
    assert ps.evaluate(now, expired, _ctx(in_hours=False), True, None, settings) == ("AWAY", "hours")
    assert ps.evaluate(now, None, _ctx(), True, None, settings) == ("IN_CLASS", "schedule")
    locked = SimpleNamespace(received_at=now, locked=True, suspended=False, idle_seconds=0)
    assert ps.evaluate(now, None, _ctx(), False, locked, settings) == ("AWAY", "agent")
