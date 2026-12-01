"""재실 자동 판정(PLAN 3.1, 13장 '재실'). 사용자 지시 2026-12-01: 시간표에 맞춰 재실·수업 중·부재 자동 전환.

예시 CSV: 월·화 1교시 09:00~09:50, 2교시 10:00~10:50. 예시교사1은 월 1·2교시 수업.
근무 시간 기본값 08:00~17:00. 2027-03-01(월) 휴일, 2027-05-08(토)은 월요일 시간표로 근무.
"""

from datetime import UTC, datetime, time, timedelta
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


# ── 점심시간: 기본 부재, 돌아오면 재실(사용자 지시 2026-12-01) ──
def test_lunch_defaults_to_away_without_agent(world, settings):
    at(2027, 3, 8, 12, 49, 59)  # 4교시 끝 무렵
    assert status(world, settings)[0] in ("PRESENT", "IN_CLASS")
    at(2027, 3, 8, 12, 50)  # 점심 시작(시작 포함)
    assert status(world, settings) == ("AWAY", "lunch")
    at(2027, 3, 8, 13, 39, 59)
    assert status(world, settings) == ("AWAY", "lunch")
    at(2027, 3, 8, 13, 40)  # 점심 끝(종료 제외): 5교시. 예시교사1은 수업 없음 → 시간표대로 재실
    assert status(world, settings) == ("PRESENT", "schedule")


def test_lunch_manual_present_lasts_until_lunch_ends(world, settings):
    db = world["db"]
    at(2027, 3, 8, 12, 55)
    assert status(world, settings) == ("AWAY", "lunch")
    ps.set_status(db, world["t1"], "PRESENT", settings)
    db.commit()
    assert status(world, settings) == ("PRESENT", "manual")
    at(2027, 3, 8, 13, 40)
    assert status(world, settings) == ("PRESENT", "schedule")


def _lunch_ctx():
    p = SimpleNamespace(kind="lunch", start_time=time(12, 50), end_time=time(13, 40), period_no=9)
    return schedule.Context(in_hours=True, weekday=1, period=p)


def _signal(now, *, age=5, idle=0, locked=False):
    return SimpleNamespace(received_at=now - timedelta(seconds=age), locked=locked, suspended=False, idle_seconds=idle)


def test_lunch_return_detected_by_agent_activity(settings):
    now = datetime(2027, 3, 8, 13, 10, tzinfo=KST)
    ev = lambda sig: ps.evaluate(now, None, _lunch_ctx(), False, sig, settings)  # noqa: E731
    # 점심 시작 뒤에 키보드·마우스를 썼다(10분 전이 마지막 사용) → 돌아옴
    assert ev(_signal(now, idle=600)) == ("PRESENT", "agent")
    # 마지막 사용이 점심 시작(12:50)보다 앞 → 자리를 비운 채
    assert ev(_signal(now, idle=20 * 60 + 1)) == ("AWAY", "lunch")
    # 화면 잠금 또는 신호 끊김은 돌아온 것이 아니다
    assert ev(_signal(now, locked=True)) == ("AWAY", "lunch")
    assert ev(_signal(now, age=91)) == ("AWAY", "lunch")
    # 노트북 프로그램이 없으면 직접 누를 때까지 부재
    assert ev(None) == ("AWAY", "lunch")


def test_lunch_outside_work_hours_is_hours_not_lunch(settings):
    now = datetime(2027, 3, 8, 13, 10, tzinfo=KST)
    ctx = schedule.Context(in_hours=False, weekday=1, period=_lunch_ctx().period)
    assert ps.evaluate(now, None, ctx, False, None, settings) == ("AWAY", "hours")


def _absence(world, weekday, from_no):
    from app.models import TeacherAbsence

    db = world["db"]
    db.add(TeacherAbsence(teacher_id=world["t1"].id, weekday=weekday, from_period_no=from_no))
    db.commit()


def test_absence_all_day_and_from_period(world, settings):
    """요일별 결근: 하루 종일이면 수업 시간에도 부재중, 교시를 정하면 그 교시가 시작한 뒤부터."""
    _absence(world, 1, 4)  # 월요일 2교시(period_no 4, 10:00)부터 결근
    at(2027, 3, 8, 9, 10)
    assert status(world, settings) == ("IN_CLASS", "schedule")  # 1교시는 아직 출근
    at(2027, 3, 8, 9, 59, 59)
    assert status(world, settings) == ("PRESENT", "schedule")
    at(2027, 3, 8, 10, 0)
    assert status(world, settings) == ("AWAY", "absence")  # 2교시 시작부터, 수업 칸이어도 부재중
    at(2027, 3, 8, 15, 0)
    assert status(world, settings) == ("AWAY", "absence")
    at(2027, 3, 9, 10, 10)  # 화요일은 영향 없음
    assert status(world, settings) == ("PRESENT", "schedule")


def test_absence_all_day_and_manual_override_wins(world, settings, bare_client):
    _absence(world, 1, None)
    at(2027, 3, 8, 8, 30)
    assert status(world, settings) == ("AWAY", "absence")
    assert world["db"].query(PresenceOverride).count() == 0
    bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=world["teacher1"])
    assert status(world, settings) == ("PRESENT", "manual")  # 직접 출근해 재실을 누르면 그 전환이 우선


def test_admin_sets_absence_and_it_applies_now(world, settings, bare_client):
    w = world
    at(2027, 3, 8, 8, 30)
    ps.refresh_all(w["db"], settings)
    w["db"].commit()
    assert ps.get(w["db"], w["t1"].id).status == "PRESENT"
    body = [{"weekday": 1, "from_period_no": None}, {"weekday": 3, "from_period_no": 10}]
    assert bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=body, headers=w["teacher1"]).status_code == 403
    r = bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=body, headers=w["admin"])
    assert r.status_code == 200
    t = next(x for x in r.json()["teachers"] if x["id"] == w["t1"].id)
    assert t["absences"] == body
    w["db"].expire_all()
    assert (ps.get(w["db"], w["t1"].id).status, ps.get(w["db"], w["t1"].id).source) == ("AWAY", "absence")  # 바로 반영
    snap = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    assert next(x for x in snap if x["id"] == w["t1"].id)["callable"] is False
    # 잘못된 값: 토요일, 같은 요일 두 번
    bad = [{"weekday": 6, "from_period_no": None}]
    assert bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=bad, headers=w["admin"]).status_code == 400
    nope = [{"weekday": 1, "from_period_no": 99}]
    assert bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=nope, headers=w["admin"]).status_code == 400
    dup = [{"weekday": 1}, {"weekday": 1, "from_period_no": 3}]
    assert bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=dup, headers=w["admin"]).status_code == 400
    # 비우면 다시 출근
    assert bare_client.put(f"/api/admin/teachers/{w['t1'].id}/absences", json=[], headers=w["admin"]).status_code == 200
    w["db"].expire_all()
    assert ps.get(w["db"], w["t1"].id).status == "PRESENT"
