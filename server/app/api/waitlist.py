"""미리 줄서기 API(사용자 지시 2026-12-01). 규칙은 app/services/waitlist.py."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import KIOSK_KINDS, TEACHER_KINDS, Auth, require
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Teacher
from app.schemas import Strict
from app.services import devices as device_service
from app.services import waitlist as service
from app.services.ratelimit import limiter

router = APIRouter(tags=["미리 줄서기"])


class WaitlistIn(Strict):
    teacher_id: int
    student_id: str = Field(max_length=20)
    phone: str = Field(max_length=20)


class WaitlistAdded(BaseModel):
    ok: bool = True


class WaitlistItem(BaseModel):
    id: int
    student_id: str
    phone: str
    created_at: str


@router.post("/waitlist", response_model=WaitlistAdded, status_code=201, summary="미리 줄서기(복도 단말기)")
def add(
    body: WaitlistIn,
    auth: Auth = Depends(require(*KIOSK_KINDS)),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> WaitlistAdded:
    wait = limiter.check_and_hit("kiosk_waitlist", str(auth.device.id), settings.RL_KIOSK_CALL_PER_MIN, 60)
    if wait is not None:
        raise ApiError(429, "rate_limited", "요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    teacher = db.get(Teacher, body.teacher_id)
    if teacher is None or not teacher.active or teacher.school_id != auth.school_id:
        raise ApiError(404, "not_found", "선생님을 찾을 수 없습니다.")
    sid = device_service.validate_student_id(settings, body.student_id)
    phone = service.clean_phone(body.phone)
    service.add(db, teacher, sid, phone, auth.device)
    return WaitlistAdded()  # 전화번호·학번은 돌려주지 않는다(복도 화면)


TEACHER = require(*TEACHER_KINDS)


@router.get("/teacher/waitlist", response_model=list[WaitlistItem], summary="내게 줄선 학생(먼저 온 순)")
def mine(auth: Auth = Depends(TEACHER), db: Session = Depends(get_session)) -> list[dict]:
    return service.list_for(db, auth.device.teacher_id)


@router.post("/teacher/waitlist/{entry_id}/done", status_code=204, summary="연락함(목록에서 지우고 전화번호도 지움)")
def done(entry_id: int, auth: Auth = Depends(TEACHER), db: Session = Depends(get_session)) -> None:
    service.done(db, auth.device.teacher_id, entry_id, auth.device.id)
