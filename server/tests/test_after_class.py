"""쉬는 시간 '직전 교시 수업' 안내(사용자 지시 2026-12-01).

쉬는 시간에 바로 앞 교시에 수업이 있었던 선생님은 재실로 보이되, 복도 단말이 호출 전에 한 번 더 안내하도록
서버가 after_class를 내보낸다. 예시 CSV: 예시교사1은 월 1·2교시, 예시교사2는 월 1교시 수업.
월 1교시 09:00~09:50, 쉬는 시간 09:50~10:00, 2교시 10:00~10:50, 쉬는 시간 10:50~11:00, 3교시 11:00~.
"""

from datetime import datetime

from app import clock
from app.models import AgentSignal, PresenceOverride
from app.services import presence as ps

KST = clock.TZ


def at(h, mi, d=8):
    clock.set_now(datetime(2027, 3, d, h, mi, tzinfo=KST))  # 2027-03-08 월


def kiosk_view(world, client, settings, who="t1"):
    db = world["db"]
    ps.refresh_all(db, settings)
    db.commit()
    snap = client.get("/api/snapshot", headers=world["kiosk"]).json()
    t = next(t for t in snap["teachers"] if t["id"] == world[who].id)
    return t["status"], t["callable"], t["after_class"]


def test_break_after_class_is_present_with_notice(world, bare_client, settings):
    at(9, 55)  # 1교시 뒤 쉬는 시간
    assert kiosk_view(world, bare_client, settings, "t1") == ("PRESENT", True, True)
    assert kiosk_view(world, bare_client, settings, "t2") == ("PRESENT", True, True)
    at(10, 55)  # 2교시 뒤 쉬는 시간: 예시교사2는 2교시 수업이 없었다
    assert kiosk_view(world, bare_client, settings, "t1") == ("PRESENT", True, True)
    assert kiosk_view(world, bare_client, settings, "t2") == ("PRESENT", True, False)


def test_no_notice_outside_break(world, bare_client, settings):
    at(9, 30)  # 수업 중
    assert kiosk_view(world, bare_client, settings) == ("IN_CLASS", False, False)
    at(11, 10)  # 3교시(수업 없음): 쉬는 시간이 아니면 안내하지 않는다
    assert kiosk_view(world, bare_client, settings) == ("PRESENT", True, False)
    at(8, 40)  # 조회 시간
    assert kiosk_view(world, bare_client, settings) == ("PRESENT", True, False)
    at(9, 55, d=9)  # 화 1교시 뒤 쉬는 시간: 예시교사1은 화 1교시 수업 없음
    assert kiosk_view(world, bare_client, settings) == ("PRESENT", True, False)


def test_manual_present_or_agent_activity_clears_notice(world, bare_client, settings):
    db, t1 = world["db"], world["t1"]
    at(9, 55)
    # 선생님이 직접 재실을 눌렀으면 돌아오신 것이다
    db.add(PresenceOverride(teacher_id=t1.id, status="PRESENT", set_at=clock.now(),
                            expires_at=datetime(2027, 3, 8, 10, 0, tzinfo=KST)))
    db.commit()
    assert kiosk_view(world, bare_client, settings) == ("PRESENT", True, False)
    db.delete(db.get(PresenceOverride, t1.id))
    # 노트북 프로그램이 지금 사용 중이라고 알리면 돌아오신 것이다
    db.add(AgentSignal(teacher_id=t1.id, locked=False, suspended=False, idle_seconds=10, received_at=clock.now()))
    db.commit()
    assert kiosk_view(world, bare_client, settings) == ("PRESENT", True, False)


def test_notice_cleared_when_break_ends_even_if_status_unchanged(world, settings, monkeypatch):
    """2교시 뒤 쉬는 시간 → 3교시: 예시교사1은 계속 재실(시간표)이지만 안내는 사라져야 한다."""
    db, t1 = world["db"], world["t1"]
    sent = []
    monkeypatch.setattr(ps, "queue_event", lambda _db, typ, data, _to: sent.append((typ, data)))
    at(10, 55)
    ps.refresh_all(db, settings)
    mine = [d for typ, d in sent if typ == "presence.changed" and d["id"] == t1.id]
    assert mine and mine[-1]["after_class"] is True
    sent.clear()
    at(11, 0)
    assert ps.refresh_all(db, settings) == 0  # 재실 값은 그대로
    mine = [d for typ, d in sent if typ == "presence.changed" and d["id"] == t1.id]
    assert mine and mine[-1]["after_class"] is False
    sent.clear()
    at(11, 5)
    ps.refresh_all(db, settings)
    assert not [d for typ, d in sent if typ == "presence.changed" and d["id"] == t1.id]  # 바뀐 것이 없으면 보내지 않는다


def test_office_teachers_api_has_flag(world, bare_client, settings):
    at(9, 55)
    ps.refresh_all(world["db"], settings)
    world["db"].commit()
    rows = bare_client.get(f"/api/offices/{world['office'].id}/teachers", headers=world["kiosk"]).json()
    assert next(r for r in rows if r["id"] == world["t1"].id)["after_class"] is True
