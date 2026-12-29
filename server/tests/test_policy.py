"""학교별 운영 규칙(사용자 지시 2026-12-29): 일과시간, 학번 형식, 호출 규칙, 용건 이름. 다른 학교에는 영향이 없어야 한다."""

import re
from datetime import datetime

import pytest

from app import clock
from app.models import Classroom, School
from app.services import class_notice, policy, presence
from tests.conftest import make_device
from tests.test_multi_school import two  # noqa: F401  (둘째 학교)


def put(client, headers, **values):
    return client.put("/api/admin/policy", headers=headers, json=values)


def call(client, w, sid="10203", category="question", kiosk="kiosk", teacher="t1"):
    return client.post("/api/calls", headers=w[kiosk], json={
        "teacher_id": w[teacher].id, "category": category, "auth": {"method": "manual", "student_id": sid}})


def test_defaults_follow_server_settings(world, bare_client, settings):
    v = bare_client.get("/api/admin/policy", headers=world["admin"]).json()
    assert all(x is None for x in v["values"].values())
    d = v["defaults"]
    assert (d["work_start"], d["work_end"], d["call_ttl_s"]) == ("08:00", "17:00", 120)
    assert d["student_id"] == {"grade_digits": 1, "class_digits": 2, "number_digits": 2,
                               "grade_max": 3, "class_max": 10, "number_max": 30}
    assert [c["label"] for c in d["categories"]] == ["질문", "상담", "제출", "기타"]
    for who in ("teacher1", "kiosk"):
        assert bare_client.get("/api/admin/policy", headers=world[who]).status_code == 403
        assert put(bare_client, world[who], call_ttl_s=60).status_code == 403


def test_default_format_generates_the_default_regex(settings):
    ours, default = re.compile(policy.StudentIdFormat().regex()), re.compile(settings.STUDENT_ID_REGEX)
    for n in range(100000):
        s = f"{n:05d}"
        assert bool(ours.fullmatch(s)) == bool(default.fullmatch(s)), s


def test_work_hours_differ_by_school(two, bare_client, settings):  # noqa: F811
    w = two
    db = w["db"]
    clock.set_now(datetime(2027, 3, 8, 18, 0, tzinfo=clock.TZ))  # 월 18:00
    presence.refresh_all(db, settings)
    db.commit()
    assert presence.get(db, w["t1"].id).status == "AWAY"
    # 야간 자율학습이 있는 학교: 저장하면 바로 다시 계산한다
    assert put(bare_client, w["admin"], work_end="22:00").status_code == 200
    db.expire_all()
    assert presence.get(db, w["t1"].id).status == "PRESENT"
    assert presence.get(db, w["tb"].id).status == "AWAY"  # 둘째 학교는 그대로 17:00
    # 직접 바꾼 재실도 그 학교의 일과 끝까지
    r = bare_client.put("/api/teacher/presence", headers=w["teacher1"], json={"status": "AWAY"})
    until = datetime.fromisoformat(r.json()["presence_expires_at"]).astimezone(clock.TZ)
    assert (until.hour, until.minute) == (22, 0)


def test_student_id_format_per_school(two, bare_client):  # noqa: F811
    w = two
    four = {"grade_digits": 1, "class_digits": 1, "number_digits": 2, "grade_max": 3, "class_max": 8, "number_max": 35}
    assert put(bare_client, w["admin"], student_id=four, work_end="23:00").status_code == 200
    rules = bare_client.get("/api/snapshot", headers=w["kiosk"]).json()["rules"]
    assert rules["student_id_length"] == 4
    assert re.fullmatch(rules["student_id_pattern"], "3835") and not re.fullmatch(rules["student_id_pattern"], "3935")
    assert "?P" not in rules["student_id_pattern"]
    assert bare_client.get("/api/snapshot", headers=w["kiosk_b"]).json()["rules"]["student_id_length"] == 5
    for h in ("teacher1", "teacher_b"):
        bare_client.put("/api/teacher/presence", headers=w[h], json={"status": "PRESENT"})
    assert call(bare_client, w, sid="10203").json()["error"]["code"] == "invalid_student_id"
    assert call(bare_client, w, sid="3835").status_code == 201
    assert call(bare_client, w, sid="3835", kiosk="kiosk_b", teacher="tb").json()["error"]["code"] == "invalid_student_id"
    assert call(bare_client, w, sid="10203", kiosk="kiosk_b", teacher="tb").status_code == 201
    # 줄서기와 교직원의 학생 찾기도 같은 규칙
    body = {"teacher_id": w["t1"].id, "student_id": "10203"}
    assert bare_client.post("/api/waitlist", headers=w["kiosk"], json=body).status_code == 400
    db = w["db"]
    db.add(Classroom(school_id=w["t1"].school_id, grade=3, class_no=8, label="3-8", active=True))
    db.commit()
    r = bare_client.get("/api/staff/students/3835", headers=w["teacher1"]).json()
    assert (r["grade"], r["class_no"], r["number"]) == (3, 8, 35)


def test_custom_server_regex_has_no_fixed_length(world, settings, bare_client):
    settings.STUDENT_ID_REGEX = r"^(?P<grade>\d)(?P<class>\d)(?P<number>\d{2})$"
    rules = bare_client.get("/api/snapshot", headers=world["kiosk"]).json()["rules"]
    assert rules["student_id_length"] is None and re.fullmatch(rules["student_id_pattern"], "1234")
    assert bare_client.get("/api/admin/policy", headers=world["admin"]).json()["defaults"]["student_id"] is None


def test_call_limits_and_categories(world, bare_client):
    w = world
    cats = [{"code": "question", "label": "수업 질문"}, {"code": "consult", "label": "진로 상담"},
            {"code": "submit", "label": "제출", "enabled": False}, {"code": "etc", "label": "기타"}]
    assert put(bare_client, w["admin"], call_ttl_s=300, call_daily_limit=1, call_cooldown_s=0, categories=cats).status_code == 200
    bare_client.put("/api/teacher/presence", headers=w["teacher1"], json={"status": "PRESENT"})
    assert call(bare_client, w, category="submit").json()["error"]["code"] == "category_disabled"
    c = call(bare_client, w).json()
    assert c["category_label"] == "수업 질문"
    ttl = datetime.fromisoformat(c["expires_at"]) - datetime.fromisoformat(c["created_at"])
    assert ttl.total_seconds() == 300
    snap = bare_client.get("/api/snapshot", headers=w["teacher1"]).json()
    assert snap["calls"][0]["category_label"] == "수업 질문"
    assert [x["label"] for x in snap["rules"]["categories"] if x["enabled"]] == ["수업 질문", "진로 상담", "기타"]
    bare_client.post(f"/api/calls/{c['id']}/respond", headers=w["teacher1"], json={"action": "now"})
    assert call(bare_client, w).json()["error"]["code"] == "daily_limit"


def test_escalation_step_and_tts_per_school(world, bare_client, monkeypatch):
    from sqlalchemy import select

    from app.models import Call
    from app.services import events

    w = world
    assert put(bare_client, w["admin"], escalation_step_s=90, board_tts_mode="off").status_code == 200
    bare_client.put("/api/teacher/presence", headers=w["teacher1"], json={"status": "PRESENT"})
    monkeypatch.setattr(events.broker, "connected", lambda _t: True)
    cid = call(bare_client, w).json()["id"]
    db = w["db"]
    row = db.scalar(select(Call).where(Call.id == cid))
    assert (row.next_escalation_at - row.created_at).total_seconds() == 90
    from app.config import get_settings
    from app.services import escalation

    clock.advance(seconds=91)
    assert escalation.escalate_due(db, get_settings()) == 1
    db.refresh(row)
    assert row.level == escalation.LEVEL_MONITOR and row.next_announce_at is None


def test_class_notice_lead_per_school(world, bare_client, settings):
    w = world
    class_notice._sent.clear()
    assert put(bare_client, w["admin"], class_notice_lead_min=10).status_code == 200
    clock.set_now(datetime(2027, 3, 8, 8, 51, tzinfo=clock.TZ))  # 1교시 9분 전
    w["db"].expire_all()
    assert class_notice.notify_due(w["db"], settings) >= 1
    class_notice._sent.clear()
    assert put(bare_client, w["admin"], class_notice_lead_min=0).status_code == 200
    w["db"].expire_all()
    assert class_notice.notify_due(w["db"], settings) == 0


@pytest.mark.parametrize("bad", [
    {"work_start": "25:00"}, {"work_start": "18:00"}, {"work_start": "10:00", "work_end": "10:00"}, {"call_ttl_s": 1},
    {"student_id": {"class_digits": 1, "class_max": 12}}, {"retention_days": 5}, {"unknown": 1},
    {"categories": [{"code": "etc", "label": "기타"}]},
    {"categories": [{"code": c, "label": "x", "enabled": False} for c in ("question", "consult", "submit", "etc")]},
])
def test_bad_values_are_rejected(world, bare_client, bad):
    assert put(bare_client, world["admin"], **bad).status_code == 400
    assert all(x is None for x in bare_client.get("/api/admin/policy", headers=world["admin"]).json()["values"].values())


def test_null_goes_back_to_server_default(world, bare_client):
    put(bare_client, world["admin"], call_ttl_s=300)
    assert put(bare_client, world["admin"], call_ttl_s=None).json()["values"]["call_ttl_s"] is None


def test_new_school_starts_with_defaults(world, settings):
    db = world["db"]
    s = School(name="새 학교", active=True)
    db.add(s)
    db.flush()
    make_device(db, "admin", school_id=s.id)
    assert policy.for_school(db, settings, s.id) is settings
