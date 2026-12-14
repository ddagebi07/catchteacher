"""학교 구분(한 서버에 여러 학교, 사용자 결정 2026-12-01). docs/EBOARD_PLAN.md 10장 T1.

교무실·교사·기기·교시표·학사일정·업무·전자칠판 표는 school_id로 나뉜다. 교사에 딸린 표는 교사의 학교를 따른다.
기기는 자기 학교(devices.school_id)의 자료만 보고 바꾼다. 다른 학교의 id를 받으면 '없음'으로 답한다.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Device, Office, School, Teacher


def first_school_id(db: Session) -> int:
    sid = db.scalar(select(func.min(School.id)))
    if sid is None:  # 마이그레이션 없이 만든 DB(시험 등)
        s = School(name="", active=True)
        db.add(s)
        db.flush()
        sid = s.id
    return sid


def school_of(_db: Session, device: Device) -> int:
    return device.school_id


def active_school_ids(db: Session) -> list[int]:
    return list(db.scalars(select(School.id).where(School.active.is_(True)).order_by(School.id)).all())


def pick_school(db: Session, school_id: int | None) -> int:
    """학교를 고르지 않은 요청(학생 등록 등): 운영 중인 학교가 하나면 그 학교, 여럿이면 골라야 한다."""
    active = active_school_ids(db)
    if school_id is not None:
        if school_id not in active:
            raise ApiError(400, "wrong_school", "학교를 다시 골라 주세요.")
        return school_id
    if len(active) == 1:
        return active[0]
    if not active:
        return first_school_id(db)
    raise ApiError(400, "school_required", "학교를 골라 주세요.")


def teacher_in(db: Session, school_id: int, teacher_id: int | None) -> Teacher | None:
    """이 학교의 교사만 돌려준다(다른 학교면 None)."""
    if teacher_id is None:
        return None
    t = db.get(Teacher, teacher_id)
    return t if t is not None and t.school_id == school_id else None


def office_in(db: Session, school_id: int, office_id: int | None) -> Office | None:
    if office_id is None:
        return None
    o = db.get(Office, office_id)
    return o if o is not None and o.school_id == school_id else None


def need_teacher(db: Session, school_id: int, teacher_id: int) -> Teacher:
    t = teacher_in(db, school_id, teacher_id)
    if t is None:
        raise ApiError(404, "not_found", "선생님을 찾을 수 없습니다.")
    return t


def need_office(db: Session, school_id: int, office_id: int) -> Office:
    o = office_in(db, school_id, office_id)
    if o is None:
        raise ApiError(404, "not_found", "교무실을 찾을 수 없습니다.")
    return o
