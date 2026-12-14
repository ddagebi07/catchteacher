"""주요 업무(업무로 찾기). 사용자 지시 2026-12-01.

관리자가 분류·업무·담당 선생님 목록을 한 번에 저장하고(PUT으로 전체 바꾸기), 키오스크는 snapshot의 duties로 보여 준다.
업무 하나에 선생님이 여럿이면 키오스크가 고르게 한다.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import Auth, require_admin
from app.db import get_session, queue_event
from app.errors import ApiError
from app.models import Duty, DutyTeacher, Teacher
from app.schemas import Strict
from app.services import audit, events

router = APIRouter(prefix="/admin", tags=["업무(관리자)"])
ADMIN = require_admin()


class DutyIn(Strict):
    # 목록을 불러올 때 받은 id를 그대로 돌려보내는 화면이 있어도 받는다(저장은 전체 바꾸기라 id는 쓰지 않는다).
    id: int | None = None
    category: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=100)
    teacher_ids: list[int] = Field(default_factory=list, max_length=20)


class DutiesIn(Strict):
    duties: list[DutyIn] = Field(max_length=300)


class DutyOut(BaseModel):
    id: int
    category: str
    name: str
    teacher_ids: list[int]


class DutiesOut(BaseModel):
    duties: list[DutyOut]


def _active_ids(db: Session, school_id: int) -> set[int]:
    return set(db.scalars(select(Teacher.id).where(Teacher.school_id == school_id, Teacher.active.is_(True))).all())


def list_duties(db: Session, school_id: int, active_only: bool = True) -> list[dict]:
    active = _active_ids(db, school_id)
    duties = db.scalars(select(Duty).where(Duty.school_id == school_id).order_by(Duty.sort, Duty.id)).all()
    links: dict[int, list[int]] = {}
    q = select(DutyTeacher).where(DutyTeacher.duty_id.in_([d.id for d in duties]))
    for dt in db.scalars(q.order_by(DutyTeacher.duty_id, DutyTeacher.sort)).all():
        if not active_only or dt.teacher_id in active:
            links.setdefault(dt.duty_id, []).append(dt.teacher_id)
    return [{"id": d.id, "category": d.category, "name": d.name, "teacher_ids": links.get(d.id, [])} for d in duties]


@router.get("/duties", response_model=DutiesOut, summary="업무 목록")
def get_duties(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> DutiesOut:
    return DutiesOut(duties=[DutyOut(**d) for d in list_duties(db, auth.school_id, active_only=False)])


@router.put("/duties", response_model=DutiesOut, summary="업무 목록 전체 저장(순서대로)")
def put_duties(body: DutiesIn, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> DutiesOut:
    sid = auth.school_id
    active = _active_ids(db, sid)
    seen: set[tuple[str, str]] = set()
    for d in body.duties:
        key = (" ".join(d.category.split()), " ".join(d.name.split()))
        if not key[0] or not key[1]:
            raise ApiError(400, "invalid_request", "분류와 업무 이름을 적어 주세요.")
        if key in seen:
            raise ApiError(400, "invalid_request", f"'{key[0]} · {key[1]}'이(가) 두 번 있습니다.")
        seen.add(key)
        bad = [i for i in d.teacher_ids if i not in active]
        if bad:
            raise ApiError(400, "invalid_request", f"'{key[1]}'의 담당 선생님을 다시 골라 주세요.")
    old = select(Duty.id).where(Duty.school_id == sid)
    db.execute(delete(DutyTeacher).where(DutyTeacher.duty_id.in_(old)))
    db.execute(delete(Duty).where(Duty.school_id == sid))
    db.flush()
    for i, d in enumerate(body.duties):
        duty = Duty(school_id=sid, category=" ".join(d.category.split()), name=" ".join(d.name.split()), sort=i)
        db.add(duty)
        db.flush()
        for j, tid in enumerate(dict.fromkeys(d.teacher_ids)):
            db.add(DutyTeacher(duty_id=duty.id, teacher_id=tid, sort=j))
    db.flush()
    audit.record(db, "duties.saved", "duties", {"count": len(body.duties)}, auth.device.id)
    queue_event(db, "roster.changed", {}, events.school(sid))
    return DutiesOut(duties=[DutyOut(**d) for d in list_duties(db, sid, active_only=False)])
