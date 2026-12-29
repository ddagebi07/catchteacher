"""미리 줄서기(사용자 지시 2026-12-01): 복도 단말기에서 학번만, 그 선생님 기기에만, 확인 또는 자정에 삭제."""

from datetime import datetime

from app import clock
from app.models import WaitlistEntry
from app.services import waitlist as wl


def _add(client, w, sid="10203", teacher=None):
    return client.post("/api/waitlist", headers=w["kiosk"],
                       json={"teacher_id": (teacher or w["t1"]).id, "student_id": sid})


def test_add_list_done(world, bare_client):
    w = world
    clock.set_now(datetime(2027, 3, 8, 10, 0, tzinfo=clock.TZ))
    r = _add(bare_client, w)
    assert r.status_code == 201 and r.json() == {"ok": True}  # 복도 화면에는 학번을 돌려주지 않는다
    clock.set_now(datetime(2027, 3, 8, 10, 1, tzinfo=clock.TZ))
    _add(bare_client, w, sid="20304")
    clock.set_now(datetime(2027, 3, 8, 10, 2, tzinfo=clock.TZ))
    _add(bare_client, w, sid="10203")  # 같은 학생이 다시 남겨도 순서는 그대로
    items = bare_client.get("/api/teacher/waitlist", headers=w["teacher1"]).json()
    assert [i["student_id"] for i in items] == ["10203", "20304"]
    assert set(items[0]) == {"id", "student_id", "created_at"}
    # 노트북 프로그램(teacher_agent)도 같은 목록, 다른 선생님은 못 본다
    assert len(bare_client.get("/api/teacher/waitlist", headers=w["teacher1b"]).json()) == 2
    assert bare_client.get("/api/teacher/waitlist", headers=w["teacher2"]).json() == []
    assert bare_client.post(f"/api/teacher/waitlist/{items[0]['id']}/done", headers=w["teacher2"]).status_code == 404
    snap = bare_client.get("/api/snapshot", headers=w["teacher1"]).json()
    assert len(snap["waitlist"]) == 2
    assert bare_client.post(f"/api/teacher/waitlist/{items[0]['id']}/done", headers=w["teacher1"]).status_code == 204
    left = bare_client.get("/api/teacher/waitlist", headers=w["teacher1"]).json()
    assert [i["student_id"] for i in left] == ["20304"]
    assert w["db"].query(WaitlistEntry).count() == 1


def test_validation_and_permissions(world, bare_client):
    w = world
    assert _add(bare_client, w, sid="40101").json()["error"]["message"] == "학번을 다시 확인해 주세요."
    # 전화번호는 받지 않는다(사용자 승인 2026-12-29)
    r = bare_client.post("/api/waitlist", headers=w["kiosk"],
                         json={"teacher_id": w["t1"].id, "student_id": "10203", "phone": "01012345678"})
    assert r.status_code == 400
    assert w["db"].query(WaitlistEntry).count() == 0
    # 복도 단말기만 남길 수 있다
    r = bare_client.post("/api/waitlist", headers=w["teacher1"],
                         json={"teacher_id": w["t1"].id, "student_id": "10203"})
    assert r.status_code == 403
    assert bare_client.get("/api/teacher/waitlist", headers=w["kiosk"]).status_code == 403


def test_purged_after_midnight(world, bare_client):
    w = world
    clock.set_now(datetime(2027, 3, 8, 16, 0, tzinfo=clock.TZ))
    _add(bare_client, w)
    db = w["db"]
    clock.set_now(datetime(2027, 3, 8, 23, 59, tzinfo=clock.TZ))
    assert wl.purge_old(db) == 0
    clock.set_now(datetime(2027, 3, 9, 0, 0, 1, tzinfo=clock.TZ))
    assert wl.purge_old(db) == 1
    db.commit()
    assert bare_client.get("/api/teacher/waitlist", headers=w["teacher1"]).json() == []


def test_waitlist_event_only_to_that_teacher(world, bare_client, monkeypatch):
    w = world
    sent = []
    monkeypatch.setattr(wl, "queue_event", lambda _db, typ, data, to: sent.append((typ, data, to)))
    _add(bare_client, w)
    typ, data, to = sent[-1]
    assert typ == "waitlist.changed" and data == {"teacher_id": w["t1"].id, "count": 1}
