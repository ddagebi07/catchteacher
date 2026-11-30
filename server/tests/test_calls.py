"""최소 구성의 재실 전환과 호출(PLAN 3.1 일부, 3.2, 13장 호출 항목)."""

import asyncio
import threading

from sqlalchemy import select

from app import clock
from app.models import Call, Delivery, Teacher
from app.services.events import Subscriber, broker


def present(c, h):
    assert c.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=h).status_code == 200


def call(c, w, sid="12345", teacher=None):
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


def test_auto_presence_not_in_minimal(world, bare_client):
    r = bare_client.put("/api/teacher/presence", json={"status": "AUTO"}, headers=world["teacher1"])
    assert r.status_code == 501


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
    assert [c["student_id"] for c in lst] == ["12345"]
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
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=w["board"]).status_code == 403
    other_kiosk = __import__("tests.conftest", fromlist=["make_device"]).make_device(
        w["db"], "kiosk", office_id=w["office"].id)[0]
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=other_kiosk).status_code == 404
    assert bare_client.post(f"/api/calls/{cid}/cancel", headers=w["kiosk"]).json()["status"] == "CANCELLED"


def test_dnd_closes_pending_as_unavailable_without_missed_count(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    bare_client.put("/api/teacher/call-mode", json={"mode": "DND"}, headers=w["teacher1"])
    assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "UNAVAILABLE"
    w["db"].expire_all()
    assert w["db"].get(Teacher, w["t1"].id).missed_streak == 0
    # UNAVAILABLE 뒤에는 재호출 대기가 없다(기본안 B5)
    bare_client.put("/api/teacher/call-mode", json={"mode": "FREE"}, headers=w["teacher1"])
    assert call(bare_client, w).status_code == 201


def test_expiry_twice_marks_unresponsive(world, bare_client):
    from app.db import session_scope
    from app.services.calls import expire_due

    w = world
    present(bare_client, w["teacher1"])
    for sid in ("11111", "22222"):
        cid = call(bare_client, w, sid=sid).json()["id"]
        clock.advance(seconds=179)
        with session_scope() as db:
            assert expire_due(db) == 0
        # 만료 직전 응답은 성공할 수 있지만 여기서는 응답하지 않는다
        clock.advance(seconds=1)
        with session_scope() as db:
            assert expire_due(db) == 1
        assert bare_client.get(f"/api/calls/{cid}", headers=w["kiosk"]).json()["status"] == "EXPIRED"
    lst = bare_client.get(f"/api/offices/{w['office'].id}/teachers", headers=w["kiosk"]).json()
    t1 = next(t for t in lst if t["id"] == w["t1"].id)
    assert t1["unresponsive"] is True and t1["callable"] is False
    present(bare_client, w["teacher1"])  # 교사가 직접 상태를 바꾸면 해제
    assert bare_client.get("/api/teacher/presence", headers=w["teacher1"]).json()["callable"] is True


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
        assert call(bare_client, w, sid=f"3000{i}").status_code == 201
    assert call(bare_client, w, sid="30009").json()["error"]["code"] == "teacher_busy"


def test_blocked_student(world, bare_client):
    from app.services.devices import ensure_student

    w = world
    st = ensure_student(w["db"], "12345")
    st.blocked = True
    w["db"].commit()
    present(bare_client, w["teacher1"])
    assert call(bare_client, w).json()["error"]["code"] == "student_blocked"


def _listen(kind, **kw):
    loop = asyncio.new_event_loop()
    sub = Subscriber(device_id=kw.pop("device_id", 0), kind=kind, loop=loop, **kw)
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
    d = w["db"].scalar(select(Delivery).where(Delivery.call_id == cid))
    assert (d.channel, d.result) == ("monitor", "sent")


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
    assert b["office"]["name"] == "교무실A" and b["calls"][0]["student_id"] == "12345"
    t = bare_client.get("/api/snapshot", headers=w["teacher1"]).json()
    assert t["teacher"]["status"] == "PRESENT" and len(t["calls"]) == 1
    assert bare_client.get("/api/snapshot", headers=w["teacher2"]).json()["calls"] == []
