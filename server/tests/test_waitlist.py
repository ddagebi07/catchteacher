"""미리 줄서기(사용자 지시 2026-12-01): 복도 단말기에서 학번·전화번호, 그 선생님 기기에만, 연락함 또는 자정에 삭제."""

from datetime import datetime

from app import clock
from app.models import WaitlistEntry
from app.services import waitlist as wl


def _add(client, w, sid="10203", phone="010-1234-5678", teacher=None):
    return client.post("/api/waitlist", headers=w["kiosk"],
                       json={"teacher_id": (teacher or w["t1"]).id, "student_id": sid, "phone": phone})


def test_add_list_done(world, bare_client):
    w = world
    clock.set_now(datetime(2027, 3, 8, 10, 0, tzinfo=clock.TZ))
    r = _add(bare_client, w)
    assert r.status_code == 201 and r.json() == {"ok": True}  # 복도 화면에는 번호를 돌려주지 않는다
    clock.set_now(datetime(2027, 3, 8, 10, 1, tzinfo=clock.TZ))
    _add(bare_client, w, sid="20304", phone="01098765432")
    clock.set_now(datetime(2027, 3, 8, 10, 2, tzinfo=clock.TZ))
    _add(bare_client, w, sid="10203", phone="010 1111 2222")  # 같은 학생은 번호만 바뀌고 순서는 그대로
    items = bare_client.get("/api/teacher/waitlist", headers=w["teacher1"]).json()
    assert [(i["student_id"], i["phone"]) for i in items] == [("10203", "01011112222"), ("20304", "01098765432")]
    # 노트북 프로그램(teacher_agent)도 같은 목록, 다른 선생님은 못 본다
    assert len(bare_client.get("/api/teacher/waitlist", headers=w["teacher1b"]).json()) == 2
    assert bare_client.get("/api/teacher/waitlist", headers=w["teacher2"]).json() == []
    assert bare_client.post(f"/api/teacher/waitlist/{items[0]['id']}/done", headers=w["teacher2"]).status_code == 404
    snap = bare_client.get("/api/snapshot", headers=w["teacher1"]).json()
    assert len(snap["waitlist"]) == 2
    assert bare_client.post(f"/api/teacher/waitlist/{items[0]['id']}/done", headers=w["teacher1"]).status_code == 204
    left = bare_client.get("/api/teacher/waitlist", headers=w["teacher1"]).json()
    assert [i["student_id"] for i in left] == ["20304"]
    assert w["db"].query(WaitlistEntry).count() == 1  # 연락한 학생의 번호는 지워졌다


def test_validation_and_permissions(world, bare_client):
    w = world
    assert _add(bare_client, w, sid="40101").json()["error"]["message"] == "학번을 다시 확인해 주세요."
    assert _add(bare_client, w, phone="02-123-4567").json()["error"]["code"] == "invalid_phone"
    assert _add(bare_client, w, phone="010-12-34").status_code == 400
    # 복도 단말기만 남길 수 있다
    r = bare_client.post("/api/waitlist", headers=w["teacher1"],
                         json={"teacher_id": w["t1"].id, "student_id": "10203", "phone": "01012345678"})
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
    assert "phone" not in str(data)
