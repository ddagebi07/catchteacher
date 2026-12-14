"""최소 구성의 재실 전환과 호출(PLAN 3.1 일부, 3.2, 13장 호출 항목)."""

import asyncio
import threading
from datetime import timedelta

from sqlalchemy import select

from app import clock
from app.models import Call, Delivery, Teacher
from app.services.events import Subscriber, broker


def present(c, h):
    assert c.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=h).status_code == 200


def call(c, w, sid="10215", teacher=None):
    return c.post("/api/calls", headers=w["kiosk"], json={
        "teacher_id": (teacher or w["t1"]).id, "category": "question",
        "auth": {"method": "manual", "student_id": sid}})


def test_presence_toggle_and_listing(world, bare_client):
    w = world
    r = bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=w["teacher1"])
    assert r.json()["callable"] is True
    lst = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    t1 = next(t for t in lst if t["id"] == w["t1"].id)
    assert t1["status"] == "PRESENT" and t1["callable"]
    r = bare_client.put("/api/teacher/call-mode", json={"mode": "DND"}, headers=w["teacher1"])
    assert r.json()["call_mode"] == "DND" and r.json()["callable"] is False
    assert r.json()["status"] == "PRESENT"  # 방해 금지여도 재실은 유지


def test_cannot_call_unavailable_teacher(world, bare_client):
    r = call(bare_client, world)
    assert r.status_code == 409 and r.json()["error"]["code"] == "teacher_unavailable"


def test_kiosk_call_flow_and_teacher_sees_student_id(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    r = call(bare_client, w)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "PENDING" and body["student_id"] is None  # 복도 화면에는 학번을 돌려주지 않음
    lst = bare_client.get("/api/teacher/calls", headers=w["teacher1"]).json()
    assert [c["student_id"] for c in lst] == ["10215"]
    r = bare_client.post(f"/api/calls/{body['id']}/respond", json={"action": "now"}, headers=w["teacher1"])
    assert r.json()["status"] == "ACCEPTED_NOW"
    assert bare_client.get(f"/api/calls/{body['id']}", headers=w["kiosk"]).json()["status"] == "ACCEPTED_NOW"


def test_kiosk_needs_student_id_and_qr_disabled(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    r = bare_client.post("/api/calls", headers=w["kiosk"], json={"teacher_id": w["t1"].id, "category": "etc"})
    assert r.json()["error"]["code"] == "auth_required"
    r = bare_client.post("/api/calls", headers=w["kiosk"], json={
        "teacher_id": w["t1"].id, "category": "etc", "auth": {"method": "qr", "payload": "RAW-QR-VALUE"}})
    assert r.json()["error"]["code"] == "qr_disabled" and "RAW-QR-VALUE" not in r.text
    assert call(bare_client, w, sid="1234").json()["error"]["code"] == "invalid_student_id"


def test_two_devices_respond_only_one_wins(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    r1 = bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    r2 = bare_client.post(f"/api/calls/{cid}/respond", json={"action": "decline"}, headers=w["teacher1b"])
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]


def test_concurrent_creation_same_student_only_one(world, app):
    from fastapi.testclient import TestClient

    w = world
    with TestClient(app, base_url="https://call.test") as c:
        present(c, w["teacher1"])
        present(c, w["teacher2"])
    results = []

    def go(t):
        with TestClient(app, base_url="https://call.test") as c:
            results.append(call(c, w, teacher=t).status_code)

    th = [threading.Thread(target=go, args=(t,)) for t in (w["t1"], w["t2"])]
    [t.start() for t in th]
    [t.join() for t in th]
    assert sorted(results) == [201, 409]


def test_others_cannot_see_or_touch(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    assert bare_client.get(f"/api/calls/{cid}", headers=w["teacher2"]).status_code == 404
    assert bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher2"]).status_code == 404
    ok = {"student_id": "10215"}
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=w["board"]).status_code == 403
    other_kiosk = __import__("tests.conftest", fromlist=["make_device"]).make_device(
        w["db"], "kiosk", office_id=w["office"].id)[0]
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=other_kiosk, json=ok).status_code == 404
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=w["kiosk"], json=ok).json()["status"] == "CANCELLED"


def test_dnd_closes_pending_as_unavailable_without_missed_count(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    bare_client.put("/api/teacher/call-mode", json={"mode": "DND"}, headers=w["teacher1"])
    assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "UNAVAILABLE"
    # UNAVAILABLE 뒤에는 재호출 대기가 없다(기본안 B5)
    bare_client.put("/api/teacher/call-mode", json={"mode": "FREE"}, headers=w["teacher1"])
    assert call(bare_client, w).status_code == 201


def test_expiry_twice_keeps_teacher_callable(world, bare_client):
    from app.db import session_scope
    from app.services.calls import expire_due

    w = world
    present(bare_client, w["teacher1"])
    for sid in ("10111", "20222"):
        cid = call(bare_client, w, sid=sid).json()["id"]
        clock.advance(seconds=119)
        with session_scope() as db:
            assert expire_due(db) == 0
        # 만료 직전 응답은 성공할 수 있지만 여기서는 응답하지 않는다
        clock.advance(seconds=1)
        with session_scope() as db:
            assert expire_due(db) == 1
        assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "EXPIRED"
    lst = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    t1 = next(t for t in lst if t["id"] == w["t1"].id)
    # "응답 어려움" 상태는 없다(2026-12-01): 만료가 반복돼도 호출 가능하고 응답 필드도 없다.
    assert "unresponsive" not in t1 and t1["callable"] is True
    assert call(bare_client, w, sid="30115").status_code == 201


def test_cooldown_after_answer(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "later"}, headers=w["teacher1"])
    r = call(bare_client, w)
    assert r.status_code == 429 and r.json()["error"]["code"] == "cooldown"
    assert 0 < r.json()["error"]["retry_after"] <= 180
    clock.advance(seconds=180)
    assert call(bare_client, w).status_code == 201


def test_teacher_busy_limit(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    for i in range(5):
        assert call(bare_client, w, sid=f"3010{i + 1}").status_code == 201
    assert call(bare_client, w, sid="30109").json()["error"]["code"] == "teacher_busy"


def test_blocked_student(world, bare_client):
    from app.services.devices import ensure_student

    w = world
    from app import clock
    from app.models import StudentBlock

    ensure_student(w["db"], "10215")
    w["db"].add(StudentBlock(school_id=w["office"].school_id, student_id="10215", created_at=clock.now()))
    w["db"].commit()
    present(bare_client, w["teacher1"])
    assert call(bare_client, w).json()["error"]["code"] == "student_blocked"


def _listen(kind, **kw):
    loop = asyncio.new_event_loop()
    sub = Subscriber(device_id=kw.pop("device_id", 0), kind=kind, loop=loop, school_id=kw.pop("school_id", 1), **kw)
    broker.subscribe(sub)
    return loop, sub


def _drain(loop, sub):
    loop.run_until_complete(asyncio.sleep(0.01))
    out = []
    while not sub.queue.empty():
        out.append(sub.queue.get_nowait())
    broker.unsubscribe(sub)
    loop.close()
    return [e for e, _ in out]


def test_board_gets_alert_and_delivery_recorded(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    loop, sub = _listen("board", device_id=w["board_dev"].id, teacher_id=None, office_id=w["office"].id)
    tloop, tsub = _listen("teacher_web", device_id=999, teacher_id=w["t1"].id, office_id=None)
    cid = call(bare_client, w).json()["id"]
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    assert _drain(loop, sub) == ["call.alert", "call.closed"]
    assert _drain(tloop, tsub) == ["call.created", "call.closed"]
    # 교사 PC 앱도 휴대폰 알림도 없으면 바로 교무실 화면(PLAN 3.3: PC → 휴대폰 → 교무실 화면)
    rows = w["db"].scalars(select(Delivery).where(Delivery.call_id == cid).order_by(Delivery.level)).all()
    assert [(d.channel, d.result) for d in rows] == [("laptop", "skipped"), ("phone", "skipped"), ("monitor", "sent")]


def test_no_board_connected_records_skipped(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    d = w["db"].scalar(select(Delivery).where(Delivery.call_id == cid))
    assert d.result == "skipped"
    assert w["db"].get(Call, cid).status == "PENDING"


def test_snapshots_by_kind(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    call(bare_client, w)
    k = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert k["home_office_id"] == w["office"].id and len(k["offices"]) == 4
    assert k["calls"] and "student_id" not in k["calls"][0]
    b = bare_client.get("/api/snapshot", headers=w["board"]).json()
    assert b["office"]["name"] == "교무실A" and b["calls"][0]["student_id"] == "10215"
    t = bare_client.get("/api/snapshot", headers=w["teacher1"]).json()
    assert t["teacher"]["status"] == "PRESENT" and len(t["calls"]) == 1
    assert bare_client.get("/api/snapshot", headers=w["teacher2"]).json()["calls"] == []


def test_kiosk_cancel_needs_the_same_student_id(world, bare_client):
    """호출내역에서 닫은 호출을 취소하려면 호출할 때 쓴 학번을 다시 눌러야 한다(사용자 지시 2026-12-01)."""
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    url = f"/api/calls/{cid}/cancel"
    assert bare_client.post(url, headers=w["kiosk"]).json()["error"]["code"] == "auth_required"
    r = bare_client.post(url, headers=w["kiosk"], json={"student_id": "10216"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "student_mismatch"
    assert bare_client.post(url, headers=w["kiosk"], json={"student_id": "99999"}).json()["error"]["code"] == "invalid_student_id"
    # 아직 대기 중이다
    assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "PENDING"
    assert bare_client.post(url, headers=w["kiosk"], json={"student_id": "10215"}).json()["status"] == "CANCELLED"
    assert bare_client.post(url, headers=w["kiosk"], json={"student_id": "10215"}).status_code == 409


def test_kiosk_cancel_guessing_is_rate_limited(world, bare_client, settings):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    codes = [
        bare_client.post(f"/api/calls/{cid}/cancel", headers=w["kiosk"], json={"student_id": "10216"}).status_code
        for _ in range(settings.RL_KIOSK_CALL_PER_MIN + 1)
    ]
    assert codes[0] == 403 and codes[-1] == 429


def test_kiosk_history_lists_own_calls_without_student_id(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    present(bare_client, w["teacher2"])
    first = call(bare_client, w).json()["id"]
    bare_client.post(f"/api/calls/{first}/cancel", headers=w["kiosk"], json={"student_id": "10215"})
    clock.set_now(clock.now() + timedelta(seconds=5))
    second = call(bare_client, w, sid="20222", teacher=w["t2"]).json()["id"]
    rows = bare_client.get("/api/calls/history", headers=w["kiosk"]).json()
    assert [r["id"] for r in rows] == [second, first]
    assert [r["status"] for r in rows] == ["PENDING", "CANCELLED"]
    assert all(r["student_id"] is None for r in rows)
    other = __import__("tests.conftest", fromlist=["make_device"]).make_device(w["db"], "kiosk", office_id=w["office"].id)[0]
    assert bare_client.get("/api/calls/history", headers=other).json() == []
    assert bare_client.get("/api/calls/history", headers=w["teacher1"]).status_code == 403
    # 어제 호출은 나오지 않는다
    clock.set_now(clock.now() + timedelta(days=1))
    assert bare_client.get("/api/calls/history", headers=w["kiosk"]).json() == []


def test_respond_later_with_custom_minutes(world, bare_client):
    """'N분 뒤 나가기'(사용자 지시 2026-12-01): minutes 1~60, 빼면 5분(옛 클라이언트 호환)."""
    w = world
    present(bare_client, w["teacher1"])
    url = lambda cid: f"/api/calls/{cid}/respond"  # noqa: E731
    cid = call(bare_client, w).json()["id"]
    for bad in ({"action": "later", "minutes": 0}, {"action": "later", "minutes": 61},
                {"action": "now", "minutes": 10}, {"action": "later", "minutes": "x"}):
        assert bare_client.post(url(cid), json=bad, headers=w["teacher1"]).status_code in (400, 422)
    assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "PENDING"
    r = bare_client.post(url(cid), json={"action": "later", "minutes": 15}, headers=w["teacher1"]).json()
    assert r["status"] == "ACCEPTED_LATER" and r["later_minutes"] == 15
    # 복도 단말기가 받아 보는 호출에도 들어 있다
    assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["later_minutes"] == 15
    # minutes를 빼면 5분
    clock.set_now(clock.now() + timedelta(seconds=400))
    present(bare_client, w["teacher1"])
    cid2 = call(bare_client, w, sid="20222").json()["id"]
    r2 = bare_client.post(url(cid2), json={"action": "later"}, headers=w["teacher1"]).json()
    assert r2["later_minutes"] == 5
    # 다른 응답은 null
    clock.set_now(clock.now() + timedelta(seconds=400))
    present(bare_client, w["teacher1"])
    cid3 = call(bare_client, w, sid="20223").json()["id"]
    assert bare_client.post(url(cid3), json={"action": "now"}, headers=w["teacher1"]).json()["later_minutes"] is None


def test_decline_switches_teacher_to_dnd_and_closes_other_pending(world, bare_client):
    # '어려움'을 고르면 방해금지가 되고, 그때 기다리던 다른 학생의 호출은 UNAVAILABLE로 끝난다(PC·휴대폰·웹 공통)
    w = world
    present(bare_client, w["teacher1"])
    first = call(bare_client, w, sid="10215").json()["id"]
    second = call(bare_client, w, sid="10216").json()["id"]
    r = bare_client.post(f"/api/calls/{first}/respond", json={"action": "decline"}, headers=w["teacher1"])
    assert r.status_code == 200 and r.json()["status"] == "DECLINED"
    lst = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    t1 = next(t for t in lst if t["id"] == w["t1"].id)
    assert t1["status"] == "PRESENT" and t1["call_mode"] == "DND" and t1["callable"] is False
    assert bare_client.get(f"/api/calls/{second}", headers=w["kiosk"]).json()["status"] == "UNAVAILABLE"
    # 재실(방해금지 해제)을 누르면 다시 받는다
    r = bare_client.put("/api/teacher/call-mode", json={"mode": "FREE"}, headers=w["teacher1"])
    assert r.json()["callable"] is True


def test_accept_does_not_change_call_mode(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    lst = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    assert next(t for t in lst if t["id"] == w["t1"].id)["call_mode"] == "FREE"
