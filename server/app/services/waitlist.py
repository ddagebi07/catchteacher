"""미리 줄서기(사용자 지시 2026-12-01).

- 복도 단말기에서 선생님이 호출을 받을 수 없을 때 학번과 전화번호를 남긴다. 같은 학생이 다시 남기면 번호만 바꾼다.
- 그 선생님의 기기(교사 웹·앱·노트북 프로그램)에만 보인다. 선생님이 전화한 뒤 '연락함'을 누르면 행을 지운다.
- 누르지 않아도 그날(서울) 자정이 지나면 지운다(사용자 결정). 전화번호는 로그·감사 기록에 남기지 않는다.
"""

from __future__ import annotations

import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import clock
from app.db import queue_event
from app.errors import ApiError
from app.models import Device, Teacher, WaitlistEntry
from app.services import audit, events

PHONE_RE = re.compile(r"01[016789]\d{7,8}")
MAX_PER_TEACHER = 50


def clean_phone(raw: str) -> str:
    digits = re.sub(r"[\s\-.]", "", raw)
    if not PHONE_RE.fullmatch(digits):
        raise ApiError(400, "invalid_phone", "전화번호를 다시 확인해 주세요(예: 010-1234-5678).")
    return digits


def to_dict(e: WaitlistEntry) -> dict:
    return {"id": e.id, "student_id": e.student_id, "phone": e.phone, "created_at": e.created_at.isoformat()}


def list_for(db: Session, teacher_id: int) -> list[dict]:
    rows = db.scalars(
        select(WaitlistEntry).where(WaitlistEntry.teacher_id == teacher_id).order_by(WaitlistEntry.created_at)
    ).all()
    return [to_dict(e) for e in rows]


def _changed(db: Session, teacher_id: int) -> None:
    queue_event(db, "waitlist.changed", {"teacher_id": teacher_id, "count": len(list_for(db, teacher_id))},
                events.teacher_devices(teacher_id))


def add(db: Session, teacher: Teacher, student_id: str, phone: str, origin: Device) -> WaitlistEntry:
    now = clock.now()
    e = db.scalar(select(WaitlistEntry).where(WaitlistEntry.teacher_id == teacher.id,
                                              WaitlistEntry.student_id == student_id))
    if e is None:
        n = len(list_for(db, teacher.id))
        if n >= MAX_PER_TEACHER:
            raise ApiError(409, "waitlist_full", "줄이 가득 찼어요. 나중에 다시 와 주세요.")
        e = WaitlistEntry(teacher_id=teacher.id, student_id=student_id, phone=phone, created_at=now,
                          origin_device_id=origin.id)
        db.add(e)
    else:
        e.phone, e.origin_device_id = phone, origin.id  # 줄 순서는 그대로
    db.flush()
    audit.record(db, "waitlist.added", f"teacher:{teacher.id}", None, origin.id)
    _changed(db, teacher.id)
    return e


def done(db: Session, teacher_id: int, entry_id: int, device_id: int) -> None:
    e = db.get(WaitlistEntry, entry_id)
    if e is None or e.teacher_id != teacher_id:
        raise ApiError(404, "not_found", "이미 처리한 학생입니다.")
    db.delete(e)
    db.flush()
    audit.record(db, "waitlist.done", f"teacher:{teacher_id}", None, device_id)
    _changed(db, teacher_id)


def purge_old(db: Session) -> int:
    """오늘(서울) 0시 전에 남긴 줄을 지운다. 스케줄러가 부른다."""
    cutoff = clock.local_midnight_utc(clock.local_now().date())
    teachers = set(db.scalars(select(WaitlistEntry.teacher_id).where(WaitlistEntry.created_at < cutoff)).all())
    if not teachers:
        return 0
    n = db.execute(delete(WaitlistEntry).where(WaitlistEntry.created_at < cutoff)).rowcount
    db.flush()
    for tid in teachers:
        _changed(db, tid)
    return n
