"""관리자 웹에서 기기 등록 코드 발급, 기기 목록·폐기(사용자 지시 2026-12-01).

CLI(pair-code, devices)와 같은 서비스 함수를 쓴다. 코드는 응답 본문으로 한 번만 돌려주고
저장·로그·URL에 남기지 않는다(DB에는 해시만). 응답은 캐시하지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.api.auth import Auth, require_admin
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Classroom, Device, Office, Teacher
from app.schemas import Strict
from app.security import format_pair_code, mask_student_id
from app.services import audit, tenancy
from app.services.devices import issue_pair_code, revoke_device

router = APIRouter(prefix="/admin", tags=["기기(관리자)"])
ADMIN = require_admin()

TARGET_KIND = {"teacher": "teacher", "kiosk": "kiosk", "board": "board", "monitor": "office_monitor", "admin": "admin",
               "classroom": "classroom"}


class PairCodeIn(Strict):
    target: Literal["teacher", "kiosk", "board", "monitor", "admin", "classroom"]
    teacher_id: int | None = None
    office_id: int | None = None
    classroom_id: int | None = None


class PairCodeOut(BaseModel):
    code: str
    expires_at: datetime
    target: str
    for_name: str


class DeviceRow(BaseModel):
    id: int
    kind: str
    label: str
    owner: str
    created_at: datetime
    last_seen_at: datetime | None
    state: Literal["active", "revoked", "expired"]
    is_me: bool


@router.post("/pair-codes", response_model=PairCodeOut, status_code=201, summary="1회용 기기 등록 코드 발급")
def new_pair_code(
    body: PairCodeIn,
    response: Response,
    auth: Auth = Depends(ADMIN),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PairCodeOut:
    ttl = timedelta(hours=settings.PAIR_CODE_TTL_H)
    kind = TARGET_KIND[body.target]
    sid = auth.school_id
    if body.target == "teacher":
        t = tenancy.teacher_in(db, sid, body.teacher_id)
        if t is None or not t.active:
            raise ApiError(400, "wrong_teacher", "선생님을 고르세요.")
        code, row = issue_pair_code(db, kind, school_id=sid, teacher_id=t.id, ttl=ttl)
        for_name = f"{t.name}T"
    elif body.target == "classroom":
        room = db.get(Classroom, body.classroom_id) if body.classroom_id is not None else None
        if room is None or not room.active or room.school_id != sid:
            raise ApiError(400, "wrong_classroom", "학급을 고르세요.")
        code, row = issue_pair_code(db, kind, school_id=sid, classroom_id=room.id, ttl=ttl)
        for_name = f"{room.grade}학년 {room.class_no}반 전자칠판"
    elif body.target == "admin":
        code, row = issue_pair_code(db, kind, school_id=sid, ttl=ttl)
        for_name = "관리자"
    else:
        o = tenancy.office_in(db, sid, body.office_id)
        if o is None or not o.active:
            raise ApiError(400, "wrong_office", "교무실을 고르세요.")
        code, row = issue_pair_code(db, kind, school_id=sid, office_id=o.id, ttl=ttl)
        for_name = o.name
    audit.record(db, "pair_code.issued", body.target, {"kind": row.kind, "via": "admin_web"}, auth.device.id)
    response.headers["Cache-Control"] = "no-store"
    return PairCodeOut(code=format_pair_code(code), expires_at=row.expires_at, target=body.target, for_name=for_name)


@router.get("/devices", response_model=list[DeviceRow], summary="등록된 기기 목록")
def list_devices(auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[DeviceRow]:
    now = clock.now()
    sid = auth.school_id
    teachers = {t.id: t.name for t in db.scalars(select(Teacher).where(Teacher.school_id == sid)).all()}
    offices = {o.id: o.name for o in db.scalars(select(Office).where(Office.school_id == sid)).all()}
    rooms = {r.id: f"{r.grade}학년 {r.class_no}반" for r in db.scalars(select(Classroom).where(Classroom.school_id == sid)).all()}
    out = []
    for d in db.scalars(select(Device).where(Device.school_id == sid).order_by(Device.id.desc())).all():
        if d.teacher_id:
            owner = f"{teachers.get(d.teacher_id, '?')}T"
        elif d.classroom_id:
            owner = rooms.get(d.classroom_id, "?")
        elif d.office_id:
            owner = offices.get(d.office_id, "?")
        elif d.student_id:
            owner = mask_student_id(d.student_id)
        else:
            owner = ""
        state = "revoked" if d.revoked_at else ("expired" if d.expires_at and d.expires_at <= now else "active")
        out.append(DeviceRow(id=d.id, kind=d.kind, label=d.label, owner=owner, created_at=d.created_at,
                             last_seen_at=d.last_seen_at, state=state, is_me=d.id == auth.device.id))
    return out


@router.post("/devices/{device_id}/revoke", response_model=list[DeviceRow], summary="기기 폐기")
def revoke(device_id: int, auth: Auth = Depends(ADMIN), db: Session = Depends(get_session)) -> list[DeviceRow]:
    d = db.get(Device, device_id)
    if d is None or d.school_id != auth.school_id:
        raise ApiError(404, "not_found", "기기를 찾을 수 없습니다.")
    if d.id == auth.device.id:
        raise ApiError(409, "cannot_revoke_self", "지금 쓰고 있는 관리자 기기는 여기서 폐기할 수 없습니다.")
    revoke_device(db, d, "admin_web", auth.device.id)
    db.flush()
    return list_devices(auth, db)
