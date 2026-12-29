"""호출. PLAN 3.2, 5장."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.auth import KIOSK_KINDS, STUDENT_KINDS, TEACHER_KINDS, Auth, require
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Call
from app.schemas import CallCancelIn, CallCreateIn, CallOut, CallRespondIn
from app.services import calls as call_service
from app.services import devices as device_service
from app.services import policy
from app.services.ratelimit import limiter

router = APIRouter(prefix="/calls", tags=["호출"])


def call_out(call: Call, *, with_student: bool) -> CallOut:
    return CallOut(
        id=call.id, teacher_id=call.teacher_id, category=call.category,  # type: ignore[arg-type]
        category_label=call_service.category_label(call),
        status=call.status, auth_method=call.auth_method,  # type: ignore[arg-type]
        created_at=call.created_at, expires_at=call.expires_at, level=call.level,
        responded_at=call.responded_at, later_minutes=call.later_minutes, student_id=call.student_id if with_student else None,
    )


@router.post("", response_model=CallOut, status_code=201, summary="호출 만들기(학생 기기, 복도 단말기)")
def create_call(
    body: CallCreateIn,
    auth: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS)),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CallOut:
    dev = auth.device
    if dev.kind == "kiosk":
        wait = limiter.check_and_hit("kiosk_call", str(dev.id), settings.RL_KIOSK_CALL_PER_MIN, 60)
        if body.auth is None:
            raise ApiError(400, "auth_required", "학번을 입력해 주세요.")
        if body.auth.method == "qr":
            # QR 해석은 M0 결과(PLAN 4.2 분기)가 정해진 뒤에 붙인다. 원문은 저장·로그하지 않는다.
            raise ApiError(400, "qr_disabled", "QR 인식은 아직 쓸 수 없습니다. 학번으로 입력해 주세요.")
        if not settings.KIOSK_MANUAL_ID_ENABLED:
            raise ApiError(400, "manual_disabled", "학번 입력을 쓸 수 없습니다.")
        student_id = device_service.validate_student_id(policy.for_school(db, settings, auth.school_id), body.auth.student_id)
        method = "manual"
    else:
        wait = limiter.check_and_hit("write", str(dev.id), settings.RL_WRITE_PER_DEVICE_PER_MIN, 60)
        if body.auth is not None:
            raise ApiError(400, "auth_not_allowed", "이 기기에서는 학번을 따로 보내지 않습니다.")
        student_id = dev.student_id or ""
        method = "device"
    if wait is not None:
        raise ApiError(429, "rate_limited", "요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
    call = call_service.create(
        db, settings, origin=dev, student_id=student_id, auth_method=method,
        teacher_id=body.teacher_id, category=body.category,
    )
    return call_out(call, with_student=dev.kind != "kiosk")


@router.get("/history", response_model=list[CallOut], summary="이 복도 단말기의 오늘 호출 내역(복도 단말기)")
def call_history(auth: Auth = Depends(require(*KIOSK_KINDS)), db: Session = Depends(get_session)) -> list[CallOut]:
    return [call_out(c, with_student=False) for c in call_service.kiosk_history(db, auth.device)]


@router.get("/{call_id}", response_model=CallOut, summary="호출 상태(만든 기기, 해당 교사)")
def get_call(
    call_id: str,
    auth: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS, *TEACHER_KINDS)),
    db: Session = Depends(get_session),
) -> CallOut:
    call = db.get(Call, call_id)
    dev = auth.device
    if call is None or not (call.origin_device_id == dev.id or (dev.teacher_id and call.teacher_id == dev.teacher_id)):
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    return call_out(call, with_student=dev.kind != "kiosk")


@router.post("/{call_id}/cancel", response_model=CallOut, summary="호출 취소(만든 기기. 복도 단말기는 학번을 다시 보낸다)")
def cancel_call(
    call_id: str,
    body: CallCancelIn | None = None,
    auth: Auth = Depends(require(*STUDENT_KINDS, *KIOSK_KINDS)),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CallOut:
    student_id = None
    if auth.device.kind == "kiosk":
        # 학번 맞히기 시도를 막는다(호출 만들기와 같은 한도)
        wait = limiter.check_and_hit("kiosk_cancel", str(auth.device.id), settings.RL_KIOSK_CALL_PER_MIN, 60)
        if wait is not None:
            raise ApiError(429, "rate_limited", "요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.", wait)
        if body is None:
            raise ApiError(400, "auth_required", "학번을 입력해 주세요.")
        student_id = device_service.validate_student_id(policy.for_school(db, settings, auth.school_id), body.student_id)
    call = call_service.cancel(db, call_id, auth.device, student_id)
    return call_out(call, with_student=auth.kind != "kiosk")


@router.post("/{call_id}/respond", response_model=CallOut, summary="교사 응답: now/later/decline")
def respond_call(
    call_id: str, body: CallRespondIn, auth: Auth = Depends(require(*TEACHER_KINDS)),
    db: Session = Depends(get_session),
) -> CallOut:
    call = call_service.respond(db, call_id, auth.device, body.action, body.minutes)
    return call_out(call, with_student=True)

