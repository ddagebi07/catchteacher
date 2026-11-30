"""관리자 명단 관리(사용자 지시 2026-12-01)."""

from sqlalchemy import select

from app.models import Call, Seat
from tests.test_calls import call, present


def _office_id(r, name):
    return next(o["id"] for o in r.json()["offices"] if o["name"] == name)


def _teacher(r, name):
    return next(t for t in r.json()["teachers"] if t["name"] == name)


def test_admin_only(world, bare_client):
    for h in (world["kiosk"], world["teacher1"], world["board"]):
        assert bare_client.get("/api/admin/roster", headers=h).status_code == 403
        assert bare_client.post("/api/admin/offices", json={"name": "x"}, headers=h).status_code == 403


def test_add_office_and_teacher_shows_on_kiosk(world, bare_client):
    w = world
    h = w["admin"]
    r = bare_client.post("/api/admin/offices", json={"name": " 교무실E "}, headers=h)
    assert r.status_code == 201
    oid = _office_id(r, "교무실E")
    r = bare_client.post("/api/admin/teachers", json={"name": "새선생", "office_id": oid}, headers=h)
    assert r.status_code == 201
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert any(o["name"] == "교무실E" for o in snap["offices"])
    assert any(t["name"] == "새선생" and t["office_id"] == oid for t in snap["teachers"])
    # 새 선생님에게 등록 코드를 줄 수 있다(이름으로 찾음)
    from datetime import timedelta

    from app.services.devices import issue_pair_code
    t = _teacher(r, "새선생")
    issue_pair_code(w["db"], "teacher", teacher_id=t["id"], ttl=timedelta(hours=1))


def test_duplicate_names_rejected(world, bare_client):
    h = world["admin"]
    assert bare_client.post("/api/admin/offices", json={"name": "교무실A"}, headers=h).json()["error"][
        "code"] == "duplicate_name"
    oid = world["office"].id
    assert bare_client.post("/api/admin/teachers", json={"name": "예시교사1", "office_id": oid}, headers=h).json()[
        "error"]["code"] == "duplicate_name"
    r = bare_client.patch(f"/api/admin/teachers/{world['t2'].id}", json={"name": "예시교사1"}, headers=h)
    assert r.json()["error"]["code"] == "duplicate_name"
    assert bare_client.post("/api/admin/offices", json={"name": "   "}, headers=h).status_code == 400


def test_deactivate_teacher_removes_seat_and_closes_calls(world, bare_client):
    w = world
    h = w["admin"]
    oid = w["office"].id
    bare_client.put(f"/api/admin/offices/{oid}/layout",
                    json={"seats": [{"teacher_id": w["t1"].id, "x": 0, "y": 0}]}, headers=h)
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    r = bare_client.patch(f"/api/admin/teachers/{w['t1'].id}", json={"active": False}, headers=h)
    assert r.status_code == 200 and _teacher(r, "예시교사1")["active"] is False
    w["db"].expire_all()
    assert w["db"].scalar(select(Seat).where(Seat.teacher_id == w["t1"].id)) is None
    assert w["db"].get(Call, cid).status == "UNAVAILABLE"
    snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    assert all(t["id"] != w["t1"].id for t in snap["teachers"])
    # 꺼진 선생님 기기는 교사 기능을 못 쓴다
    assert bare_client.get("/api/teacher/presence", headers=w["teacher1"]).status_code == 403
    # 다시 켜면 돌아온다
    bare_client.patch(f"/api/admin/teachers/{w['t1'].id}", json={"active": True}, headers=h)
    assert bare_client.get("/api/teacher/presence", headers=w["teacher1"]).status_code == 200


def test_move_teacher_between_offices(world, bare_client):
    w = world
    h = w["admin"]
    oid = w["office"].id
    bare_client.put(f"/api/admin/offices/{oid}/layout",
                    json={"seats": [{"teacher_id": w["t1"].id, "x": 0, "y": 0}]}, headers=h)
    r = bare_client.post("/api/admin/offices", json={"name": "교무실E"}, headers=h)
    new = _office_id(r, "교무실E")
    r = bare_client.patch(f"/api/admin/teachers/{w['t1'].id}", json={"office_id": new}, headers=h)
    assert _teacher(r, "예시교사1")["office_id"] == new
    assert bare_client.get(f"/api/offices/{oid}/layout", headers=w["kiosk"]).json()["seats"] == []


def test_office_with_teachers_cannot_be_turned_off(world, bare_client):
    w = world
    h = w["admin"]
    oid = w["office"].id
    r = bare_client.patch(f"/api/admin/offices/{oid}", json={"active": False}, headers=h)
    assert r.json()["error"]["code"] == "office_not_empty"
    r = bare_client.post("/api/admin/offices", json={"name": "빈교무실"}, headers=h)
    empty = _office_id(r, "빈교무실")
    r = bare_client.patch(f"/api/admin/offices/{empty}", json={"active": False, "name": "빈교무실2"}, headers=h)
    row = next(o for o in r.json()["offices"] if o["id"] == empty)
    assert row["active"] is False and row["name"] == "빈교무실2"
    assert bare_client.post("/api/admin/teachers", json={"name": "누구", "office_id": empty},
                            headers=h).json()["error"]["code"] == "office_inactive"
