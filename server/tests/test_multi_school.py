"""한 서버에 여러 학교(T1, docs/EBOARD_PLAN.md 10장). 두 학교의 자료가 서로 보이지도 바뀌지도 않아야 한다."""

import asyncio

import pytest

from app import clock
from app.models import Office, School, StudentBlock, Teacher
from app.services import events, presence, tenancy
from tests.conftest import make_device


@pytest.fixture
def two(world, bare_client):
    """첫 학교(world)와 같은 이름의 교무실·선생님·교시를 가진 둘째 학교."""
    w = world
    db = w["db"]
    b = School(name="둘째학교", active=True)
    db.add(b)
    db.flush()
    off = Office(school_id=b.id, name="교무실A", active=True)
    db.add(off)
    db.flush()
    tb = Teacher(school_id=b.id, office_id=off.id, name="예시교사1", active=True)
    db.add(tb)
    db.commit()
    admin_b, admin_b_dev = make_device(db, "admin", school_id=b.id)
    teacher_b, _ = make_device(db, "teacher_web", teacher_id=tb.id)
    kiosk_b, _ = make_device(db, "kiosk", office_id=off.id)
    csv = "요일,교시,시작,끝\n월~금,1,09:00,09:50\n월~금,점심,12:00,13:00\n"
    r = bare_client.post("/api/admin/csv/periods", json={"content": csv, "dry_run": False}, headers=admin_b)
    assert r.status_code == 200, r.json()
    return dict(w, sb=b, office_b=off, tb=tb, admin_b=admin_b, admin_b_dev=admin_b_dev, teacher_b=teacher_b,
                kiosk_b=kiosk_b)


def test_roster_layout_devices_and_duties_are_per_school(two, bare_client):
    w = two
    ra = bare_client.get("/api/admin/roster", headers=w["admin"]).json()
    rb = bare_client.get("/api/admin/roster", headers=w["admin_b"]).json()
    assert w["tb"].id not in {t["id"] for t in ra["teachers"]}
    assert [t["id"] for t in rb["teachers"]] == [w["tb"].id] and [o["id"] for o in rb["offices"]] == [w["office_b"].id]
    # 다른 학교의 교사·교무실은 '없음'
    assert bare_client.patch(f"/api/admin/teachers/{w['t1'].id}", json={"active": False},
                             headers=w["admin_b"]).status_code == 404
    assert bare_client.patch(f"/api/admin/offices/{w['office'].id}", json={"name": "x"},
                             headers=w["admin_b"]).status_code == 404
    assert bare_client.put(f"/api/admin/offices/{w['office'].id}/layout", json={"seats": []},
                           headers=w["admin_b"]).status_code == 404
    assert bare_client.get(f"/api/offices/{w['office'].id}/layout", headers=w["kiosk_b"]).status_code == 404
    # 같은 이름의 교무실·선생님은 학교가 다르면 된다
    assert bare_client.post("/api/admin/teachers", json={"name": "예시교사2", "office_id": w["office_b"].id},
                            headers=w["admin_b"]).status_code == 201
    # 기기 목록과 폐기
    ids_b = {d["id"] for d in bare_client.get("/api/admin/devices", headers=w["admin_b"]).json()}
    assert w["kiosk_dev"].id not in ids_b and w["admin_b_dev"].id in ids_b
    assert bare_client.post(f"/api/admin/devices/{w['kiosk_dev'].id}/revoke", headers=w["admin_b"]).status_code == 404
    # 등록 코드는 자기 학교 대상으로만
    r = bare_client.post("/api/admin/pair-codes", json={"target": "teacher", "teacher_id": w["t1"].id},
                         headers=w["admin_b"])
    assert r.status_code == 400
    # 업무
    assert bare_client.put("/api/admin/duties", json={"duties": [{"category": "교무", "name": "시간표",
                                                                  "teacher_ids": [w["t1"].id]}]},
                           headers=w["admin_b"]).status_code == 400
    assert bare_client.put("/api/admin/duties", json={"duties": [{"category": "교무", "name": "시간표",
                                                                  "teacher_ids": [w["tb"].id]}]},
                           headers=w["admin_b"]).status_code == 200
    assert bare_client.get("/api/admin/duties", headers=w["admin"]).json()["duties"] == []


def test_snapshot_and_csv_are_per_school(two, bare_client):
    w = two
    snap_a = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
    snap_b = bare_client.get("/api/snapshot", headers=w["kiosk_b"]).json()
    assert w["tb"].id not in {t["id"] for t in snap_a["teachers"]}
    assert [t["id"] for t in snap_b["teachers"]] == [w["tb"].id]
    assert [o["id"] for o in snap_b["offices"]] == [w["office_b"].id]
    pa = bare_client.get("/api/admin/csv/periods", headers=w["admin"]).text
    pb = bare_client.get("/api/admin/csv/periods", headers=w["admin_b"]).text
    assert pa != pb and "점심,12:00,13:00" in pb
    # 첫 학교의 교시표를 올려도 둘째 학교 교시표는 그대로
    bare_client.post("/api/admin/csv/periods", json={"content": pa.lstrip("﻿"), "dry_run": False}, headers=w["admin"])
    assert bare_client.get("/api/admin/csv/periods", headers=w["admin_b"]).text == pb
    # 시간표 CSV에 다른 학교 선생님 이름(같은 이름)은 자기 학교 선생님으로 들어간다
    r = bare_client.post("/api/admin/csv/timetable", headers=w["admin_b"],
                         json={"content": "선생님,월,화,수,목,금\n예시교사1,1(1-1:국어),,,,\n", "dry_run": False})
    assert r.status_code == 200, r.json()
    assert "예시교사1,1(1-1:국어)" in bare_client.get("/api/admin/csv/timetable", headers=w["admin_b"]).text
    assert "1(1-1:국어)" not in bare_client.get("/api/admin/csv/timetable", headers=w["admin"]).text


def test_calls_cannot_cross_schools_and_student_ids_overlap(two, bare_client):
    w = two
    for h in (w["teacher1"], w["teacher_b"]):
        assert bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=h).status_code == 200
    body = {"category": "question", "auth": {"method": "manual", "student_id": "10215"}}
    # 다른 학교 선생님은 부를 수 없다
    assert bare_client.post("/api/calls", headers=w["kiosk_b"], json={**body, "teacher_id": w["t1"].id}).status_code == 404
    # 같은 학번이 두 학교에서 동시에 기다릴 수 있다
    assert bare_client.post("/api/calls", headers=w["kiosk"], json={**body, "teacher_id": w["t1"].id}).status_code == 201
    assert bare_client.post("/api/calls", headers=w["kiosk_b"], json={**body, "teacher_id": w["tb"].id}).status_code == 201
    # 차단도 학교별
    db = w["db"]
    db.add(StudentBlock(school_id=w["sb"].id, student_id="10216", created_at=clock.now()))
    db.commit()
    r = bare_client.post("/api/calls", headers=w["kiosk_b"],
                         json={**body, "teacher_id": w["tb"].id, "auth": {"method": "manual", "student_id": "10216"}})
    assert r.json()["error"]["code"] == "student_blocked"
    bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=w["teacher2"])
    r = bare_client.post("/api/calls", headers=w["kiosk"],
                         json={**body, "teacher_id": w["t2"].id, "auth": {"method": "manual", "student_id": "10216"}})
    assert r.status_code == 201


def test_presence_events_stay_in_school(two, bare_client):
    w = two
    loop = asyncio.new_event_loop()
    sub_a = events.Subscriber(device_id=1, kind="kiosk", teacher_id=None, office_id=None, loop=loop,
                              school_id=w["office"].school_id)
    sub_b = events.Subscriber(device_id=2, kind="kiosk", teacher_id=None, office_id=None, loop=loop,
                              school_id=w["sb"].id)
    for s in (sub_a, sub_b):
        events.broker.subscribe(s)
    try:
        bare_client.put("/api/teacher/presence", json={"status": "PRESENT"}, headers=w["teacher_b"])
        loop.run_until_complete(asyncio.sleep(0))
        got_a = [e for e, d in _items(sub_a) if e == "presence.changed"]
        got_b = [d["id"] for e, d in _items(sub_b) if e == "presence.changed"]
        assert got_a == [] and got_b == [w["tb"].id]
    finally:
        for s in (sub_a, sub_b):
            events.broker.unsubscribe(s)
        loop.close()


def _items(sub):
    out = []
    while not sub.queue.empty():
        out.append(sub.queue.get_nowait())
    return out


def test_refresh_uses_each_schools_periods(two, settings):
    """교시표가 다르면 같은 시각에 한 학교는 점심(부재), 다른 학교는 그렇지 않다."""
    from datetime import UTC, datetime

    w = two
    db = w["db"]
    clock.set_now(datetime(2027, 3, 2, 3, 30, tzinfo=UTC))  # 서울 12:30(화)
    presence.refresh_all(db, settings)
    db.commit()
    assert presence.get(db, w["tb"].id).source == "lunch"
    assert presence.get(db, w["t1"].id).source != "lunch"  # 첫 학교의 점심은 12:50부터(예시 교시표)


def test_pick_school_and_student_register(two, client, settings):
    w = two
    # 학교가 둘이면 학생 등록에 학교가 필요하다
    r = client.post("/api/students/register", json={"student_id": "10215"})
    assert r.json()["error"]["code"] == "school_required"
    schools = client.get("/api/schools").json()
    assert {s["name"] for s in schools} >= {"둘째학교"}
    r = client.post("/api/students/register", json={"student_id": "10215", "school_id": w["sb"].id})
    assert r.status_code == 200
    assert client.get("/api/me").json()["school"]["id"] == w["sb"].id
    assert tenancy.pick_school(w["db"], w["sb"].id) == w["sb"].id


def test_operator_adds_school_and_new_admin_sees_only_it(two, bare_client, client):
    w = two
    # 운영자가 아니면 안 된다
    assert bare_client.get("/api/admin/schools", headers=w["admin"]).status_code == 403
    db = w["db"]
    op_h, op_dev = make_device(db, "admin", school_id=w["office"].school_id, operator=True)
    rows = bare_client.get("/api/admin/schools", headers=op_h).json()
    assert [r["name"] for r in rows if r["is_mine"]] == [db.get(School, w["office"].school_id).name]
    r = bare_client.post("/api/admin/schools", json={"name": "셋째학교"}, headers=op_h)
    assert r.status_code == 201
    code = r.json()["admin_code"]
    assert bare_client.post("/api/admin/schools", json={"name": "셋째학교"}, headers=op_h).status_code == 409
    # 받은 코드로 등록한 관리자 기기는 새 학교의 빈 명단만 본다
    assert client.post("/api/devices/pair", json={"code": code, "client": "web"}).status_code == 200
    me = client.get("/api/me").json()
    assert me["school"]["name"] == "셋째학교" and me["can_admin"] and not me["operator"]
    roster = client.get("/api/admin/roster").json()
    assert roster["teachers"] == [] and roster["offices"] == []
    # 학교를 끄면 그 학교 기기는 더 쓰지 못한다
    sid3 = me["school"]["id"]
    assert bare_client.patch(f"/api/admin/schools/{sid3}", json={"active": False}, headers=op_h).status_code == 200
    assert client.get("/api/me").status_code == 401
    assert bare_client.patch(f"/api/admin/schools/{op_dev.school_id}", json={"active": False},
                             headers=op_h).status_code == 409


def test_teacher_admin_of_other_school_has_no_admin(two, bare_client):
    """선생님의 관리자 권한은 그 선생님 학교의 기기에서만."""
    w = two
    db = w["db"]
    w["tb"].is_admin = True
    db.commit()
    assert bare_client.get("/api/admin/roster", headers=w["teacher_b"]).json()["teachers"][0]["id"] == w["tb"].id


def test_site_school_name_is_schools_name(two, bare_client):
    w = two
    r = bare_client.put("/api/admin/site", json={"school_name": "새이름학교"}, headers=w["admin_b"])
    assert r.status_code == 200 and r.json()["school_name"] == "새이름학교"
    names = {s["name"] for s in bare_client.get("/api/schools").json()}
    assert "새이름학교" in names
