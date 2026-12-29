"""기록 자동 삭제(사용자 승인 2026-12-29): 호출은 학교별 기간, 감사 기록은 따로 3년."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import clock
from app.models import (AuditLog, Call, Classroom, Delivery, Device, Student, StudentCall, StudentCallDelivery)
from app.services import audit, retention
from tests.conftest import make_device
from tests.test_multi_school import two  # noqa: F401


@pytest.fixture(autouse=True)
def _fresh():
    retention._reset()
    yield
    retention._reset()


def n(db, model):
    return db.scalar(select(func.count()).select_from(model))


def add_call(db, teacher, device, sid, days):
    at = clock.now() - timedelta(days=days)
    if db.get(Student, sid) is None:
        db.add(Student(student_id=sid, blocked=False, created_at=at))
        db.flush()
    c = Call(id=str(uuid.uuid4()), school_id=teacher.school_id, student_id=sid, teacher_id=teacher.id, category="etc",
             status="EXPIRED", auth_method="manual", created_at=at, expires_at=at, origin_device_id=device.id)
    db.add(c)
    db.flush()
    db.add(Delivery(call_id=c.id, level=1, channel="laptop", result="sent", at=at))
    db.flush()
    return c.id


def test_old_calls_go_recent_calls_stay(world, settings):
    db, w = world["db"], world
    old = add_call(db, w["t1"], w["kiosk_dev"], "10203", 367)
    new = add_call(db, w["t1"], w["kiosk_dev"], "10204", 364)
    out = retention.run(db, settings)
    assert out["calls"] == 1 and out["deliveries"] == 1 and out["students"] == 1
    assert db.get(Call, old, populate_existing=True) is None and db.get(Call, new) is not None
    assert [s for s in db.scalars(select(Student.student_id))] == ["10204"]
    assert retention.run(db, settings)["calls"] == 0  # 다시 돌려도 같다


def test_retention_period_is_per_school(two, settings, bare_client):  # noqa: F811
    w, db = two, two["db"]
    add_call(db, w["t1"], w["kiosk_dev"], "10203", 100)
    keep = add_call(db, w["tb"], w["admin_b_dev"], "10203", 100)
    db.commit()
    assert bare_client.put("/api/admin/policy", headers=w["admin"], json={"retention_days": 90}).status_code == 200
    db.expire_all()
    retention.run(db, settings)
    assert db.scalars(select(Call.id)).all() == [keep]
    assert db.get(Student, "10203") is not None  # 다른 학교가 아직 쓰는 학번


def test_student_calls_are_purged_too(world, settings):
    db, w = world["db"], world
    room = Classroom(school_id=w["t1"].school_id, grade=1, class_no=2, label="1-2", active=True)
    db.add(room)
    db.flush()
    at = clock.now() - timedelta(days=400)
    db.add(StudentCall(id="s1", student_id="10203", classroom_id=room.id, number=3, place_kind="office", place_label="교무실",
                       caller_name="예시교사1", origin_device_id=w["kiosk_dev"].id, status="DONE", created_at=at, expires_at=at))
    db.flush()
    db.add(StudentCallDelivery(call_id="s1", level=1, channel="board", result="sent", at=at))
    db.flush()
    retention.run(db, settings)
    assert n(db, StudentCall) == 0 and n(db, StudentCallDelivery) == 0


def test_audit_kept_three_years_with_student_id_masked(world, settings):
    db = world["db"]
    now = clock.now()
    clock.set_now(now - timedelta(days=1200))
    audit.record(db, "device.revoked", "device:1", {"reason": "x"})
    clock.set_now(now - timedelta(days=400))
    audit.record(db, "student.block", "student:10203", {"student_id": "10203", "school_id": 1})
    audit.record(db, "student_call.created", "student_call:a", {"student_id": "10203"})
    clock.set_now(now - timedelta(days=10))
    audit.record(db, "student.block", "student:10204", {"student_id": "10204", "school_id": 1})
    clock.set_now(now)
    db.flush()
    out = retention.run(db, settings)
    assert out["audit"] == 1 and out["audit_masked"] == 2
    rows = db.scalars(select(AuditLog).where(AuditLog.action.like("student%")).order_by(AuditLog.id)).all()
    assert [r.detail["student_id"] for r in rows] == ["10***", "10***", "10204"]
    assert [r.target for r in rows] == ["student:10***", "student_call:a", "student:10204"]


def test_old_student_devices_forget_the_student(world, settings):
    db = world["db"]
    clock_now = clock.now()
    db.add(Student(student_id="10203", blocked=False, created_at=clock_now - timedelta(days=500)))
    db.flush()
    _, gone = make_device(db, "student_web", student_id="10203")
    gone.revoked_at = clock_now - timedelta(days=400)
    db.commit()
    retention.run(db, settings)
    db.expire_all()
    assert db.get(Device, gone.id).student_id is None and db.get(Student, "10203") is None


def test_active_student_device_keeps_the_student(world, settings):
    db = world["db"]
    db.add(Student(student_id="10203", blocked=False, created_at=clock.now() - timedelta(days=500)))
    db.flush()
    _, dev = make_device(db, "student_web", student_id="10203")
    retention.run(db, settings)
    db.expire_all()
    assert db.get(Device, dev.id).student_id == "10203"


def test_runs_once_a_day_after_backup(world, settings, monkeypatch):
    runs = []
    monkeypatch.setattr(retention, "run", lambda *_: runs.append(clock.local_now()))
    base = clock.local_now().replace(hour=3, minute=59, second=59, microsecond=0)
    for shift, expected in ((0, 0), (1, 1), (3600, 1), (86400, 1), (86401, 2)):
        clock.set_now(base + timedelta(seconds=shift))
        if shift == 86400:  # 다음 날 03:59:59
            pass
        retention.run_due(world["db"], settings)
        assert len(runs) == expected, shift


def test_cli_purge_dry_run_and_real(world, settings, capsys):
    from app import cli

    db, w = world["db"], world
    add_call(db, w["t1"], w["kiosk_dev"], "10203", 30)
    db.commit()
    day = clock.local_now().date().isoformat()
    assert cli.main(["purge", "--before", day, "--dry-run"]) == 0
    db.expire_all()
    assert n(db, Call) == 1 and "호출: 1건" in capsys.readouterr().out
    assert cli.main(["purge", "--before", day]) == 0
    db.expire_all()
    assert n(db, Call) == 0 and n(db, AuditLog) == 1
