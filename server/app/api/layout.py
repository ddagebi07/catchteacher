"""교무실 자리 배치. 관리자가 웹에서 네모 상자를 배치한다(사용자 지시 2026-11-30, PLAN 0.3 변경)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import Auth, require, require_admin
from app.db import get_session, queue_event
from app.errors import ApiError
from app.models import Office, Seat, Teacher
from app.schemas import AdminTeacherOut, DeskSize, LayoutIn, LayoutOut, SeatOut
from app.services import audit, events

router = APIRouter(tags=["자리 배치"])
ADMIN = require_admin()


# 교사 책상 크기는 고정(사용자 지시 2026-11-30). 배치도는 16:10이라 같은 화면 길이도 세로 단위가 1.6배다.
# 가로로 놓으면 화면 폭의 10% × 6%, 세로로 놓으면 6% × 10%. 본교무실처럼 수십 명이 들어가도록 작게 했다(사용자 지시 2026-12-01).
CANVAS_ASPECT = 1.6
DESK_LONG, DESK_SHORT = 100, 60


def desk_size(rot: int) -> tuple[int, int]:
    if rot in (0, 180):
        return DESK_LONG, round(DESK_SHORT * CANVAS_ASPECT)
    return DESK_SHORT, round(DESK_LONG * CANVAS_ASPECT)


DESK = DeskSize(w0=desk_size(0)[0], h0=desk_size(0)[1], w90=desk_size(90)[0], h90=desk_size(90)[1])


def _office(db: Session, office_id: int, school_id: int) -> Office:
    o = db.get(Office, office_id)
    if o is None or not o.active or o.school_id != school_id:
        raise ApiError(404, "not_found", "교무실을 찾을 수 없습니다.")
    return o


def layout_of(db: Session, office_id: int) -> LayoutOut:
    seats = db.scalars(select(Seat).where(Seat.office_id == office_id).order_by(Seat.id)).all()
    return LayoutOut(
        office_id=office_id,
        seats=[
            SeatOut(id=s.id, teacher_id=s.teacher_id, label=s.label, x=s.x, y=s.y, w=s.w, h=s.h, rot=s.rot)
            for s in seats
        ],
        desk=DESK,
    )


@router.get("/offices/{office_id}/layout", response_model=LayoutOut, summary="교무실 자리 배치")
def get_layout(office_id: int, auth: Auth = Depends(require()), db: Session = Depends(get_session)) -> LayoutOut:
    _office(db, office_id, auth.school_id)
    return layout_of(db, office_id)


@router.get("/admin/teachers", response_model=list[AdminTeacherOut], summary="배치에 쓸 교사 목록(관리자)")
def admin_teachers(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[AdminTeacherOut]:
    rows = db.scalars(select(Teacher).where(Teacher.school_id == auth.school_id, Teacher.active.is_(True))
                      .order_by(Teacher.name)).all()
    return [AdminTeacherOut(id=t.id, name=t.name, office_id=t.office_id) for t in rows]


@router.put("/admin/offices/{office_id}/layout", response_model=LayoutOut, summary="자리 배치 저장(관리자, 전체 교체)")
def put_layout(
    office_id: int, body: LayoutIn, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)
) -> LayoutOut:
    _office(db, office_id, auth.school_id)
    seen: set[int] = set()
    sizes: list[tuple[int, int, int]] = []
    for i, s in enumerate(body.seats, start=1):
        if s.teacher_id is not None:
            w, h = desk_size(s.rot)
            rot = s.rot
        elif s.w is None or s.h is None:
            raise ApiError(400, "invalid_request", f"{i}번 이름표 상자에 크기가 없습니다.")
        else:
            w, h, rot = s.w, s.h, 0
        sizes.append((w, h, rot))
        if s.x + w > 1000 or s.y + h > 1000:
            raise ApiError(400, "out_of_bounds", f"{i}번 상자가 배치도 밖으로 나갔습니다.")
        if s.teacher_id is not None:
            t = db.get(Teacher, s.teacher_id)
            if t is None or not t.active or t.office_id != office_id:
                raise ApiError(400, "wrong_teacher", f"{i}번 상자의 선생님이 이 교무실 소속이 아닙니다.")
            if s.teacher_id in seen:
                raise ApiError(400, "duplicate_teacher", f"{t.name} 선생님이 두 자리에 배치되었습니다.")
            seen.add(s.teacher_id)
        elif not s.label.strip():
            raise ApiError(400, "label_required", f"{i}번 상자에 선생님이나 이름표를 넣어 주세요.")
    db.execute(delete(Seat).where(Seat.office_id == office_id))
    for s, (w, h, rot) in zip(body.seats, sizes, strict=True):
        label = "" if s.teacher_id is not None else s.label.strip()
        db.add(Seat(office_id=office_id, teacher_id=s.teacher_id, label=label, x=s.x, y=s.y, w=w, h=h, rot=rot))
    db.flush()
    audit.record(db, "layout.saved", f"office:{office_id}", {"seats": len(body.seats)}, auth.device.id)
    out = layout_of(db, office_id)
    queue_event(db, "layout.changed", out.model_dump(), events.school(auth.school_id))
    return out
