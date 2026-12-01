"""관리자 웹 시간표 CSV 올리기·내려받기(사용자 지시 2026-12-01)."""

from datetime import datetime

from app import clock
from app.services import presence as ps


def test_admin_only(world, bare_client):
    for h in (world["teacher1"], world["kiosk"], world["board"]):
        assert bare_client.get("/api/admin/csv/timetable", headers=h).status_code == 403
        assert bare_client.post("/api/admin/csv/timetable", json={"content": "x"}, headers=h).status_code == 403
    # 명단 CSV는 웹에서 받지 않는다(명단 화면에서 고침)
    assert bare_client.get("/api/admin/csv/teachers", headers=world["admin"]).status_code in (400, 404, 422)


def test_download_roundtrip(world, bare_client):
    h = world["admin"]
    for kind in ("periods", "timetable", "calendar"):
        r = bare_client.get(f"/api/admin/csv/{kind}", headers=h)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert r.headers["cache-control"] == "no-store"
        text = r.content.decode("utf-8")
        assert text.startswith("﻿")
        # 내려받은 그대로 올리면 바뀌는 것이 없다
        res = bare_client.post(f"/api/admin/csv/{kind}", json={"content": text, "dry_run": True}, headers=h).json()
        assert (res["added"], res["changed"], res["removed"]) == ([], [], []), kind
    tt = bare_client.get("/api/admin/csv/timetable", headers=h).text
    assert tt.startswith("\ufeff선생님,월,화,수,목,금") and "예시교사1,1 2,,3,," in tt


def test_upload_preview_then_apply_updates_presence(world, bare_client):
    w = world
    h = w["admin"]
    clock.set_now(datetime(2027, 3, 9, 11, 10, tzinfo=clock.TZ))  # 화 3교시
    db = w["db"]
    content = "선생님,월,화,수,목,금\n예시교사1,,3,,,\n"
    r = bare_client.post("/api/admin/csv/timetable", json={"content": content, "dry_run": True}, headers=h)
    res = r.json()
    assert r.status_code == 200 and res["applied"] is False
    assert "예시교사1 화 3교시" in res["added"] and res["removed"]
    db.expire_all()
    assert "예시교사1,1 2,,3,," in bare_client.get("/api/admin/csv/timetable", headers=h).text  # 미리 보기는 그대로

    r = bare_client.post("/api/admin/csv/timetable", json={"content": content, "dry_run": False}, headers=h)
    assert r.json()["applied"] is True
    db.expire_all()
    assert "예시교사1,,3,,," in bare_client.get("/api/admin/csv/timetable", headers=h).text
    # 반영하면 바로 재실을 다시 계산한다
    assert ps.get(db, w["t1"].id).status == "IN_CLASS"


def test_invalid_csv_changes_nothing(world, bare_client):
    h = world["admin"]
    before = bare_client.get("/api/admin/csv/timetable", headers=h).text
    bad = "teacher,weekday,period\n없는교사,1,2\n예시교사1,9,2\n"
    r = bare_client.post("/api/admin/csv/timetable", json={"content": bad, "dry_run": False}, headers=h)
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "invalid_csv" and len(err["details"]) >= 2
    r = bare_client.post("/api/admin/csv/periods", json={"content": "wrong,header\n", "dry_run": True}, headers=h)
    assert r.status_code == 400 and "요일,교시,시작,끝" in r.json()["error"]["details"][0]
    assert bare_client.get("/api/admin/csv/timetable", headers=h).text == before
