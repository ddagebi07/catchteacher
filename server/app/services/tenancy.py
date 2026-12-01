"""학교 구분(한 서버에 여러 학교, 사용자 결정 2026-12-01). docs/EBOARD_PLAN.md 10장 T1.

전자칠판 기능의 표(classrooms, announcements, call_places, site_settings, neis_cache)는 school_id로 나뉜다.
기존 표(offices, teachers, devices …)에는 아직 학교가 없으므로, 그 기기들은 첫 학교에 속한 것으로 본다.
T1 단계에서 offices·devices 등에 school_id를 넣으면 school_of만 고치면 된다.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Classroom, Device, School


def first_school_id(db: Session) -> int:
    sid = db.scalar(select(func.min(School.id)))
    if sid is None:  # 마이그레이션 없이 만든 DB(시험 등)
        s = School(name="", active=True)
        db.add(s)
        db.flush()
        sid = s.id
    return sid


def school_of(db: Session, device: Device) -> int:
    if device.classroom_id is not None:
        room = db.get(Classroom, device.classroom_id)
        if room is not None:
            return room.school_id
    return first_school_id(db)


def active_school_ids(db: Session) -> list[int]:
    return list(db.scalars(select(School.id).where(School.active.is_(True)).order_by(School.id)).all())
