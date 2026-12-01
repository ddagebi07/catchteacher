"""시간표의 수업 장소(사용자 지시 2026-12-01): '1(1-1) 3(2-5)'로 적고, 수업 중이면 화면에 '1-1 수업 중'."""

from datetime import datetime

from app import clock
from app.services import presence as ps


def _upload(client, h, content, dry_run=False):
    return client.post("/api/admin/csv/timetable", json={"content": content, "dry_run": dry_run}, headers=h)


def test_place_roundtrip_and_change(world, bare_client):
    h = world["admin"]
    assert _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-1) 2(1-2),,3,,\n").status_code == 200
    tt = bare_client.get("/api/admin/csv/timetable", headers=h).text
    assert "예시교사1,1(1-1) 2(1-2),,3,," in tt
    # 장소만 바꾸면 '변경'으로 보인다
    res = _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-3) 2(1-2),,3,,\n", dry_run=True).json()
    assert res["added"] == [] and res["removed"] == []
    assert res["changed"] == ["예시교사1 월 1교시: 장소 1-1 → 1-3"]


def test_class_place_in_snapshot_only_while_in_class(world, bare_client, settings):
    w, h = world, world["admin"]
    _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-1) 2(2-3),,,,\n")
    db = w["db"]

    def place():
        ps.refresh_all(db, settings)
        db.commit()
        snap = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()
        t = next(t for t in snap["teachers"] if t["id"] == w["t1"].id)
        return t["status"], t["class_place"]

    clock.set_now(datetime(2027, 3, 8, 9, 10, tzinfo=clock.TZ))  # 월 1교시
    assert place() == ("IN_CLASS", "1-1")
    clock.set_now(datetime(2027, 3, 8, 9, 55, tzinfo=clock.TZ))  # 쉬는 시간
    assert place() == ("PRESENT", None)
    clock.set_now(datetime(2027, 3, 8, 10, 10, tzinfo=clock.TZ))  # 월 2교시
    assert place() == ("IN_CLASS", "2-3")
    board = bare_client.get("/api/snapshot", headers=w["board"]).json()
    assert next(t for t in board["teachers"] if t["id"] == w["t1"].id)["class_place"] == "2-3"


def test_consecutive_classes_announce_new_place(world, bare_client, settings, monkeypatch):
    """1교시 1-1 → 2교시 1-2처럼 수업 중이 이어져도 학급이 바뀌면 화면에 알린다."""
    w = world
    _upload(bare_client, w["admin"], "선생님,월,화,수,목,금\n예시교사1,1(1-1) 2(1-2),,,,\n")
    db = w["db"]
    sent = []
    monkeypatch.setattr(ps, "queue_event", lambda _db, typ, data, _to: sent.append((typ, data)))
    clock.set_now(datetime(2027, 3, 8, 9, 10, tzinfo=clock.TZ))
    ps.refresh_all(db, settings)
    # 1교시와 2교시 사이를 건너뛴 것처럼(상태는 계속 IN_CLASS) 바로 2교시로
    sent.clear()
    clock.set_now(datetime(2027, 3, 8, 10, 10, tzinfo=clock.TZ))
    ps.refresh_all(db, settings)
    mine = [d for typ, d in sent if typ == "presence.changed" and d["id"] == w["t1"].id]
    assert mine and mine[-1]["class_place"] == "1-2"


def test_roster_timetable_name(world, bare_client):
    h = world["admin"]
    t1, t2 = world["t1"].id, world["t2"].id
    r = bare_client.patch(f"/api/admin/teachers/{t1}", json={"timetable_name": "교사1"}, headers=h)
    assert {t["id"]: t["timetable_name"] for t in r.json()["teachers"]}[t1] == "교사1"
    # 시간표 파일의 '교사1'이 예시교사1로 들어간다
    assert _upload(bare_client, h, "선생님,월,화,수,목,금\n교사1,1(1-1),,,,\n").status_code == 200
    assert "예시교사1,1(1-1)" in bare_client.get("/api/admin/csv/timetable", headers=h).text
    # 다른 선생님의 이름·시간표 이름과 겹치면 안 된다
    assert bare_client.patch(f"/api/admin/teachers/{t2}", json={"timetable_name": "교사1"}, headers=h).status_code == 409
    assert bare_client.patch(f"/api/admin/teachers/{t2}", json={"timetable_name": "예시교사1"}, headers=h).status_code == 409
    # 빈 글이면 지운다
    r = bare_client.patch(f"/api/admin/teachers/{t1}", json={"timetable_name": ""}, headers=h)
    assert {t["id"]: t["timetable_name"] for t in r.json()["teachers"]}[t1] is None


def test_subject_roundtrip_change_and_old_syntax(world, bare_client):
    """과목은 '1(1-1:국어)'로 적는다(사용자 승인 2026-12-01). 장소 없이 '3(:수학)'도 되고, 예전 문법도 그대로 받는다."""
    from sqlalchemy import select

    from app.models import TimetableEntry

    h, db = world["admin"], world["db"]
    assert _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-1:국어) 2(1-2),,3(:수학),,\n").status_code == 200
    rows = {(e.weekday, e.place, e.subject) for e in db.scalars(select(TimetableEntry))}
    assert rows == {(1, "1-1", "국어"), (1, "1-2", None), (3, None, "수학")}
    tt = bare_client.get("/api/admin/csv/timetable", headers=h).text
    assert "예시교사1,1(1-1:국어) 2(1-2),,3(:수학),," in tt
    res = _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-1:문학) 2(1-2),,3(:수학),,\n", dry_run=True).json()
    assert res["changed"] == ["예시교사1 월 1교시: 과목 국어 → 문학"]
    bad = _upload(bare_client, h, "선생님,월,화,수,목,금\n예시교사1,1(1-1:" + "가" * 31 + "),,,,\n", dry_run=True)
    assert bad.status_code == 400 and any("과목은 30자" in d for d in bad.json()["error"]["details"])
