"""오래된 기록 자동 삭제(사용자 승인 2026-12-29, 상용화 1단계).

- 호출·전달·학생 호출·예약: 학교별 보관 기간(관리 화면, 기본 TC_RETENTION_DAYS)이 지나면 지운다.
- 감사 기록(누가 언제 기기·권한을 바꿨는지): 따로 TC_AUDIT_RETENTION_DAYS(기본 3년) 보관한다.
  그 안의 학번은 호출 보관 기간(서버 기본값)이 지나면 앞 두 자리만 남긴다.
- 끝난 학생 기기의 학번도 같은 기간이 지나면 지우고, 어디에도 쓰이지 않는 학번은 목록에서 뺀다.
스케줄러가 매일 04시(서울, 03시 30분 백업 뒤)에 한 번 부른다. 여러 번 불러도 결과가 같다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.models import (Appointment, AuditLog, Call, Classroom, Delivery, Device, School, Slot, Student, StudentBlock,
                        StudentCall, StudentCallDelivery, Teacher)
from app.security import mask_student_id
from app.services import audit, policy

log = logging.getLogger(__name__)

RUN_HOUR = 4
_last_run: date | None = None


def _reset() -> None:
    global _last_run
    _last_run = None


def _delete(db: Session, model, where) -> int:  # noqa: ANN001
    return db.execute(delete(model).where(where).execution_options(synchronize_session=False)).rowcount


def count_records(db: Session, cutoff: datetime, school_id: int | None = None) -> dict[str, int]:
    """지울 기록 수(지우지 않는다)."""
    return {name: db.scalar(select(func.count()).select_from(model).where(where)) or 0
            for name, model, where in _record_filters(cutoff, school_id)}


def purge_records(db: Session, cutoff: datetime, school_id: int | None = None) -> dict[str, int]:
    """cutoff 전에 만든 호출·예약 기록을 지운다. school_id가 없으면 모든 학교."""
    return {name: _delete(db, model, where) for name, model, where in _record_filters(cutoff, school_id)}


def _record_filters(cutoff: datetime, school_id: int | None) -> list[tuple]:
    call = Call.created_at < cutoff
    student_call = StudentCall.created_at < cutoff
    # 아직 오지 않은 상담 예약은 일찍 신청했어도 남긴다
    appt = (Appointment.created_at < cutoff) & Appointment.slot_id.in_(select(Slot.id).where(Slot.end_at < cutoff))
    if school_id is not None:
        call &= Call.school_id == school_id
        student_call &= StudentCall.classroom_id.in_(select(Classroom.id).where(Classroom.school_id == school_id))
        appt &= Appointment.slot_id.in_(
            select(Slot.id).join(Teacher, Teacher.id == Slot.teacher_id).where(Teacher.school_id == school_id))
    # 딸린 표를 먼저 지운다(외래 키)
    return [
        ("deliveries", Delivery, Delivery.call_id.in_(select(Call.id).where(call))),
        ("calls", Call, call),
        ("student_call_deliveries", StudentCallDelivery,
         StudentCallDelivery.call_id.in_(select(StudentCall.id).where(student_call))),
        ("student_calls", StudentCall, student_call),
        ("appointments", Appointment, appt),
    ]


def _forget_students(db: Session, cutoff: datetime) -> int:
    """끝난 학생 기기에서 학번을 떼고, 남은 기록이 없는 학번을 목록에서 뺀다."""
    db.execute(
        update(Device)
        .where(Device.kind == "student_web", Device.student_id.is_not(None),
               or_(Device.revoked_at < cutoff, Device.expires_at < cutoff))
        .values(student_id=None)
        .execution_options(synchronize_session=False)
    )
    used = [select(m.student_id).where(m.student_id.is_not(None)) for m in (Call, Appointment, Device, StudentBlock)]
    where = Student.created_at < cutoff
    for q in used:
        where &= Student.student_id.not_in(q)
    return _delete(db, Student, where)


def _mask_audit(db: Session, cutoff: datetime) -> int:
    n = 0
    for row in db.scalars(select(AuditLog).where(AuditLog.at < cutoff, AuditLog.action.like("student%"))).all():
        sid = (row.detail or {}).get("student_id")
        if not sid or "*" in sid:
            continue
        masked = mask_student_id(sid)
        row.detail = {**row.detail, "student_id": masked}
        row.target = row.target.replace(sid, masked) if row.target.startswith("student:") else row.target
        n += 1
    db.flush()
    return n


def run(db: Session, settings: Settings) -> dict[str, int]:
    """모든 학교의 보관 기간을 적용한다. 자정(서울) 기준."""
    today = clock.local_now().date()
    total: dict[str, int] = {}
    for sid in db.scalars(select(School.id)).all():
        days = policy.for_school(db, settings, sid).RETENTION_DAYS
        for k, v in purge_records(db, clock.local_midnight_utc(today - timedelta(days=days)), sid).items():
            total[k] = total.get(k, 0) + v
    base = clock.local_midnight_utc(today - timedelta(days=settings.RETENTION_DAYS))
    total["students"] = _forget_students(db, base)
    total["audit_masked"] = _mask_audit(db, base)
    total["audit"] = _delete(db, AuditLog, AuditLog.at < clock.local_midnight_utc(
        today - timedelta(days=settings.AUDIT_RETENTION_DAYS)))
    if any(total.values()):
        audit.record(db, "retention.purged", today.isoformat(), total)
        log.info("보관 기간이 지난 기록 삭제: %s", total)
    return total


def run_due(db: Session, settings: Settings) -> bool:
    """하루에 한 번(04시 이후 첫 호출). 서버를 다시 켜면 그날 한 번 더 돌 수 있지만 지울 것이 없다."""
    global _last_run
    now = clock.local_now()
    if now.hour < RUN_HOUR or _last_run == now.date():
        return False
    _last_run = now.date()
    run(db, settings)
    return True
